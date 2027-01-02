"""Stateful Pioneer Level III LaserDisc controller."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Callable

from .backends.base import LDPlayerBackend
from .media import discover_media, format_media_page, save_selected_video
from .protocol import LDCommand, parse_command

log = logging.getLogger(__name__)


class LDController:
    """Interprets Pioneer Level III commands and drives an LDPlayerBackend."""

    def __init__(
        self,
        backend: LDPlayerBackend,
        fps: float = 29.97,
        chapters: dict[int, int] | None = None,
        ack_callback: Callable[[str], None] | None = None,
        media_dirs: list[Path] | None = None,
        state_file: Path | None = None,
        active_video: Path | None = None,
        per_page: int = 10,
        list_timeout_s: float = 12.0,
        load_timeout_s: float = 4.0,
    ) -> None:
        self.backend = backend
        self.fps = fps
        self.chapters: dict[int, int] = dict(chapters) if chapters else {}
        self.ack_callback = ack_callback
        self.media_dirs = [Path(d) for d in media_dirs] if media_dirs is not None else None
        self.state_file = Path(state_file) if state_file is not None else None
        self.active_video = Path(active_video) if active_video is not None else None
        self.per_page = max(1, per_page)
        self.list_timeout_s = list_timeout_s
        self.load_timeout_s = load_timeout_s

        self.state: str = "PARK"
        self.address_mode: str = "FR"
        self.speed_reg: int = 60  # 60 = 1.0x nominal Pioneer multi-speed
        self.stop_marker: int | None = None
        self.video_mode: int = 1  # 0=MSX only, 1=superimpose, 2=LD only
        self.audio_mode: int = 3  # 0=mute, 1=left, 2=right, 3=stereo
        self.osd_enabled: bool = False

        self._overlay_mode: str | None = None
        self._overlay_expires_at: float = 0.0
        self._list_page: int = 1

    def _emit_ack(self, reply: str) -> None:
        if self.ack_callback:
            self.ack_callback(reply)

    def _resolve_target(self, cmd: LDCommand) -> int:
        mode = cmd.prefix or self.address_mode
        assert cmd.arg is not None
        if mode == "CH":
            if cmd.arg in self.chapters:
                return self.chapters[cmd.arg]
            fallback = cmd.arg * 1000
            log.warning("Unmapped chapter %d; falling back to frame %d", cmd.arg, fallback)
            return fallback
        return cmd.arg

    def _current_chapter(self) -> int:
        frame = self.backend.get_current_frame()
        if not self.chapters:
            return frame // 1000
        current = 0
        for ch, start_frame in sorted(self.chapters.items()):
            if start_frame <= frame:
                current = ch
            else:
                break
        return current

    def handle_line(self, line: str) -> str | None:
        """Parse and execute a single command line. Returns optional reply string."""
        cmd = parse_command(line)
        if cmd is None:
            log.warning("Ignoring unrecognized command: %r", line)
            return None
        return self.execute(cmd)

    def execute(self, cmd: LDCommand) -> str | None:
        """Execute a parsed LDCommand and return an optional Pioneer reply."""
        m = cmd.mnemonic

        if m == "FR":
            self.address_mode = "FR"
            return None

        if m == "CH":
            self.address_mode = "CH"
            return None

        if m == "PL":
            if cmd.arg is not None:
                target = self._resolve_target(cmd)
                self.backend.seek_frame(target)
            self.backend.play(1.0)
            self.state = "PLAY"
            return None

        if m == "LD":
            # Authentic Palcom cassette boot: mute Right channel (FSK data) on TV,
            # cue start of disc, and play at 1.0x while cas-audio-sink feeds MSX EAR.
            self.stop_marker = None
            self.audio_mode = 1
            self.backend.set_audio_mode(1)
            self.backend.seek_frame(0)
            self.backend.play(1.0)
            self.backend.trigger_ld_boot()
            self.state = "PLAY"
            return "R\r"

        if m in ("ST", "PA"):
            self.backend.pause()
            self.state = "STILL"
            return None

        if m == "RJ":
            self.stop_marker = None
            self.backend.reject()
            self.state = "PARK"
            return "R\r"

        if m == "SE":
            if cmd.arg is not None:
                target = self._resolve_target(cmd)
                self.backend.seek_frame(target)
            self.backend.pause()
            self.state = "STILL"
            return "R\r"

        if m == "SM":
            if cmd.arg is None:
                self.stop_marker = None
            else:
                self.stop_marker = self._resolve_target(cmd)
            return None

        if m == "CL":
            self.stop_marker = None
            return None

        if m == "SP":
            if cmd.arg is not None:
                self.speed_reg = max(1, min(255, cmd.arg))
                if self.state == "MULTI_FWD":
                    self.backend.play(self.speed_reg / 60.0)
                elif self.state == "MULTI_REV":
                    self.backend.play(-self.speed_reg / 60.0)
            return None

        if m == "MF":
            if cmd.arg is not None:
                self.backend.seek_frame(self._resolve_target(cmd))
            self.backend.play(self.speed_reg / 60.0)
            self.state = "MULTI_FWD"
            return None

        if m == "MR":
            if cmd.arg is not None:
                self.backend.seek_frame(self._resolve_target(cmd))
            self.backend.play(-self.speed_reg / 60.0)
            self.state = "MULTI_REV"
            return None

        if m == "NF":
            self.backend.play(6.0)
            self.state = "SCAN_FWD"
            return None

        if m == "NR":
            self.backend.play(-6.0)
            self.state = "SCAN_REV"
            return None

        if m == "SF":
            self.backend.step_frame(1)
            self.state = "STILL"
            return None

        if m == "SR":
            self.backend.step_frame(-1)
            self.state = "STILL"
            return None

        if m == "AD":
            if cmd.arg is not None and 0 <= cmd.arg <= 3:
                self.audio_mode = cmd.arg
                self.backend.set_audio_mode(cmd.arg)
            return None

        if m == "DS":
            if cmd.arg is not None:
                self.osd_enabled = bool(cmd.arg)
                text = f"{self.backend.get_current_frame():05d}" if self.osd_enabled else ""
                self.backend.set_osd(self.osd_enabled, text)
            return None

        if m == "VD":
            if cmd.arg is not None:
                mode = max(0, min(2, cmd.arg))
                self.video_mode = mode
                self.backend.set_video_mode(mode)
            return None

        if m == "LDLIST":
            if cmd.arg == 0:
                self.backend.set_overlay_osd(False, "")
                self._overlay_mode = None
                return None
            media = discover_media(self.media_dirs)
            total_pages = max(1, (len(media) + self.per_page - 1) // self.per_page)
            if cmd.arg is None:
                if self._overlay_mode == "list" and total_pages > 1:
                    page = (self._list_page % total_pages) + 1
                else:
                    page = 1
            else:
                page = min(cmd.arg, total_pages)
            text, clamped_page, _ = format_media_page(
                media,
                self.active_video,
                page=page,
                per_page=self.per_page,
            )
            self.backend.set_overlay_osd(True, text)
            self._overlay_mode = "list"
            self._list_page = clamped_page
            self._overlay_expires_at = time.monotonic() + self.list_timeout_s
            return None

        if m == "LDLOAD":
            media = discover_media(self.media_dirs)
            if cmd.arg is None or cmd.arg < 1 or cmd.arg > len(media):
                self.backend.set_overlay_osd(
                    True,
                    f"MEDIA #{cmd.arg} NOT FOUND\nUse CALL LDLIST",
                )
                self._overlay_mode = "notice"
                self._overlay_expires_at = time.monotonic() + self.load_timeout_s
                return None
            target = media[cmd.arg - 1]
            self.backend.set_overlay_osd(
                True,
                f"LOADING MEDIA #{cmd.arg}...\n{target.name}",
            )
            self._overlay_mode = "notice"
            self._overlay_expires_at = time.monotonic() + max(15.0, self.load_timeout_s)
            try:
                self.backend.load_video(target)
            except Exception as exc:
                log.error("Failed to load media %s: %s", target, exc)
                self.backend.set_overlay_osd(
                    True,
                    f"FAILED TO LOAD:\n{target.name}",
                )
                self._overlay_mode = "notice"
                self._overlay_expires_at = time.monotonic() + self.load_timeout_s
                return None

            self.active_video = target
            self.state = "PARK"
            self.stop_marker = None
            chapters_path = target.parent / "chapters.json"
            if chapters_path.is_file():
                try:
                    raw = json.loads(chapters_path.read_text(encoding="utf-8"))
                    self.chapters = {int(k): int(v) for k, v in raw.items()}
                except (OSError, ValueError, TypeError) as exc:
                    log.warning("Failed to reload chapters %s: %s", chapters_path, exc)
                    self.chapters = {}
            else:
                self.chapters = {}
            if self.state_file is not None:
                save_selected_video(self.state_file, target)
            self.backend.set_overlay_osd(
                True,
                f"LOADED #{cmd.arg} (PARKED):\n{target.name}",
            )
            self._overlay_mode = "notice"
            self._overlay_expires_at = time.monotonic() + self.load_timeout_s
            return None

        if m in ("OP", "SA"):
            log.info("Command %s acknowledged (no physical tray/disc operation)", m)
            return "R\r"

        if m == "?F":
            return f"{self.backend.get_current_frame():05d}\r"

        if m == "?C":
            return f"{self._current_chapter():02d}\r"

        if m == "?P":
            if self.state == "PARK":
                return "P01\r"
            if self.state == "STILL":
                return "P05\r"
            return "P04\r"

        return None

    def poll_stop_marker(self) -> bool:
        """Check whether playback reached stop_marker; pause & emit R\\r if so."""
        if self.state != "PLAY" or self.stop_marker is None:
            return False
        current = self.backend.get_current_frame()
        if current >= self.stop_marker:
            target = self.stop_marker
            self.stop_marker = None
            self.backend.seek_frame(target)
            self.backend.pause()
            self.state = "STILL"
            log.info("Reached stop marker at frame %d", target)
            self._emit_ack("R\r")
            return True
        return False

    def poll_timers(self, now: float | None = None) -> None:
        """Auto-hide menu/notice OSD overlays once their display timeout expires."""
        if self._overlay_mode is None:
            return
        cur = time.monotonic() if now is None else now
        if cur >= self._overlay_expires_at:
            self.backend.set_overlay_osd(False, "")
            self._overlay_mode = None
