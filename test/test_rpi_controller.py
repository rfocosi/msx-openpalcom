#!/usr/bin/env python3
"""Unit and integration tests for the Raspberry Pi LD player & compositor."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "rpi"))
sys.path.insert(0, str(ROOT / "test"))

from openpalcom_laserdeck.backends.base import DryRunBackend
from openpalcom_laserdeck.backends.mpv_backend import MpvBackend
from openpalcom_laserdeck.controller import LDController
from openpalcom_laserdeck.inputs import FileTailInput
from openpalcom_laserdeck.protocol import CommandBuffer, LDCommand, parse_command


class TestProtocol(unittest.TestCase):
    def test_command_buffer_chunks_and_crlf(self) -> None:
        buf = CommandBuffer()
        self.assertEqual(buf.feed(b"FR15"), [])
        self.assertEqual(buf.feed(b"00SE\r\nPL"), ["FR1500SE"])
        self.assertEqual(buf.feed(b"\rST\r"), ["PL", "ST"])
        self.assertEqual(buf.feed(b"\r\n  \r"), [])
        buf.feed(b"RJ")
        self.assertEqual(buf.flush(), ["RJ"])

    def test_parse_all_pioneer_commands(self) -> None:
        cases = {
            "PL": LDCommand("PL", raw="PL"),
            "LD": LDCommand("LD", raw="LD"),
            "st": LDCommand("ST", raw="ST"),
            "PA": LDCommand("PA", raw="PA"),
            "RJ": LDCommand("RJ", raw="RJ"),
            "FR1500SE": LDCommand("SE", arg=1500, prefix="FR", raw="FR1500SE"),
            "CH3SE": LDCommand("SE", arg=3, prefix="CH", raw="CH3SE"),
            "FR2500SM": LDCommand("SM", arg=2500, prefix="FR", raw="FR2500SM"),
            "FR100PL": LDCommand("PL", arg=100, prefix="FR", raw="FR100PL"),
            "120SP": LDCommand("SP", arg=120, raw="120SP"),
            "30SP": LDCommand("SP", arg=30, raw="30SP"),
            "0AD": LDCommand("AD", arg=0, raw="0AD"),
            "3AD": LDCommand("AD", arg=3, raw="3AD"),
            "0DS": LDCommand("DS", arg=0, raw="0DS"),
            "1DS": LDCommand("DS", arg=1, raw="1DS"),
            "0VD": LDCommand("VD", arg=0, raw="0VD"),
            "1VD": LDCommand("VD", arg=1, raw="1VD"),
            "2VD": LDCommand("VD", arg=2, raw="2VD"),
            "NF": LDCommand("NF", raw="NF"),
            "NR": LDCommand("NR", raw="NR"),
            "MF": LDCommand("MF", raw="MF"),
            "MR": LDCommand("MR", raw="MR"),
            "SF": LDCommand("SF", raw="SF"),
            "SR": LDCommand("SR", raw="SR"),
            "CL": LDCommand("CL", raw="CL"),
            "?F": LDCommand("?F", raw="?F"),
            "?C": LDCommand("?C", raw="?C"),
            "?P": LDCommand("?P", raw="?P"),
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(parse_command(raw), expected)

        self.assertIsNone(parse_command(""))
        self.assertIsNone(parse_command("BOGUS"))


class TestController(unittest.TestCase):
    def test_playback_seek_chapters_and_queries(self) -> None:
        acks: list[str] = []
        be = DryRunBackend()
        ctrl = LDController(be, chapters={1: 100, 3: 4500}, ack_callback=acks.append)

        self.assertEqual(ctrl.handle_line("?P"), "P01\r")
        self.assertEqual(ctrl.handle_line("FR1500SE"), "R\r")
        self.assertEqual(be.current_frame, 1500)
        self.assertEqual(ctrl.handle_line("?F"), "01500\r")
        self.assertEqual(ctrl.handle_line("?P"), "P05\r")

        self.assertEqual(ctrl.handle_line("CH3SE"), "R\r")
        self.assertEqual(be.current_frame, 4500)
        self.assertEqual(ctrl.handle_line("?C"), "03\r")

        ctrl.handle_line("120SP")
        ctrl.handle_line("MF")
        self.assertEqual(be.rate, 2.0)
        ctrl.handle_line("30SP")
        self.assertEqual(be.rate, 0.5)
        ctrl.handle_line("MR")
        self.assertEqual(be.rate, -0.5)

        ctrl.handle_line("0AD")
        self.assertEqual(be.audio_mode, 0)
        ctrl.handle_line("2AD")
        self.assertEqual(be.audio_mode, 2)

        ctrl.handle_line("0VD")
        self.assertEqual(be.video_mode, 0)
        ctrl.handle_line("1VD")
        self.assertEqual(be.video_mode, 1)
        ctrl.handle_line("2VD")
        self.assertEqual(be.video_mode, 2)

        ctrl.handle_line("1DS")
        self.assertTrue(be.osd_enabled)
        self.assertEqual(be.osd_text, "04500")
        ctrl.handle_line("0DS")
        self.assertFalse(be.osd_enabled)

        ctrl.handle_line("SF")
        self.assertEqual(be.current_frame, 4501)
        ctrl.handle_line("SR")
        self.assertEqual(be.current_frame, 4500)

        self.assertEqual(ctrl.handle_line("RJ"), "R\r")
        self.assertTrue(be.parked)
        self.assertEqual(ctrl.handle_line("?P"), "P01\r")

    def test_ld_command_cues_start_and_mutes_right_channel_on_tv(self) -> None:
        be = DryRunBackend()
        ctrl = LDController(be)
        ctrl.handle_line("FR500SE")
        ctrl.handle_line("FR900SM")

        self.assertEqual(ctrl.handle_line("LD"), "R\r")
        self.assertEqual(ctrl.state, "PLAY")
        self.assertEqual(ctrl.audio_mode, 1)  # Left-only on TV (Right is FSK data)
        self.assertEqual(be.audio_mode, 1)
        self.assertEqual(be.current_frame, 0)
        self.assertTrue(be.playing)
        self.assertIsNone(ctrl.stop_marker)
        self.assertIn(("trigger_ld_boot", None), be.events)

    def test_stop_marker_triggers_pause_and_ack(self) -> None:
        acks: list[str] = []
        be = DryRunBackend()
        ctrl = LDController(be, ack_callback=acks.append)

        ctrl.handle_line("FR100SM")
        ctrl.handle_line("PL")
        be.current_frame = 99
        self.assertFalse(ctrl.poll_stop_marker())
        self.assertEqual(ctrl.state, "PLAY")

        be.current_frame = 102
        self.assertTrue(ctrl.poll_stop_marker())
        self.assertEqual(ctrl.state, "STILL")
        self.assertEqual(be.current_frame, 100)
        self.assertIsNone(ctrl.stop_marker)
        self.assertEqual(acks, ["R\r"])

    def test_replay_exact_msx_wire_log(self) -> None:
        from verify_openmsx import EXPECTED_WIRE

        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "printer.log"
            log_path.write_bytes(EXPECTED_WIRE)
            inp = FileTailInput(log_path, from_start=True)
            be = DryRunBackend()
            ctrl = LDController(be)

            lines = inp.read_commands() + inp.flush()
            self.assertGreater(len(lines), 15)
            for line in lines:
                cmd = parse_command(line)
                self.assertIsNotNone(cmd, f"Unrecognized MSX wire command: {line!r}")
                ctrl.execute(cmd)

            video_modes = [val for kind, val in be.events if kind == "set_video_mode"]
            self.assertIn(0, video_modes)
            self.assertIn(1, video_modes)
            self.assertIn(2, video_modes)


class TestMpvBackendIpc(unittest.TestCase):
    def test_json_ipc_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sock_path = Path(tmp) / "mpv.sock"
            received: list[list] = []
            ready = threading.Event()
            stop = threading.Event()

            def server_loop() -> None:
                srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                srv.bind(str(sock_path))
                srv.listen(1)
                srv.settimeout(0.2)
                ready.set()
                conn = None
                try:
                    while not stop.is_set():
                        try:
                            conn, _ = srv.accept()
                            break
                        except socket.timeout:
                            continue
                    if conn is None:
                        return
                    conn.settimeout(0.2)
                    buf = b""
                    while not stop.is_set():
                        try:
                            chunk = conn.recv(4096)
                        except socket.timeout:
                            continue
                        if not chunk:
                            break
                        buf += chunk
                        while b"\n" in buf:
                            line, buf = buf.split(b"\n", 1)
                            msg = json.loads(line.decode("utf-8"))
                            received.append(msg["command"])
                            reply = {"request_id": msg["request_id"], "error": "success", "data": 150}
                            conn.sendall((json.dumps(reply) + "\n").encode("utf-8"))
                finally:
                    if conn is not None:
                        conn.close()
                    srv.close()

            th = threading.Thread(target=server_loop, daemon=True)
            th.start()
            self.assertTrue(ready.wait(2.0))

            mpv = MpvBackend(ipc_socket=sock_path, fps=30.0, spawn=False)
            mpv.start()
            try:
                mpv.play(1.0)
                mpv.pause()
                mpv.seek_frame(300)
                mpv.step_frame(1)
                mpv.step_frame(-1)
                mpv.set_audio_mode(0)
                mpv.set_audio_mode(1)
                mpv.set_video_mode(0)
                mpv.set_video_mode(2)
                mpv.set_osd(True, "00300")
                self.assertEqual(mpv.get_current_frame(), 150)
                mpv.reject()
            finally:
                mpv.stop()
                stop.set()
                th.join(timeout=2.0)

            self.assertIn(["set_property", "pause", False], received)
            self.assertIn(["set_property", "pause", True], received)
            self.assertIn(["seek", 10.0, "absolute+exact"], received)
            self.assertIn(["frame-step"], received)
            self.assertIn(["frame-back-step"], received)
            self.assertIn(["set_property", "mute", True], received)
            self.assertIn(["set_property", "vid", "no"], received)
            self.assertIn(["set_property", "vid", "auto"], received)
            self.assertIn(["set_property", "osd-msg1", "00300"], received)


class TestGStreamerCompositor(unittest.TestCase):
    def test_dual_pipeline_headless(self) -> None:
        from openpalcom_laserdeck.backends.gstreamer_compositor import GStreamerCompositorBackend

        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "test_ld.webm"
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc=duration=2:size=320x240:rate=30",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:duration=2",
                    "-ac",
                    "2",
                    "-c:v",
                    "libvpx",
                    "-g",
                    "10",
                    "-b:v",
                    "500k",
                    "-c:a",
                    "libvorbis",
                    str(video),
                ],
                check=True,
                timeout=30,
            )

            be = GStreamerCompositorBackend(
                video_path=video,
                capture="test",
                width=320,
                height=240,
                fps=30.0,
                output_fps=15,
                use_gl=False,
                video_sink="fakesink",
                audio_sink="fakesink",
                cas_audio_sink="fakesink",
            )
            be.start()
            try:
                be.set_video_mode(0)
                be.set_video_mode(1)
                be.set_video_mode(2)
                be.seek_frame(30)
                be.set_osd(True, "00030")
                be.set_audio_mode(1)
                be.set_audio_mode(0)
                be.set_audio_mode(3)
                be.play(1.0)
                time.sleep(0.3)
                be.pause()
                be.reject()
                time.sleep(0.1)
            finally:
                be.stop()

            self.assertEqual(be.errors, [], f"GStreamer pipeline errors: {be.errors}")

    def test_x11_window_discovery_and_capture_resolution(self) -> None:
        from unittest import mock

        from openpalcom_laserdeck.backends.gstreamer_compositor import (
            _find_x11_windows,
            _parse_xwininfo_tree,
            _resolve_x11_capture_xid,
        )

        sample_tree = """\
