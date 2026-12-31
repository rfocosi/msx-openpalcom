"""Palcom 2400-baud half-cycle FM decoder and standard MSX cassette re-modulator.

Pioneer Palcom LaserDiscs store MSX programs on the Right analog audio channel
using 2400-baud half-cycle FM (1200/2400 Hz):
  - bit 0 = 0.5 cycle of 1200 Hz (~416.7 us, 1 long half-cycle)
  - bit 1 = 1.0 cycle of 2400 Hz (~416.7 us, 2 short half-cycles)
  - byte framing = 8N2 LSB-first (1 start=0, 8 data LSB-first, 2 stop=1)

Standard MSX BIOS cassette routines (TAPION/TAPIN, RUN"CAS:", BLOAD"CAS:",R)
expect full-cycle FSK:
  - 1200 baud: bit 0 = 1 cycle of 1200 Hz, bit 1 = 2 cycles of 2400 Hz
  - 2400 baud: bit 0 = 1 cycle of 2400 Hz, bit 1 = 2 cycles of 4800 Hz

This module decodes Palcom FM from an LD audio track and converts the decoded
MSX tape blocks into standard `.cas` or MSX-BIOS-compatible `.wav` files.
"""

from __future__ import annotations

import array
import io
import math
import subprocess
import wave
from pathlib import Path
from typing import Any, Sequence

CAS_SYNC = bytes.fromhex("1FA6DEBACC137D74")


def decode_palcom_fm_samples(
    samples: Sequence[int] | array.array,
    sample_rate: int = 44100,
) -> list[bytes]:
    """Decode Palcom 2400-baud half-cycle FM PCM samples into raw MSX blocks."""
    n = len(samples)
    if n < 2:
        return []

    # Half-cycle nominal lengths in samples
    short_nom = sample_rate / 4800.0  # 2400 Hz half-period (~9.19 @ 44.1 kHz)
    long_nom = sample_rate / 2400.0  # 1200 Hz half-period (~18.375 @ 44.1 kHz)
    short_lo = short_nom * 0.55
    short_hi = short_nom * 1.38
    long_hi = long_nom * 1.45

    # Find all zero-crossings (both rising and falling edges)
    zc: list[int] = []
    prev = samples[0]
    for i in range(1, n):
        cur = samples[i]
        if (prev < 0 <= cur) or (prev >= 0 > cur):
            zc.append(i)
        prev = cur

    # Convert half-cycle durations to bits (0, 1, or -1 for gap/noise)
    bits: list[int] = []
    i = 0
    num_halves = len(zc) - 1
    while i < num_halves:
        h = zc[i + 1] - zc[i]
        if short_hi < h <= long_hi:
            bits.append(0)
            i += 1
        elif short_lo <= h <= short_hi:
            if i + 1 < num_halves:
                h2 = zc[i + 2] - zc[i + 1]
                if short_lo <= h2 <= short_hi:
                    bits.append(1)
                    i += 2
                    continue
            bits.append(-1)
            i += 1
        else:
            bits.append(-1)
            i += 1

    # Extract 8N2 LSB-first byte blocks following sync leaders (>=100 ones)
    blocks: list[bytes] = []
    k = 0
    total_bits = len(bits)
    while k < total_bits:
        run = 0
        while k < total_bits and bits[k] == 1:
            run += 1
            k += 1
        if run >= 100 and k < total_bits and bits[k] == -1:
            k += 1  # Phase-sync past an orphan half-cycle at end of leader
        if run >= 100 and k < total_bits and bits[k] == 0:
            blk = bytearray()
            while k + 11 <= total_bits:
                if bits[k] == 0:  # Start bit
                    val = 0
                    valid = True
                    for j in range(8):
                        b = bits[k + 1 + j]
                        if b < 0:
                            valid = False
                            break
                        val |= b << j
                    if valid and bits[k + 9] == 1 and bits[k + 10] == 1:
                        blk.append(val)
                        k += 11
                        continue
                    break
                elif bits[k] == 1:
                    r2 = 0
                    while k + r2 < total_bits and bits[k + r2] == 1:
                        r2 += 1
                    if r2 >= 50:
                        break
                    k += 1
                else:
                    break
            if blk:
                blocks.append(bytes(blk))
        else:
            k += 1

    return blocks


def extract_palcom_blocks(
    media_path: str | Path,
    max_seconds: float = 180.0,
    channel: str = "right",
    sample_rate: int = 44100,
) -> list[bytes]:
    """Extract PCM audio from media_path via ffmpeg and decode Palcom FM blocks."""
    ch_expr = "c1" if channel.lower() == "right" else "c0"
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        str(media_path),
        "-t",
        str(max_seconds),
        "-af",
        f"pan=mono|c0={ch_expr}",
        "-ar",
        str(sample_rate),
        "-ac",
        "1",
        "-f",
        "s16le",
        "pipe:1",
    ]
    res = subprocess.run(cmd, capture_output=True, check=True, timeout=60)
    samples = array.array("h")
    samples.frombytes(res.stdout)
    return decode_palcom_fm_samples(samples, sample_rate=sample_rate)


