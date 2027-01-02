"""Media discovery, pagination formatting, and selected-disc persistence."""

from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

VIDEO_EXTENSIONS = (".mkv", ".mp4", ".ogv", ".webm", ".avi")
_USB_ROOT = Path("/media/usb")
_SD_DISCS_DIR = Path("/lddata/discs")


def _scan_dir(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    matches: list[Path] = []
    try:
        entries = list(directory.iterdir())
    except OSError:
        return []
    for entry in entries:
        try:
            if entry.is_file() and entry.suffix.lower() in VIDEO_EXTENSIONS:
                matches.append(entry)
        except OSError:
            continue
    matches.sort(key=lambda p: p.name.lower())
    return matches


def _safe_resolve(path: Path) -> Path:
    try:
        return path.resolve()
    except OSError:
        return path


def discover_media(media_dirs: list[Path] | None = None) -> list[Path]:
    """Return discovered LaserDisc video files (USB first, then SD discs)."""
    results: list[Path] = []
    seen: set[Path] = set()

    def _add(paths: list[Path]) -> None:
        for p in paths:
            rp = _safe_resolve(p)
            if rp not in seen:
                seen.add(rp)
                results.append(p)

    if media_dirs is not None:
        for d in media_dirs:
            _add(_scan_dir(Path(d)))
        return results

    if _USB_ROOT.is_dir():
        try:
            mounts = sorted((p for p in _USB_ROOT.iterdir() if p.is_dir()), key=lambda p: p.name.lower())
        except OSError:
            mounts = []
        for mnt in mounts:
            _add(_scan_dir(mnt / "discs"))
            _add(_scan_dir(mnt))

    _add(_scan_dir(_SD_DISCS_DIR))
    return results


def load_selected_video(state_file: Path) -> Path | None:
    """Read the persisted selected video path if it still exists."""
    try:
        if not state_file.is_file():
            return None
        raw = state_file.read_text(encoding="utf-8").splitlines()
        if not raw:
            return None
        candidate = Path(raw[0].strip())
        if candidate and candidate.is_file():
            return candidate
    except OSError:
        return None
    return None


def save_selected_video(state_file: Path, video_path: Path) -> None:
    """Persist the selected video path safely with fsync."""
    try:
        state_file.parent.mkdir(parents=True, exist_ok=True)
        with state_file.open("w", encoding="utf-8") as fh:
            fh.write(f"{video_path}\n")
            fh.flush()
            os.fsync(fh.fileno())
    except OSError as exc:
        log.warning("Could not persist selected video to %s: %s", state_file, exc)


def _is_usb_path(path: Path) -> bool:
    try:
        path.relative_to(_USB_ROOT)
        return True
    except ValueError:
        return False


def format_media_page(
    media: list[Path],
    active: Path | None,
    page: int = 1,
    per_page: int = 10,
) -> tuple[str, int, int]:
    """Format one OSD page of numbered media files.

    Returns (osd_text, clamped_page, total_pages).
    """
    per_page = max(1, per_page)
    total_pages = max(1, (len(media) + per_page - 1) // per_page)
    clamped_page = max(1, min(page, total_pages))

    if not media:
        return ("OPENPALCOM MEDIA\n\n  No media files found.", 1, 1)

    has_usb = any(_is_usb_path(p) for p in media)
    has_sd = any(not _is_usb_path(p) for p in media)
    tag_usb = has_usb and has_sd
    active_resolved = _safe_resolve(active) if active is not None else None

    start = (clamped_page - 1) * per_page
    end = min(len(media), start + per_page)

    lines = [f"OPENPALCOM MEDIA (Page {clamped_page}/{total_pages})"]
    for idx in range(start, end):
        item = media[idx]
        is_active = active_resolved is not None and _safe_resolve(item) == active_resolved
        marker = "*" if is_active else " "
        prefix = "[USB] " if tag_usb and _is_usb_path(item) else ""
        display_name = f"{prefix}{item.name}"
        if len(display_name) > 38:
            display_name = display_name[:35] + "..."
        lines.append(f"{idx + 1:2d}: {marker} {display_name}")

    if total_pages > 1:
        lines.append("LDLOAD(n) | LDLIST next | LDLIST(0) hide")
    else:
        lines.append("LDLOAD(n) to load | LDLIST(0) to hide")

    return ("\n".join(lines), clamped_page, total_pages)
