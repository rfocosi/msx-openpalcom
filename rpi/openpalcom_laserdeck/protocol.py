"""Pioneer Level III RS-232C command parser and byte buffer."""

from __future__ import annotations

import re
from dataclasses import dataclass

# Prefixed commands: e.g. FR1500SE, CH3SE, FR2500SM, FR100PL, FR120MF
_PREFIXED_RE = re.compile(r"^(FR|CH)(\d+)(SE|PL|SM|MF|MR)$")

# Numeric-prefixed commands: e.g. 120SP, 3AD, 1DS, 2VD, 1500SE, 2500SM, 100PL
_NUM_PREFIX_RE = re.compile(r"^(\d+)(SP|AD|DS|VD|SE|SM|PL)$")

# Bare 2-letter mnemonics
_BARE_MNEMONICS = {
    "PL",
    "LD",
    "ST",
    "PA",
    "RJ",
    "SE",
    "SM",
    "NF",
    "NR",
    "MF",
    "MR",
    "SF",
    "SR",
    "FR",
    "CH",
    "CL",
    "OP",
    "SA",
}

# Status queries
_QUERIES = {"?F", "?C", "?P"}

# OpenPalcom extended commands: LDLIST, LDLIST <page>, LDLOAD <index>
_EXT_CMD_RE = re.compile(r"^(LDLIST|LDLOAD)(?:\s+(\d+))?$")


@dataclass(frozen=True)
class LDCommand:
    """Parsed Pioneer Level III LaserDisc command."""

    mnemonic: str
    arg: int | None = None
    prefix: str | None = None
    raw: str = ""


class CommandBuffer:
    """Accumulates raw serial/file bytes and yields CR-delimited command lines."""

    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, data: bytes) -> list[str]:
        """Feed raw bytes and return complete CR-terminated command strings."""
        commands: list[str] = []
        for b in data:
            if b == 0x0D:  # CR terminates a Pioneer command
                if self._buf:
                    line = self._buf.decode("ascii", errors="ignore").strip()
                    self._buf.clear()
                    if line:
                        commands.append(line)
            elif b == 0x0A:  # Ignore stray LF
                continue
            else:
                self._buf.append(b)
        return commands

    def flush(self) -> list[str]:
        """Return any trailing unterminated command (useful for --once mode)."""
        if not self._buf:
            return []
        line = self._buf.decode("ascii", errors="ignore").strip()
        self._buf.clear()
        return [line] if line else []


def parse_command(line: str) -> LDCommand | None:
    """Parse a single Pioneer Level III command line (without CR)."""
    raw = line.strip().upper()
    if not raw:
        return None

    if raw in _QUERIES:
        return LDCommand(mnemonic=raw, raw=raw)

    m = _PREFIXED_RE.match(raw)
    if m:
        prefix, num, mnemonic = m.groups()
        return LDCommand(mnemonic=mnemonic, arg=int(num), prefix=prefix, raw=raw)

    m = _NUM_PREFIX_RE.match(raw)
    if m:
        num, mnemonic = m.groups()
        return LDCommand(mnemonic=mnemonic, arg=int(num), raw=raw)

    if raw in _BARE_MNEMONICS:
        return LDCommand(mnemonic=raw, raw=raw)

    m = _EXT_CMD_RE.match(raw)
    if m:
        mnemonic, num = m.groups()
        if mnemonic == "LDLOAD":
            if num is None:
                return None
            return LDCommand(mnemonic="LDLOAD", arg=int(num), raw=raw)
        return LDCommand(mnemonic="LDLIST", arg=int(num) if num is not None else None, raw=raw)

    return None
