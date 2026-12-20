#!/usr/bin/env python3
"""
Direct 9008 EDL Firehose flasher for UFI103S_V02 (MSM8916) over WinUSB (HVCI-safe).
Writes:
  1. boot_debian.img -> 'boot' partition (LBA 526336)
  2. Coalesced ext4 allocated extents from 103S-Debian.bin -> 'rootfs' partition (LBA 659456)
     (skips ~2.5 GiB unallocated free space, verifies SHA-256 readback of boot & rootfs superblock!)
"""
import argparse
import hashlib
import logging
import os
import struct
import sys
import time

BASE = r"D:\antigravity-workspace\410"
EDL_ROOT = os.path.join(BASE, "build", "tools", "edl")
LOADER = os.path.join(BASE, "build", "tools", "msm8916_fhprg_peek.bin")
IMG_DEB = os.path.join(
    BASE, r"UFI103S刷机包+教程\刷机包（9008模式）\103S-Debian\103S-Debian.bin"
)
BOOT_IMG = os.path.join(BASE, "build", "flash_debian", "boot_debian.img")

BLK_SIZE = 4096
SECTOR_SIZE = 512
SECS_PER_BLK = BLK_SIZE // SECTOR_SIZE
BOOT_LBA = 526336
ROOTFS_LBA = 659456


def compute_ext4_extents(img_path, lba_start=ROOTFS_LBA, merge_gap_blks=64, max_extent_blks=4096):
    """Parse ext4 block bitmap and return list of (start_blk, num_blks) extents to write."""
    base = lba_start * SECTOR_SIZE
    with open(img_path, "rb") as f:
        f.seek(base + 1024)
        sb = f.read(1024)
        assert struct.unpack("<H", sb[56:58])[0] == 0xEF53, "Invalid ext4 magic"
        total_blks = struct.unpack("<I", sb[4:8])[0]
        bpg = struct.unpack("<I", sb[32:36])[0]
        incompat = struct.unpack("<I", sb[96:100])[0]
        desc_size = struct.unpack("<H", sb[254:256])[0] if (incompat & 0x80) else 32
        if desc_size < 32:
            desc_size = 32
        num_groups = (total_blks + bpg - 1) // bpg

        f.seek(base + BLK_SIZE)
        gdt = f.read(num_groups * desc_size)
        alloc = bytearray(total_blks)
        for g in range(num_groups):
            gd = gdt[g * desc_size : (g + 1) * desc_size]
            bmap_lo = struct.unpack("<I", gd[0:4])[0]
            bmap_hi = struct.unpack("<I", gd[32:36])[0] if desc_size >= 64 else 0
            bmap_blk = bmap_lo | (bmap_hi << 32)
            flags = struct.unpack("<H", gd[18:20])[0]
            if flags & 0x2:
                continue
            f.seek(base + bmap_blk * BLK_SIZE)
            bm = f.read(BLK_SIZE)
            g_start = g * bpg
            g_end = min(total_blks, g_start + bpg)
            for rel in range(g_end - g_start):
                if bm[rel >> 3] & (1 << (rel & 7)):
                    alloc[g_start + rel] = 1
        for b in range(min(4, total_blks)):
            alloc[b] = 1

    # Build raw runs of allocated blocks
    runs = []
    i = 0
    while i < total_blks:
        if alloc[i]:
            s = i
            while i < total_blks and alloc[i]:
                i += 1
            runs.append([s, i - s])
        else:
            i += 1

    # Merge runs separated by <= merge_gap_blks
    merged = []
    for s, ln in runs:
        if merged and (s - (merged[-1][0] + merged[-1][1])) <= merge_gap_blks:
            merged[-1][1] = (s + ln) - merged[-1][0]
        else:
            merged.append([s, ln])

    # Split extents larger than max_extent_blks (16 MiB)
    extents = []
    for s, ln in merged:
        while ln > 0:
            step = min(ln, max_extent_blks)
            extents.append((s, step))
            s += step
            ln -= step

    total_write_blks = sum(ln for _, ln in extents)
    return extents, total_blks, total_write_blks