def inspect_msx_tape_blocks(blocks: list[bytes]) -> dict[str, Any]:
    """Inspect decoded MSX cassette header/data blocks and return metadata."""
    info: dict[str, Any] = {
        "block_count": len(blocks),
        "type": "unknown",
        "name": "",
    }
    if not blocks:
        return info

    hdr = blocks[0]
    if len(hdr) >= 16:
        sig = hdr[:10]
        info["name"] = hdr[10:16].decode("ascii", errors="replace").strip()
        if sig == b"\xD0" * 10:
            info["type"] = "binary"
            if len(blocks) >= 2 and len(blocks[1]) >= 6:
                data = blocks[1]
                start = int.from_bytes(data[0:2], "little")
                end = int.from_bytes(data[2:4], "little")
                exec_addr = int.from_bytes(data[4:6], "little")
                info["start"] = start
                info["end"] = end
                info["exec"] = exec_addr
                info["payload_len"] = len(data) - 6
                info["expected_len"] = end - start + 1
        elif sig == b"\xD3" * 10:
            info["type"] = "basic"
        elif sig == b"\xEA" * 10:
            info["type"] = "ascii"

    return info


def blocks_to_cas(blocks: list[bytes]) -> bytes:
    """Convert decoded MSX blocks into an 8-byte-aligned standard .cas image."""
    out = bytearray()
    for blk in blocks:
        out.extend(CAS_SYNC)
        out.extend(blk)
        pad = (-len(blk)) % 8
        if pad:
            out.extend(b"\x00" * pad)
    return bytes(out)


def _append_fsk_bit(
    out: array.array,
    bit: int,
    bit_index: int,
    baud: int,
    sample_rate: int,
    amplitude: int,
) -> int:
    start = round(bit_index * sample_rate / baud)
    end = round((bit_index + 1) * sample_rate / baud)
    n = end - start
    cycles = 2 if bit else 1
    two_pi_cycles = 2.0 * math.pi * cycles
    for k in range(n):
        out.append(int(amplitude * math.sin(two_pi_cycles * k / n)))
    return bit_index + 1


def blocks_to_msx_wav(
    blocks: list[bytes],
    baud: int = 2400,
    sample_rate: int = 44100,
    amplitude: int = 24000,
) -> bytes:
    """Synthesize a clean standard MSX-BIOS-compatible mono 16-bit PCM WAV."""
    if baud not in (1200, 2400):
        raise ValueError(f"Unsupported MSX cassette baud rate: {baud} (expected 1200 or 2400)")

    pcm = array.array("h")

    def add_silence(seconds: float) -> None:
        pcm.extend([0] * int(sample_rate * seconds))

    add_silence(0.25)

    for idx, blk in enumerate(blocks):
        bit_index = 0
        # Long sync leader for header (Block 0), shorter leader for data blocks
        leader_seconds = 3.5 if idx == 0 else 1.5
        leader_bits = int(leader_seconds * baud)
        for _ in range(leader_bits):
            bit_index = _append_fsk_bit(pcm, 1, bit_index, baud, sample_rate, amplitude)

        for byte in blk:
            # MSX 8N2 LSB-first: 1 start bit (0), 8 data bits, 2 stop bits (1)
            bit_index = _append_fsk_bit(pcm, 0, bit_index, baud, sample_rate, amplitude)
            for j in range(8):
                bit_index = _append_fsk_bit(
                    pcm, (byte >> j) & 1, bit_index, baud, sample_rate, amplitude
                )
            bit_index = _append_fsk_bit(pcm, 1, bit_index, baud, sample_rate, amplitude)
            bit_index = _append_fsk_bit(pcm, 1, bit_index, baud, sample_rate, amplitude)

        # Inter-block silence gives MSX BIOS time to print "Found: <name>" and re-sync
        if idx + 1 < len(blocks):
            add_silence(0.5)

    add_silence(0.25)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def encode_palcom_fm_samples(
    blocks: list[bytes],
    sample_rate: int = 44100,
    amplitude: int = 16000,
) -> array.array:
    """Synthesize Palcom 2400-baud half-cycle FM PCM samples (for unit testing)."""
    pcm = array.array("h")
    polarity = 1.0
    bit_rate = 2400

    def emit_half(n: int) -> None:
        nonlocal polarity
        for k in range(n):
            pcm.append(int(amplitude * polarity * math.sin(math.pi * (k + 0.5) / n)))
        polarity = -polarity

    def emit_bit(bit: int, bit_idx: int) -> int:
        start = round(bit_idx * sample_rate / bit_rate)
        end = round((bit_idx + 1) * sample_rate / bit_rate)
        n = end - start
        if bit:
            n1 = n // 2
            n2 = n - n1
            emit_half(n1)
            emit_half(n2)
        else:
            emit_half(n)
        return bit_idx + 1

    pcm.extend([0] * int(sample_rate * 0.05))
    for blk in blocks:
        bit_idx = 0
        for _ in range(250):  # Sync leader (>=100 ones)
            bit_idx = emit_bit(1, bit_idx)
        for byte in blk:
            bit_idx = emit_bit(0, bit_idx)
            for j in range(8):
                bit_idx = emit_bit((byte >> j) & 1, bit_idx)
            bit_idx = emit_bit(1, bit_idx)
            bit_idx = emit_bit(1, bit_idx)
        # Emit trailing mark bits so the final stop bit has a closing zero-crossing
        for _ in range(4):
            bit_idx = emit_bit(1, bit_idx)
        pcm.extend([0] * int(sample_rate * 0.05))

    return pcm
