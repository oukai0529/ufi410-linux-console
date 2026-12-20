# Flashing & 9008 Unbricking Guide for Qualcomm 410 (`FLASH_AND_RECOVERY.md`)

[简体中文](../../FLASH_AND_RECOVERY.md) | **English**

> Step-by-step guide for flashing Debian 12 ARM64 and deploying `UFI-Manager` onto Qualcomm Snapdragon 410 (`MSM8916`) USB WiFi dongles (`UFI103S_V02`, `UFI001C`, `UZ801`), including Windows 11 HVCI driver compatibility, EFS backup, and 9008 EDL recovery.

---

## Critical Pre-Flash Rules

1. **Back Up EFS & Stock `aboot` First (`modemst1`, `modemst2`, `fsg`, `aboot`)**:
   - Each device's unique IMEI and RF calibration live inside `modemst1`, `modemst2`, and `fsg`. Losing them without a backup results in zero signal and zeroed IMEI.
   - Never flash another device's `modemst1/2` onto your board.
2. **Verify Board Revision & SIM MUX GPIO**:
   - Inspect PCB silkscreen (`UFI103S_V02`, `UFI001C`, `UZ801`).
   - On `UFI103S_V02`, the external physical SIM slot is selected via `GPIO 0–3` (`gpio512=0, 513=0, 514=1, 515=0`). Mask the conflicting `openstick-sim-changer.service` (automated by `deploy_ufi_manager.py`).
3. **Never Violate the Three Linux 6.4 Kernel Safety Rules**:
   - Never touch `/sys/class/leds/mmc0::/*`, `/sys/kernel/debug/regmap/0-00/registers`, or QFPROM `0x0005c000+0x00..0xBF` (triggers immediate kernel panic or TrustZone XPU reset).

---

## Phase 1: Windows 11 Driver Setup (HVCI / Memory Integrity Compatible)

Legacy 2016 Qualcomm serial drivers (`qcusbser.sys`) are blocked by Windows 11 Memory Integrity (HVCI). **You do NOT need to disable HVCI**:

1. **Remove Conflicting 2016 Drivers** (Admin PowerShell):
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\fix_win11_usb_drivers.ps1
   ```
2. **Bind Native Microsoft `WinUSB` via Zadig**:
   - Download [Zadig](https://zadig.akeo.ie/).
   - **Enter 9008 EDL Mode**: Unplug the dongle → hold the front **Reset** pinhole → plug into PC USB and hold ~3 seconds (LED remains off).
   - In Zadig: `Options` → `List All Devices` → select `QHSUSB__BULK` (`05C6:9008`) → target driver **`WinUSB`** → click `Install / Replace Driver`.

---

## Phase 2: Full Disk & EFS Backup

Install [`bkerler/edl`](https://github.com/bkerler/edl) in a local Python venv (`build/tools/edl_venv`) and obtain the MSM8916 firehose programmer `prog_emmc_firehose_8916.mbn`:

```bash
# 1. Verify 9008 handshake and inspect GPT
edl printgpt --loader=prog_emmc_firehose_8916.mbn

# 2. Back up critical EFS & stock aboot partitions
edl r modemst1,modemst2,fsg,aboot backup_modemst1.bin,backup_modemst2.bin,backup_fsg.bin,backup_aboot.bin --loader=prog_emmc_firehose_8916.mbn

# 3. Recommended: Full 4 GB raw eMMC dump (~5-8 min)
edl rf full_backup_4gb.bin --loader=prog_emmc_firehose_8916.mbn
```
> Keep `full_backup_4gb.bin` and EFS backups strictly offline/local — **never upload them to public storage or Git**.

---

## Phase 3: Prepare & Flash Debian 12

### Method A: 9008 EDL Direct Flash (Works from Any State / Unbrick)
1. Obtain an OpenStick Debian 12 ARM64 base image for MSM8916 (`boot.img`, `rootfs.img`, 14-partition GPT, `lk2nd`).
2. Prepare images into `build/flash_debian/` following [`scripts/prepare_debian_flash.py`](../../scripts/prepare_debian_flash.py), preserving MPSS-enabling `aboot` and your original `modemst1`, `modemst2`, and `fsg`.
3. Put the dongle into `05C6:9008` mode and run:
   ```bash
   python scripts/flash_debian_9008.py
   ```
4. Replug the dongle **without holding Reset** to boot normally.

### Method B: Fastboot Flash (When `lk2nd` Is Already Installed)
Hold Reset while plugging in to enter Fastboot (`fastboot devices`), then use [`scripts/flash_debian_fastboot.py`](../../scripts/flash_debian_fastboot.py) to flash `boot` and `rootfs`.

---

## Phase 4: First Boot Provisioning & Modem Firmware Restore

After ~30 seconds, the host enumerates a driverless **USB RNDIS adapter** (and optional **WinUSB ADB**):

1. **Restore `/lib/firmware/`**: Copy your original `mba.mbn`, `modem.b*`, `modem.mdt`, `wcnss.*` files extracted from your stock dump into `/lib/firmware/`.
2. **Base OS Provisioning** (see [`scripts/provision_step1_base.py`](../../scripts/provision_step1_base.py)):
   ```bash
   apt-get update
   apt-get install -y python3-aiohttp python3-yaml git \
     modemmanager libqmi-utils network-manager hostapd dnsmasq avahi-daemon curl iptables
   ```
   - Pin fixed RNDIS `host_addr` / `dev_addr` in `/usr/sbin/linux-usb-gadget` (prevents repeated Windows network prompts & DHCP exhaustion).
   - Expand `rootfs` across full eMMC (`resize2fs /dev/mmcblk0p14`).
3. **Optional Components**:
   - **AdGuard Home (ARM64)** -> `/opt/AdGuardHome/AdGuardHome`
   - **Mihomo (ARM64)** -> `/usr/local/bin/mihomo`
   - **lpac v2.3.0 (eUICC)** -> `/opt/lpac/` (with isolated `libqmi 1.36`)

---

## Phase 5: One-Command `UFI-Manager` Deployment

1. Place your SSH private key at `build/keys/ufi_ed25519` (gitignored).
2. Deploy via single-stream tar-over-SSH:
   ```bash
   python scripts/deploy_ufi_manager.py
   ```
   This normalizes LF line endings and file timestamps, installs all systemd units, masks `openstick-sim-changer.service`, enables `noatime,commit=60` + volatile `journald`, restarts `ufi-manager`, and verifies `/api/health`.
3. Browse to **`http://192.168.69.1`** (`admin` / `admin123`).

