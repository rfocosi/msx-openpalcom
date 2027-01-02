# OpenPalcom LaserDeck (`msx-openpalcom`)

Open-source suite recreating the **Pioneer PX-7 Palcom** LaserDisc experience on any MSX computer:

- **ROM / RAM extension (`openpalcom.rom` / `opalcom.bin`)** — MSX-BASIC extension implementing Pioneer PX-7 P-BASIC `CALL` / `_` LaserDisc commands and emitting standard **Pioneer Level III RS-232C ASCII commands** (CR-terminated, `0x0D`) over either the MSX parallel printer port or an MSX RS-232C (Intel 8251) interface.
- **MCU bridge (`bridge/openpalcom-bridge/`)** — Centronics parallel-to-USB-serial bridge firmware for Arduino Uno/Nano (5V) and Raspberry Pi Pico / Pico 2 (3.3V with level shifters).
- **Raspberry Pi player (`rpi/openpalcom-laserdeck.py`)** — Dual-pipeline GStreamer player, live MSX superimpose compositor, and Palcom FSK remodulator.
- **Fast-boot Pi SD image (`rpi-image/`)** — Minimal read-only Buildroot 2026.02.3 appliance image for Raspberry Pi 4/5.

The MSX extension builds two targets from a single shared core (`src/openpalcom_core.inc`):

- **`target/openpalcom.rom`** — 16 KB MSX Cartridge ROM (`0x4000`–`0x7FFF`) with standard `"AB"` header, native `STATEMENT` handler, and `SLTWRK` per-slot RAM workspace.
- **`target/opalcom.bin`** — MSX `BLOAD ...,R` RAM-resident binary (`0xC000`, MSX-DOS 8.3-compatible filename) hooking `H.GONE` (`0xFF43`) to intercept both `CALL` (`0xCA`) and `_` (`0x5F`) statements. Safe to reload (idempotent hook installation; preserves state across re-`BLOAD`).

---

## Building

Requires Docker with the `rfocosi/msx-sdcc-toolchain:latest` image (which provides `sdasm` / `sdasz80` / `sdcc` / `objcopy`).

```bash
make all     # Builds target/openpalcom.rom and target/opalcom.bin
make rom     # Builds target/openpalcom.rom only
make bin     # Builds target/opalcom.bin only
make test    # Builds both and runs headless openMSX verification
make clean   # Removes build/* and target/*
```

---

## Usage

### Option 1: Cartridge ROM (`target/openpalcom.rom`)

Load directly into a cartridge slot (no RAM reservation required):

```bash
openmsx -carta target/openpalcom.rom -script printer.tcl
```

### Option 2: RAM Binary (`target/opalcom.bin`)

Start openMSX with `target/` mounted as disk A on a Disk-BASIC machine (without `-carta` so the RAM hook handles `CALL` / `_` directly):

```bash
openmsx -machine Yamaha_YIS-805-128R2 -diska target -script printer.tcl
```

Reserve high RAM below `0xC000` before loading from disk:

```basic
CLEAR 200,&HBFFF
BLOAD "OPALCOM.BIN",R
```

Both formats expose the exact same `CALL` / `_` commands (`_SEARCH(12000)` is equivalent to `CALL SEARCH(12000)`).

### Inspecting Output in openMSX

With `-script printer.tcl`, openMSX logs emitted Pioneer RS-232C commands to `printer.log`. To watch them in a terminal:

```bash
tail -f printer.log | tr '\r' '\n'
```

*(openMSX buffers logger output; run `unplug printerport; plug printerport logger` in the openMSX console or close openMSX to flush immediately.)*

---

## Supported Commands

Covers all 18 Pioneer PX-7 P-BASIC commands (core LaserDisc commands active, PX-7-specific graphics/table commands stubbed safely), plus `LDCFG` and `LDRAW`. All emitted strings are terminated with Carriage Return (`\r` / `0x0D`).

