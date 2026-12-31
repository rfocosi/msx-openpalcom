# Raspberry Pi MSX LaserDisc Player & Compositor

Plays a LaserDisc video file on a **Raspberry Pi 4 or 5**, composites a live **MSX USB video capture** feed on top (with real-time black-key superimposing), and interprets **Pioneer Level III RS-232C commands** emitted by `ldrom.rom` / `ldctrl.bin`.

---

## Architecture

```
MSX (ldrom.rom / ldctrl.bin)
 ├── Video Out ──────────► USB Capture (V4L2 /dev/video0) ──┐
 │                                                          ├──► GStreamer Dual-Pipeline ──► HDMI
 └── Printer / RS-232C ──► Arduino USB-Serial / USB-RS232 ──┤     (GLSL black-key overlay)
                           └──► ld_player daemon ───────────┘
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

```bash
# Balanced size & fast seeking (keyframe every 0.5s)
ffmpeg -i laserdisc_capture.mkv -c:v libx264 -preset fast -g 15 -keyint_min 15 \
  -pix_fmt yuv420p -c:a aac -b:a 192k ld_fast.mp4

# Instant single-frame seeking (larger file, all I-frames)
ffmpeg -i laserdisc_capture.mkv -c:v libx264 -preset ultrafast -g 1 \
  -pix_fmt yuv420p -c:a aac -b:a 192k ld_allintra.mp4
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
python3 rpi/msx-ld-player.py \
  --video ld_fast.mp4 \
  --capture /dev/video0 \
  --serial /dev/ttyACM0 --baud 115200 \
  --chapters chapters.json \
  --key-threshold 0.08
```

### 2. Raspberry Pi with MSX RS-232C Cartridge + USB-to-RS232 Adapter

```bash
python3 rpi/msx-ld-player.py \
  --video ld_fast.mp4 \
  --capture /dev/video0 \
  --serial /dev/ttyUSB0 --baud 4800
```

### 3. Testing on Desktop with openMSX `printer.log`

```bash
# Terminal 1: dry-run logger
python3 rpi/msx-ld-player.py --backend dryrun --file printer.log --from-start

# Terminal 2: live video test using GStreamer test pattern as fake MSX capture
python3 rpi/msx-ld-player.py \
  --video ld_fast.mp4 \
  --capture test \
  --file printer.log --from-start
```

---

## Tuning Superimpose Keying

- `--key-threshold` (default `0.08`): luma cutoff for the GLSL black-key shader. Raise slightly (e.g. `0.12`) if composite capture black looks slightly noisy/dark grey; lower (e.g. `0.04`) if dark blue MSX colors become transparent.
- `--no-gl`: switches from OpenGL (`glvideomixer` + `glshader`) to CPU `compositor` + `alpha` if running without GPU acceleration.
- `--video-sink` / `--audio-sink`: override default sinks (e.g. `waylandsink`, `kmssink`, `fakesink`).
