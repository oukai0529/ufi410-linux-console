#!/bin/bash
# Executed AFTER rmtfs.service boots MPSS and BEFORE ModemManager.service starts!
# Ensures SIM MUX GPIO (512..515 -> gpio514=1) is set, wakes DMS to online, and
# retries UIM slot 1 power-cycle up to 2 times if Slot 1 latches no-atr-received or possibly-removed.
set -u

if [ -f /etc/ufi-manager/sim-radio-off ]; then
    exit 0
fi

/usr/local/sbin/ufi-sim-mux.sh >/dev/null 2>&1 || true

for _ in $(seq 1 48); do
    [ -e /dev/wwan0qmi0 ] && break
    sleep 0.25
done

[ -e /dev/wwan0qmi0 ] || exit 0
command -v qmicli >/dev/null 2>&1 || exit 0

qmicli -d /dev/wwan0qmi0 -p --dms-set-operating-mode=online >/dev/null 2>&1 || true
sleep 2.5

for attempt in 1 2 3 4; do
    CARD=$(qmicli -d /dev/wwan0qmi0 -p --uim-get-card-status 2>/dev/null || true)
    if echo "$CARD" | grep -q "Card state: 'present'" && echo "$CARD" | grep -q "Application state: 'ready'"; then
        if qmicli -d /dev/wwan0qmi0 -p --dms-uim-get-pin-status >/dev/null 2>&1; then
            exit 0
        fi
    fi
    /usr/local/sbin/ufi-sim-mux.sh >/dev/null 2>&1 || true
    qmicli -d /dev/wwan0qmi0 -p --uim-sim-power-off=1 >/dev/null 2>&1 || true
    sleep 1
    qmicli -d /dev/wwan0qmi0 -p --uim-sim-power-on=1 >/dev/null 2>&1 || true
    sleep 3.5
done
exit 0