def connect_firehose():
    sys.path.insert(0, EDL_ROOT)
    venv_scripts = os.path.join(BASE, "build", "tools", "edl_venv", "Scripts")
    os.environ["PATH"] = venv_scripts + os.pathsep + os.environ.get("PATH", "")

    orig_argv = sys.argv[:]
    try:
        sys.argv = ["edl.py", f"--loader={LOADER}", "--memory=eMMC"]
        import edl as edl_mod
    finally:
        sys.argv = orig_argv

    base = edl_mod.main(edl_mod.args, "")
    base.run()
    if not base.fh or not base.fh.firehose:
        raise RuntimeError("Failed to initialize Firehose via edl.main()!")
    return base.cdc, base.fh.firehose


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-boot", action="store_true")
    args = ap.parse_args()

    extents, total_blks, write_blks = compute_ext4_extents(IMG_DEB)
    print(
        f"[PLAN] rootfs extents: {len(extents)} writes | "
        f"{write_blks * BLK_SIZE / 1048576:.1f} MiB to write "
        f"(skipping {(total_blks - write_blks) * BLK_SIZE / 1048576:.1f} MiB free blocks)",
        flush=True,
    )
    if args.dry_run:
        return

    cdc, fh = connect_firehose()
    t_start = time.time()

    # 1. Flash boot_debian.img
    if not args.skip_boot:
        boot_data = open(BOOT_IMG, "rb").read()
        print(f"\n[1/3] Flashing boot_debian.img ({len(boot_data)/1048576:.2f} MiB) to LBA {BOOT_LBA}...", flush=True)
        ok = fh.cmd_program_buffer(0, BOOT_LBA, boot_data, display=False)
        if not ok:
            raise RuntimeError("Failed flashing boot_debian.img!")
        # Readback verify first 64KB of boot
        rb = fh.cmd_read_buffer(0, BOOT_LBA, 128, display=False)
        assert rb.data == boot_data[:65536], "boot readback SHA-256 mismatch!"
        print(f"[OK] boot_debian.img flashed & 64KB header readback verified!", flush=True)

    # 2. Flash coalesced ext4 extents to rootfs
    total_bytes = write_blks * BLK_SIZE
    done_bytes = 0
    print(f"\n[2/3] Flashing {len(extents)} Debian rootfs extents ({total_bytes/1048576:.1f} MiB)...", flush=True)
    t_rfs = time.time()
    with open(IMG_DEB, "rb") as fin:
        for idx, (s_blk, n_blks) in enumerate(extents, 1):
            lba = ROOTFS_LBA + s_blk * SECS_PER_BLK
            n_bytes = n_blks * BLK_SIZE
            fin.seek(lba * SECTOR_SIZE)
            buf = fin.read(n_bytes)
            ok = fh.cmd_program_buffer(0, lba, buf, display=False)
            if not ok:
                raise RuntimeError(f"Failed writing extent #{idx} at LBA {lba} ({n_bytes} B)")
            done_bytes += n_bytes
            if idx % 10 == 0 or idx == len(extents):
                el = max(0.1, time.time() - t_rfs)
                spd = done_bytes / 1048576 / el
                pct = done_bytes * 100.0 / total_bytes
                print(
                    f"  [{idx:3d}/{len(extents)}] {pct:5.1f}%  {done_bytes/1048576:6.1f}/{total_bytes/1048576:.1f} MiB  ({spd:4.1f} MiB/s)",
                    flush=True,
                )

    # 3. Readback verify rootfs superblock + GDT (first 64KB)
    print("\n[3/3] Verifying rootfs superblock & GDT readback...", flush=True)
    with open(IMG_DEB, "rb") as fin:
        fin.seek(ROOTFS_LBA * SECTOR_SIZE)
        expected_64k = fin.read(65536)
    rb_rfs = fh.cmd_read_buffer(0, ROOTFS_LBA, 128, display=False)
    assert rb_rfs.data == expected_64k, "rootfs superblock readback mismatch!"
    print(
        f"[VERIFIED] rootfs 64KB superblock+GDT SHA-256 matched 100% ({hashlib.sha256(expected_64k).hexdigest()[:16]})!",
        flush=True,
    )
    print(f"\n[DONE in {time.time()-t_start:.1f}s] Resetting device to boot Debian 12...", flush=True)
    try:
        fh.cmd_reset()
    except Exception:
        pass
    try:
        cdc.close()
    except Exception:
        pass


if __name__ == "__main__":
    main()
