"""Command input sources: serial port, tailing printer.log, and stdin."""

from __future__ import annotations

import logging
import os
import select
import sys
from pathlib import Path

from .protocol import CommandBuffer

log = logging.getLogger(__name__)


class CommandInput:
    """Base interface for reading CR-delimited Pioneer commands."""

    def read_commands(self) -> list[str]:
        raise NotImplementedError

    def write_reply(self, reply: str) -> None:
        """Send an optional reply (e.g. R\\r, ?F) back to the host."""

    def close(self) -> None:
        """Release resources."""


class SerialInput(CommandInput):
    """Reads commands from a serial device (Arduino USB-serial or MSX RS-232C)."""

    def __init__(self, port: str, baudrate: int = 4800, timeout: float = 0.05) -> None:
        import serial  # type: ignore[import-untyped]

        self._ser = serial.Serial(port=port, baudrate=baudrate, timeout=timeout)
        self._buf = CommandBuffer()
        log.info("Opened serial input %s at %d baud", port, baudrate)

    def read_commands(self) -> list[str]:
        waiting = self._ser.in_waiting
        data = self._ser.read(waiting if waiting > 0 else 1)
        if not data:
            return []
        return self._buf.feed(data)

    def write_reply(self, reply: str) -> None:
        self._ser.write(reply.encode("ascii"))
        self._ser.flush()

    def close(self) -> None:
        self._ser.close()


class FileTailInput(CommandInput):
    """Tails a binary command log file (such as openMSX printer.log)."""

    def __init__(self, path: str | Path, from_start: bool = False) -> None:
        self.path = Path(path)
        self.from_start = from_start
        self._buf = CommandBuffer()
        self._offset = 0
        self._inode: int | None = None

        if not from_start and self.path.exists():
            st = self.path.stat()
            self._offset = st.st_size
            self._inode = st.st_ino

    def read_commands(self) -> list[str]:
        if not self.path.exists():
            self._offset = 0
            self._inode = None
            return []

        st = self.path.stat()
        # Handle file replacement (new inode) or truncation (smaller size)
        if self._inode is not None and (st.st_ino != self._inode or st.st_size < self._offset):
            self._offset = 0
            self._buf = CommandBuffer()

        self._inode = st.st_ino
        if st.st_size <= self._offset:
            return []

        with self.path.open("rb") as f:
            f.seek(self._offset)
            data = f.read()
            self._offset = f.tell()

        return self._buf.feed(data)

    def flush(self) -> list[str]:
        return self._buf.flush()


class StdinInput(CommandInput):
    """Reads commands from stdin without blocking the main loop."""

    def __init__(self) -> None:
        self._buf = CommandBuffer()
        self.eof = False

    def read_commands(self) -> list[str]:
        if self.eof:
            return []
        readable, _, _ = select.select([sys.stdin], [], [], 0.0)
        if not readable:
            return []
        chunk = os.read(sys.stdin.fileno(), 1024)
        if not chunk:
            self.eof = True
            return self._buf.flush()
        # Normalize terminal LF into CR so interactive typing works seamlessly
        return self._buf.feed(chunk.replace(b"\n", b"\r"))
