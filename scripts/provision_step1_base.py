#!/usr/bin/env python3
"""
M5 Step 1 Provisioning over WinUSB ADB (18d1:d001):
  1. Push all 58 verified 3-carrier+giffgaff modem firmware files to /lib/firmware
  2. Restore aboot.bin (from 123.bin) + /lk2nd_rproc_mode='all' to enable 4G MPSS modem!
  3. Fix /usr/sbin/linux-usb-gadget to 1d6b:0104 (IAD Composite + MS OS RNDIS + ADB)
     so Windows 11 natively loads BOTH USB RNDIS (192.168.69.1) and adb.exe plug-and-play!
  4. Configure static usb0 (192.168.69.1/24) + dnsmasq DHCP (no default gateway hijack!)
  5. Remove vendor auto-dial modem.nmconnection (roaming protection!), enable SSH + key
  6. Expand ext4 rootfs, set hostname & timezone, sync & reboot!
"""
import hashlib
import os
import subprocess
import sys
import time

BASE = r"D:\antigravity-workspace\410"
VENV_SCRIPTS = os.path.join(BASE, "build", "tools", "edl_venv", "Scripts")
os.environ["PATH"] = VENV_SCRIPTS + os.pathsep + os.environ.get("PATH", "")

MODEM_DIR = os.path.join(
    BASE,
    r"UFI103S刷机包+教程\OP和Debian重新刷机（fastboot模式）\工具和包\103S一键替换基带文件\modem",
)
ABOOT_123 = os.path.join(BASE, "build", "flash_debian", "aboot.bin")
KEY_DIR = os.path.join(BASE, "build", "keys")
KEY_PRIV = os.path.join(KEY_DIR, "ufi_ed25519")
KEY_PUB = KEY_PRIV + ".pub"

USB_GADGET_SCRIPT = r"""#!/bin/sh
CONFIGFS=/sys/kernel/config/usb_gadget/g1

setup() {
    [ -d "$CONFIGFS" ] && gc -c 2>/dev/null || true

    gc -a rndis
    sleep 1
    gc -a ffs
    mkdir -p /dev/usb-ffs/adb
    mountpoint -q /dev/usb-ffs/adb || mount -t functionfs adb /dev/usb-ffs/adb

    # Use Linux Multifunction Composite VID:PID (1d6b:0104) with IAD + MS OS RNDIS descriptors
    # Avoids Windows Android SingleAdbInterface collision on 18d1:d001
    echo 0x1d6b > "$CONFIGFS/idVendor"
    echo 0x0104 > "$CONFIGFS/idProduct"
    echo 0xEF > "$CONFIGFS/bDeviceClass"
    echo 0x02 > "$CONFIGFS/bDeviceSubClass"
    echo 0x01 > "$CONFIGFS/bDeviceProtocol"

    mkdir -p "$CONFIGFS/strings/0x409"
    echo "UFI103S-410" > "$CONFIGFS/strings/0x409/manufacturer"
    echo "UFI-410 Linux Modem" > "$CONFIGFS/strings/0x409/product"
    echo "0123456789" > "$CONFIGFS/strings/0x409/serialnumber"

    echo 1 > "$CONFIGFS/os_desc/use"
    echo 0xcd > "$CONFIGFS/os_desc/b_vendor_code"
    echo "MSFT100" > "$CONFIGFS/os_desc/qw_sign"
    for rdir in "$CONFIGFS"/functions/rndis.*; do
        echo "02:00:c2:a7:5c:18" > "$rdir/host_addr" 2>/dev/null || true
        echo "02:00:c2:a7:5c:19" > "$rdir/dev_addr" 2>/dev/null || true
        if [ -d "$rdir/os_desc/interface.rndis" ]; then
            echo "RNDIS" > "$rdir/os_desc/interface.rndis/compatible_id"
            echo "5162001" > "$rdir/os_desc/interface.rndis/sub_compatible_id"
        fi
    done

    pgrep -x adbd >/dev/null || adbd -D &
    sleep 1

    gc -e

    # Bring up fixed USB management IP 192.168.69.1/24
    sleep 1
    if ip link show usb0 >/dev/null 2>&1; then
        nmcli dev set usb0 managed no 2>/dev/null || true
        ip link set usb0 up
        ip addr flush dev usb0 2>/dev/null || true
        ip addr add 192.168.69.1/24 dev usb0 2>/dev/null || true
    fi
}

reset() {
    if [ -d "$CONFIGFS" ]; then
        gc -c 2>/dev/null || true
    fi
}

case "$1" in
    reset) reset ;;
    setup) setup ;;
    *) ;;
esac
"""

DNSMASQ_USB_CONF = """bind-dynamic
dhcp-authoritative
dhcp-leasefile=/tmp/dnsmasq.leases
dhcp-lease-max=250
interface=usb0
dhcp-range=interface:usb0,192.168.69.10,192.168.69.240,255.255.255.0,2h
dhcp-host=02:00:c2:a7:5c:18,192.168.69.10,2h
# Empty gateway (option 3) and DNS (option 6) so USB RNDIS never hijacks PC internet
dhcp-option=interface:usb0,3
dhcp-option=interface:usb0,6
address=/ufi.local/192.168.69.1
"""

NM_UNMANAGED_CONF = """[keyfile]
unmanaged-devices=interface-name:usb0;interface-name:uap0
"""


