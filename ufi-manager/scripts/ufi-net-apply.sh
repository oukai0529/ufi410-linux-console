#!/bin/bash
# UFI-Manager Network Topology Controller for UFI103S_V02 (MSM8916 wcn36xx, Debian 12)
# Hardware note: mainline wcn36xx does not support simultaneous AP+STA ("interface combinations are not supported").
# Modes:
#   ap_sta (Smart STA + Auto-AP Fallback): connects wlan0 to saved upstream WiFi (for zero-roam SMS forwarding);
#          if no saved WiFi connects during the 16s poll, fall back to a local AP (192.168.68.1).
#   ap_4g  (Hotspot Mode): wlan0 always runs AP hotspot (192.168.68.1) sharing 4G cellular NAT (if mobile data enabled).
# USB RNDIS (usb0) ALWAYS maintains fixed IP 192.168.69.1/24 (no default gateway pushed to PC).
set -euo pipefail
export LC_ALL=C

MODE="${1:-ap_sta}"
AP_SSID="${2:-UFI-410-Manager}"
AP_PASS="${3:-ufi12345678}"
AP_CHAN="${4:-6}"
AP_HIDDEN="${5:-0}"
AP_IP="${6:-192.168.68.1}"
USB_IP="${7:-192.168.69.1}"

AP_PREFIX="${AP_IP%.*}"
USB_PREFIX="${USB_IP%.*}"

mkdir -p /etc/ufi-manager /etc/dnsmasq.d /run/ufi-manager /etc/NetworkManager/conf.d /etc/sysctl.d

# 0. Permanent Kernel Networking, 4-Core RPS & Anti-Bufferbloat Tuning for MSM8916
cat >/etc/NetworkManager/conf.d/95-ufi-wifi-powersave.conf <<'EOF'
[connection]
wifi.powersave = 2
EOF

cat >/etc/sysctl.d/99-ufi-performance.conf <<'EOF'
net.core.rmem_max = 4194304
net.core.wmem_max = 4194304
net.core.rmem_default = 262144
net.core.wmem_default = 262144
net.ipv4.tcp_rmem = 4096 131072 4194304
net.ipv4.tcp_wmem = 4096 131072 4194304
net.core.netdev_max_backlog = 2500
net.core.rps_sock_flow_entries = 4096
net.ipv4.tcp_mtu_probing = 1
net.ipv4.tcp_fastopen = 3
net.ipv4.ip_forward = 1
EOF
sysctl --system >/dev/null 2>&1 || true

apply_perf_tuning() {
    # Disable wcn36xx BMPS power_save (fixes 3.6Mbps RX cap & Reason-7 drops -> 18.8Mbps!)
    iw dev wlan0 set power_save off 2>/dev/null || true
    # Shrink excessive 1000-pkt FIFO queues to crush 3600ms bufferbloat
    for dev in wlan0 wwan0; do
        ip link set "$dev" txqueuelen 150 2>/dev/null || true
    done
    ip link set usb0 txqueuelen 500 2>/dev/null || true
    # Spread packet processing across all 4 Cortex-A53 cores (CPU0..3 = 0xf)
    for qdir in /sys/class/net/wlan0/queues/rx-* /sys/class/net/wwan0/queues/rx-* /sys/class/net/usb0/queues/rx-*; do
        [ -d "$qdir" ] || continue
        echo f > "$qdir/rps_cpus" 2>/dev/null || true
        echo 1024 > "$qdir/rps_flow_cnt" 2>/dev/null || true
    done
    for xdir in /sys/class/net/wlan0/queues/tx-* /sys/class/net/wwan0/queues/tx-* /sys/class/net/usb0/queues/tx-*; do
        [ -d "$xdir" ] && echo f > "$xdir/xps_cpus" 2>/dev/null || true
    done
    # Spread GICv2 WiFi & BAM DMA hardware IRQs across cores where kernel permits
    local irq_tx irq_rx irq_bam
    irq_tx=$(awk '/wcn36xx_tx/{gsub(":","",$1); print $1; exit}' /proc/interrupts 2>/dev/null || true)
    irq_rx=$(awk '/wcn36xx_rx/{gsub(":","",$1); print $1; exit}' /proc/interrupts 2>/dev/null || true)
    irq_bam=$(awk '/bam_dma/{gsub(":","",$1); print $1; exit}' /proc/interrupts 2>/dev/null || true)
    [ -n "$irq_tx" ] && echo 2 > "/proc/irq/$irq_tx/smp_affinity" 2>/dev/null || true
    [ -n "$irq_rx" ] && echo 4 > "/proc/irq/$irq_rx/smp_affinity" 2>/dev/null || true
    [ -n "$irq_bam" ] && echo 8 > "/proc/irq/$irq_bam/smp_affinity" 2>/dev/null || true
}

