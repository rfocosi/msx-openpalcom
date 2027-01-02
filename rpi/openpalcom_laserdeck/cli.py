"""Command-line entry point for OpenPalcom LaserDeck."""

from __future__ import annotations

import argparse
import json
import logging
import signal
import sys
import time
from pathlib import Path

from .backends.base import DryRunBackend
from .controller import LDController
from .inputs import CommandInput, FileTailInput, SerialInput, StdinInput

log = logging.getLogger("openpalcom-laserdeck")


def _load_chapters(path: str | None) -> dict[int, int]:
    if not path:
        return {}
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return {int(k): int(v) for k, v in raw.items()}


def _build_backend(args: argparse.Namespace):
    if args.backend == "dryrun":
        return DryRunBackend()

    if not args.video:
        raise SystemExit(f"--video is required for backend '{args.backend}'")

    if args.backend == "mpv":
        from .backends.mpv_backend import MpvBackend

        return MpvBackend(video_path=args.video, fps=args.fps)

    if args.backend == "gstreamer":
        from .backends.gstreamer_compositor import GStreamerCompositorBackend

        return GStreamerCompositorBackend(
            video_path=args.video,
            capture=args.capture,
            width=args.width,
            height=args.height,
            fps=args.fps,
            key_threshold=args.key_threshold,
            use_gl=not args.no_gl,
            video_sink=args.video_sink,
            audio_sink=args.audio_sink,
            cas_audio_sink=args.cas_audio_sink,
            cas_remod=args.cas_remod,
            cas_baud=args.cas_baud,
            window_title=args.window_title,
        )

    raise SystemExit(f"Unknown backend: {args.backend}")


def _build_input(args: argparse.Namespace) -> CommandInput:
    if args.serial:
        return SerialInput(port=args.serial, baudrate=args.baud)
    if args.file:
        return FileTailInput(path=args.file, from_start=args.from_start)
    if args.stdin:
        return StdinInput()
    raise SystemExit("Specify one input source: --serial, --file, or --stdin")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="OpenPalcom LaserDeck — MSX LaserDisc player & live video compositor for Raspberry Pi 4/5."
    )
    p.add_argument("--video", help="Path to LaserDisc video file (MP4/MKV/etc.)")
    p.add_argument(
        "--capture",
        default="none",
        help="MSX capture device: 'none', 'test', 'x11:<window-name-or-xid>' (e.g. 'x11:openMSX'), or V4L2 device like '/dev/video0' (default: none)",
    )
    p.add_argument(
        "--backend",
        choices=("gstreamer", "mpv", "dryrun"),
        default="gstreamer",
        help="Video playback/compositor backend (default: gstreamer)",
    )

    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--serial", help="Serial device (e.g. /dev/ttyACM0 or /dev/ttyUSB0)")
    src.add_argument("--file", help="Command log file to tail (e.g. openMSX printer.log)")
    src.add_argument("--stdin", action="store_true", help="Read commands from stdin")

    p.add_argument("--baud", type=int, default=4800, help="Serial baud rate (default: 4800)")
    p.add_argument("--from-start", action="store_true", help="Read --file from byte 0")
    p.add_argument("--once", action="store_true", help="Process available input and exit")
    p.add_argument("--fps", type=float, default=29.97, help="LD video frame rate (default: 29.97)")
    p.add_argument("--chapters", help="Optional JSON file mapping chapter -> start frame")
    p.add_argument("--width", type=int, default=720, help="Output width (default: 720)")
    p.add_argument("--height", type=int, default=480, help="Output height (default: 480)")
    p.add_argument(
        "--key-threshold",
        type=float,
        default=0.08,
        help="GLSL luma black-key threshold for MSX superimpose (default: 0.08)",
    )
    p.add_argument("--no-gl", action="store_true", help="Use CPU GStreamer compositor")
    p.add_argument(
        "--window-title",
        default="OpenPalcom LaserDeck",
        help="Player window title when using an X11 GL video sink (default: 'OpenPalcom LaserDeck')",
    )
    p.add_argument("--video-sink", help="Override GStreamer video sink (e.g. waylandsink, fakesink)")
    p.add_argument("--audio-sink", help="Override GStreamer audio sink (e.g. autoaudiosink, fakesink)")
    p.add_argument(
        "--cas-audio-sink",
        help="Optional GStreamer sink receiving cassette FSK audio for MSX CMT EAR (e.g. 'alsasink device=plughw:1,0')",
    )
    p.add_argument(
        "--cas-remod",
        action="store_true",
        help="Decode Palcom half-cycle FM from LD video and play standard MSX FSK WAV on --cas-audio-sink when LD\\r arrives",
    )
    p.add_argument(
        "--cas-baud",
        type=int,
        choices=(1200, 2400),
        default=2400,
        help="Baud rate for --cas-remod synthesized MSX cassette audio (default: 2400)",
    )
    p.add_argument(
        "--media-dir",
        action="append",
        default=None,
        help="Override media scan directory for LDLIST/LDLOAD (may be repeated)",
    )
    p.add_argument(
        "--state-file",
        default=None,
        help="Optional path to persist the selected video across reboots (LDLOAD)",
    )
    p.add_argument("--verbose", "-v", action="store_true", help="Enable debug logging")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    chapters = _load_chapters(args.chapters)
    backend = _build_backend(args)
    cmd_input = _build_input(args)
    controller = LDController(
        backend=backend,
        fps=args.fps,
        chapters=chapters,
        ack_callback=cmd_input.write_reply,
        media_dirs=[Path(d) for d in args.media_dir] if args.media_dir else None,
        state_file=Path(args.state_file) if args.state_file else None,
        active_video=Path(args.video) if args.video else None,
    )

    running = True

    def _stop_handler(_signum, _frame):
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, _stop_handler)
    signal.signal(signal.SIGTERM, _stop_handler)

    backend.start()
    try:
        while running:
            if not backend.poll():
                log.info("Backend stopped or output window closed; exiting")
                break
            commands = cmd_input.read_commands()
            for line in commands:
                log.debug("RX: %r", line)
                reply = controller.handle_line(line)
                if reply:
                    cmd_input.write_reply(reply)

            controller.poll_stop_marker()
            controller.poll_timers()

            if args.once:
                if isinstance(cmd_input, FileTailInput):
                    for line in cmd_input.flush():
                        controller.handle_line(line)
                break

            if isinstance(cmd_input, StdinInput) and cmd_input.eof:
                break

            time.sleep(0.03)
    finally:
        cmd_input.close()
        backend.stop()

    return 0


if __name__ == "__main__":
    sys.exit(main())