def ensure_ssh_key():
    os.makedirs(KEY_DIR, exist_ok=True)
    if not os.path.exists(KEY_PRIV):
        subprocess.run(
            ["ssh-keygen", "-t", "ed25519", "-N", "", "-f", KEY_PRIV, "-C", "ufi410-admin"],
            check=True,
        )
    return open(KEY_PUB, "r", encoding="utf-8").read().strip()


def connect_adb():
    import libusb_package
    from adb_shell.adb_device import AdbDeviceUsb

    dev = libusb_package.find(idVendor=0x18D1, idProduct=0xD001)
    if dev:
        try:
            dev.reset()
        except Exception:
            pass
        time.sleep(1.5)
    d = AdbDeviceUsb(serial="0123456789")
    d.connect(auth_timeout_s=6.0, transport_timeout_s=6.0)
    return d


def push_bytes(d, data: bytes, remote_path: str):
    tmp = os.path.join(BASE, "build", "_tmp_push")
    with open(tmp, "wb") as f:
        f.write(data)
    d.push(tmp, remote_path, read_timeout_s=60.0)
    os.remove(tmp)


def main():
    pubkey = ensure_ssh_key()
    print(f"[1/5] SSH key ready: {KEY_PRIV}", flush=True)

    d = connect_adb()
    try:
        # Push all 58 modem firmware files
        files = sorted(os.listdir(MODEM_DIR))
        print(f"[2/5] Pushing {len(files)} modem firmware files to /lib/firmware...", flush=True)
        for i, fn in enumerate(files, 1):
            lp = os.path.join(MODEM_DIR, fn)
            if os.path.isfile(lp):
                d.push(lp, f"/lib/firmware/{fn}", read_timeout_s=60.0)
            if i % 15 == 0 or i == len(files):
                print(f"  pushed {i}/{len(files)} firmware files", flush=True)

        # Push aboot.bin (123.bin lk2nd with MPSS enabled!)
        print("[3/5] Pushing original 123.bin aboot.bin (MPSS-enabled lk2nd)...", flush=True)
        d.push(ABOOT_123, "/tmp/aboot_123.bin", read_timeout_s=30.0)

        # Push updated USB gadget script, dnsmasq USB config, NM unmanaged config
        print("[4/5] Pushing USB RNDIS+ADB composite gadget & SSH/dnsmasq configs...", flush=True)
        push_bytes(d, USB_GADGET_SCRIPT.replace("\r\n", "\n").encode("utf-8"), "/usr/sbin/linux-usb-gadget")
        push_bytes(d, DNSMASQ_USB_CONF.replace("\r\n", "\n").encode("utf-8"), "/etc/dnsmasq.d/ufi-usb.conf")
        push_bytes(d, NM_UNMANAGED_CONF.replace("\r\n", "\n").encode("utf-8"), "/etc/NetworkManager/conf.d/90-ufi-unmanaged.conf")
        push_bytes(d, (pubkey + "\n").encode("utf-8"), "/tmp/ufi_pubkey")

        # Execute base configuration atomically
        print("[5/5] Applying aboot, rproc mode, SSH, permissions, rootfs resize & rebooting...", flush=True)
        setup_cmd = (
            "set -e; "
            "chmod 755 /usr/sbin/linux-usb-gadget; "
            "chmod 644 /lib/firmware/* 2>/dev/null || true; "
            "rm -f /etc/NetworkManager/system-connections/modem.nmconnection "
            "/etc/NetworkManager/system-connections/Xiaomi_B2F9.nmconnection "
            "/etc/NetworkManager/system-connections/usb.nmconnection; "
            "dd if=/tmp/aboot_123.bin of=/dev/disk/by-partlabel/aboot bs=4096 conv=fsync; "
            "rm -f /tmp/aboot_123.bin; "
            "printf 'all' > /lk2nd_rproc_mode; "
            "echo 'root:ufi410root' | chpasswd; "
            "mkdir -p /root/.ssh && chmod 700 /root/.ssh; "
            "cat /tmp/ufi_pubkey >> /root/.ssh/authorized_keys && sort -u -o /root/.ssh/authorized_keys /root/.ssh/authorized_keys; "
            "chmod 600 /root/.ssh/authorized_keys && rm -f /tmp/ufi_pubkey; "
            "sed -i 's/^#*PermitRootLogin.*/PermitRootLogin yes/' /etc/ssh/sshd_config; "
            "sed -i 's/^#*PasswordAuthentication.*/PasswordAuthentication yes/' /etc/ssh/sshd_config; "
            "systemctl enable ssh dnsmasq rmtfs ModemManager NetworkManager; "
            "echo 'ufi-410' > /etc/hostname; "
            "ln -sf /usr/share/zoneinfo/Asia/Shanghai /etc/localtime; "
            "resize2fs /dev/mmcblk0p14 || true; "
            "sync; "
            "echo BASE_PROVISION_OK"
        )
        out = d.shell(setup_cmd, read_timeout_s=45.0, transport_timeout_s=10.0)
        print(out, flush=True)
        assert "BASE_PROVISION_OK" in out, "Provisioning did not print BASE_PROVISION_OK!"
        print("[OK] Rebooting Debian 12 to activate 4G MPSS modem + USB RNDIS (192.168.69.1) + SSH...", flush=True)
        try:
            d.shell("nohup sh -c 'sleep 1; reboot' >/dev/null 2>&1 &", read_timeout_s=5.0, transport_timeout_s=5.0)
        except Exception:
            pass
    finally:
        try:
            d.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