| MSX-BASIC Command | Wire Output | Description |
| :--- | :--- | :--- |
| `CALL REMOTE(dev, "P+")` / `"P"` | `PL\r` | Play (device `0`–`15`) |
| `CALL REMOTE(dev, "P/")` / `"S"` | `ST\r` | Still / Pause |
| `CALL REMOTE(dev, "P@")` | `RJ\r` | Reject / Stop |
| `CALL REMOTE(dev, "S+")` / `"S-"` | `NF\r` / `NR\r` | Scan forward / reverse |
| `CALL REMOTE(dev, "M+")` / `"M-"` | `MF\r` / `MR\r` | Multi-speed forward / reverse |
| `CALL REMOTE(dev, "C+")` / `"C-"` / `"C"` | `120SP\r` / `30SP\r` / `60SP\r` | Multi-speed preset (fast / slow / normal) |
| `CALL REMOTE(dev, "F+")` / `"F-"` | `SF\r` / `SR\r` | Step forward / reverse |
| `CALL REMOTE(dev, "D+")` / `"D-"` | `1DS\r` / `0DS\r` | Frame/chapter display on / off |
| `CALL REMOTE(dev, "A+")` / `"A-"` | `3AD\r` / `0AD\r` | Audio stereo / mute |
| `CALL REMOTE(dev, "W")` | *(no-op)* | Wait / sync marker |
| `CALL SEARCH(type, F, n)` or `CALL SEARCH(type, "F", n)` | `FR<n>SE\r` | Search to frame `n` (`0`–`65535`) |
| `CALL SEARCH(type, C, n)` or `CALL SEARCH(type, "C", n)` | `CH<n>SE\r` | Search to chapter `n` (`0`–`65535`) |
| `CALL SEARCH(n)` | `FR<n>SE\r` | Shorthand search to frame `n` |
| `CALL FRAME(n)` | `FR<n>SE\r` | Search to frame `n` |
| `CALL FRAME` / `CALL FRAME OFF` | `1DS\r` / `0DS\r` | Frame display on / off |
| `CALL CHAPTER(n[, ...])` | `CH<n>SE\r` | Search to chapter `n` (skips extra PX-7 args like `, GOSUB`) |
| `CALL CHAPTER` / `CALL CHAPTER OFF` | *(no-op)* | Safe PX-7 compatibility stub |
| `CALL IMPOSE` / `CALL IMPOSE(n)` / `CALL IMPOSE OFF` | `0VD\r` / `1VD\r` / `2VD\r` | `0`/OFF=MSX only, `1`/bare=superimpose, `2`=LD only |
| `CALL MUTE` / `CALL MUTE ON` / `CALL MUTE OFF` | `0AD\r` / `3AD\r` | Mute audio / restore stereo audio |
| `CALL MUTE(n)` | `3AD`/`0AD`/`2AD`/`1AD` | `0`=stereo, `1`=mute, `2`=R, `3`=L |
| `CALL EXTV(var)` | *(sets `var = 1`)* | Reports external video present (int, single, or double var) |
| `CALL VIDEO` / `CALL VIDEO(n[, ...])` | `0VD\r` / `1VD\r` / `2VD\r` | `0`=MSX only, `1`/bare=superimpose, `2`=LD only |
| `CALL LD` / `CALL LD(1)` | `LD\r` | Start disc from frame 0, mute Right FSK channel on TV, and queue `RUN"CAS:"` to load `.BAS` from LD audio |
| `CALL LD(2)` | `LD\r` | Start disc from frame 0 and queue `BLOAD"CAS:",R` to load binary from LD audio |
| `CALL LD(0)` | `PL\r` | Play only (without cassette boot) |
| `CALL LDRAW("<cmd>")` | `<cmd>\r` | Raw Pioneer Level III RS-232C pass-through (appends `\r` if omitted) |
| `CALL LDLIST` / `CALL LDLIST(p)` / `CALL LDLIST(0)` | `LDLIST\r` / `LDLIST <p>\r` / `LDLIST 0\r` | Show paginated media list on HDMI OSD (10/page; bare advances page, `0` hides) |
| `CALL LDLOAD(n)` | `LDLOAD <n>\r` | Hot-swap to media #`n` (left parked, brief OSD confirmation, persisted across reboots) |
| `CALL LDCFG(0)` | *(prints `1 = Parallel printer port` or `2 = RS-232C`)* | Print active transport via BIOS `CHPUT` (`0x00A2`) |
| `CALL LDCFG(1)` | *(selects mode 1)* | Parallel printer port via BIOS `LPTOUT` (`0x00A5`) (default) |
| `CALL LDCFG(2)` | *(selects mode 2)* | MSX RS-232C (Intel 8251 @ `0x80`/`0x81`, 4800 8N1) |
| `CALL PAN(...)`, `CALL DEF UNIV(...)` / `DEV UNIV(...)` | *(no-op)* | Safe PX-7 compatibility stub |
| `CALL BLIND(...)`, `CALL LCOPY`, `CALL SCLOAD(...)`, `CALL SCSAVE(...)`, `CALL SYMBOL(...)` | *(no-op)* | Safe PX-7 graphics compatibility stubs |

