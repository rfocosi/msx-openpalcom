#!/bin/sh
# Lightweight background Ethernet DHCP + optional Wi-Fi + optional SSH (zero boot delay)
WIFI_CONF="/lddata/wifi.conf"
SSH_ENABLE="/lddata/config/ssh.enable"
SSH_DATA="/lddata/config/ssh"
SSH_RUN="/tmp/ssh"

eth0_watcher() {
    [ -d /sys/class/net/eth0 ] || return 0
    ip link set eth0 up 2>/dev/null || true
    ETH_DHCP_PID=""

    while true; do
        CARRIER=0
        [ -r /sys/class/net/eth0/carrier ] && CARRIER="$(cat /sys/class/net/eth0/carrier 2>/dev/null || echo 0)"
        if [ "${CARRIER}" = "1" ]; then
            ETH_IP="$(ip -4 addr show dev eth0 2>/dev/null | sed -n 's/.*inet \([0-9.]*\).*/\1/p' | head -n 1)"
            if [ -z "${ETH_IP}" ]; then
                [ -n "${ETH_DHCP_PID}" ] && kill "${ETH_DHCP_PID}" 2>/dev/null || true
                udhcpc -i eth0 -f -t 6 -T 2 -A 3 -x hostname:openpalcom-laserdeck >/tmp/udhcpc-eth0.log 2>&1 &
                ETH_DHCP_PID=$!
            fi
        elif [ -n "${ETH_DHCP_PID}" ]; then
            kill "${ETH_DHCP_PID}" 2>/dev/null || true
            ETH_DHCP_PID=""
            ip addr flush dev eth0 2>/dev/null || true
        fi
        sleep 5
    done
}

start_wifi() {
    [ -f "${WIFI_CONF}" ] || return 0

    SSID=""
    PSK=""
    COUNTRY="US"
    while IFS='=' read -r key val; do
        case "${key}" in
            \#*|"") continue ;;
            SSID) SSID="$(printf '%s' "${val}" | tr -d '\r')" ;;
            PSK) PSK="$(printf '%s' "${val}" | tr -d '\r')" ;;
            COUNTRY) COUNTRY="$(printf '%s' "${val}" | tr -d '\r')" ;;
        esac
    done < "${WIFI_CONF}"

    [ -n "${SSID}" ] || return 0

    modprobe brcmfmac 2>/dev/null || true
    i=0
    while ! ip link show wlan0 >/dev/null 2>&1 && [ "$i" -lt 20 ]; do
        sleep 1
        i=$((i + 1))
    done
    ip link show wlan0 >/dev/null 2>&1 || return 0

    for rf in /sys/class/rfkill/rfkill*/soft; do
        [ -w "${rf}" ] && echo 0 > "${rf}" 2>/dev/null || true
    done
    ip link set wlan0 up 2>/dev/null || true
    iw dev wlan0 set power_save off 2>/dev/null || true

    mkdir -p /var/run/wpa_supplicant
    cat > /tmp/wpa_supplicant.conf <<EOF
ctrl_interface=/var/run/wpa_supplicant
country=${COUNTRY}
network={
    ssid="${SSID}"
    scan_ssid=1
EOF
    if [ -n "${PSK}" ]; then
        printf '    psk="%s"\n' "${PSK}" >> /tmp/wpa_supplicant.conf
    else
        printf '    key_mgmt=NONE\n' >> /tmp/wpa_supplicant.conf
    fi
    printf '}\n' >> /tmp/wpa_supplicant.conf
    chmod 600 /tmp/wpa_supplicant.conf

    wpa_supplicant -i wlan0 -c /tmp/wpa_supplicant.conf >/tmp/wpa.log 2>&1 &
    i=0
    while [ "$i" -lt 15 ]; do
        if grep -q "CTRL-EVENT-CONNECTED" /tmp/wpa.log 2>/dev/null; then
            udhcpc -i wlan0 -f -t 6 -T 2 -A 3 -x hostname:openpalcom-laserdeck >/tmp/udhcpc-wlan0.log 2>&1 &
            break
        fi
        sleep 1
        i=$((i + 1))
    done
}

start_ssh() {
    [ -f "${SSH_ENABLE}" ] || return 0
    [ -x /usr/sbin/sshd ] || return 0

    mkdir -p "${SSH_DATA}" "${SSH_RUN}" /var/empty
    chown root:root "${SSH_RUN}"
    chmod 755 "${SSH_RUN}"

    for type in ed25519 rsa; do
        if [ ! -f "${SSH_DATA}/ssh_host_${type}_key" ]; then
            ssh-keygen -t "${type}" -N "" -f "${SSH_DATA}/ssh_host_${type}_key" >/dev/null 2>&1 || true
        fi
        if [ -f "${SSH_DATA}/ssh_host_${type}_key" ]; then
            cp "${SSH_DATA}/ssh_host_${type}_key" "${SSH_RUN}/ssh_host_${type}_key"
            cp "${SSH_DATA}/ssh_host_${type}_key.pub" "${SSH_RUN}/ssh_host_${type}_key.pub" 2>/dev/null || true
            chown root:root "${SSH_RUN}/ssh_host_${type}_key"
            chmod 600 "${SSH_RUN}/ssh_host_${type}_key"
        fi
    done

    cat > "${SSH_RUN}/sshd_config" <<EOF
Port 22
HostKey ${SSH_RUN}/ssh_host_ed25519_key
HostKey ${SSH_RUN}/ssh_host_rsa_key
AuthorizedKeysFile ${SSH_RUN}/authorized_keys
PermitRootLogin no
AllowUsers openpalcom
PasswordAuthentication yes
Subsystem sftp /usr/libexec/sftp-server
EOF
    chmod 644 "${SSH_RUN}/sshd_config"

    if [ -f /lddata/config/authorized_keys ]; then
        cp /lddata/config/authorized_keys "${SSH_RUN}/authorized_keys"
        chown openpalcom:openpalcom "${SSH_RUN}/authorized_keys"
        chmod 600 "${SSH_RUN}/authorized_keys"
    fi

    pidof sshd >/dev/null 2>&1 || /usr/sbin/sshd -f "${SSH_RUN}/sshd_config"
}

eth0_watcher &
start_wifi || true
start_ssh || true
wait
