#!/usr/bin/env bash
set -euo pipefail

TARGET_DIR="$1"

# Ensure mount points and player install directory exist on read-only rootfs
mkdir -p "${TARGET_DIR}/lddata" "${TARGET_DIR}/media/usb" "${TARGET_DIR}/opt/msx-ld-player"

# Install MSX LaserDisc player & Palcom extractor from mounted /work/rpi
RPI_SRC="/work/rpi"
if [ -d "${RPI_SRC}" ]; then
    rm -rf "${TARGET_DIR}/opt/msx-ld-player"/*
    cp -a "${RPI_SRC}/msx-ld-player.py" "${TARGET_DIR}/opt/msx-ld-player/"
    cp -a "${RPI_SRC}/msx-ld-extract.py" "${TARGET_DIR}/opt/msx-ld-player/"
    cp -a "${RPI_SRC}/ld_player" "${TARGET_DIR}/opt/msx-ld-player/"
    find "${TARGET_DIR}/opt/msx-ld-player" -type d -name '__pycache__' -exec rm -rf {} +
    find "${TARGET_DIR}/opt/msx-ld-player" -type f -name '*.py[cod]' -delete
    chmod +x "${TARGET_DIR}/opt/msx-ld-player/msx-ld-player.py" \
             "${TARGET_DIR}/opt/msx-ld-player/msx-ld-extract.py"
else
    echo "Warning: ${RPI_SRC} not found; skipping msx-ld-player copy" >&2
fi

# Make /etc/asound.conf writable at runtime (via /tmp/asound.conf) for dual-HDMI routing
if [ -f "${TARGET_DIR}/etc/asound.conf" ] && [ ! -L "${TARGET_DIR}/etc/asound.conf" ]; then
    cp -a "${TARGET_DIR}/etc/asound.conf" "${TARGET_DIR}/etc/asound.conf.default"
fi
ln -sf /tmp/asound.conf "${TARGET_DIR}/etc/asound.conf"

# Remove slow/blocking SysV init scripts; msx-ld uses /etc/init.d/rcS directly
rm -f \
    "${TARGET_DIR}/etc/init.d/S01syslogd" \
    "${TARGET_DIR}/etc/init.d/S02klogd" \
    "${TARGET_DIR}/etc/init.d/S02sysctl" \
    "${TARGET_DIR}/etc/init.d/S10udev" \
    "${TARGET_DIR}/etc/init.d/S20urandom" \
    "${TARGET_DIR}/etc/init.d/S30dbus" \
    "${TARGET_DIR}/etc/init.d/S40network" \
    "${TARGET_DIR}/etc/init.d/S50sshd" \
    "${TARGET_DIR}/etc/init.d/S90seatd"

# Ensure executable permissions on board scripts
chmod +x "${TARGET_DIR}/etc/init.d/rcS" \
         "${TARGET_DIR}/usr/bin/msx-ld-launch" \
         "${TARGET_DIR}/usr/libexec/expand-lddata.sh" \
         "${TARGET_DIR}/usr/libexec/msx-ld-net.sh" \
         "${TARGET_DIR}/usr/libexec/usb-automount.sh"
