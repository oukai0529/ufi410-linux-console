#!/bin/bash
# 1. Select external physical SIM slot on UFI103S_V02 (ufi-001c PCB analog SIM MUX).
#    Verified from original 123.bin DTB (thwc,ufi001c):
#      gpio0 (512) = sim:sel2 -> 0
#      gpio1 (513) = sim:en   -> 0 (active low enable)
#      gpio2 (514) = sim:sel  -> 1 (select external physical SIM slot!)
#      gpio3 (515) = sim:en2  -> 0
# 2. Load qcom-q6v5-mss AFTER SIM MUX is set, and wait for 4080000.remoteproc
#    so rmtfs & ModemManager start cleanly on try #1 with zero race conditions!
set -u

GPIO_BASE=512
for offset in 0 1 2 3; do
    g=$((GPIO_BASE + offset))
    if [ ! -d "/sys/class/gpio/gpio${g}" ]; then
        echo "$g" > /sys/class/gpio/export 2>/dev/null || true
    fi
done

set_gpio() {
    local pin="/sys/class/gpio/gpio$1" value="$2" level=low
    [ -d "$pin" ] || return 1
    # Writing "out" drives the line low, even on an already selected SIM.
    # Select the initial level atomically and leave an active mux undisturbed.
    if [ "$(cat "$pin/direction")" = out ]; then
        if [ "$(cat "$pin/value")" != "$value" ]; then
            echo "$value" > "$pin/value"
        fi
    else
        if [ "$value" = 1 ]; then level=high; fi
        echo "$level" > "$pin/direction"
    fi
}

if [ -f /etc/ufi-manager/sim-radio-off ]; then
    set_gpio 513 1 || true
    set_gpio 514 0 || true
    for d in /sys/devices/platform/soc@0/4080000.remoteproc/remoteproc/remoteproc*/state /sys/class/remoteproc/remoteproc*/state; do
        [ -f "$d" ] || continue
        rname="$(cat "$(dirname "$d")/name" 2>/dev/null || true)"
        if echo "$d $rname" | grep -qiE "4080000|mss|modem"; then
            if [ "$(cat "$d" 2>/dev/null || true)" = "running" ]; then
                echo stop > "$d" 2>/dev/null || true
            fi
            break
        fi
    done
    exit 0
fi

set_gpio 512 0 && set_gpio 514 1 && set_gpio 513 0 && set_gpio 515 0 || {
    echo "Failed to select the external SIM slot" >&2
    exit 1
}

# Load MPSS remoteproc driver now that the physical SIM slot is electrically connected
modprobe qcom-q6v5-mss 2>/dev/null || true
for _ in $(seq 1 20); do
    if ls /sys/devices/platform/soc@0/4080000.remoteproc/remoteproc/remoteproc* >/dev/null 2>&1; then
        break
    fi
    sleep 0.25
done
exit 0
