"""Abstract backend interface and DryRunBackend implementation."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


class LDPlayerBackend:
    """Interface implemented by all video player / compositor backends."""

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass

    def play(self, rate: float = 1.0) -> None:
        raise NotImplementedError

    def pause(self) -> None:
        raise NotImplementedError

    def reject(self) -> None:
        raise NotImplementedError

    def seek_frame(self, frame: int) -> None:
        raise NotImplementedError

    def step_frame(self, delta: int) -> None:
        raise NotImplementedError

    def set_audio_mode(self, mode: int) -> None:
        raise NotImplementedError

    def set_video_mode(self, mode: int) -> None:
        raise NotImplementedError

    def set_osd(self, enabled: bool, text: str = "") -> None:
        raise NotImplementedError

    def load_video(self, video_path: str | Path) -> None:
        """Optional hook to hot-swap the active LaserDisc video file (left parked)."""

    def set_overlay_osd(self, enabled: bool, text: str = "") -> None:
        """Optional hook to show/hide a top-layer status/menu OSD overlay."""

    def trigger_ld_boot(self) -> None:
        """Optional hook called on LD\\r to start re-modulated cassette audio."""

    def poll(self) -> bool:
        """Pump backend events/bus; return False if backend exited or window closed."""
        return True

    def get_current_frame(self) -> int:
        raise NotImplementedError


class DryRunBackend(LDPlayerBackend):
    """Records all backend operations without requiring media or display."""

    def __init__(self) -> None:
        self.events: list[tuple[str, Any]] = []
        self.current_frame: int = 0
        self.playing: bool = False
        self.rate: float = 1.0
        self.parked: bool = True
        self.audio_mode: int = 3
        self.video_mode: int = 1
        self.osd_enabled: bool = False
        self.osd_text: str = ""
        self.video_path: str | None = None
        self.overlay_osd_enabled: bool = False
        self.overlay_osd_text: str = ""

    def start(self) -> None:
        self.events.append(("start", None))

    def stop(self) -> None:
        self.events.append(("stop", None))

    def play(self, rate: float = 1.0) -> None:
        self.parked = False
        self.playing = True
        self.rate = rate
        self.events.append(("play", rate))
        log.info("[dryrun] play(rate=%.2f)", rate)

    def pause(self) -> None:
        self.playing = False
        self.events.append(("pause", None))
        log.info("[dryrun] pause()")

    def reject(self) -> None:
        self.playing = False
        self.parked = True
        self.current_frame = 0
        self.events.append(("reject", None))
        log.info("[dryrun] reject()")

    def seek_frame(self, frame: int) -> None:
        self.parked = False
        self.current_frame = max(0, frame)
        self.events.append(("seek_frame", self.current_frame))
        log.info("[dryrun] seek_frame(%d)", self.current_frame)

    def step_frame(self, delta: int) -> None:
        self.parked = False
        self.playing = False
        self.current_frame = max(0, self.current_frame + delta)
        self.events.append(("step_frame", delta))
        log.info("[dryrun] step_frame(%+d) -> %d", delta, self.current_frame)

    def set_audio_mode(self, mode: int) -> None:
        self.audio_mode = mode
        self.events.append(("set_audio_mode", mode))
        log.info("[dryrun] set_audio_mode(%d)", mode)

    def set_video_mode(self, mode: int) -> None:
        self.video_mode = mode
        self.events.append(("set_video_mode", mode))
        log.info("[dryrun] set_video_mode(%d)", mode)

    def set_osd(self, enabled: bool, text: str = "") -> None:
        self.osd_enabled = enabled
        self.osd_text = text
        self.events.append(("set_osd", (enabled, text)))
        log.info("[dryrun] set_osd(enabled=%s, text=%r)", enabled, text)

    def load_video(self, video_path: str | Path) -> None:
        self.video_path = str(video_path)
        self.playing = False
        self.parked = True
        self.current_frame = 0
        self.events.append(("load_video", str(video_path)))
        log.info("[dryrun] load_video(%r)", str(video_path))

    def set_overlay_osd(self, enabled: bool, text: str = "") -> None:
        self.overlay_osd_enabled = enabled
        self.overlay_osd_text = text
        self.events.append(("set_overlay_osd", (enabled, text)))
        log.info("[dryrun] set_overlay_osd(enabled=%s, text=%r)", enabled, text)

    def trigger_ld_boot(self) -> None:
        self.events.append(("trigger_ld_boot", None))
        log.info("[dryrun] trigger_ld_boot()")

    def get_current_frame(self) -> int:
        return self.current_frame