# 1. Always keep USB RNDIS interface up at fixed IP 192.168.69.1/24
USB_IFACE=""
for cand in usb0 rndis0; do
    if ip link show "$cand" >/dev/null 2>&1; then
        USB_IFACE="$cand"
        break
    fi
done
if [ -n "$USB_IFACE" ]; then
    nmcli dev set "$USB_IFACE" managed no 2>/dev/null || true
    ip link set "$USB_IFACE" up || true
    if ! ip -4 addr show dev "$USB_IFACE" | grep -q "inet ${USB_IP}/24"; then
        ip addr flush dev "$USB_IFACE" 2>/dev/null || true
        ip addr add "${USB_IP}/24" dev "$USB_IFACE" 2>/dev/null || true
    fi
fi

# Helper: configure dnsmasq (always serves USB; serves AP only when AP is active)
# When AdGuard Home owns DNS port 53 (/etc/ufi-manager/adguard-active), dnsmasq sets port=0 (DHCP-only).
write_dnsmasq() {
    local WITH_AP="$1"
    local AGH_ACTIVE="0"
    if [ -f /etc/ufi-manager/adguard-active ] && [ -x /opt/AdGuardHome/AdGuardHome ]; then
        AGH_ACTIVE="1"
    fi
    rm -f /etc/dnsmasq.d/ufi-usb.conf
    cat >/etc/dnsmasq.d/ufi-manager.conf <<EOF
bind-dynamic
dhcp-authoritative
domain-needed
bogus-priv
dhcp-leasefile=/tmp/dnsmasq.leases
dhcp-lease-max=250
EOF
    if [ "$AGH_ACTIVE" = "1" ]; then
        echo "port=0" >>/etc/dnsmasq.d/ufi-manager.conf
    fi
    if [ "$WITH_AP" = "1" ]; then
        cat >>/etc/dnsmasq.d/ufi-manager.conf <<EOF
interface=wlan0
dhcp-range=interface:wlan0,${AP_PREFIX}.100,${AP_PREFIX}.200,255.255.255.0,12h
dhcp-option=interface:wlan0,3,${AP_IP}
dhcp-option=interface:wlan0,6,${AP_IP}
EOF
        if [ "$AGH_ACTIVE" = "0" ]; then
            cat >>/etc/dnsmasq.d/ufi-manager.conf <<EOF
address=/ufi.local/${AP_IP}
address=/ufi.lan/${AP_IP}
address=/ufi.home/${AP_IP}
EOF
        fi
    fi
    if [ -n "$USB_IFACE" ]; then
        cat >>/etc/dnsmasq.d/ufi-manager.conf <<EOF
interface=${USB_IFACE}
dhcp-range=interface:${USB_IFACE},${USB_PREFIX}.10,${USB_PREFIX}.240,255.255.255.0,2h
dhcp-host=02:00:c2:a7:5c:18,${USB_PREFIX}.10,2h
dhcp-option=interface:${USB_IFACE},3
dhcp-option=interface:${USB_IFACE},6
EOF
        if [ "$WITH_AP" = "0" ] && [ "$AGH_ACTIVE" = "0" ]; then
            echo "address=/ufi.local/${USB_IP}" >>/etc/dnsmasq.d/ufi-manager.conf
        fi
    fi
    # Release port 53 before AdGuard Home takes over. DHCP failure must be visible.
    systemctl restart dnsmasq || echo "WARN: dnsmasq restart failed" >&2
    if [ "$AGH_ACTIVE" = "1" ]; then
        # adguardhome.service is ordered After=ufi-net-init.service. Waiting for
        # its start job here would block both jobs and the web console forever.
        systemctl --no-block start adguardhome || echo "WARN: AdGuard Home start request failed" >&2
    fi
    systemctl --no-block start avahi-daemon || echo "WARN: Avahi start request failed" >&2
}

