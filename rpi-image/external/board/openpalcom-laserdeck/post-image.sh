#!/usr/bin/env bash
set -euo pipefail

BOARD_DIR="$(dirname "$0")"
GENIMAGE_CFG="${BOARD_DIR}/genimage.cfg"
GENIMAGE_TMP="${BUILD_DIR}/genimage.tmp"

# Stage config.txt, cmdline.txt, and ensure Pi 4/5 firmware files are present
mkdir -p "${BINARIES_DIR}/rpi-firmware"
install -m 0644 "${BOARD_DIR}/config.txt" "${BINARIES_DIR}/rpi-firmware/config.txt"
install -m 0644 "${BOARD_DIR}/cmdline.txt" "${BINARIES_DIR}/rpi-firmware/cmdline.txt"

if [ ! -f "${BINARIES_DIR}/rpi-firmware/start4.elf" ] || [ ! -f "${BINARIES_DIR}/rpi-firmware/fixup4.dat" ]; then
    RPI_FW_BOOT_DIR="$(ls -d "${BUILD_DIR}"/rpi-firmware-*/boot 2>/dev/null | head -n 1 || true)"
    if [ -n "${RPI_FW_BOOT_DIR}" ] && [ -f "${RPI_FW_BOOT_DIR}/start4.elf" ] && [ -f "${RPI_FW_BOOT_DIR}/fixup4.dat" ]; then
        install -m 0644 "${RPI_FW_BOOT_DIR}/start4.elf" "${BINARIES_DIR}/rpi-firmware/start4.elf"
        install -m 0644 "${RPI_FW_BOOT_DIR}/fixup4.dat" "${BINARIES_DIR}/rpi-firmware/fixup4.dat"
    else
        echo "Error: start4.elf / fixup4.dat not found in ${BINARIES_DIR}/rpi-firmware or ${BUILD_DIR}/rpi-firmware-*/boot/" >&2
        exit 1
    fi
fi

# Stage LDDATA template directory (expanded to exFAT on first boot)
LDDATA_DIR="${BINARIES_DIR}/lddata"
rm -rf "${LDDATA_DIR}"
mkdir -p "${LDDATA_DIR}/discs" "${LDDATA_DIR}/config/ssh"

cat > "${LDDATA_DIR}/laserdeck.conf" <<'EOF'
# OpenPalcom LaserDeck configuration (editable on Windows/macOS/Linux)
# Leave values set to "auto" for plug-and-play detection.

# LaserDisc video path, or "auto" (checks USB sticks in /media/usb/* first, then /lddata/discs/)
VIDEO=auto

# Optional chapters JSON path, or "auto" (looks for chapters.json next to VIDEO)
CHAPTERS=auto

# MSX video capture device: "auto" (/dev/openpalcom-capture), "/dev/video0", "test", or "none"
CAPTURE=auto

# MSX command bridge serial port: "auto" (/dev/openpalcom-bridge), "/dev/ttyACM0", or "/dev/ttyUSB0"
SERIAL=auto

# Serial baud rate: "auto" (115200 for ttyACM*, 4800 for ttyUSB*)
BAUD=auto

# Output video mode
WIDTH=720
HEIGHT=480
FPS=29.97
KEY_THRESHOLD=0.08
USE_GL=1

# Cassette FSK audio sink for MSX CMT EAR:
#   "auto"  -> first USB audio device (card 1+) or Pi Headphones jack
#   "none"  -> disabled
#   or an explicit GStreamer sink like: alsasink device=plughw:1,0
CAS_AUDIO_SINK=auto
CAS_REMOD=1
CAS_BAUD=2400

# Optional extra flags passed to openpalcom-laserdeck.py
EXTRA_ARGS=
EOF

cat > "${LDDATA_DIR}/wifi.conf.example" <<'EOF'
# Rename this file to wifi.conf to enable background Wi-Fi on boot (zero boot delay).
SSID=YourNetworkName
PSK=YourWifiPassword
COUNTRY=US
EOF

cat > "${LDDATA_DIR}/README.txt" <<'EOF'
OpenPalcom LaserDeck (Raspberry Pi 4/5) - LDDATA Partition
==========================================================

On first boot, this partition expands automatically to fill the SD card and
is formatted as exFAT so LaserDisc video files larger than 4 GB are supported
on Windows, macOS, and Linux.

- discs/            : Optional folder for LaserDisc videos (.mkv/.mp4/.ogv/.webm)
                      and optional chapters.json on the SD card.
- USB flash drives  : Plug in any FAT32 or exFAT USB stick with a video file at
                      the root or inside discs/ (USB takes priority over SD).
- laserdeck.conf    : Edit player settings (capture, serial, audio, keying).
- wifi.conf.example : Rename to wifi.conf to connect Wi-Fi in the background.
- config/ssh.enable : Create an empty file named config/ssh.enable to start SSH
                      (user: openpalcom, default password: openpalcom).

Root filesystem is read-only SquashFS LZ4 and USB sticks mount read-only, so
powering off the Raspberry Pi at the switch will not corrupt the SD card.
EOF

trap 'rm -rf "${GENIMAGE_TMP}"' EXIT
rm -rf "${GENIMAGE_TMP}"

genimage \
    --rootpath "${LDDATA_DIR}" \
    --tmppath "${GENIMAGE_TMP}" \
    --inputpath "${BINARIES_DIR}" \
    --outputpath "${BINARIES_DIR}" \
    --config "${GENIMAGE_CFG}"
