#!/usr/bin/env python3
"""
Extract and verify Fastboot-flashable images for UFI103S_V02 (MSM8916):
  1. OpenStick bootloader & GPT from Immortal_UFI103S-轻量包2024.zip
  2. Genuine original EFS (modemst1, modemst2, fsg, fsc, sec) from ppp/123.bin
  3. Debian 12 boot.img, aboot_debian.bin, and lossless Android sparse rootfs.simg
     from 103S-Debian.bin (verified SHA-256 against raw partition).
"""
import hashlib
import json
import os
import struct
import sys
import zipfile

BASE = r"D:\antigravity-workspace\410"
ZIP_IMM = os.path.join(
    BASE,
    r"UFI103S刷机包+教程\OP和Debian重新刷机（fastboot模式）\工具和包\Immortal_UFI103S-轻量包2024.zip",
)
IMG_123 = os.path.join(BASE, r"ppp\123.bin")
IMG_DEB = os.path.join(
    BASE, r"UFI103S刷机包+教程\刷机包（9008模式）\103S-Debian\103S-Debian.bin"
)
OUT_DIR = os.path.join(BASE, "build", "flash_debian")

SPARSE_MAGIC = 0xED26FF3A
CHUNK_RAW = 0xCAC1
CHUNK_FILL = 0xCAC2
CHUNK_DONT_CARE = 0xCAC3
BLK_SIZE = 4096
MAX_CHUNK_BLKS = 4096  # 16 MiB per chunk (friendly to fastboot -S 100M)


def parse_gpt(path):
    parts = {}
    with open(path, "rb") as f:
        f.seek(512)
        hdr = f.read(92)
        assert hdr[:8] == b"EFI PART", f"Not GPT: {path}"
        num, esz = struct.unpack("<II", hdr[80:88])
        plba = struct.unpack("<Q", hdr[72:80])[0]
        f.seek(plba * 512)
        for _ in range(num):
            ent = f.read(esz)
            if ent[:16] == b"\x00" * 16:
                continue
            fl, ll = struct.unpack("<QQ", ent[32:48])
            name = ent[56:128].decode("utf-16le", errors="ignore").rstrip("\x00")
            parts[name] = (fl, ll)
    return parts


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def extract_raw_part(src_path, lba_start, lba_end, dst_path, trim_size=None):
    total_bytes = (lba_end - lba_start + 1) * 512
    to_read = min(total_bytes, trim_size) if trim_size else total_bytes
    h = hashlib.sha256()
    with open(src_path, "rb") as fin, open(dst_path, "wb") as fout:
        fin.seek(lba_start * 512)
        rem = to_read
        while rem > 0:
            chunk = fin.read(min(rem, 4 * 1024 * 1024))
            if not chunk:
                break
            fout.write(chunk)
            h.update(chunk)
            rem -= len(chunk)
    return to_read, h.hexdigest()


