#!/usr/bin/env python3
"""Executable wrapper for the Raspberry Pi MSX LaserDisc player daemon."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ld_player.cli import main

if __name__ == "__main__":
    sys.exit(main())