xwininfo: Window id: 0x3b8 (the root window) (has no name)
  Root window id: 0x3b8 (the root window) (has no name)
  Children:
     0xa00188 "openMSX 21.0 - Yamaha YIS-805/128R2": ("mutter-x11-frames" "mutter-x11-frames")  690x567+293+324  +293+324
        0x1200008 "openMSX 21.0 - Yamaha YIS-805/128R2": ("openmsx" "openmsx")  640x480+25+62  +318+386
     0xa00181 "OpenGL renderer": ("mutter-x11-frames" "mutter-x11-frames")  690x567+935+425  +935+425
        0x1000002 "OpenGL renderer": ()  640x480+25+62  +960+487
"""
        parsed = _parse_xwininfo_tree(sample_tree)
        self.assertEqual(len(parsed), 4)
        self.assertEqual(parsed[0][1], 0xA00188)
        self.assertEqual(parsed[1][1], 0x1200008)
        self.assertGreater(parsed[1][0], parsed[0][0])

        fake_proc = mock.Mock(returncode=0, stdout=sample_tree)
        with (
            mock.patch.dict("os.environ", {"DISPLAY": ":0"}, clear=False),
            mock.patch("shutil.which", return_value="/usr/bin/xwininfo"),
            mock.patch("subprocess.run", return_value=fake_proc),
        ):
            self.assertEqual(_find_x11_windows("openMSX", exact=False), [0x1200008])
            self.assertEqual(_find_x11_windows("OpenGL renderer", exact=True), [0x1000002])
            self.assertEqual(_resolve_x11_capture_xid("0x1200008"), 0x1200008)
            self.assertEqual(_resolve_x11_capture_xid("openMSX"), 0x1200008)


class TestPalcomFsk(unittest.TestCase):
    def test_synthetic_palcom_roundtrip(self) -> None:
        import io
        import wave

        from openpalcom_laserdeck.palcom_fsk import (
            CAS_SYNC,
            blocks_to_cas,
            blocks_to_msx_wav,
            decode_palcom_fm_samples,
            encode_palcom_fm_samples,
            inspect_msx_tape_blocks,
        )

        hdr = (b"\xEA" * 10) + b"TESTLD"
        body = b'10 PRINT "HI"\r\n\x1a'
        samples = encode_palcom_fm_samples([hdr, body], sample_rate=44100)
        decoded = decode_palcom_fm_samples(samples, sample_rate=44100)
        self.assertEqual(decoded, [hdr, body])

        info = inspect_msx_tape_blocks(decoded)
        self.assertEqual(info["block_count"], 2)
        self.assertEqual(info["type"], "ascii")
        self.assertEqual(info["name"], "TESTLD")

        cas = blocks_to_cas(decoded)
        self.assertTrue(cas.startswith(CAS_SYNC + hdr))
        self.assertEqual(len(cas) % 8, 0)

        wav_bytes = blocks_to_msx_wav(decoded, baud=2400, sample_rate=44100)
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            self.assertEqual(wf.getnchannels(), 1)
            self.assertEqual(wf.getsampwidth(), 2)
            self.assertEqual(wf.getframerate(), 44100)
            self.assertGreater(wf.getnframes(), 44100 * 4)

    @unittest.skipUnless(
        (ROOT / ".local" / "badlands.ogv").exists(),
        ".local/badlands.ogv not present",
    )
    def test_real_badlands_ogv_extract_remod_and_openmsx_load(self) -> None:
        import os

        from openpalcom_laserdeck.backends.gstreamer_compositor import GStreamerCompositorBackend
        from openpalcom_laserdeck.palcom_fsk import (
            blocks_to_msx_wav,
            extract_palcom_blocks,
            inspect_msx_tape_blocks,
        )

        ogv_path = ROOT / ".local" / "badlands.ogv"
        blocks = extract_palcom_blocks(ogv_path, max_seconds=140.0, channel="right")
        self.assertEqual(len(blocks), 2)
        self.assertEqual(len(blocks[1]), 19831)

        info = inspect_msx_tape_blocks(blocks)
        self.assertEqual(info["type"], "binary")
        self.assertEqual(info["name"], "BADLND")
        self.assertEqual(info["start"], 0x8000)
        self.assertEqual(info["end"], 0xCD70)
        self.assertEqual(info["exec"], 0x8000)

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            wav_path = t / "badlands_msx.wav"
            scr_path = t / "screen.txt"
            wav_path.write_bytes(blocks_to_msx_wav(blocks, baud=2400))

            cmds = [
                "set speed 9999",
                "set throttle off",
                f'cassetteplayer insert "{wav_path}"',
                "cassetteplayer rewind",
                "set power on",
                'after time 6 { type_via_keybuf "BLOAD\\"CAS:\\"\\r" }',
                f'after time 140 {{ set f [open "{scr_path}" w]; puts $f [get_screen]; close $f; exit 0 }}',
            ]
            payload = "".join(
                f"<command>{c.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')}</command>\n"
                for c in cmds
            )
            env = os.environ.copy()
            env["SDL_VIDEODRIVER"] = "dummy"
            env["SDL_AUDIODRIVER"] = "dummy"
            res = subprocess.run(
                [
                    "openmsx",
                    "-machine",
                    "Toshiba_HX-10",
                    "-carta",
                    str(ROOT / "target" / "openpalcom.rom"),
                    "-control",
                    "stdio",
                ],
                input=payload,
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            screen = scr_path.read_text(encoding="utf-8", errors="replace")
            self.assertIn("Found:BADLND", screen, screen)
            self.assertIn("Ok", screen.split("Found:BADLND", 1)[1], screen)

        be = GStreamerCompositorBackend(
            video_path=ogv_path,
            capture="test",
            width=320,
            height=240,
            fps=30000 / 1001,
            output_fps=15,
            use_gl=False,
            video_sink="fakesink",
            audio_sink="fakesink",
            cas_audio_sink="fakesink",
            cas_remod=True,
            cas_baud=2400,
        )
        be.start()
        try:
            be.trigger_ld_boot()
            be.seek_frame(1500)
            be.play(1.0)
            time.sleep(0.3)
            be.pause()
        finally:
            be.stop()
        self.assertEqual(be.errors, [], f"GStreamer errors: {be.errors}")


if __name__ == "__main__":
    unittest.main()
