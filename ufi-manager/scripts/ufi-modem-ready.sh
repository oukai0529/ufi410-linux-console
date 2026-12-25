#!/bin/bash
# Never let a second caller touch UIM during another recovery. If recover.sh
# passed its open descriptor, flock on that same description is idempotent.
set -eu
[ ! -f /etc/ufi-manager/sim-radio-off ] || exit 0
lock=/run/ufi-modem-recover.lock
if [[ ! /proc/$$/fd/9 -ef "$lock" ]]; then
    exec 9>>"$lock"
fi
flock -n 9 || { echo "BUSY: modem initialization in progress"; exit 75; }
[ ! -f /etc/ufi-manager/sim-radio-off ] || exit 0
exec /usr/bin/python3 -B /opt/ufi-manager/sim_slot.py
