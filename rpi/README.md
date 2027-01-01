# OpenPalcom LaserDeck — Raspberry Pi Player & Compositor

Plays a LaserDisc video file on a **Raspberry Pi 4 or 5**, composites a live **MSX USB video capture** feed on top (with real-time black-key superimposing), and interprets **Pioneer Level III RS-232C commands** emitted by `openpalcom.rom` / `opalcom.bin`.

---

## Architecture

```
MSX (openpalcom.rom / opalcom.bin)
 ├── Video Out ──────────► USB Capture (V4L2 /dev/video0) ──┐
 │                                                          ├──► GStreamer Dual-Pipeline ──► HDMI
 └── Printer / RS-232C ──► Arduino USB-Serial / USB-RS232 ──┤     (GLSL black-key overlay)
                           └──► openpalcom_laserdeck ───────┘
```

- **Decoupled dual pipeline (`gstreamer` backend):** Pausing, seeking, or rejecting the LaserDisc video never freezes or interrupts the live MSX screen.
- **Three PX-7 superimpose modes (`0VD` / `1VD` / `2VD`):**
  - `0VD` (`CALL IMPOSE(0)` / `CALL IMPOSE OFF`): MSX capture only
  - `1VD` (`CALL IMPOSE` / `CALL IMPOSE(1)`): MSX black-keyed over LD video
  - `2VD` (`CALL IMPOSE(2)`): LD video only
- **Supported backends:** `gstreamer` (dual-pipeline compositor, GLSL or CPU `--no-gl`), `mpv` (JSON IPC LD-only), and `dryrun` (command/state logging).

---

## Installation on Raspberry Pi OS (64-bit)

```bash
sudo apt update && sudo apt install -y \
  python3-serial python3-gi gir1.2-gstreamer-1.0 \
  gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
  gstreamer1.0-plugins-bad gstreamer1.0-gl gstreamer1.0-libav \
  mpv ffmpeg
```

---

## Preparing LaserDisc Video for Fast Frame Seeking

CAV LaserDisc games perform frequent `FR<n>SE` seeks. Re-encoding with a short keyframe interval (or all-intra for instant seeks) makes seeking snappy on Pi 4/5:

> **Important (Palcom FSK Data Track):** Many MSX LaserDisc games encode the `.BAS` / `.BIN` program as 1200/2400-baud cassette FSK audio tones on the **Right analog audio channel**. Never downmix to mono or use lossy audio codecs (like AAC) on discs that contain a cassette data track — always preserve stereo audio losslessly (`-c:a copy`, `-c:a flac`, or `-c:a pcm_s16le` in MKV).

```bash
# Lossless stereo audio + fast seeking (recommended for Palcom discs with .BAS/.BIN data track)
ffmpeg -i laserdisc_capture.mkv -c:v libx264 -preset fast -g 15 -keyint_min 15 \
  -pix_fmt yuv420p -c:a flac ld_fast.mkv

# Instant single-frame seeking (larger file, all I-frames + lossless stereo)
ffmpeg -i laserdisc_capture.mkv -c:v libx264 -preset ultrafast -g 1 \
  -pix_fmt yuv420p -c:a flac ld_allintra.mkv
```

---

## Cassette FSK Audio Link (`CALL LD` / `.BAS` Boot)

When `--cas-audio-sink` is provided, `GStreamerCompositorBackend` splits the LaserDisc's stereo audio via `tee` + `deinterleave`:

- **HDMI / TV (`--audio-sink`):** receives the normal `audiopanorama` / `volume`-controlled mix. On `LD\r`, the controller switches TV audio to Left-only (`1AD`) so the FSK data screech isn't audible on the TV.
- **MSX Cassette `EAR` (`--cas-audio-sink`):** always receives the **raw, unmuted, unmodified Right channel** FSK audio stream (supporting both initial `CALL LD` boot and mid-game `CLOAD` / `BLOAD "CAS:"` loads).