---

## Phase 6: Troubleshooting & Recovery

### Updating an existing Debian USB setup

For a normal console upgrade, follow Phase 5. The deployer verifies the entire upload, replaces files individually and preserves existing automation examples and instructions. It leaves the system USB script alone. Only update that script separately for the matching `gc` composite device if the host address drifts. Do not rerun first-time bootloader provisioning for this repair.

1. Keep a verified WiFi SSH connection to the same device. Back up `/usr/sbin/linux-usb-gadget`. Check local customizations, `gc`, `adbd`, `linux-adbd-utils.service` and the `g1` layout for compatibility.
2. Copy `scripts/linux-usb-gadget` from the verified release bundle to a new temporary file beside the installed script. Keep LF endings. Compare both SHA-256 digests, check with `sh -n`, set mode 755, run `sync`, rename into place and sync again.
3. Over WiFi SSH run `systemctl restart linux-adbd-utils`. USB disconnects briefly. Confirm host address `192.168.69.10`, `http://192.168.69.1/api/health` and ADB. To roll back, restore the backup over WiFi and restart the same unit.
4. If Python reports `LIBUSB_ERROR_ACCESS` while `adb devices` already lists the dongle, use `adb -s 0123456789 shell` after confirming its serial number, or use USB SSH.

### Prolonged pale blue LED and unavailable console

Find the dongle's IPv4 address in the router client list. From the same LAN, open `http://<device-ip>/api/health`. If it returns `"ok": true`, open the home page by IP. The single radio stops advertising the AP once connected upstream. Direct IP access also works when name resolution fails.

If neither page responds, connect USB and check `http://192.168.69.1`. Run these read-only checks via SSH or USB ADB.

```sh
systemctl list-jobs --no-pager
systemctl --failed --no-pager
systemctl show ufi-net-init adguardhome ufi-manager -p Id -p ActiveState -p SubState
journalctl -b -o short-monotonic -u ufi-net-init -u adguardhome -n 25 --no-pager
cat /sys/fs/ext4/mmcblk0p14/errors_count
```

On older builds, if network setup stays `activating` while AdGuard Home and the console wait, check for a synchronous AdGuard Home start in `ufi-net-apply.sh`. Deploy the fix containing `systemctl --no-block start adguardhome`. PIDs change across boots. Never reuse a PID from an earlier log. An ext4 `recovery complete` line indicates completed journal replay. Persistent I/O errors or a read-only root filesystem call for data protection and offline checks. Never repair a mounted root filesystem in place.

| Symptom | Cause | Recovery |
|---|---|---|
| **Lost access after bad WiFi config** | STA retrying unreachable SSID | **Option 1**: Hold **Reset for 2s** while powered on to force `UFI-410-Manager` AP;<br>**Option 2**: Plug into PC USB and open `http://192.168.69.1`. |
| **USB RNDIS up but SSH/HTTP fails** | Host VPN/TUN hijacking private subnets or firewall | 1) Bypass `192.168.69.0/24`;<br>2) Use `python scripts/ufi_adb.py shell "ip a"` (raw USB WinUSB ADB ignores host network stack). |
| **SIM missing / `no-atr-received`** | Cold-boot SIM MUX timing or slot contact | Click **MPSS Hot-Recovery** in Web UI or run `/usr/local/sbin/ufi-modem-recover.sh` (~10s, no reboot). |
| **Complete boot failure (hard brick)** | Corrupted kernel/rootfs (9008 ROM is unbrickable) | Unplug → hold Reset → plug USB 3s → confirm `05C6:9008` → restore `edl wf full_backup_4gb.bin` or rerun `python scripts/flash_debian_9008.py`. |
