#!/usr/bin/env bash
set -euo pipefail

TARGET_DIR="$1"

# Ensure mount points and player install directory exist on read-only rootfs
mkdir -p "${TARGET_DIR}/lddata" "${TARGET_DIR}/media/usb" "${TARGET_DIR}/opt/openpalcom-laserdeck"

# Install OpenPalcom LaserDeck player & Palcom extractor from mounted /work/rpi
RPI_SRC="/work/rpi"
if [ -d "${RPI_SRC}" ]; then
    rm -rf "${TARGET_DIR}/opt/openpalcom-laserdeck"/*
    cp -a "${RPI_SRC}/openpalcom-laserdeck.py" "${TARGET_DIR}/opt/openpalcom-laserdeck/"
    cp -a "${RPI_SRC}/openpalcom-extract.py" "${TARGET_DIR}/opt/openpalcom-laserdeck/"
    cp -a "${RPI_SRC}/openpalcom_laserdeck" "${TARGET_DIR}/opt/openpalcom-laserdeck/"
    find "${TARGET_DIR}/opt/openpalcom-laserdeck" -type d -name '__pycache__' -exec rm -rf {} +
    find "${TARGET_DIR}/opt/openpalcom-laserdeck" -type f -name '*.py[cod]' -delete
    chmod +x "${TARGET_DIR}/opt/openpalcom-laserdeck/openpalcom-laserdeck.py" \
             "${TARGET_DIR}/opt/openpalcom-laserdeck/openpalcom-extract.py"
else
    echo "Warning: ${RPI_SRC} not found; skipping openpalcom-laserdeck copy" >&2
fi

# Make /etc/asound.conf writable at runtime (via /tmp/asound.conf) for dual-HDMI routing
if [ -f "${TARGET_DIR}/etc/asound.conf" ] && [ ! -L "${TARGET_DIR}/etc/asound.conf" ]; then
    cp -a "${TARGET_DIR}/etc/asound.conf" "${TARGET_DIR}/etc/asound.conf.default"
fi
ln -sf /tmp/asound.conf "${TARGET_DIR}/etc/asound.conf"

# Remove slow/blocking SysV init scripts; OpenPalcom LaserDeck uses /etc/init.d/rcS directly
rm -f \
    "${TARGET_DIR}/etc/init.d/S01seedrng" \
    "${TARGET_DIR}/etc/init.d/S01syslogd" \
    "${TARGET_DIR}/etc/init.d/S02klogd" \
    "${TARGET_DIR}/etc/init.d/S02sysctl" \
    "${TARGET_DIR}/etc/init.d/S10udev" \
    "${TARGET_DIR}/etc/init.d/S10udevd" \
    "${TARGET_DIR}/etc/init.d/S11modules" \
    "${TARGET_DIR}/etc/init.d/S20urandom" \
    "${TARGET_DIR}/etc/init.d/S30dbus" \
    "${TARGET_DIR}/etc/init.d/S40network" \
    "${TARGET_DIR}/etc/init.d/S50crond" \
    "${TARGET_DIR}/etc/init.d/S50sshd" \
    "${TARGET_DIR}/etc/init.d/S70seatd" \
    "${TARGET_DIR}/etc/init.d/S90seatd"

# Remove legacy pre-rename msx-ld leftovers if rebuilding over an older output/target
rm -rf \
    "${TARGET_DIR}/usr/bin/msx-ld-launch" \
    "${TARGET_DIR}/usr/libexec/msx-ld-net.sh" \
    "${TARGET_DIR}/etc/udev/rules.d/90-msx-ld-perms.rules" \
    "${TARGET_DIR}/etc/udev/rules.d/99-msx-ld-devices.rules" \
    "${TARGET_DIR}/opt/msx-ld-player"

# Ensure executable permissions on board scripts
chmod +x "${TARGET_DIR}/etc/init.d/rcS" \
         "${TARGET_DIR}/usr/bin/openpalcom-laserdeck-launch" \
         "${TARGET_DIR}/usr/libexec/expand-lddata.sh" \
         "${TARGET_DIR}/usr/libexec/openpalcom-net.sh" \
         "${TARGET_DIR}/usr/libexec/usb-automount.sh"