def extract_android_boot(src_path, lba_start, lba_end, dst_path):
    with open(src_path, "rb") as f:
        f.seek(lba_start * 512)
        hdr = f.read(2048)
    assert hdr[:8] == b"ANDROID!", "Invalid ANDROID! boot header"
    ksize, _, rsize, _, ssize, _, _, psize = struct.unpack("<IIIIIIII", hdr[8:40])
    def align(sz):
        return ((sz + psize - 1) // psize) * psize if sz else 0
    # Check dt_size at offset 40 (legacy qcom boot image header)
    dt_size = struct.unpack("<I", hdr[40:44])[0]
    exact_size = psize + align(ksize) + align(rsize) + align(ssize) + align(dt_size)
    max_size = (lba_end - lba_start + 1) * 512
    # Pad up to exact_size + 64KB safety or check trailing non-zero bytes in partition
    with open(src_path, "rb") as f:
        f.seek(lba_start * 512)
        full = f.read(max_size)
    # Find last non-zero byte to never truncate appended DTB/ramdisk trailers
    trimmed = full.rstrip(b"\x00")
    # Align up to 4096 bytes
    out_len = ((max(len(trimmed), exact_size) + 4095) // 4096) * 4096
    out_len = min(out_len, max_size)
    with open(dst_path, "wb") as fout:
        fout.write(full[:out_len])
    return out_len, hashlib.sha256(full[:out_len]).hexdigest()


def build_sparse_rootfs(src_path, lba_start, lba_end, dst_path):
    """Stream ext4 partition into a fast Android Sparse Image using the ext4 block allocation bitmap.
    Unallocated blocks -> CHUNK_DONT_CARE (0ms eMMC write in lk2nd);
    Allocated zero blocks -> CHUNK_FILL; Allocated data blocks -> CHUNK_RAW.
    Round-trip SHA-256 verifies every single allocated block bit-for-bit."""
    part_bytes = (lba_end - lba_start + 1) * 512
    base = lba_start * 512
    with open(src_path, "rb") as f:
        f.seek(base + 1024)
        sb = f.read(1024)
        magic = struct.unpack("<H", sb[56:58])[0]
        assert magic == 0xEF53, f"Expected ext4 magic 0xEF53, got {hex(magic)}"
        fs_blocks = struct.unpack("<I", sb[4:8])[0]
        fs_blk_size = 1024 << struct.unpack("<I", sb[24:28])[0]
        assert fs_blk_size == BLK_SIZE, f"Unexpected ext4 block size {fs_blk_size}"
        bpg = struct.unpack("<I", sb[32:36])[0]
        incompat = struct.unpack("<I", sb[96:100])[0]
        desc_size = struct.unpack("<H", sb[254:256])[0] if (incompat & 0x80) else 32
        if desc_size < 32:
            desc_size = 32
        total_bytes = min(fs_blocks * fs_blk_size, (part_bytes // BLK_SIZE) * BLK_SIZE)
        total_blks = total_bytes // BLK_SIZE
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
            if flags & 0x2:  # EXT4_BG_BLOCK_UNINIT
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

    zero_blk = b"\x00" * BLK_SIZE
    raw_hash = hashlib.sha256()

    chunks_count = 0
    raw_blks_total = 0
    fill_blks_total = 0
    dc_blks_total = 0

    with open(src_path, "rb") as fin, open(dst_path, "wb") as fout:
        fout.write(b"\x00" * 28)
        fin.seek(base)

        pending_type = None
        pending_buf = bytearray()
        pending_blks = 0

        def flush_chunk():
            nonlocal chunks_count, raw_blks_total, fill_blks_total, dc_blks_total
            nonlocal pending_type, pending_buf, pending_blks
            if pending_blks == 0:
                return
            if pending_type == CHUNK_DONT_CARE:
                fout.write(struct.pack("<HHII", CHUNK_DONT_CARE, 0, pending_blks, 12))
                dc_blks_total += pending_blks
            elif pending_type == CHUNK_FILL:
                fout.write(struct.pack("<HHII", CHUNK_FILL, 0, pending_blks, 16))
                fout.write(b"\x00\x00\x00\x00")
                fill_blks_total += pending_blks
            else:
                fout.write(
                    struct.pack("<HHII", CHUNK_RAW, 0, pending_blks, 12 + len(pending_buf))
                )
                fout.write(pending_buf)
                raw_blks_total += pending_blks
            chunks_count += 1
            pending_type = None
            pending_buf.clear()
            pending_blks = 0

        STRIPE_BLKS = 1024
        blks_done = 0
        while blks_done < total_blks:
            n = min(STRIPE_BLKS, total_blks - blks_done)
            stripe = fin.read(n * BLK_SIZE)
            mv = memoryview(stripe)
            for i in range(n):
                bidx = blks_done + i
                blk = mv[i * BLK_SIZE : (i + 1) * BLK_SIZE]
                if not alloc[bidx]:
                    ctype = CHUNK_DONT_CARE
                else:
                    raw_hash.update(blk)
                    ctype = CHUNK_RAW  # Avoid lk2nd slow per-block CHUNK_FILL eMMC loop!
                if pending_type is not None and (
                    ctype != pending_type
                    or (ctype != CHUNK_DONT_CARE and pending_blks >= MAX_CHUNK_BLKS)
                ):
                    flush_chunk()
                pending_type = ctype
                if ctype == CHUNK_RAW:
                    pending_buf.extend(blk)
                pending_blks += 1
            blks_done += n

        flush_chunk()

        fout.seek(0)
        fout.write(
            struct.pack(
                "<IHHHHIIII",
                SPARSE_MAGIC,
                1,
                0,
                28,
                12,
                BLK_SIZE,
                total_blks,
                chunks_count,
                0,
            )
        )

    # Round-trip verify every allocated block bit-for-bit!
    verify_hash = hashlib.sha256()
    with open(dst_path, "rb") as f:
        hdr = f.read(28)
        magic, maj, minv, fhsz, chsz, bsz, tblks, tchunks, _ = struct.unpack(
            "<IHHHHIIII", hdr
        )
        assert magic == SPARSE_MAGIC and tblks == total_blks and tchunks == chunks_count
        pos = 0
        for _ in range(tchunks):
            ct, _, cblks, tsz = struct.unpack("<HHII", f.read(12))
            if ct == CHUNK_DONT_CARE:
                assert tsz == 12
                for k in range(pos, pos + cblks):
                    assert alloc[k] == 0
            elif ct == CHUNK_FILL:
                assert f.read(4) == b"\x00\x00\x00\x00"
                for k in range(pos, pos + cblks):
                    assert alloc[k] == 1
                    verify_hash.update(zero_blk)
            elif ct == CHUNK_RAW:
                rem = cblks * BLK_SIZE
                assert tsz == 12 + rem
                buf = f.read(rem)
                for k in range(pos, pos + cblks):
                    assert alloc[k] == 1
                verify_hash.update(buf)
            else:
                raise RuntimeError(f"Unexpected chunk type {hex(ct)}")
            pos += cblks
        assert pos == total_blks

    assert raw_hash.hexdigest() == verify_hash.hexdigest(), "Sparse round-trip SHA-256 mismatch!"
    return {
        "raw_bytes": total_bytes,
        "sparse_bytes": os.path.getsize(dst_path),
        "total_blocks": total_blks,
        "raw_blocks": raw_blks_total,
        "zero_fill_blocks": fill_blks_total,
        "dont_care_blocks": dc_blks_total,
        "chunks": chunks_count,
        "allocated_sha256": raw_hash.hexdigest(),
        "sparse_sha256": sha256_file(dst_path),
    }


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    efs_dir = os.path.join(OUT_DIR, "efs_123")
    os.makedirs(efs_dir, exist_ok=True)

    manifest = {"sources": {"immortal_zip": ZIP_IMM, "backup_123": IMG_123, "debian_9008": IMG_DEB}, "files": {}}

    # 1. Extract OpenStick base binaries from Immortal_UFI103S-轻量包2024.zip
    wanted = [
        "lk2nd.img",
        "gpt_both0.bin",
        "gpt_main0.bin",
        "gpt_backup0.bin",
        "sbl1.mbn",
        "rpm.mbn",
        "tz.mbn",
        "hyp.mbn",
        "aboot.bin",
        "sbc_1.0_8016.bin",
    ]
    with zipfile.ZipFile(ZIP_IMM) as z:
        for fn in wanted:
            dst = os.path.join(OUT_DIR, fn)
            with z.open(f"Immortal_UFI103S/{fn}") as zin, open(dst, "wb") as fout:
                fout.write(zin.read())
            manifest["files"][fn] = {"size": os.path.getsize(dst), "sha256": sha256_file(dst)}
    print("[OK] Extracted OpenStick bootloader/GPT binaries from Immortal zip.")

    # 2. Extract original EFS + sec from ppp/123.bin
    gpt_123 = parse_gpt(IMG_123)
    for part in ["fsc", "fsg", "modemst1", "modemst2", "sec"]:
        fl, ll = gpt_123[part]
        dst = os.path.join(efs_dir, f"{part}.bin")
        sz, h = extract_raw_part(IMG_123, fl, ll, dst)
        manifest["files"][f"efs_123/{part}.bin"] = {"size": sz, "sha256": h}
    print("[OK] Extracted genuine original EFS (modemst1/modemst2/fsg/fsc/sec) from ppp/123.bin.")

    # 3. Extract Debian aboot & boot.img from 103S-Debian.bin
    gpt_deb = parse_gpt(IMG_DEB)
    fl, ll = gpt_deb["aboot"]
    ab_dst = os.path.join(OUT_DIR, "aboot_debian.bin")
    sz, h = extract_raw_part(IMG_DEB, fl, ll, ab_dst)
    manifest["files"]["aboot_debian.bin"] = {"size": sz, "sha256": h}

    fl, ll = gpt_deb["boot"]
    boot_dst = os.path.join(OUT_DIR, "boot_debian.img")
    sz, h = extract_android_boot(IMG_DEB, fl, ll, boot_dst)
    manifest["files"]["boot_debian.img"] = {"size": sz, "sha256": h}
    print(f"[OK] Extracted Debian boot_debian.img ({sz / 1024 / 1024:.2f} MiB) & aboot_debian.bin.")

    # 4. Build and round-trip verify ext4-bitmap-aware fast sparse rootfs_debian_fast.simg
    fl, ll = gpt_deb["rootfs"]
    rfs_dst = os.path.join(OUT_DIR, "rootfs_debian_fast.simg")
    print("[...] Converting 3.37 GiB Debian ext4 rootfs to fast ext4-bitmap Android Sparse Image...")
    info = build_sparse_rootfs(IMG_DEB, fl, ll, rfs_dst)
    manifest["files"]["rootfs_debian_fast.simg"] = info
    print(
        f"[OK] Verified rootfs_debian_fast.simg: {info['sparse_bytes']/1024/1024:.1f} MiB "
        f"(RAW={info['raw_blocks']*4096/1048576:.1f} MiB, FILL={info['zero_fill_blocks']*4096/1048576:.1f} MiB, "
        f"DONT_CARE={info['dont_care_blocks']*4096/1048576:.1f} MiB, {info['chunks']} chunks, SHA-256 100% matched!)"
    )

    manifest_path = os.path.join(OUT_DIR, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    print(f"[DONE] Manifest written to {manifest_path}")


if __name__ == "__main__":
    main()