start_ap() {
    nmcli dev disconnect wlan0 2>/dev/null || true
    nmcli dev set wlan0 managed no 2>/dev/null || true
    if pgrep -f "hostapd.*/etc/ufi-manager/hostapd.conf" >/dev/null 2>&1; then
        pkill -TERM -f "hostapd.*/etc/ufi-manager/hostapd.conf" 2>/dev/null || true
        sleep 1.5
    fi
    # Do NOT call `iw dev wlan0 set type __ap` on MSM8916 wcn36xx (can trigger firmware crash);
    # let hostapd configure nl80211 AP mode directly!
    ip link set wlan0 up 2>/dev/null || true
    if ! ip -4 addr show dev wlan0 | grep -q "inet ${AP_IP}/24"; then
        ip addr flush dev wlan0 2>/dev/null || true
        ip addr add "${AP_IP}/24" dev wlan0 2>/dev/null || true
    fi

    cat >/etc/ufi-manager/hostapd.conf <<EOF
interface=wlan0
driver=nl80211
ssid=${AP_SSID}
hw_mode=g
channel=${AP_CHAN}
ieee80211n=1
ht_capab=[SHORT-GI-20]
wmm_enabled=1
dtim_period=1
max_num_sta=16
ignore_broadcast_ssid=${AP_HIDDEN}
ctrl_interface=/run/hostapd
EOF
    if [ -n "$AP_PASS" ] && [ "${#AP_PASS}" -ge 8 ]; then
        cat >>/etc/ufi-manager/hostapd.conf <<EOF
auth_algs=1
wpa=2
wpa_passphrase=${AP_PASS}
wpa_key_mgmt=WPA-PSK
rsn_pairwise=CCMP
EOF
    fi
    if ! nohup hostapd -B -P /run/ufi-manager/hostapd.pid /etc/ufi-manager/hostapd.conf </dev/null >/run/ufi-manager/hostapd.log 2>&1; then
        echo "ERROR: hostapd startup failed, keeping USB management available" >&2
        write_dnsmasq 0
        return 1
    fi
    sleep 1
    write_dnsmasq 1
    sysctl -w net.ipv4.ip_forward=1 >/dev/null 2>&1 || true
    iptables -t nat -F POSTROUTING 2>/dev/null || true
    for wan in wwan0 rmnet_data0; do
        iptables -t nat -A POSTROUTING -o "$wan" -j MASQUERADE 2>/dev/null || true
    done
    iptables -t mangle -F FORWARD 2>/dev/null || true
    iptables -t mangle -A FORWARD -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu 2>/dev/null || true
    # Normalize carrier downlink DSCP/TOS tags to WMM Best-Effort TID 0 to avoid wcn36xx multi-TID BA stalls
    iptables -t mangle -F POSTROUTING 2>/dev/null || true
    iptables -t mangle -A POSTROUTING -o wlan0 -j DSCP --set-dscp 0 2>/dev/null || \
        iptables -t mangle -A POSTROUTING -o wlan0 -j TOS --set-tos 0x00 2>/dev/null || true
    iptables -t mangle -A POSTROUTING -o wlan0 -j CLASSIFY --set-class 0:0 2>/dev/null || true
    iptables -P FORWARD ACCEPT 2>/dev/null || true
    apply_perf_tuning
}

if ! ip link show wlan0 >/dev/null 2>&1; then
    write_dnsmasq 0
    echo "WARN: wlan0 missing; USB only."
    exit 0
fi

# Gracefully stop any running hostapd before switching mode
if pgrep -f "hostapd.*/etc/ufi-manager/hostapd.conf" >/dev/null 2>&1; then
    pkill -TERM -f "hostapd.*/etc/ufi-manager/hostapd.conf" 2>/dev/null || true
    sleep 1.5
fi
systemctl stop hostapd 2>/dev/null || true

if [ "$MODE" = "ap_sta" ]; then
    # Check if any saved upstream WiFi connection exists in NetworkManager
    SAVED_CNT=$(nmcli -t -f TYPE connection show 2>/dev/null | grep -c "^802-11-wireless$" || true)
    if [ "$SAVED_CNT" -gt 0 ]; then
        ST_PRE=$(nmcli -t -f DEVICE,STATE dev 2>/dev/null | awk -F: '$1=="wlan0"{print $2}' || true)
        if [ "$ST_PRE" != "connected" ]; then
            ip addr flush dev wlan0 2>/dev/null || true
            ip link set wlan0 up 2>/dev/null || true
            nmcli dev set wlan0 managed yes 2>/dev/null || true
            sleep 2
            # The loop below owns the retry window. nmcli otherwise waits up to 90s.
            nmcli --wait 0 dev connect wlan0 >/dev/null 2>&1 || true
        fi

        CONNECTED=0
        for _ in $(seq 1 16); do
            ST=$(nmcli -t -f DEVICE,STATE dev 2>/dev/null | awk -F: '$1=="wlan0"{print $2}' || true)
            if [ "$ST" = "connected" ]; then
                CONNECTED=1
                break
            fi
            sleep 1
        done

        if [ "$CONNECTED" = "1" ]; then
            write_dnsmasq 0
            apply_perf_tuning
            STA_IP=$(ip -4 -o addr show wlan0 | awk '{print $4; exit}')
            echo "OK mode=sta_connected wlan0=${STA_IP} usb=${USB_IFACE:-none}(${USB_IP})"
            exit 0
        fi
    fi
    # No saved WiFi or connection failed -> automatic safe AP fallback!
    start_ap
    echo "OK mode=ap_fallback ssid=${AP_SSID} ap=${AP_IP} ch=${AP_CHAN} usb=${USB_IFACE:-none}(${USB_IP})"
    exit 0
else
    # Pure AP / 4G Hotspot mode
    start_ap
    echo "OK mode=ap_4g ssid=${AP_SSID} ap=${AP_IP} ch=${AP_CHAN} usb=${USB_IFACE:-none}(${USB_IP})"
    exit 0
fi
