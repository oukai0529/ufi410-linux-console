#!/bin/bash
# Explicit MPSS recovery only. WLAN (a204000) and DNS are independent.
set -eu
exec 9>>/run/ufi-modem-recover.lock
flock -n 9 || { echo "BUSY: modem recovery already in progress"; exit 75; }
if [ -f /etc/ufi-manager/sim-radio-off ]; then
    echo "SKIPPED: SIM radio manually disabled"
    exit 3
fi

fail() { echo "ERR: $1" >&2; exit 1; }
# Restore the modem services even on a failed intermediate step.
restore() {
    [ ! -f /etc/ufi-manager/sim-radio-off ] || return 0
    systemctl start --no-block rmtfs ModemManager >/dev/null 2>&1 || true
}
trap restore EXIT
systemctl stop ModemManager || fail "ModemManager stop"
systemctl stop rmtfs || fail "rmtfs stop"
pkill -x qmi-proxy 2>/dev/null || true
sleep 0.5

# Do not match generic remoteproc names. Only the exact modem is eligible.
for d in /sys/class/remoteproc/remoteproc*; do
    [ "$(cat "$d/name" 2>/dev/null || true)" = 4080000.remoteproc ] || continue
    if [ "$(cat "$d/state")" = running ]; then
        echo stop > "$d/state" || fail "MPSS stop"
        sleep 1.5
    fi
    break
done
/usr/local/sbin/ufi-sim-mux.sh || fail "external SIM mux"
sleep 0.5
# rmtfs -P owns the remoteproc on this image. Do not start it twice.
systemctl start rmtfs || fail "rmtfs start"
slot_rc=0
/usr/local/sbin/ufi-modem-ready.sh || slot_rc=$?
systemctl reset-failed ModemManager >/dev/null 2>&1 || true
systemctl start ModemManager || fail "ModemManager start"
trap - EXIT
[ -e /dev/wwan0qmi0 ] || fail "QMI port unavailable"
if [ "$slot_rc" -ne 0 ]; then
    echo "WARN: Slot 1 not ready (status $slot_rc)"
    exit "$slot_rc"
fi
deadline=$((SECONDS + 18))
while (( SECONDS < deadline )); do
    mid=$(timeout 3 mmcli -L 2>/dev/null | sed -n 's|.*/Modem/\([0-9][0-9]*\).*|\1|p' | head -1)
    if [ -n "$mid" ] && timeout 3 mmcli -m "$mid" -K 2>/dev/null | grep -Eq '^modem\.generic\.sim[[:space:]]*:[[:space:]]*/.*/SIM/[0-9]+'; then
        echo "OK: MPSS, QMI and SIM detected"
        exit 0
    fi
    sleep 0.5
done
echo "WARN: Slot 1 ready, ModemManager has no SIM object yet"
exit 2
