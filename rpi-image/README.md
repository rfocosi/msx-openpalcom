# OpenPalcom LaserDeck — Raspberry Pi 4/5 Minimal Fast-Boot Image (`rpi-image/`)

Builds a dedicated, read-only, power-cut-safe **Buildroot 2026.02.3** SD card image (`sdcard.img`) for **Raspberry Pi 4 / 400 / CM4 / Pi 5 / 500 / CM5**, modeled after `tiny-openmsx`.

---

## Key Features

- **Minimal & fast boot:** Custom BusyBox `rcS` (no systemd, no desktop bloat, no getty on `tty1`), launching `openpalcom-laserdeck.py` fullscreen inside **`cage`** (Wayland kiosk) + **`seatd`** with **GLES2 / V3D** hardware compositing (and automatic `--no-gl --video-sink kmssink` fallback).
- **Power-cut safe:** Root filesystem is read-only **SquashFS LZ4**; USB flash drives mount **read-only**.
- **Both USB and SD disc storage:** On first boot, partition 3 (`LDDATA`) auto-expands to fill the SD card and formats as **exFAT** (supporting >4 GB LaserDisc captures on Windows, macOS, and Linux). USB sticks take priority over `LDDATA/discs/`.
- **Zero-SSH configuration:** Edit `laserdeck.conf` directly on the `LDDATA` partition from any PC.
- **Hardware auto-detection (`udev`):**
  - `/dev/openpalcom-bridge` — Arduino Uno/Nano, RP2040/RP2350 Pico, FTDI/CH340/CP2102 serial bridges (default `115200` for `ttyACM*`, `4800` for `ttyUSB*`)
  - `/dev/openpalcom-capture` — USB UVC V4L2 video capture card
  - `CAS_AUDIO_SINK=auto` — first USB audio interface (card 1+) or Pi `Headphones` jack
- **Optional background networking (zero boot delay):** Ethernet DHCP runs automatically (hostname `openpalcom-laserdeck`); rename `wifi.conf.example` → `wifi.conf` for Wi-Fi, and create an empty `config/ssh.enable` file for SSH (user `openpalcom`, default password `openpalcom`).

---

## Partition Layout

| Partition | Label / Type | Purpose |
| :--- | :--- | :--- |
| `p1` | `boot` (FAT32, 96 MB) | Pi 4/5 firmware, `config.txt`, `cmdline.txt`, kernel `Image`, DTBs |
| `p2` | `rootfs` (SquashFS LZ4, `ro`) | Read-only OS, Mesa VC4/V3D, `cage`, `seatd`, Python 3, GStreamer 1.0, FFmpeg, `/opt/openpalcom-laserdeck/` |
| `p3` | `LDDATA` (auto-expands to **exFAT**) | `discs/`, `laserdeck.conf`, optional `wifi.conf` and `config/ssh.enable` |

---

## Building

Requires Docker. The first full build downloads and compiles the Buildroot packages (~25–45 min depending on CPU/network). You can reuse an existing Buildroot download cache via `BR2_DL_DIR` (for example `tiny-openmsx/dl`):

```bash
# Validate Kconfig resolution only (fast)
make rpi-image-defconfig

# Full SD card image build -> rpi-image/output/images/sdcard.img
make rpi-image

# Reuse an existing Buildroot download cache:
BR2_DL_DIR=/home/rfocosi/workspace/tiny-openmsx/dl ./rpi-image/build.sh build
```

Other subcommands:

```bash
./rpi-image/build.sh menuconfig
./rpi-image/build.sh linux-menuconfig
./rpi-image/build.sh shell
```

---

## Flashing

Flash `rpi-image/output/images/sdcard.img` using Raspberry Pi Imager ("Use custom"), Balena Etcher, or `dd`:

```bash
sudo dd if=rpi-image/output/images/sdcard.img of=/dev/sdX bs=4M status=progress conv=fsync
```

---

## Adding LaserDisc Videos

- **Via USB stick (preferred):** Format a USB stick as FAT32 or exFAT and put your `.mkv`/`.mp4`/`.ogv`/`.webm` file (plus optional `chapters.json`) at the root or inside `discs/`. Plug it in before or after boot — USB takes priority over SD.
- **Via SD card:** Boot once so `LDDATA` auto-expands to exFAT, then copy videos into `LDDATA/discs/` on your PC.
- **Switching between multiple discs from the MSX:** Use `CALL LDLIST` (shows 10 items per page on the HDMI OSD; calling `CALL LDLIST` again while visible advances pages, `CALL LDLIST(p)` jumps to page `p`, `CALL LDLIST(0)` hides) and `CALL LDLOAD(n)` (hot-swaps to disc `n`, leaves it parked, and persists the choice in `LDDATA/config/selected_video`).

Edit `LDDATA/laserdeck.conf` if you need to override `VIDEO`, `CAPTURE`, `SERIAL`, `BAUD`, `CAS_AUDIO_SINK`, `CAS_REMOD`, `CAS_BAUD`, `KEY_THRESHOLD`, or `USE_GL=0` (switches to CPU `compositor` + `kmssink`).
