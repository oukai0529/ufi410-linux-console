#!/usr/bin/env python3
"""
Direct USB ADB client for OpenStick Debian 12 using adb-shell over libusb (works even when
Windows binds parent 18d1:d001 directly to WinUSB). Supports `shell` and `push`.
"""
import os
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENV_SCRIPTS = os.path.join(BASE, "build", "tools", "edl_venv", "Scripts")
os.environ["PATH"] = VENV_SCRIPTS + os.pathsep + os.environ.get("PATH", "")

from adb_shell.adb_device import AdbDeviceUsb
from usb1 import USBErrorAccess


def reset_usb():
    import libusb_package
    dev = libusb_package.find(idVendor=0x18D1, idProduct=0xD001)
    if dev:
        try:
            dev.reset()
        except Exception:
            pass
    time.sleep(1.5)


def connect():
    dev = AdbDeviceUsb(serial="0123456789")
    try:
        dev.connect(auth_timeout_s=4.0, transport_timeout_s=4.0)
        return dev
    except Exception:
        try:
            dev.close()
        except Exception:
            pass
        reset_usb()
        dev = AdbDeviceUsb(serial="0123456789")
        dev.connect(auth_timeout_s=6.0, transport_timeout_s=6.0)
        return dev


def main():
    if len(sys.argv) < 2:
        print("Usage: ufi_adb.py shell <cmd> | push <local> <remote> | pull <remote> <local>")
        sys.exit(1)
    op = sys.argv[1]
    try:
        dev = connect()
    except USBErrorAccess:
        sys.exit("USB access is busy or denied. If adb.exe already owns this interface, "
                 "use adb -s 0123456789 shell or SSH over 192.168.69.1.")
    try:
        if op == "shell":
            cmd = " ".join(sys.argv[2:])
            out = dev.shell(cmd, read_timeout_s=120.0)
            sys.stdout.buffer.write(out.encode("utf-8", errors="replace"))
        elif op == "push":
            local_p, remote_p = sys.argv[2], sys.argv[3]
            if os.path.isdir(local_p):
                dev.shell(f"mkdir -p '{remote_p}'")
                count = 0
                for root, _, files in os.walk(local_p):
                    rel = os.path.relpath(root, local_p)
                    rdir = remote_p if rel == "." else remote_p.rstrip("/") + "/" + rel.replace("\\", "/")
                    dev.shell(f"mkdir -p '{rdir}'")
                    for fn in files:
                        lp = os.path.join(root, fn)
                        rp = rdir.rstrip("/") + "/" + fn
                        dev.push(lp, rp)
                        count += 1
                print(f"[OK] Pushed {count} files from {local_p} -> {remote_p}")
            else:
                dev.push(local_p, remote_p)
                print(f"[OK] Pushed {local_p} -> {remote_p}")
        elif op == "pull":
            dev.pull(sys.argv[2], sys.argv[3])
            print(f"[OK] Pulled {sys.argv[2]} -> {sys.argv[3]}")
    finally:
        dev.close()


if __name__ == "__main__":
    main()
