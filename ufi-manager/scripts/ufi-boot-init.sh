#!/bin/bash
# Executed before ufi-manager starts on boot:
# 1. Enforce eMMC flash-wear longevity protection (noatime, commit=60, RAM journald, tmpfs /tmp)
# 2. Ensure /opt/ufi-automations scaffolding exists
# 3. Configure 256MB LZ4 ZRAM swap for 512MB RAM headroom
# 4. Enforce roam-guard safe state & apply saved WiFi AP+STA / 4G hotspot / USB RNDIS topology
set -u

# A rapid power cycle can leave a stale mDNS record and make Avahi select
# ufi-2.local. Try once after the usual 120s address TTL, outside boot ordering.
if [ "${1:-}" = --retry-mdns-name ]; then
    grep -Eq '^host-name=ufi[[:space:]]*$' /etc/avahi/avahi-daemon.conf || exit 0
    avahi=(org.freedesktop.Avahi / org.freedesktop.Avahi.Server)
    name=$(busctl --timeout=3s call "${avahi[@]}" GetHostName) || exit 0
    [[ $name =~ ^s\ \"ufi-[0-9]+\"$ ]] || exit 0
    # Respect another live owner. Avahi also probes for conflicts on SetHostName.
    if busctl --timeout=8s call -- "${avahi[@]}" ResolveHostName iisiu -1 -1 ufi.local -1 0 >/dev/null 2>&1; then
        exit 0
    fi
    busctl --timeout=5s call "${avahi[@]}" SetHostName s ufi
    exit $?
fi

# 0. eMMC Flash Longevity & RAM Log Protection (critical for 24/7 wall-plug operation on 4GB eMMC!)
mount -o remount,noatime,commit=60 / 2>/dev/null || true
if ! findmnt -n -o FSTYPE /tmp 2>/dev/null | grep -q tmpfs; then
    mount -t tmpfs -o size=64M,nosuid,nodev,mode=1777 tmpfs /tmp 2>/dev/null || true
fi
mkdir -p /etc/systemd/journald.conf.d
if [ ! -f /etc/systemd/journald.conf.d/99-ufi-ramlog.conf ]; then
    cat >/etc/systemd/journald.conf.d/99-ufi-ramlog.conf <<'EOF'
[Journal]
Storage=volatile
RuntimeMaxUse=12M
RuntimeKeepFree=24M
ForwardToSyslog=no
EOF
    systemctl restart systemd-journald 2>/dev/null || true
    rm -rf /var/log/journal/* 2>/dev/null || true
fi

# Ensure Agent Automation Server directories exist
mkdir -p /opt/ufi-automations/hooks/on_event.d /opt/ufi-automations/jobs /opt/ufi-automations/services /opt/ufi-automations/logs

# SIM selection belongs to ufi-sim-mux.service. Networking can start while
# the modem is probing and must never reconfigure a live slot.

# 2. Ensure ZRAM swap (256MB LZ4) for 512MB RAM headroom
if ! swapon --show 2>/dev/null | grep -q zram; then
    modprobe zram 2>/dev/null || true
    if [ -e /sys/block/zram0/disksize ]; then
        echo lz4 >/sys/block/zram0/comp_algorithm 2>/dev/null || true
        echo 268435456 >/sys/block/zram0/disksize 2>/dev/null || true
        mkswap /dev/zram0 >/dev/null 2>&1 && swapon -p 100 /dev/zram0 2>/dev/null || true
    fi
fi

# 3. Read saved network settings from SQLite (or fall back to safe defaults)
eval "$(python3 - <<'PY'
import json, os, sqlite3, shlex
cfg = {
    "network_mode": "ap_sta",
    "ap_ssid": "UFI-410-Manager",
    "ap_password": "ufi12345678",
    "ap_channel": 11,
    "ap_hidden": False,
    "ap_ip": "192.168.68.1",
    "usb_ip": "192.168.69.1",
    "roam_guard_enabled": True,
    "mobile_data_enabled": False,
}
db = "/var/lib/ufi-manager/ufi.db"
if os.path.exists(db):
    try:
        c = sqlite3.connect(db)
        for k in list(cfg.keys()):
            r = c.execute("SELECT value FROM settings WHERE key=?", (k,)).fetchone()
            if r:
                cfg[k] = json.loads(r[0])
        c.close()
    except Exception:
        pass
print(f"MODE={shlex.quote(str(cfg['network_mode']))}")
print(f"SSID={shlex.quote(str(cfg['ap_ssid']))}")
print(f"PASS={shlex.quote(str(cfg['ap_password']))}")
print(f"CHAN={shlex.quote(str(cfg['ap_channel']))}")
print(f"HID={'1' if cfg['ap_hidden'] else '0'}")
print(f"AP_IP={shlex.quote(str(cfg['ap_ip']))}")
print(f"USB_IP={shlex.quote(str(cfg['usb_ip']))}")
print(f"ROAM_GUARD={'1' if cfg['roam_guard_enabled'] else '0'}")
print(f"MOBILE_DATA={'1' if cfg['mobile_data_enabled'] else '0'}")
PY
)"

# If mobile data is disabled, make sure ufi-cellular is down on boot
if [ "${MOBILE_DATA:-0}" = "0" ]; then
    nmcli connection modify ufi-cellular connection.autoconnect no 2>/dev/null || true
    nmcli connection down ufi-cellular 2>/dev/null || true
fi
if [ "${ROAM_GUARD:-1}" = "1" ]; then
    nmcli connection modify ufi-cellular gsm.home-only yes 2>/dev/null || true
fi

# Report failure to systemd. The console uses Wants= so it can still start on USB.
/usr/local/sbin/ufi-net-apply.sh "$MODE" "$SSID" "$PASS" "$CHAN" "$HID" "$AP_IP" "$USB_IP"
net_status=$?
if command -v busctl >/dev/null && grep -qs '^host-name=ufi$' /etc/avahi/avahi-daemon.conf; then
    systemd-run --quiet --collect --unit=ufi-mdns-retry --on-active=125s --timer-property=AccuracySec=5s \
        /usr/local/sbin/ufi-boot-init.sh --retry-mdns-name || echo "WARN: mDNS retry not scheduled" >&2
fi
exit "$net_status"