Connect the Right channel of your Raspberry Pi audio output (e.g. a dedicated USB audio adapter or 3.5mm jack) to the MSX cassette `EAR` input pin (common ground).

### Palcom Half-Cycle FM vs Standard MSX Cassette Audio (`--cas-remod`)

Real Pioneer Palcom LaserDiscs (e.g. *Badlands*) encode their Right-channel data track using **2400-baud half-cycle FM (`1200/2400 Hz`)**, whereas standard MSX BIOS `RUN"CAS:"` / `BLOAD"CAS:",R` expects **full-cycle FSK** (`1200/2400 Hz` at 1200 baud or `2400/4800 Hz` at 2400 baud).

Add `--cas-remod` (and optionally `--cas-baud 1200|2400`) to decode the Palcom FM track on startup and play a clean, re-modulated standard MSX cassette WAV to `--cas-audio-sink` whenever `CALL LD` / `CALL LD(2)` sends `LD\r`:

```bash
python3 rpi/openpalcom-laserdeck.py \
  --video .local/badlands.ogv \
  --capture /dev/video0 \
  --serial /dev/ttyACM0 --baud 115200 \
  --cas-audio-sink "alsasink device=plughw:1,0" \
  --cas-remod --cas-baud 2400
```

You can also inspect or extract the embedded MSX program standalone with `rpi/openpalcom-extract.py`:

```bash
python3 rpi/openpalcom-extract.py .local/badlands.ogv \
  --out-cas badlands.cas \
  --out-wav badlands_msx.wav --baud 2400
```

Optional `chapters.json` mapping Pioneer chapter numbers to start frames:

```json
{
  "1": 0,
  "2": 1500,
  "3": 4200
}
```

---

## Running

### 1. Raspberry Pi 4/5 with USB Capture + Arduino USB-Serial Bridge

```bash
python3 rpi/openpalcom-laserdeck.py \
  --video ld_fast.mkv \
  --capture /dev/video0 \
  --serial /dev/ttyACM0 --baud 115200 \
  --cas-audio-sink "alsasink device=plughw:1,0" \
  --chapters chapters.json \
  --key-threshold 0.08
```

### 2. Raspberry Pi with MSX RS-232C Cartridge + USB-to-RS232 Adapter

```bash
python3 rpi/openpalcom-laserdeck.py \
  --video ld_fast.mp4 \
  --capture /dev/video0 \
  --serial /dev/ttyUSB0 --baud 4800
```

### 3. Testing on Desktop with openMSX `printer.log`

```bash
# Terminal 1: dry-run logger
python3 rpi/openpalcom-laserdeck.py --backend dryrun --file printer.log --from-start

# Terminal 2: live video test capturing the real openMSX X11 window as MSX overlay
# (start openMSX first; type COLOR 15,1,1 in MSX BASIC so black keys transparent over LD video)
GST_GL_WINDOW=x11 python3 rpi/openpalcom-laserdeck.py \
  --video ld_fast.mp4 \
  --capture x11:openMSX \
  --window-title "OpenPalcom LaserDeck" \
  --file printer.log --from-start

# Alternative: dummy GStreamer moving-ball overlay (--capture test) or LD-only (--capture none)
python3 rpi/openpalcom-laserdeck.py \
  --video ld_fast.mp4 \
  --capture test \
  --file printer.log --from-start
```

---

## Tuning Superimpose Keying

- `--key-threshold` (default `0.08`): luma cutoff for the GLSL black-key shader. Raise slightly (e.g. `0.12`) if composite capture black looks slightly noisy/dark grey; lower (e.g. `0.04`) if dark blue MSX colors become transparent.
- `--no-gl`: switches from OpenGL (`glvideomixer` + `glshader`) to CPU `compositor` + `alpha` if running without GPU acceleration.
- `--video-sink` / `--audio-sink`: override default sinks (e.g. `waylandsink`, `kmssink`, `fakesink`).
