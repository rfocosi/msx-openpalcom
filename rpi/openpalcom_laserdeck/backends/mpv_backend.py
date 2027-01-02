"""mpv JSON IPC backend for standalone LD playback or external compositing."""

from __future__ import annotations

import json
import logging
import os
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from .base import LDPlayerBackend

log = logging.getLogger(__name__)


class MpvBackend(LDPlayerBackend):
    """Drives an mpv process via its newline-delimited JSON IPC UNIX socket."""

    def __init__(
        self,
        video_path: str | Path | None = None,
        ipc_socket: str | Path | None = None,
        fps: float = 29.97,
        spawn: bool = True,
        extra_args: list[str] | None = None,
    ) -> None:
        self.video_path = str(video_path) if video_path is not None else None
        self.fps = fps
        self.spawn = spawn
        self.extra_args = list(extra_args) if extra_args else []

        self._temp_dir: tempfile.TemporaryDirectory[str] | None = None
        if ipc_socket is None:
            self._temp_dir = tempfile.TemporaryDirectory(prefix="openpalcom_mpv_")
            self.ipc_socket = str(Path(self._temp_dir.name) / "mpv.sock")
        else:
            self.ipc_socket = str(ipc_socket)

        self._proc: subprocess.Popen[str] | None = None
        self._sock: socket.socket | None = None
        self._recv_buf = b""
        self._req_id = 0
        self._current_frame = 0
        self._rate = 1.0

    def start(self) -> None:
        if self.spawn:
            cmd = [
                "mpv",
                "--idle=yes",
                "--keep-open=yes",
                "--no-terminal",
                "--hr-seek=yes",
                f"--input-ipc-server={self.ipc_socket}",
                *self.extra_args,
            ]
            log.info("Spawning mpv: %s", " ".join(cmd))
            self._proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)

            deadline = time.monotonic() + 5.0
            while not os.path.exists(self.ipc_socket):
                if self._proc.poll() is not None:
                    err = self._proc.stderr.read() if self._proc.stderr else ""
                    raise RuntimeError(f"mpv exited early ({self._proc.returncode}): {err}")
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Timed out waiting for mpv IPC socket: {self.ipc_socket}")
                time.sleep(0.05)

        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.settimeout(2.0)
        self._sock.connect(self.ipc_socket)

        if self.video_path:
            self._send(["loadfile", self.video_path, "replace"])
            self._send(["set_property", "pause", True])

    def stop(self) -> None:
        if self._sock is not None:
            try:
                if self.spawn:
                    self._send(["quit"], expect_reply=False)
            except OSError:
                pass
            try:
                self._sock.close()
            finally:
                self._sock = None

        if self._proc is not None:
            try:
                self._proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                self._proc.terminate()
                self._proc.wait(timeout=2.0)
            self._proc = None

        if self._temp_dir is not None:
            self._temp_dir.cleanup()
            self._temp_dir = None

    def _send(self, command: list[Any], expect_reply: bool = True) -> dict[str, Any] | None:
        if self._sock is None:
            raise RuntimeError("MpvBackend is not started")
        self._req_id += 1
        req_id = self._req_id
        payload = json.dumps({"command": command, "request_id": req_id}) + "\n"
        self._sock.sendall(payload.encode("utf-8"))
        if not expect_reply:
            return None

        while True:
            nl = self._recv_buf.find(b"\n")
            if nl != -1:
                line = self._recv_buf[:nl]
                self._recv_buf = self._recv_buf[nl + 1 :]
                if not line:
                    continue
                msg = json.loads(line.decode("utf-8"))
                if msg.get("request_id") == req_id:
                    return msg
            chunk = self._sock.recv(4096)
            if not chunk:
                return None
            self._recv_buf += chunk

    def play(self, rate: float = 1.0) -> None:
        self._rate = rate
        if rate < 0:
            self._send(["set_property", "play-direction", "backward"])
            self._send(["set_property", "speed", abs(rate)])
        else:
            self._send(["set_property", "play-direction", "forward"])
            self._send(["set_property", "speed", max(0.01, rate)])
        self._send(["set_property", "pause", False])

    def pause(self) -> None:
        self._send(["set_property", "pause", True])

    def reject(self) -> None:
        self._send(["set_property", "pause", True])
        self._send(["seek", 0.0, "absolute+exact"])
        self._send(["set_property", "vid", "no"])
        self._current_frame = 0

    def seek_frame(self, frame: int) -> None:
        frame = max(0, frame)
        self._send(["set_property", "vid", "auto"])
        self._send(["seek", frame / self.fps, "absolute+exact"])
        self._send(["set_property", "pause", True])
        self._current_frame = frame

    def step_frame(self, delta: int) -> None:
        if delta >= 0:
            self._send(["frame-step"])
            self._current_frame += 1
        else:
            self._send(["frame-back-step"])
            self._current_frame = max(0, self._current_frame - 1)

    def set_audio_mode(self, mode: int) -> None:
        if mode == 0:
            self._send(["set_property", "mute", True])
        elif mode == 1:
            self._send(["set_property", "mute", False])
            self._send(["set_property", "af", "lavfi=[pan=stereo|c0=c0|c1=c0]"])
        elif mode == 2:
            self._send(["set_property", "mute", False])
            self._send(["set_property", "af", "lavfi=[pan=stereo|c0=c1|c1=c1]"])
        else:
            self._send(["set_property", "mute", False])
            self._send(["set_property", "af", ""])

    def set_video_mode(self, mode: int) -> None:
        # mpv standalone only controls its own LD video layer visibility
        if mode == 0:
            self._send(["set_property", "vid", "no"])
        else:
            self._send(["set_property", "vid", "auto"])

    def set_osd(self, enabled: bool, text: str = "") -> None:
        if enabled:
            self._send(["set_property", "osd-msg1", text or "${estimated-frame-number}"])
        else:
            self._send(["set_property", "osd-msg1", ""])

    def load_video(self, video_path: str | Path) -> None:
        self.video_path = str(video_path)
        self._send(["loadfile", self.video_path, "replace"])
        self._send(["set_property", "pause", True])
        self._send(["set_property", "vid", "no"])
        self._current_frame = 0

    def set_overlay_osd(self, enabled: bool, text: str = "") -> None:
        if enabled:
            self._send(["set_property", "osd-msg2", text])
        else:
            self._send(["set_property", "osd-msg2", ""])

    def get_current_frame(self) -> int:
        reply = self._send(["get_property", "estimated-frame-number"])
        if reply and reply.get("error") == "success" and isinstance(reply.get("data"), (int, float)):
            self._current_frame = int(reply["data"])
        return self._current_frame
