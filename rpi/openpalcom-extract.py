#!/usr/bin/env python3
"""Extract and re-modulate MSX cassette data from a Palcom LaserDisc image."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from openpalcom_laserdeck.palcom_fsk import (
    blocks_to_cas,
    blocks_to_msx_wav,
    extract_palcom_blocks,
    inspect_msx_tape_blocks,
)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description="Decode Palcom 2400-baud half-cycle FM audio track to MSX .cas / standard .wav."
    )
    p.add_argument("input", help="Input LaserDisc video/audio file (.ogv, .mkv, .wav, etc.)")
    p.add_argument("--out-cas", help="Write decoded MSX cassette image (.cas)")
    p.add_argument("--out-wav", help="Write re-modulated standard MSX cassette audio (.wav)")
    p.add_argument("--baud", type=int, choices=(1200, 2400), default=2400, help="Output WAV baud rate")
    p.add_argument("--max-seconds", type=float, default=180.0, help="Seconds of audio to scan (default: 180)")
    p.add_argument("--channel", choices=("right", "left"), default="right", help="Audio channel (default: right)")
    args = p.parse_args(argv)

    blocks = extract_palcom_blocks(args.input, max_seconds=args.max_seconds, channel=args.channel)
    if not blocks:
        print("No Palcom FM blocks found.", file=sys.stderr)
        return 1

    info = inspect_msx_tape_blocks(blocks)
    print(f"Blocks: {info['block_count']}")
    print(f"Type:   {info['type']}")
    print(f"Name:   {info['name']}")
    if info["type"] == "binary" and "start" in info:
        print(
            f"Range:  0x{info['start']:04X}-0x{info['end']:04X} "
            f"(exec 0x{info['exec']:04X}, payload {info['payload_len']}/{info['expected_len']} B)"
        )
    for i, blk in enumerate(blocks):
        print(f"  Block {i}: {len(blk)} bytes")

    if args.out_cas:
        cas_bytes = blocks_to_cas(blocks)
        Path(args.out_cas).write_bytes(cas_bytes)
        print(f"Wrote CAS: {args.out_cas} ({len(cas_bytes)} bytes)")

    if args.out_wav:
        wav_bytes = blocks_to_msx_wav(blocks, baud=args.baud)
        Path(args.out_wav).write_bytes(wav_bytes)
        print(f"Wrote WAV: {args.out_wav} ({len(wav_bytes)} bytes, {args.baud} baud)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
