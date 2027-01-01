#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${ROOT_DIR}/.." && pwd)"
IMAGE_NAME="openpalcom-laserdeck-builder"
HOST_UID="$(id -u)"
HOST_GID="$(id -g)"
DL_DIR="${BR2_DL_DIR:-${ROOT_DIR}/dl}"

mkdir -p "${DL_DIR}" "${ROOT_DIR}/output"

echo "[openpalcom-laserdeck] Building Docker image (${IMAGE_NAME})..."
docker build \
    --build-arg UID="${HOST_UID}" \
    --build-arg GID="${HOST_GID}" \
    -t "${IMAGE_NAME}" \
    "${ROOT_DIR}"

run_in_container() {
    local tty_flags=""
    if [ -t 0 ] && [ -t 1 ]; then
        tty_flags="-it"
    fi
    docker run --rm ${tty_flags} \
        -v "${ROOT_DIR}/external:/work/external" \
        -v "${DL_DIR}:/work/dl" \
        -v "${ROOT_DIR}/output:/work/output" \
        -v "${REPO_DIR}/rpi:/work/rpi:ro" \
        -e BR2_DL_DIR=/work/dl \
        "${IMAGE_NAME}" \
        "$@"
}

CMD="${1:-build}"
shift || true

case "${CMD}" in
    build)
        echo "[openpalcom-laserdeck] Configuring openpalcom_laserdeck_rpi64_defconfig..."
        run_in_container make -C /opt/buildroot O=/work/output BR2_EXTERNAL=/work/external openpalcom_laserdeck_rpi64_defconfig
        echo "[openpalcom-laserdeck] Building image with $(nproc) jobs..."
        run_in_container make -C /opt/buildroot O=/work/output -j"$(nproc)" "$@"
        echo "[openpalcom-laserdeck] Build complete: ${ROOT_DIR}/output/images/sdcard.img"
        ;;
    defconfig)
        echo "[openpalcom-laserdeck] Resolving openpalcom_laserdeck_rpi64_defconfig..."
        run_in_container make -C /opt/buildroot O=/work/output BR2_EXTERNAL=/work/external openpalcom_laserdeck_rpi64_defconfig "$@"
        echo "[openpalcom-laserdeck] Resolved config: ${ROOT_DIR}/output/.config"
        ;;
    menuconfig)
        run_in_container make -C /opt/buildroot O=/work/output BR2_EXTERNAL=/work/external menuconfig
        ;;
    linux-menuconfig)
        run_in_container make -C /opt/buildroot O=/work/output BR2_EXTERNAL=/work/external linux-menuconfig
        ;;
    make)
        run_in_container make -C /opt/buildroot O=/work/output BR2_EXTERNAL=/work/external "$@"
        ;;
    shell)
        run_in_container /bin/bash
        ;;
    *)
        echo "Usage: $0 [build|defconfig|menuconfig|linux-menuconfig|make <target>|shell]"
        exit 1
        ;;
esac