Unrecognized `CALL` / `_` names chain cleanly back to MSX-BASIC (other cartridge ROMs or `Syntax error`).

---

## Hardware Notes

- **Mode 1 (Parallel Printer Port, default):** Uses MSX BIOS `LPTOUT` (`0x00A5`), which writes the data byte to port `0x91`, polls `BUSY` on port `0x90`, and pulses `/STROBE`. Works directly with a Centronics-to-Arduino RS-232 bridge and openMSX `printerport logger`.
- **Mode 2 (MSX RS-232C):** Configures the standard MSX Intel 8253 PIT (ports `0x86`/`0x87`, divisor `24` for 4800 baud) and Intel 8251 USART (ports `0x80`/`0x81`, 8N1). Uses a bounded `TxRDY` (bit 0) poll timeout so missing RS-232C hardware will not hang the machine.

---

## Compatible Pioneer Players

- Pioneer LD-V4200 / LD-V4300D / LD-V8000 (native Level III RS-232C)
- Pioneer LD-700 / LD-1100 / LD-V2000 (via Arduino parallel-to-player bridge)
- Philips 22AV777 / Sony LDP-1500 (adapter protocol translation required)

---

## Verification

`test/verify_openmsx.py` runs headless openMSX (with `printerport logger`) against both `target/openpalcom.rom` (Toshiba HX-10, MSX1) and `target/opalcom.bin` (Yamaha YIS-805-128R2, MSX2 + Disk-BASIC, loaded twice to verify idempotency), asserting:

- Binary headers and sizes (`16384` bytes for `.rom`, exact `0xFE` span for `.bin`)
- Exact byte-for-byte 174-byte Pioneer RS-232C command log across both targets
- `CALL EXTV(A)` sets `A = 1`, `CALL LDCFG(0)` prints `1 = Parallel printer port` / `2 = RS-232C`, `CALL LDCFG(9)` prints `Invalid mode (0-2)`, `CALL UNKNOWN` reports `Syntax error`, and BASIC remains responsive

---

## Project Layout

```
Makefile                # Build and test targets
src/
  openpalcom_core.inc         # Shared P-BASIC parser, translator, and I/O routines
  openpalcom_rom.asm / .params # 16 KB MSX cartridge ROM wrapper (openpalcom.rom)
  openpalcom_bin.asm / .params # H.GONE RAM binary wrapper (opalcom.bin)
bridge/
  openpalcom-bridge/          # Arduino/RP2040/RP2350 Centronics-to-USB-serial bridge
  README.md                   # 14-pin MSX wiring, 5V safety, and flashing guide
rpi/
  openpalcom-laserdeck.py     # Raspberry Pi 4/5 LD player & video compositor CLI
  openpalcom-extract.py       # Palcom FM cassette extractor / remodulator CLI
  openpalcom_laserdeck/       # Protocol parser, controller, GStreamer/mpv backends
  README.md                   # RPi setup, lossless stereo FSK prep, tuning guide
rpi-image/
  build.sh                    # Buildroot 2026.02.3 Docker builder for Pi 4/5 SD image
  README.md                   # Fast-boot SquashFS + exFAT image layout & flashing guide
test/
  verify_openmsx.py           # Headless openMSX end-to-end test suite
  test_rpi_controller.py      # RPi controller, mpv IPC, and GStreamer tests
  test_bridge_logic.cpp       # Host C++ tests for bridge ring buffer & BUSY sync
archive/                      # Legacy prototypes and LDCTRL_legacy.ASM
```

---

*Independent open-source project; not affiliated with Pioneer Corporation.*
