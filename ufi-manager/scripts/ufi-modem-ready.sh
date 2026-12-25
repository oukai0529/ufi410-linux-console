#!/bin/bash
# Executed AFTER rmtfs.service boots MPSS and BEFORE ModemManager.service starts!
# 1. If SIM radio is manually disabled (stealth mode), exit cleanly without touching SIM/MPSS.
# 2. Ensure SIM MUX GPIO (512..515 -> gpio514=1) is set and wake DMS to online.
# 3. Passively poll UIM Slot 1 first (avoids unnecessary power-cycling that stresses SIM cards).
# 4. Only if Slot 1 fails to reach present/ready, perform up to 2 clean ISO 7816 power cycles.
set -u

if [ -f /etc/ufi-manager/sim-radio-off ]; then
    exit 0
fi

log_msg() {
    command -v logger >/dev/null 2>&1 && logger -t ufi-modem-ready "$1" || true
}

/usr/local/sbin/ufi-sim-mux.sh >/dev/null 2>&1 || true

for _ in $(seq 1 48); do
    [ -e /dev/wwan0qmi0 ] && break
    sleep 0.25
done

[ -e /dev/wwan0qmi0 ] || exit 0
command -v qmicli >/dev/null 2>&1 || exit 0

sleep 1.5
timeout 6 qmicli -d /dev/wwan0qmi0 -p --dms-set-operating-mode=online >/dev/null 2>&1 || true

is_sim_ready() {
    local card
    card=$(timeout 6 qmicli -d /dev/wwan0qmi0 -p --uim-get-card-status 2>/dev/null || true)
    if echo "$card" | grep -q "Card state: 'present'" && echo "$card" | grep -q "Application state: 'ready'"; then
        return 0
    fi
    return 1
}

# Passive polls first (up to 3 x 2s = 6s) with zero power-cycle stress
for i in 1 2 3; do
    sleep 2
    if is_sim_ready; then
        log_msg "passive poll #${i}: Slot 1 present/ready"
        exit 0
    fi
    log_msg "passive poll #${i}: Slot 1 not ready yet"
done

# Fallback: up to 2 clean ISO 7816 power cycles for slow-ATR or wedged cards
for i in 1 2; do
    /usr/local/sbin/ufi-sim-mux.sh >/dev/null 2>&1 || true
    timeout 6 qmicli -d /dev/wwan0qmi0 -p --uim-sim-power-off=1 >/dev/null 2>&1 || true
    sleep 1.2
    timeout 6 qmicli -d /dev/wwan0qmi0 -p --uim-sim-power-on=1 >/dev/null 2>&1 || true
    sleep 3.5
    if is_sim_ready; then
        log_msg "power-cycle #${i}: Slot 1 present/ready"
        exit 0
    fi
    log_msg "power-cycle #${i}: Slot 1 still not ready"
done
log_msg "finished without Slot 1 ready"
exit 0
