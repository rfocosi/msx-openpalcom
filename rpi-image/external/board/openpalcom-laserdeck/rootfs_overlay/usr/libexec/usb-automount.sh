#!/bin/sh
# udev hotplug handler for USB flash drives (mounted read-only for power-cut safety)
ACT="${1:-${ACTION:-add}}"
NAME="${2:-${MDEV:-}}"
[ -n "${NAME}" ] || exit 0

DEV="/dev/${NAME}"
MNT="/media/usb/${NAME}"

case "${ACT}" in
    add)
        mkdir -p "${MNT}"
        mount -t exfat -o ro,iocharset=utf8 "${DEV}" "${MNT}" 2>/dev/null || \
        mount -t exfat -o ro "${DEV}" "${MNT}" 2>/dev/null || \
        mount -t vfat -o ro,utf8,shortname=mixed "${DEV}" "${MNT}" 2>/dev/null || \
        mount -o ro "${DEV}" "${MNT}" 2>/dev/null || \
        rmdir "${MNT}" 2>/dev/null || true
        ;;
    remove)
        umount -l "${MNT}" 2>/dev/null || true
        rmdir "${MNT}" 2>/dev/null || true
        ;;
esac
