#!/bin/sh
# First-boot automatic expansion of LDDATA (partition 3).
# Expands partition 3 to fill the SD card and formats it as exFAT so >4 GB
# LaserDisc video files work on Windows, macOS, and Linux.
# Falls back to FAT32 only if mkfs.exfat is unavailable.

MMC_DEV=""
if [ -b /dev/mmcblk0p3 ]; then
    MMC_DEV="mmcblk0"
elif [ -b /dev/mmcblk1p3 ]; then
    MMC_DEV="mmcblk1"
else
    exit 0
fi
DISK="/dev/${MMC_DEV}"
PART3="/dev/${MMC_DEV}p3"

[ -r "/sys/block/${MMC_DEV}/size" ] || exit 0
[ -r "/sys/block/${MMC_DEV}/${MMC_DEV}p3/start" ] || exit 0
[ -r "/sys/block/${MMC_DEV}/${MMC_DEV}p3/size" ] || exit 0

DISK_SECTORS="$(cat "/sys/block/${MMC_DEV}/size" 2>/dev/null || echo 0)"
P3_START="$(cat "/sys/block/${MMC_DEV}/${MMC_DEV}p3/start" 2>/dev/null || echo 0)"
P3_SIZE="$(cat "/sys/block/${MMC_DEV}/${MMC_DEV}p3/size" 2>/dev/null || echo 0)"

[ "${DISK_SECTORS}" -gt 0 ] 2>/dev/null || exit 0
[ "${P3_START}" -gt 0 ] 2>/dev/null || exit 0
[ "${P3_SIZE}" -gt 0 ] 2>/dev/null || exit 0

# Cap end sector at 32-bit MBR limit (4294967294 => ~2 TB with 512B sectors)
TARGET_END=$((DISK_SECTORS - 1))
if [ "${TARGET_END}" -gt 4294967294 ]; then
    TARGET_END=4294967294
fi

TARGET_SECTORS=$((TARGET_END - P3_START + 1))
GROW_SECTORS=$((TARGET_SECTORS - P3_SIZE))

# Skip if <= 16 MB (32768 sectors) unallocated
if [ "${GROW_SECTORS}" -le 32768 ]; then
    exit 0
fi

OLD_MNT="/tmp/lddata-old"
NEW_MNT="/tmp/lddata-new"
BAK_DIR="/tmp/lddata-backup"

mkdir -p "${OLD_MNT}"
if ! mount -t exfat -o ro "${PART3}" "${OLD_MNT}" 2>/dev/null && \
   ! mount -t vfat -o ro "${PART3}" "${OLD_MNT}" 2>/dev/null; then
    rmdir "${OLD_MNT}" 2>/dev/null || true
    exit 0
fi

# Safety check: only back up & reformat if existing data fits comfortably in RAM
USED_KB="$(du -sk "${OLD_MNT}" 2>/dev/null | awk '{print $1}')"
MEM_AVAIL_KB="$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo 2>/dev/null)"
[ -n "${USED_KB}" ] || USED_KB=0
[ -n "${MEM_AVAIL_KB}" ] || MEM_AVAIL_KB=0

if [ "${MEM_AVAIL_KB}" -eq 0 ] || [ "${USED_KB}" -ge $((MEM_AVAIL_KB / 2)) ]; then
    umount "${OLD_MNT}" 2>/dev/null || true
    rmdir "${OLD_MNT}" 2>/dev/null || true
    exit 0
fi

chvt 1 2>/dev/null || true
if [ -w /dev/tty1 ]; then
    printf '\033[2J\033[H\n\n' > /dev/tty1
    printf '  ============================================================\n' > /dev/tty1
    printf '   OpenPalcom LaserDeck - First Boot Setup\n' > /dev/tty1
    printf '  ============================================================\n\n' > /dev/tty1
    printf '   Expanding LDDATA partition to fill the SD card...\n\n' > /dev/tty1
    printf '   Please wait and DO NOT power off the Raspberry Pi!\n\n' > /dev/tty1
fi

rm -rf "${BAK_DIR}"
mkdir -p "${BAK_DIR}"
if ! cp -a "${OLD_MNT}/." "${BAK_DIR}/" 2>/tmp/expand-lddata.log; then
    umount "${OLD_MNT}" 2>/dev/null || true
    rm -rf "${BAK_DIR}" "${OLD_MNT}"
    exit 0
fi
umount "${OLD_MNT}" 2>/dev/null || true
rmdir "${OLD_MNT}" 2>/dev/null || true

if command -v mkfs.exfat >/dev/null 2>&1; then
    PART_TYPE="07"
    FS_TYPE="exfat"
else
    PART_TYPE="0c"
    FS_TYPE="vfat"
fi

if ! printf '%s,%s,%s\n' "${P3_START}" "${TARGET_SECTORS}" "${PART_TYPE}" | sfdisk -N 3 --no-reread --force "${DISK}" >>/tmp/expand-lddata.log 2>&1; then
    rm -rf "${BAK_DIR}"
    exit 0
fi

if ! resizepart "${DISK}" 3 "${TARGET_SECTORS}" >>/tmp/expand-lddata.log 2>&1; then
    rm -rf "${BAK_DIR}"
    exit 0
fi

if [ "${FS_TYPE}" = "exfat" ]; then
    if ! mkfs.exfat -L LDDATA "${PART3}" >>/tmp/expand-lddata.log 2>&1; then
        rm -rf "${BAK_DIR}"
        exit 0
    fi
else
    if ! mkfs.vfat -F 32 -n LDDATA "${PART3}" >>/tmp/expand-lddata.log 2>&1; then
        rm -rf "${BAK_DIR}"
        exit 0
    fi
fi

mkdir -p "${NEW_MNT}"
if mount -t "${FS_TYPE}" -o rw,noatime,iocharset=utf8 "${PART3}" "${NEW_MNT}" >>/tmp/expand-lddata.log 2>&1 || \
   mount -t "${FS_TYPE}" -o rw,noatime "${PART3}" "${NEW_MNT}" >>/tmp/expand-lddata.log 2>&1; then
    cp -a "${BAK_DIR}/." "${NEW_MNT}/" >>/tmp/expand-lddata.log 2>&1 || true
    sync
    umount "${NEW_MNT}" 2>/dev/null || true
fi
rm -rf "${BAK_DIR}" "${NEW_MNT}"

if [ -w /dev/tty1 ]; then
    printf '   LDDATA expansion complete (%s)!\n' "${FS_TYPE}" > /dev/tty1
fi
