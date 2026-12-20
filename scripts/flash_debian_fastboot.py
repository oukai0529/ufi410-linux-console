#!/usr/bin/env python3
"""
Safe, staged Fastboot flasher for UFI103S_V02 -> OpenStick Debian 12 + original 123.bin EFS.
Stages:
  ab : Install lk2nd into boot, backup current 02root EFS, return to stock bootloader fastboot
  c  : Flash OpenStick 14-part GPT, sbl1/rpm/tz/hyp/cdt, genuine 123.bin EFS, Debian lk2nd aboot
  d  : Flash Debian 12 boot_debian.img and lossless sparse rootfs_debian.simg, then reboot
"""
import argparse
import os
import subprocess
import sys
import time

BASE = r"D:\antigravity-workspace\410"
FB = os.path.join(
    BASE,
    r"UFI103S刷机包+教程\OP和Debian重新刷机（fastboot模式）\工具和包\103S一键替换基带文件\fastboot.exe",
)
STAGING = os.path.join(BASE, "build", "flash_debian")


def run_fb(args, check=True, timeout=600):
    cmd = [FB] + args
    print(f"\n>>> fastboot {' '.join(args)}", flush=True)
    proc = subprocess.run(cmd, timeout=timeout)
    if check and proc.returncode != 0:
        raise RuntimeError(f"fastboot {' '.join(args)} failed (rc={proc.returncode})")
    return proc


def wait_fastboot(timeout=45):
    print(f"[...] Waiting for Fastboot device (up to {timeout}s)...", flush=True)
    t0 = time.time()
    while time.time() - t0 < timeout:
        proc = subprocess.run([FB, "devices"], capture_output=True, text=True)
        lines = [l.strip() for l in proc.stdout.splitlines() if l.strip()]
        if lines:
            print(f"[OK] Fastboot detected: {lines}", flush=True)
            return lines[0].split()[0]
        time.sleep(1.5)
    raise TimeoutError("Timed out waiting for Fastboot device!")


def stage_ab():
    wait_fastboot()
    run_fb(["erase", "boot"])
    run_fb(["flash", "boot", os.path.join(STAGING, "lk2nd.img")])
    run_fb(["reboot"])
    time.sleep(3)
    wait_fastboot()

    efs02 = os.path.join(STAGING, "efs_02root")
    os.makedirs(efs02, exist_ok=True)
    for part in ["fsc", "fsg", "modemst1", "modemst2"]:
        run_fb(["oem", "dump", part])
        run_fb(["get_staged", os.path.join(efs02, f"{part}.bin")])

    run_fb(["erase", "lk2nd"], check=False)
    run_fb(["erase", "boot"])
    run_fb(["reboot", "bootloader"])
    time.sleep(3)
    wait_fastboot()
    print("\n[STAGE AB COMPLETE] Ready for GPT repartition + bootloader + EFS + aboot (Stage C).")


def stage_c():
    wait_fastboot()
    efs123 = os.path.join(STAGING, "efs_123")
    steps = [
        ["flash", "partition", os.path.join(STAGING, "gpt_both0.bin")],
        ["flash", "hyp", os.path.join(STAGING, "hyp.mbn")],
        ["flash", "rpm", os.path.join(STAGING, "rpm.mbn")],
        ["flash", "sbl1", os.path.join(STAGING, "sbl1.mbn")],
        ["flash", "tz", os.path.join(STAGING, "tz.mbn")],
        ["flash", "sec", os.path.join(efs123, "sec.bin")],
        ["flash", "fsc", os.path.join(efs123, "fsc.bin")],
        ["flash", "fsg", os.path.join(efs123, "fsg.bin")],
        ["flash", "modemst1", os.path.join(efs123, "modemst1.bin")],
        ["flash", "modemst2", os.path.join(efs123, "modemst2.bin")],
        ["flash", "aboot", os.path.join(STAGING, "aboot_debian.bin")],
        ["flash", "cdt", os.path.join(STAGING, "sbc_1.0_8016.bin")],
        ["erase", "boot"],
        ["erase", "rootfs"],
        ["reboot"],
    ]
    for s in steps:
        run_fb(s)
    time.sleep(4)
    wait_fastboot()
    print("\n[STAGE C COMPLETE] Device is now in Debian lk2nd Fastboot! Ready for Stage D.")


def stage_d():
    wait_fastboot()
    run_fb(["flash", "boot", os.path.join(STAGING, "boot_debian.img")], timeout=120)
    run_fb(["erase", "rootfs"], timeout=60)
    run_fb(
        ["-S", "100M", "flash", "rootfs", os.path.join(STAGING, "rootfs_debian_fast.simg")],
        timeout=600,
    )
    run_fb(["reboot"])
    print("\n[STAGE D COMPLETE] Debian 12 flashed and rebooting!")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--stage", choices=["ab", "c", "d"], required=True)
    args = p.parse_args()
    if args.stage == "ab":
        stage_ab()
    elif args.stage == "c":
        stage_c()
    elif args.stage == "d":
        stage_d()
