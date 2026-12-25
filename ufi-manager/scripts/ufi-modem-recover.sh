#!/bin/bash
# Non-reboot MPSS Baseband Remoteproc Recovery for UFI103S_V02 (MSM8916 Linux 6.4)
# Heals Linux 6.4 rpmsg WWAN bug where carrier emm-detached / ModemManager restart causes:
#   "wwan wwan0: port wwan0qmi0 disconnected" -> "No modems were found"
# Sequence verified on real hardware:
#   stop ModemManager & rmtfs -> stop 4080000.remoteproc -> re-apply SIM MUX GPIO ->
#   start 4080000.remoteproc -> start rmtfs -> wait /dev/wwan0qmi0 -> ufi-modem-ready.sh -> start ModemManager.
set -u

LOCKFILE="/run/ufi-modem-recover.lock"
exec 9>"$LOCKFILE"
if ! flock -n 9; then
    echo "BUSY: modem recovery already in progress"
    exit 0
fi

if [ -f /etc/ufi-manager/sim-radio-off ]; then
    echo "SKIPPED: SIM radio manually disabled"
    exit 0
fi

echo "[1/5] Stopping ModemManager & rmtfs..."
systemctl stop ModemManager 2>/dev/null || true
systemctl stop rmtfs 2>/dev/null || true
pkill -x qmi-proxy 2>/dev/null || true
sleep 0.5

# Locate 4080000.remoteproc (q6v5-mss) state node
RPROC_STATE=""
for d in /sys/devices/platform/soc@0/4080000.remoteproc/remoteproc/remoteproc*/state /sys/class/remoteproc/remoteproc*/state; do
    [ -f "$d" ] || continue
    rdir="$(dirname "$d")"
    rname="$(cat "$rdir/name" 2>/dev/null || true)"
    if echo "$d $rname" | grep -qiE "4080000|mss|modem"; then
        RPROC_STATE="$d"
        break
    fi
done

if [ -n "$RPROC_STATE" ]; then
    echo "[2/5] Bouncing MPSS remoteproc ($RPROC_STATE)..."
    CUR_ST="$(cat "$RPROC_STATE" 2>/dev/null || true)"
    if [ "$CUR_ST" = "running" ]; then
        echo stop > "$RPROC_STATE" 2>/dev/null || true
        sleep 1.5
    fi
    /usr/local/sbin/ufi-sim-mux.sh 2>/dev/null || true
    echo start > "$RPROC_STATE" 2>/dev/null || true
else
    echo "[2/5] WARN: MPSS remoteproc sysfs not found, re-applying SIM MUX..."
    /usr/local/sbin/ufi-sim-mux.sh 2>/dev/null || true
fi

echo "[3/5] Starting rmtfs & waiting for /dev/wwan0qmi0..."
systemctl start rmtfs 2>/dev/null || true
for _ in $(seq 1 48); do
    [ -e /dev/wwan0qmi0 ] && break
    sleep 0.25
done

if [ ! -e /dev/wwan0qmi0 ]; then
    echo "ERR: /dev/wwan0qmi0 failed to re-enumerate"
    systemctl start ModemManager 2>/dev/null || true
    exit 1
fi

echo "[4/5] Initializing DMS online & UIM slot 1..."
/usr/local/sbin/ufi-modem-ready.sh 2>/dev/null || true

echo "[5/5] Starting ModemManager & waiting for modem probe..."
systemctl reset-failed ModemManager 2>/dev/null || true
systemctl start ModemManager 2>/dev/null || true
for _ in $(seq 1 24); do
    if mmcli -L 2>/dev/null | grep -q "/Modem/"; then
        echo "OK: MPSS & /dev/wwan0qmi0 recovered and modem detected"
        exit 0
    fi
    sleep 0.5
done

echo "WARN: /dev/wwan0qmi0 present, ModemManager still probing"
exit 0
