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
    local g="$1"
    local v="$2"
    if [ -d "/sys/class/gpio/gpio${g}" ]; then
        echo out > "/sys/class/gpio/gpio${g}/direction" 2>/dev/null || true
        echo "$v" > "/sys/class/gpio/gpio${g}/value" 2>/dev/null || true
    fi
}

set_gpio 512 0
set_gpio 513 0
set_gpio 514 1
set_gpio 515 0

# Load MPSS remoteproc driver now that the physical SIM slot is electrically connected
modprobe qcom-q6v5-mss 2>/dev/null || true
for _ in $(seq 1 20); do
    if ls /sys/devices/platform/soc@0/4080000.remoteproc/remoteproc/remoteproc* >/dev/null 2>&1; then
        break
    fi
    sleep 0.25
done
exit 0
