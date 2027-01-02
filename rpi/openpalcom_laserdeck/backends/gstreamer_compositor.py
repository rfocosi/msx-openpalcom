"""Dual-pipeline GStreamer 1.0 LaserDisc player + live MSX compositor backend.

Pipeline 1 (LD Player):
    filesrc -> decodebin -> video -> videoconvert -> videoscale -> RGBA -> textoverlay -> appsink
                         -> audio -> audioconvert -> audiopanorama -> volume -> audio_sink

Pipeline 2 (Live MSX + Compositor):
    appsrc (latest LD frame or black) -> [glupload -> glcolorconvert] -> mixer sink_0 (z=0)
    MSX capture (v4l2src / videotestsrc) -> [glupload -> glcolorconvert -> glshader keyer] -> mixer sink_1 (z=1)
    mixer -> video_sink

Decoupling via appsink -> appsrc guarantees pausing, seeking, or stopping the
LaserDisc never freezes or interrupts the live MSX screen.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from .base import LDPlayerBackend

log = logging.getLogger(__name__)

# GLSL fragment shader for black-key superimposing MSX video over LD video.
MSX_KEY_FRAGMENT_SHADER = """
#version 100
#ifdef GL_ES
precision mediump float;
#endif
varying vec2 v_texcoord;
uniform sampler2D tex;
uniform float u_key_enable;
uniform float u_threshold;
void main() {
    vec4 c = texture2D(tex, v_texcoord);
    float luma = dot(c.rgb, vec3(0.299, 0.587, 0.114));
    float a = mix(1.0, smoothstep(u_threshold, u_threshold + 0.04, luma), u_key_enable);
    gl_FragColor = vec4(c.rgb, c.a * a);
}
"""


# Compact 5x7 uppercase bitmap font for the parked standby screen (capture="none").
_FONT_5X7: dict[str, tuple[str, ...]] = {
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    ":": ("00000", "00100", "00100", "00000", "00100", "00100", "00000"),
    ".": ("00000", "00000", "00000", "00000", "00000", "01100", "01100"),
    "/": ("00001", "00010", "00010", "00100", "01000", "01000", "10000"),
    "_": ("00000", "00000", "00000", "00000", "00000", "00000", "11111"),
    "(": ("00010", "00100", "01000", "01000", "01000", "00100", "00010"),
    ")": ("01000", "00100", "00010", "00010", "00010", "00100", "01000"),
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00110", "01000", "10000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("00110", "01000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00010", "01100"),
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01110", "10001", "10000", "10000", "10000", "10001", "01110"),
    "D": ("11100", "10010", "10001", "10001", "10001", "10010", "11100"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01110", "10001", "10000", "10111", "10001", "10001", "01110"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("01110", "00100", "00100", "00100", "00100", "00100", "01110"),
    "J": ("00111", "00010", "00010", "00010", "10010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
}


def _render_standby_frame(width: int, height: int, lines: list[str]) -> bytes:
    """Render centered crisp text on a dark navy RGBA frame."""
    bg = b"\x0c\x18\x2c\xff"
    buf = bytearray(bg * (width * height))
    if not lines or width <= 0 or height <= 0:
        return bytes(buf)

    clean_lines = [line.upper() for line in lines]
    max_len = max((len(line) for line in clean_lines), default=1)
    scale = min(max(1, (width * 4) // max(1, max_len * 6 * 5)), max(1, height // 180), 3)
    char_w = 6 * scale
    char_h = 7 * scale
    line_step = 12 * scale
    total_h = (len(clean_lines) - 1) * line_step + char_h
    start_y = max(0, (height - total_h) // 2)

    title_color = b"\x66\xe0\xff\xff"
    text_color = b"\xe8\xf0\xf8\xff"

    for row_idx, raw_line in enumerate(clean_lines):
        color = title_color if row_idx == 0 else text_color
        max_chars = max(1, (width - 8) // char_w)
        line = raw_line[:max_chars]
        line_w = len(line) * char_w - scale
        x0 = max(0, (width - line_w) // 2)
        y0 = start_y + row_idx * line_step
        for col_idx, ch in enumerate(line):
            glyph = _FONT_5X7.get(ch, _FONT_5X7[" "])
            cx = x0 + col_idx * char_w
            for gy, bits in enumerate(glyph):
                for gx, bit in enumerate(bits):
                    if bit != "1":
                        continue
                    px_start = cx + gx * scale
                    py_start = y0 + gy * scale
                    for sy in range(scale):
                        py = py_start + sy
                        if py < 0 or py >= height:
                            continue
                        row_off = py * width * 4
                        for sx in range(scale):
                            px = px_start + sx
                            if 0 <= px < width:
                                off = row_off + px * 4
                                buf[off : off + 4] = color
    return bytes(buf)


def _build_overlay_backdrop(width: int, height: int, line_count: int) -> bytes:
    """Create a transparent RGBA frame with a translucent dark card & cyan border."""
    buf = bytearray(width * height * 4)
    if width < 40 or height < 40:
        return bytes(buf)

    x0 = 16
    x1 = width - 16
    y0 = 16
    y1 = min(height - 16, 46 + max(1, line_count) * 24)
    bg = b"\x08\x12\x24\xf0"
    border = b"\x40\xc0\xf0\xf0"
    span_w = x1 - x0
    row_bg = bg * span_w
    row_border = border * span_w

    for y in range(y0, y1):
        row_off = (y * width + x0) * 4
        if y < y0 + 2 or y >= y1 - 2:
            buf[row_off : row_off + span_w * 4] = row_border
        else:
            buf[row_off : row_off + span_w * 4] = row_bg
            buf[row_off : row_off + 8] = border + border
            buf[row_off + (span_w - 2) * 4 : row_off + span_w * 4] = border + border

    return bytes(buf)


def _request_pad(element, name: str):
    if hasattr(element, "request_pad_simple"):
        return element.request_pad_simple(name)
    return element.get_request_pad(name)


_XWININFO_LINE_RE = re.compile(r'^(\s+)(0x[0-9a-fA-F]+)\s+"([^"]*)":\s*\(([^)]*)\)')


def _parse_xwininfo_tree(output: str) -> list[tuple[int, int, str, str]]:
    """Parse `xwininfo -root -tree` output into (indent, xid, title, wm_class)."""
    entries: list[tuple[int, int, str, str]] = []
    for line in output.splitlines():
        match = _XWININFO_LINE_RE.match(line)
        if not match:
            continue
        indent, xid_hex, title, wm_class = match.groups()
        entries.append((len(indent), int(xid_hex, 16), title, wm_class))
    return entries


def _find_x11_windows(title_query: str, *, exact: bool = False) -> list[int]:
    """Return X11 client window IDs matching `title_query`, deepest child first."""
    if not os.environ.get("DISPLAY") or shutil.which("xwininfo") is None:
        return []
    try:
        res = subprocess.run(
            ["xwininfo", "-root", "-tree"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if res.returncode != 0:
        return []

    needle = title_query.lower()
    matches: list[tuple[int, int]] = []
    for indent, xid, title, wm_class in _parse_xwininfo_tree(res.stdout):
        if "mutter-x11-frames" in wm_class.lower():
            continue
        if exact:
            if title != title_query:
                continue
        elif needle not in title.lower():
            continue
        matches.append((indent, xid))

    matches.sort(key=lambda item: item[0], reverse=True)
    return [xid for _, xid in matches]


def _resolve_x11_capture_xid(spec: str, timeout_s: float = 5.0) -> int:
    """Resolve an `x11:<xid-or-title>` capture specification to an X11 window ID."""
    target = spec.strip()
    if not target:
        raise RuntimeError("Empty X11 capture spec; expected x11:<window-name-or-xid>")
    try:
        return int(target, 0)
    except ValueError:
        pass

    deadline = time.monotonic() + timeout_s
    while True:
        xids = _find_x11_windows(target, exact=False)
        if xids:
            return xids[0]
        if time.monotonic() >= deadline:
            break
        time.sleep(0.15)
    raise RuntimeError(f"Could not find X11 window matching {target!r} within {timeout_s:.1f}s")


def _set_x11_window_title(xid: int, title: str) -> bool:
    """Set X11 title properties on a window via `xprop`."""
    if not os.environ.get("DISPLAY") or shutil.which("xprop") is None:
        return False
    ok = False
    for prop, fmt in (
        ("_NET_WM_NAME", "8u"),
        ("_NET_WM_ICON_NAME", "8u"),
        ("WM_NAME", "8s"),
        ("WM_ICON_NAME", "8s"),
    ):
        try:
            res = subprocess.run(
                ["xprop", "-id", hex(xid), "-f", prop, fmt, "-set", prop, title],
                capture_output=True,
                timeout=2.0,
                check=False,
            )
            if res.returncode == 0:
                ok = True
        except (OSError, subprocess.SubprocessError):
            continue
    return ok


class GStreamerCompositorBackend(LDPlayerBackend):
    """Plays an LD video file and composites a live MSX capture source over it."""

    def __init__(
        self,
        video_path: str | Path,
        capture: str = "none",
        width: int = 720,
        height: int = 480,
        fps: float = 29.97,
        output_fps: int = 30,
        key_threshold: float = 0.08,
        use_gl: bool = True,
        video_sink: str | None = None,
        audio_sink: str | None = None,
        cas_audio_sink: str | None = None,
        cas_remod: bool = False,
        cas_baud: int = 2400,
        window_title: str = "OpenPalcom LaserDeck",
    ) -> None:
        self.video_path = str(video_path)
        self.capture = capture
        self.width = width
        self.height = height
        self.fps = fps
        self.output_fps = output_fps
        self.key_threshold = key_threshold
        self.use_gl = use_gl
        self.video_sink_name = video_sink or ("glimagesink" if use_gl else "autovideosink")
        self.audio_sink_name = audio_sink or "autoaudiosink"
        self.cas_audio_sink_name = cas_audio_sink
        self.cas_remod = cas_remod
        self.cas_baud = cas_baud
        self.window_title = window_title

        self._pre_start_gl_xids: set[int] = set()
        self._window_titled: bool = False
        self._window_title_attempts: int = 0

        self._remod_dir: tempfile.TemporaryDirectory[str] | None = None
        self._remod_wav_path: str | None = None
        self._cas_pipeline = None

        self.errors: list[str] = []
        self._lock = threading.Lock()
        self._frame_size = width * height * 4
        self._black_frame = b"\x00\x00\x00\xff" * (width * height)
        self._transparent_frame = b"\x00\x00\x00\x00" * (width * height)
        if self.capture == "none":
            self._parked_frame = _render_standby_frame(
                width,
                height,
                [
                    "OPENPALCOM LASERDECK",
                    "READY - DISC PARKED",
                    f"VIDEO: {Path(self.video_path).name}",
                    "WAITING FOR MSX COMMANDS...",
                ],
            )
        else:
            self._parked_frame = self._black_frame
        self._latest_ld_frame: bytes = self._black_frame
        self._overlay_enabled: bool = False
        self._overlay_text: str = ""
        self._overlay_frame: bytes = self._transparent_frame
        self._overlay_dirty: bool = True
        self._parked = True
        self._last_frame_num = 0
        self._current_rate = 1.0
        self._video_mode = 1
        self._osd_enabled = False

        self._gst = None
        self._glib = None
        self._ld_pipeline = None
        self._comp_pipeline = None
        self._osd = None
        self._pan = None
        self._vol = None
        self._ld_src = None
        self._ld_pad = None
        self._msx_pad = None
        self._msx_key = None
        self._osd_src = None
        self._menu_osd = None
        self._osd_pad = None

        self._stop_pusher = threading.Event()
        self._pusher_thread: threading.Thread | None = None

    def start(self) -> None:
        import gi

        gi.require_version("Gst", "1.0")
        from gi.repository import GLib, Gst

        Gst.init(None)
        self._gst = Gst
        self._glib = GLib

        if self.cas_remod and self.cas_audio_sink_name:
            self._prepare_remod_wav()

        self._build_ld_pipeline(Gst)
        self._build_compositor_pipeline(Gst)

        if self.window_title and self.video_sink_name != "fakesink" and os.environ.get("DISPLAY"):
            self._pre_start_gl_xids = set(_find_x11_windows("OpenGL renderer", exact=True))
        else:
            self._pre_start_gl_xids = set()
        self._window_titled = False
        self._window_title_attempts = 0

        # Start compositor first so MSX video is live immediately
        self._comp_pipeline.set_state(Gst.State.PLAYING)
        ret, _, _ = self._comp_pipeline.get_state(5 * Gst.SECOND)
        if ret == Gst.StateChangeReturn.FAILURE:
            self._drain_bus_errors(self._comp_pipeline, "compositor")
            raise RuntimeError(f"Failed to start compositor pipeline: {self.errors}")

        self._try_apply_window_title()

        # Preroll LD pipeline to PAUSED (Still on frame 0)
        self._ld_pipeline.set_state(Gst.State.PAUSED)
        ret, _, _ = self._ld_pipeline.get_state(5 * Gst.SECOND)
        if ret == Gst.StateChangeReturn.FAILURE:
            self._drain_bus_errors(self._ld_pipeline, "openpalcom_laserdeck")
            raise RuntimeError(f"Failed to preroll LD pipeline: {self.errors}")

        self.set_video_mode(self._video_mode)

        self._stop_pusher.clear()
        self._pusher_thread = threading.Thread(target=self._push_loop, daemon=True)
        self._pusher_thread.start()

    def stop(self) -> None:
        self._stop_pusher.set()
        if self._pusher_thread is not None:
            self._pusher_thread.join(timeout=2.0)
            self._pusher_thread = None

        if self._gst is not None:
            if self._cas_pipeline is not None:
                self._drain_bus_errors(self._cas_pipeline, "cas_remod")
                self._cas_pipeline.set_state(self._gst.State.NULL)
                self._cas_pipeline = None
            if self._ld_pipeline is not None:
                self._drain_bus_errors(self._ld_pipeline, "openpalcom_laserdeck")
                self._ld_pipeline.set_state(self._gst.State.NULL)
            if self._comp_pipeline is not None:
                self._drain_bus_errors(self._comp_pipeline, "compositor")
                self._comp_pipeline.set_state(self._gst.State.NULL)

        if self._remod_dir is not None:
            self._remod_dir.cleanup()
            self._remod_dir = None
            self._remod_wav_path = None

    def _prepare_remod_wav(self) -> None:
        from ..palcom_fsk import blocks_to_msx_wav, extract_palcom_blocks, inspect_msx_tape_blocks

        log.info("Decoding Palcom FM track from %s for MSX re-modulation...", self.video_path)
        blocks = extract_palcom_blocks(self.video_path)
        if not blocks:
            log.warning("No Palcom FM blocks found in %s; --cas-remod will be silent", self.video_path)
            return
        info = inspect_msx_tape_blocks(blocks)
        wav_bytes = blocks_to_msx_wav(blocks, baud=self.cas_baud)
        self._remod_dir = tempfile.TemporaryDirectory(prefix="openpalcom_remod_")
        wav_path = Path(self._remod_dir.name) / "ld_boot.wav"
        wav_path.write_bytes(wav_bytes)
        self._remod_wav_path = str(wav_path)
        log.info(
            "Prepared re-modulated MSX WAV (%s %s, %d baud, %d bytes)",
            info["type"],
            info["name"],
            self.cas_baud,
            len(wav_bytes),
        )

    def trigger_ld_boot(self) -> None:
        if not (self.cas_remod and self.cas_audio_sink_name and self._remod_wav_path):
            return
        Gst = self._gst
        if self._cas_pipeline is not None:
            self._drain_bus_errors(self._cas_pipeline, "cas_remod")
            self._cas_pipeline.set_state(Gst.State.NULL)
            self._cas_pipeline = None

        pipe = Gst.Pipeline.new("cas_remod")
        src = self._make(Gst, "filesrc", "cas_filesrc")
        src.set_property("location", self._remod_wav_path)
        wav = self._make(Gst, "wavparse", "cas_wavparse")
        conv = self._make(Gst, "audioconvert", "cas_aconv")
        resamp = self._make(Gst, "audioresample", "cas_aresamp")
        sink = self._make_sink(Gst, self.cas_audio_sink_name, "cas_sink")
        for el in (src, wav, conv, resamp, sink):
            pipe.add(el)
        src.link(wav)
        wav.link(conv)
        conv.link(resamp)
        resamp.link(sink)
        self._cas_pipeline = pipe
        pipe.set_state(Gst.State.PLAYING)

    def _make(self, Gst, factory: str, name: str | None = None):
        el = Gst.ElementFactory.make(factory, name)
        if el is None:
            raise RuntimeError(f"GStreamer element '{factory}' is not available")
        return el

    def _make_sink(self, Gst, spec: str, name: str):
        if any(ch.isspace() for ch in spec):
            el = Gst.parse_bin_from_description(spec, True)
            el.set_name(name)
            return el
        return self._make(Gst, spec, name)

    def _build_ld_pipeline(self, Gst) -> None:
        pipe = Gst.Pipeline.new("openpalcom_laserdeck")
        src = self._make(Gst, "filesrc", "ld_filesrc")
        src.set_property("location", self.video_path)
        dec = self._make(Gst, "decodebin", "ld_decodebin")

        # Video branch
        vq = self._make(Gst, "queue", "ld_vq")
        vconv = self._make(Gst, "videoconvert", "ld_vconv")
        vscale = self._make(Gst, "videoscale", "ld_vscale")
        vcaps = self._make(Gst, "capsfilter", "ld_vcaps")
        vcaps.set_property(
            "caps",
            Gst.Caps.from_string(f"video/x-raw,format=RGBA,width={self.width},height={self.height}"),
        )
        osd = self._make(Gst, "textoverlay", "ld_osd")
        osd.set_property("silent", True)
        osd.set_property("valignment", "top")
        osd.set_property("halignment", "left")
        osd.set_property("font-desc", "Sans Bold 22")
        sink = self._make(Gst, "appsink", "ld_sink")
        sink.set_property("emit-signals", True)
        sink.set_property("max-buffers", 2)
        sink.set_property("drop", True)
        sink.set_property("sync", True)
        sink.connect("new-sample", self._on_ld_sample)

        # Audio branch
        aq = self._make(Gst, "queue", "ld_aq")
        aconv = self._make(Gst, "audioconvert", "ld_aconv")
        pan = self._make(Gst, "audiopanorama", "ld_pan")
        vol = self._make(Gst, "volume", "ld_vol")
        asink = self._make_sink(Gst, self.audio_sink_name, "ld_asink")

        for el in (src, dec, vq, vconv, vscale, vcaps, osd, sink, aq, aconv):
            pipe.add(el)

        src.link(dec)
        vq.link(vconv)
        vconv.link(vscale)
        vscale.link(vcaps)
        vcaps.link(osd)
        osd.link(sink)

        aq.link(aconv)

        if self.cas_audio_sink_name and not self.cas_remod:
            # Split stereo audio: TV gets pan/volume-controlled mix;
            # MSX cassette EAR gets raw, unmuted, unmodified Right channel (src_1).
            acaps = self._make(Gst, "capsfilter", "ld_acaps")
            acaps.set_property("caps", Gst.Caps.from_string("audio/x-raw,channels=2"))
            atee = self._make(Gst, "tee", "ld_atee")
            tv_q = self._make(Gst, "queue", "ld_tv_q")
            cas_q = self._make(Gst, "queue", "ld_cas_q")
            deint = self._make(Gst, "deinterleave", "ld_deint")
            left_q = self._make(Gst, "queue", "ld_left_q")
            left_sink = self._make(Gst, "fakesink", "ld_left_sink")
            left_sink.set_property("sync", False)
            left_sink.set_property("async", False)
            right_q = self._make(Gst, "queue", "ld_right_q")
            right_conv = self._make(Gst, "audioconvert", "ld_right_conv")
            right_resamp = self._make(Gst, "audioresample", "ld_right_resamp")
            cas_sink = self._make_sink(Gst, self.cas_audio_sink_name, "ld_cas_sink")

            for el in (
                acaps,
                atee,
                tv_q,
                pan,
                vol,
                asink,
                cas_q,
                deint,
                left_q,
                left_sink,
                right_q,
                right_conv,
                right_resamp,
                cas_sink,
            ):
                pipe.add(el)

            aconv.link(acaps)
            acaps.link(atee)

            atee.link(tv_q)
            tv_q.link(pan)
            pan.link(vol)
            vol.link(asink)

            atee.link(cas_q)
            cas_q.link(deint)

            left_q.link(left_sink)
            right_q.link(right_conv)
            right_conv.link(right_resamp)
            right_resamp.link(cas_sink)

            def on_deint_pad(_deint, pad):
                pad_name = pad.get_name()
                if pad_name == "src_0":
                    target = left_q.get_static_pad("sink")
                elif pad_name == "src_1":
                    target = right_q.get_static_pad("sink")
                else:
                    return
                if target and not target.is_linked():
                    pad.link(target)

            deint.connect("pad-added", on_deint_pad)
        else:
            for el in (pan, vol, asink):
                pipe.add(el)
            aconv.link(pan)
            pan.link(vol)
            vol.link(asink)

        def on_pad_added(_decodebin, pad):
            caps = pad.get_current_caps() or pad.query_caps(None)
            if not caps or caps.get_size() == 0:
                return
            struct_name = caps.get_structure(0).get_name()
            if struct_name.startswith("video/"):
                target = vq.get_static_pad("sink")
            elif struct_name.startswith("audio/"):
                target = aq.get_static_pad("sink")
            else:
                return
            if target and not target.is_linked():
                pad.link(target)

        dec.connect("pad-added", on_pad_added)

        self._ld_pipeline = pipe
        self._osd = osd
        self._pan = pan
        self._vol = vol

    def _build_compositor_pipeline(self, Gst) -> None:
        pipe = Gst.Pipeline.new("msx_compositor")

        ld_src = self._make(Gst, "appsrc", "ld_src")
        ld_src.set_property("is-live", True)
        ld_src.set_property("format", Gst.Format.TIME)
        ld_src.set_property("do-timestamp", True)
        ld_src.set_property("block", False)
        ld_src.set_property("max-bytes", self._frame_size * 2)
        ld_src.set_property(
            "caps",
            Gst.Caps.from_string(
                f"video/x-raw,format=RGBA,width={self.width},height={self.height},framerate={self.output_fps}/1"
            ),
        )
        ld_q = self._make(Gst, "queue", "comp_ld_q")
        ld_q.set_property("max-size-buffers", 2)
        ld_q.set_property("leaky", 2)  # downstream
        pipe.add(ld_src)
        pipe.add(ld_q)
        ld_src.link(ld_q)

        if self.use_gl:
            mix = self._make(Gst, "glvideomixer", "mix")
            mix.set_property("background", "black")
            ld_up = self._make(Gst, "glupload", "ld_glup")
            ld_cc = self._make(Gst, "glcolorconvert", "ld_glcc")
            out_caps = self._make(Gst, "capsfilter", "out_caps")
            out_caps.set_property(
                "caps",
                Gst.Caps.from_string(
                    f"video/x-raw(memory:GLMemory),width={self.width},height={self.height},framerate={self.output_fps}/1"
                ),
            )
            vsink = self._make_sink(Gst, self.video_sink_name, "vsink")
            for el in (ld_up, ld_cc, mix, out_caps, vsink):
                pipe.add(el)
            ld_q.link(ld_up)
            ld_up.link(ld_cc)
            ld_pad = _request_pad(mix, "sink_%u")
            ld_pad.set_property("zorder", 0)
            ld_pad.set_property("alpha", 1.0)
            ld_cc.get_static_pad("src").link(ld_pad)
            mix.link(out_caps)
            out_caps.link(vsink)
        else:
            mix = self._make(Gst, "compositor", "mix")
            mix.set_property("background", "black")
            vconv_out = self._make(Gst, "videoconvert", "out_vconv")
            vsink = self._make_sink(Gst, self.video_sink_name, "vsink")
            for el in (mix, vconv_out, vsink):
                pipe.add(el)
            ld_pad = _request_pad(mix, "sink_%u")
            ld_pad.set_property("zorder", 0)
            ld_pad.set_property("alpha", 1.0)
            ld_q.get_static_pad("src").link(ld_pad)
            mix.link(vconv_out)
            vconv_out.link(vsink)

        self._ld_src = ld_src
        self._ld_pad = ld_pad

        # Optional live MSX capture branch
        if self.capture != "none":
            msx_rate = None
            if self.capture == "test":
                msx_src = self._make(Gst, "videotestsrc", "msx_src")
                msx_src.set_property("is-live", True)
                msx_src.set_property("pattern", "ball")
            elif self.capture.startswith("x11:"):
                xid = _resolve_x11_capture_xid(self.capture[4:])
                log.info("Capturing live X11 window %s for MSX overlay", hex(xid))
                msx_src = self._make(Gst, "ximagesrc", "msx_src")
                msx_src.set_property("xid", xid)
                msx_src.set_property("use-damage", False)
                msx_src.set_property("show-pointer", False)
                msx_rate = self._make(Gst, "capsfilter", "msx_rate")
                msx_rate.set_property(
                    "caps",
                    Gst.Caps.from_string(f"video/x-raw,framerate={self.output_fps}/1"),
                )
            else:
                msx_src = self._make(Gst, "v4l2src", "msx_src")
                msx_src.set_property("device", self.capture)

            msx_q = self._make(Gst, "queue", "msx_q")
            msx_q.set_property("max-size-buffers", 2)
            msx_q.set_property("leaky", 2)  # downstream
            msx_conv = self._make(Gst, "videoconvert", "msx_vconv")
            msx_scale = self._make(Gst, "videoscale", "msx_vscale")
            msx_caps = self._make(Gst, "capsfilter", "msx_caps")
            msx_caps.set_property(
                "caps",
                Gst.Caps.from_string(
                    f"video/x-raw,format=RGBA,width={self.width},height={self.height}"
                ),
            )
            for el in (msx_src, msx_q, msx_conv, msx_scale, msx_caps):
                pipe.add(el)
            if msx_rate is not None:
                pipe.add(msx_rate)
                msx_src.link(msx_rate)
                msx_rate.link(msx_q)
            else:
                msx_src.link(msx_q)
            msx_q.link(msx_conv)
            msx_conv.link(msx_scale)
            msx_scale.link(msx_caps)

            if self.use_gl:
                msx_up = self._make(Gst, "glupload", "msx_glup")
                msx_cc = self._make(Gst, "glcolorconvert", "msx_glcc")
                msx_key = self._make(Gst, "glshader", "msx_key")
                msx_key.set_property("fragment", MSX_KEY_FRAGMENT_SHADER)
                for el in (msx_up, msx_cc, msx_key):
                    pipe.add(el)
                msx_caps.link(msx_up)
                msx_up.link(msx_cc)
                msx_cc.link(msx_key)
                msx_pad = _request_pad(mix, "sink_%u")
                msx_pad.set_property("zorder", 1)
                msx_pad.set_property("alpha", 1.0)
                msx_key.get_static_pad("src").link(msx_pad)
                self._msx_key = msx_key
            else:
                msx_key = self._make(Gst, "alpha", "msx_key")
                msx_key.set_property("method", "custom")
                msx_key.set_property("target-r", 0)
                msx_key.set_property("target-g", 0)
                msx_key.set_property("target-b", 0)
                msx_key.set_property("angle", 15.0)
                msx_key.set_property("black-sensitivity", 128)
                msx_key.set_property("white-sensitivity", 0)
                msx_conv2 = self._make(Gst, "videoconvert", "msx_vconv2")
                pipe.add(msx_key)
                pipe.add(msx_conv2)
                msx_caps.link(msx_conv2)
                msx_conv2.link(msx_key)
                msx_pad = _request_pad(mix, "sink_%u")
                msx_pad.set_property("zorder", 1)
                msx_pad.set_property("alpha", 1.0)
                msx_key.get_static_pad("src").link(msx_pad)
                self._msx_key = msx_key

            self._msx_pad = msx_pad

        # Top-layer OSD overlay branch (zorder=2) for media list & load notices
        osd_src = self._make(Gst, "appsrc", "osd_src")
        osd_src.set_property("is-live", True)
        osd_src.set_property("format", Gst.Format.TIME)
        osd_src.set_property("do-timestamp", True)
        osd_src.set_property("block", False)
        osd_src.set_property("max-bytes", self._frame_size * 2)
        osd_src.set_property(
            "caps",
            Gst.Caps.from_string(
                f"video/x-raw,format=RGBA,width={self.width},height={self.height},framerate=0/1"
            ),
        )
        osd_q = self._make(Gst, "queue", "comp_osd_q")
        osd_q.set_property("max-size-buffers", 2)
        osd_q.set_property("leaky", 2)  # downstream
        menu_osd = self._make(Gst, "textoverlay", "menu_osd")
        menu_osd.set_property("silent", True)
        menu_osd.set_property("valignment", "top")
        menu_osd.set_property("halignment", "left")
        menu_osd.set_property("line-alignment", "left")
        menu_osd.set_property("xpad", 32)
        menu_osd.set_property("ypad", 26)
        menu_osd.set_property("font-desc", "DejaVu Sans Mono Bold 14")
        menu_osd.set_property("shaded-background", False)
        menu_osd.set_property("draw-outline", True)
        menu_osd.set_property("draw-shadow", False)
        menu_osd.set_property("color", 0xFFFFFFFF)
        menu_osd.set_property("outline-color", 0xFF000000)

        osd_vconv_in = self._make(Gst, "videoconvert", "osd_vconv_in")
        osd_vconv = self._make(Gst, "videoconvert", "osd_vconv")
        for el in (osd_src, osd_q, osd_vconv_in, menu_osd, osd_vconv):
            pipe.add(el)
        osd_src.link(osd_q)
        osd_q.link(osd_vconv_in)
        osd_vconv_in.link(menu_osd)
        menu_osd.link(osd_vconv)

        osd_pad = _request_pad(mix, "sink_%u")
        osd_pad.set_property("zorder", 2)
        osd_pad.set_property("alpha", 0.0)
        if self.use_gl:
            osd_up = self._make(Gst, "glupload", "osd_glup")
            osd_cc = self._make(Gst, "glcolorconvert", "osd_glcc")
            for el in (osd_up, osd_cc):
                pipe.add(el)
            osd_vconv.link(osd_up)
            osd_up.link(osd_cc)
            osd_cc.get_static_pad("src").link(osd_pad)
        else:
            osd_vconv.get_static_pad("src").link(osd_pad)

        self._osd_src = osd_src
        self._menu_osd = menu_osd
        self._osd_pad = osd_pad

        self._comp_pipeline = pipe

    def _on_ld_sample(self, sink):
        sample = sink.emit("pull-sample")
        if sample is None:
            return self._gst.FlowReturn.OK
        buf = sample.get_buffer()
        if buf is None:
            return self._gst.FlowReturn.OK
        ok, map_info = buf.map(self._gst.MapFlags.READ)
        if ok:
            try:
                if len(map_info.data) == self._frame_size:
                    with self._lock:
                        self._latest_ld_frame = bytes(map_info.data)
                        if buf.pts != self._gst.CLOCK_TIME_NONE:
                            self._last_frame_num = int((buf.pts / self._gst.SECOND) * self.fps)
            finally:
                buf.unmap(map_info)
        if self._osd_enabled and self._osd is not None:
            self._osd.set_property("text", f"{self._last_frame_num:05d}")
        return self._gst.FlowReturn.OK

    def _push_loop(self) -> None:
        Gst = self._gst
        interval = 1.0 / max(1, self.output_fps)
        last_osd_push = 0.0
        while not self._stop_pusher.is_set():
            t0 = time.monotonic()
            with self._lock:
                frame = self._parked_frame if self._parked else self._latest_ld_frame
                osd_dirty = self._overlay_dirty
                osd_enabled = self._overlay_enabled
                osd_text = self._overlay_text
                osd_frame = self._overlay_frame
                if osd_dirty:
                    self._overlay_dirty = False

            buf = Gst.Buffer.new_allocate(None, len(frame), None)
            buf.fill(0, frame)
            ret = self._ld_src.emit("push-buffer", buf)
            if ret in (Gst.FlowReturn.FLUSHING, Gst.FlowReturn.EOS, Gst.FlowReturn.ERROR):
                break

            if self._osd_src is not None and (osd_dirty or last_osd_push == 0.0 or (t0 - last_osd_push) >= 0.5):
                if osd_dirty:
                    if self._menu_osd is not None:
                        self._menu_osd.set_property("text", osd_text)
                        self._menu_osd.set_property("silent", not osd_enabled)
                    if self._osd_pad is not None:
                        self._osd_pad.set_property("alpha", 1.0 if osd_enabled else 0.0)
                osd_buf = Gst.Buffer.new_allocate(None, len(osd_frame), None)
                osd_buf.fill(0, osd_frame)
                self._osd_src.emit("push-buffer", osd_buf)
                last_osd_push = t0

            elapsed = time.monotonic() - t0
            remaining = interval - elapsed
            if remaining > 0:
                self._stop_pusher.wait(remaining)

    def _try_apply_window_title(self) -> None:
        self._window_title_attempts += 1
        if not self.window_title or self.video_sink_name == "fakesink" or not os.environ.get("DISPLAY"):
            self._window_titled = True
            return
        xids = [
            x
            for x in _find_x11_windows("OpenGL renderer", exact=True)
            if x not in self._pre_start_gl_xids
        ]
        if xids:
            if _set_x11_window_title(xids[0], self.window_title):
                log.info("Renamed player window %s to %r", hex(xids[0]), self.window_title)
            self._window_titled = True

    def poll(self) -> bool:
        if self._glib is not None:
            ctx = self._glib.MainContext.default()
            while ctx.iteration(False):
                pass
        if not self._window_titled and self._window_title_attempts < 20:
            self._try_apply_window_title()
        if self._gst is not None:
            if self._comp_pipeline is not None:
                self._drain_bus_errors(self._comp_pipeline, "compositor")
            if self._ld_pipeline is not None:
                self._drain_bus_errors(self._ld_pipeline, "openpalcom_laserdeck")
            if self.errors:
                return False
        return True

    def _drain_bus_errors(self, pipeline, label: str) -> None:
        Gst = self._gst
        bus = pipeline.get_bus()
        if bus is None:
            return
        while True:
            msg = bus.pop_filtered(Gst.MessageType.ERROR)
            if msg is None:
                break
            err, debug = msg.parse_error()
            text = f"[{label}] {err.message} ({debug})"
            log.error(text)
            self.errors.append(text)

    def play(self, rate: float = 1.0) -> None:
        Gst = self._gst
        with self._lock:
            self._parked = False
        if rate == 1.0 and self._current_rate == 1.0:
            self._ld_pipeline.set_state(Gst.State.PLAYING)
            return

        cur_ns = int((self.get_current_frame() / self.fps) * Gst.SECOND)
        self._current_rate = rate
        self._ld_pipeline.set_state(Gst.State.PLAYING)
        if rate > 0:
            self._ld_pipeline.seek(
                rate,
                Gst.Format.TIME,
                Gst.SeekFlags.FLUSH | Gst.SeekFlags.ACCURATE,
                Gst.SeekType.SET,
                cur_ns,
                Gst.SeekType.NONE,
                0,
            )
        else:
            self._ld_pipeline.seek(
                rate,
                Gst.Format.TIME,
                Gst.SeekFlags.FLUSH | Gst.SeekFlags.ACCURATE,
                Gst.SeekType.SET,
                0,
                Gst.SeekType.SET,
                cur_ns,
            )

    def pause(self) -> None:
        self._ld_pipeline.set_state(self._gst.State.PAUSED)

    def reject(self) -> None:
        with self._lock:
            self._parked = True
            self._last_frame_num = 0
        self._ld_pipeline.set_state(self._gst.State.PAUSED)
        self._ld_pipeline.seek_simple(
            self._gst.Format.TIME,
            self._gst.SeekFlags.FLUSH | self._gst.SeekFlags.ACCURATE,
            0,
        )

    def seek_frame(self, frame: int) -> None:
        Gst = self._gst
        frame = max(0, frame)
        ns = int((frame / self.fps) * Gst.SECOND)
        with self._lock:
            self._parked = False
            self._last_frame_num = frame
        self._ld_pipeline.set_state(Gst.State.PAUSED)
        self._ld_pipeline.seek_simple(
            Gst.Format.TIME,
            Gst.SeekFlags.FLUSH | Gst.SeekFlags.ACCURATE,
            ns,
        )
        self._current_rate = 1.0
        if self._osd_enabled and self._osd is not None:
            self._osd.set_property("text", f"{frame:05d}")

    def step_frame(self, delta: int) -> None:
        Gst = self._gst
        with self._lock:
            self._parked = False
        self._ld_pipeline.set_state(Gst.State.PAUSED)
        if delta > 0:
            self._ld_pipeline.send_event(
                Gst.Event.new_step(Gst.Format.BUFFERS, abs(delta), 1.0, True, False)
            )
            with self._lock:
                self._last_frame_num += delta
        else:
            self.seek_frame(max(0, self.get_current_frame() + delta))

    def set_audio_mode(self, mode: int) -> None:
        if self._vol is None or self._pan is None:
            return
        if mode == 0:
            self._vol.set_property("mute", True)
        elif mode == 1:
            self._vol.set_property("mute", False)
            self._pan.set_property("panorama", -1.0)
        elif mode == 2:
            self._vol.set_property("mute", False)
            self._pan.set_property("panorama", 1.0)
        else:
            self._vol.set_property("mute", False)
            self._pan.set_property("panorama", 0.0)

    def set_video_mode(self, mode: int) -> None:
        mode = max(0, min(2, mode))
        self._video_mode = mode
        if self._ld_pad is None:
            return

        if mode == 0:  # MSX capture only
            self._ld_pad.set_property("alpha", 0.0)
            if self._msx_pad is not None:
                self._msx_pad.set_property("alpha", 1.0)
            self._set_key_enabled(False)
        elif mode == 1:  # Superimpose (MSX black-keyed over LD)
            self._ld_pad.set_property("alpha", 1.0)
            if self._msx_pad is not None:
                self._msx_pad.set_property("alpha", 1.0)
            self._set_key_enabled(True)
        else:  # LD only
            self._ld_pad.set_property("alpha", 1.0)
            if self._msx_pad is not None:
                self._msx_pad.set_property("alpha", 0.0)
            self._set_key_enabled(False)

    def _set_key_enabled(self, enabled: bool) -> None:
        if self._msx_key is None:
            return
        if self.use_gl:
            Gst = self._gst
            key_val = 1.0 if enabled else 0.0
            uniforms = Gst.Structure.new_from_string(
                f"uniforms,u_key_enable=(float){key_val},u_threshold=(float){self.key_threshold}"
            )
            self._msx_key.set_property("uniforms", uniforms)
        else:
            self._msx_key.set_property("method", "custom" if enabled else "set")
            if not enabled:
                self._msx_key.set_property("alpha", 1.0)

    def set_osd(self, enabled: bool, text: str = "") -> None:
        self._osd_enabled = enabled
        if self._osd is None:
            return
        self._osd.set_property("silent", not enabled)
        if enabled:
            self._osd.set_property("text", text or f"{self._last_frame_num:05d}")

    def set_overlay_osd(self, enabled: bool, text: str = "") -> None:
        if enabled:
            line_count = len(text.splitlines()) if text else 1
            backdrop = _build_overlay_backdrop(self.width, self.height, line_count)
        else:
            backdrop = self._transparent_frame
        with self._lock:
            self._overlay_enabled = enabled
            self._overlay_text = text if enabled else ""
            self._overlay_frame = backdrop
            self._overlay_dirty = True

    def load_video(self, video_path: str | Path) -> None:
        """Hot-swap the LD decoder pipeline while keeping the live compositor running."""
        Gst = self._gst
        new_path = str(video_path)
        with self._lock:
            self._parked = True
            self._last_frame_num = 0
            self._current_rate = 1.0
            self._latest_ld_frame = self._black_frame

        if Gst is not None:
            if self._cas_pipeline is not None:
                self._drain_bus_errors(self._cas_pipeline, "cas_remod")
                self._cas_pipeline.set_state(Gst.State.NULL)
                self._cas_pipeline = None
            if self._ld_pipeline is not None:
                self._drain_bus_errors(self._ld_pipeline, "openpalcom_laserdeck")
                self._ld_pipeline.set_state(Gst.State.NULL)
                self._ld_pipeline = None

        if self._remod_dir is not None:
            self._remod_dir.cleanup()
            self._remod_dir = None
            self._remod_wav_path = None

        self.video_path = new_path
        if self.capture == "none":
            new_standby = _render_standby_frame(
                self.width,
                self.height,
                [
                    "OPENPALCOM LASERDECK",
                    "READY - DISC PARKED",
                    f"VIDEO: {Path(new_path).name}",
                    "WAITING FOR MSX COMMANDS...",
                ],
            )
            with self._lock:
                self._parked_frame = new_standby

        if Gst is None:
            return

        if self.cas_remod and self.cas_audio_sink_name:
            self._prepare_remod_wav()

        self._build_ld_pipeline(Gst)
        self._ld_pipeline.set_state(Gst.State.PAUSED)
        ret, _, _ = self._ld_pipeline.get_state(5 * Gst.SECOND)
        if ret == Gst.StateChangeReturn.FAILURE:
            self._drain_bus_errors(self._ld_pipeline, "openpalcom_laserdeck")
            raise RuntimeError(f"Failed to preroll new LD video {new_path!r}: {self.errors}")

        if self._osd_enabled and self._osd is not None:
            self._osd.set_property("silent", False)
            self._osd.set_property("text", "00000")

    def get_current_frame(self) -> int:
        if self._ld_pipeline is not None and self._gst is not None:
            ok, pos_ns = self._ld_pipeline.query_position(self._gst.Format.TIME)
            if ok and pos_ns >= 0:
                frame = int((pos_ns / self._gst.SECOND) * self.fps)
                with self._lock:
                    self._last_frame_num = frame
                return frame
        with self._lock:
            return self._last_frame_num
