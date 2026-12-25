# UFI103S_V02 (MSM8916 / Qualcomm 410) Engineering Handover & Hardware Ledger

[简体中文](../../HANDOVER.md) | **English**

> **Purpose**: Maintained continuously across every milestone so any developer or AI Agent (Codex / Claude Code / Antigravity) can inspect hardware specs, verified kernel workarounds, and release workflows and resume immediately without regressions.

---

## 1. Hardware & System Profile

| Item | Specification |
|---|---|
| Board Revision | `UFI103S_V02` (circuit-compatible with `thwc,ufi001c`) |
| SoC / CPU | Qualcomm Snapdragon 410 (`MSM8916`), 4× Cortex-A53 `aarch64` (`200/400/800/1000 MHz`) |
| On-Chip Thermal | Read-only TSENS calibration (`0x0005c000+0xD0..0xD7,0xEF`) + status (`0x004a9030`) delivering 0.1°C 5-sensor readings (CPU0-1 / CPU2-3 / GPU / Modem0 / Modem1) |
| RAM / Storage | `512 MB` RAM (`372.7 MB` usable + `256 MB` LZ4 ZRAM, steady-state `~112 MB`) / `4 GB` eMMC (`3.3 GB` ext4 rootfs, `noatime,commit=60` + volatile `journald`, `~2.3–2.4 GB` free) |
| Modem / RF | Original EFS restored locally; `/lib/firmware` (58 files); firmware `UFI103_CT 20220801`; FDD **`B1/B3/B5`** + WCDMA + GSM (`1×1 SISO`, no TDD B38–41, no VoLTE/IMS) |
| WiFi | Single-radio `2.4 GHz` `WCN3620` (`wcn36xx`); Smart STA + 16s AP fallback + 2s Reset key rescue |
| SIM Slot | External full-size SIM via `GPIO 512=0, 513=0, 514=1, 515=0` (`ufi-sim-mux.service`; `openstick-sim-changer` masked) |
| RGB LED | Real physical LEDs wired to **Red=`GPIO 22` (`gpio534`), Green=`GPIO 21` (`gpio533`), Blue=`GPIO 20` (`gpio532`)** (active-high digital on/off) |
| OS | **Debian 12 Bookworm** (`aarch64`, Linux `6.4.0-rc4`, OpenStick 14-partition GPT, MPSS-enabled `lk2nd` `aboot`) |

---

## 2. Access Interfaces

| Service | Endpoint | Notes |
|---|---|---|
| **AP Hotspot** | `UFI-410-Manager` / `http://192.168.68.1` / `http://ufi.local` | WPA2-CCMP (default `ufi12345678`). Broadcast only in AP or fallback mode. Use the router-assigned address when connected upstream. |
| **USB RNDIS** | `http://192.168.69.1` | Fixed MACs (`02:00:c2:a7:5c:19` / `:18`), no default gateway advertised (never hijacks host internet) |
| **Web Console** | Port `80` (`ufi-manager.service`) | Default `admin` / `admin123` |
| **SSH / WinUSB ADB** | `ssh root@192.168.69.1` / `scripts/ufi_adb.py` | Key at `build/keys/ufi_ed25519` (gitignored); ADB ignores host VPN/firewall |

---

## 3. Critical Kernel Findings & Do-Not-Regress List

1. **NEVER touch `/sys/class/leds/mmc0::/*`** — triggers instant Linux 6.4 kernel panic. Blocked in `apply_led_mode()`, `exec_shell_command()`, and `manage_file_sync()`.
2. **NEVER read QFPROM `0x0005c000+0x00..0xBF` or dump `/sys/kernel/debug/regmap/0-00/registers`** — triggers TrustZone XPU or PM8916 reset. Only `0xD0..0xD7` and `0xEF` are readable for TSENS.
3. **Modem recovery**. Only a missing QMI port warrants automatic MPSS recovery. Target only `4080000.remoteproc` and let `rmtfs -P` start it. Require four missing samples, wait at least 300 seconds between recoveries, stop after two consecutive failures and never reboot the host for a missing SIM.
4. **Fixed USB RNDIS MAC & RAM Leases**: Fixed `host_addr`/`dev_addr` in `/usr/sbin/linux-usb-gadget` and moved `dnsmasq` leases to `/tmp/dnsmasq.leases` to prevent DHCP exhaustion and Windows re-enumeration.
5. **Cold boot**. `sim_slot.py` checks DMS and the Slot 1 application only. See the 2026-12-26 entry for limits and logging. Keep the initial EPS bearer APN in sync before dialing.
6. **`wcn36xx` & Asymmetric LTE Tuning**: Disabled BMPS power-save, enabled HT20 Short-GI + 4-core RPS/XPS + 4 MB TCP windows + `iptables` downlink DSCP -> TID 0 normalization; exposed LTE `B1/B3/B5` band locking for congested cells.
7. **3-Layer Anti-Stale-Cache Deployment**: `deploy_ufi_manager.py` stamps current `mtime` into tar headers (avoiding `1970-01-01` HTTP `304` mismatches), `app.py` sends `Cache-Control: no-cache, no-store`, and `index.html` versions static assets.

---

## 4. Milestones (M0–M12.1 and maintenance)

### 2026-12-26 External SIM, ModemManager compatibility and DNS startup

- Check external Slot 1 and ModemManager separately. If the slot reports `absent`, `power-down` or `no-atr-received`, check the card response first. If UIM reports `present/ready` with primary GW on Slot 1 but legacy DMS reports `not-present` and PIN status error 37, ModemManager 1.20.4 can incorrectly report `sim-missing`. The optional patch below addresses this case.
- DMS can remain in `shutting-down` at boot. Confirm twice, request online once and verify. Select the mux once. Networking and DNS can start during the UIM handshake. Runtime radio-off uses low power, with a persistent marker to inhibit the next modem boot. Successful activation requires a ready external application and a valid MM SIM object. Avoid toggle stress tests.
- `/run/ufi-slot1-attempt` is shared across the boot. Allow one startup OFF/ON pair for sustained missing ATR or possible removal. Only request ON if already powered down. If a pair leaves the card powered down, wait at least 120 seconds and confirm again before allowing one more ON. Never power-cycle missing, locked, starting or unknown cards. The worker rechecks a ready card before a single stale-service reprobe. Dashboard refresh does not reset hardware. Inspect the 12 sanitized summaries in `/var/lib/ufi-manager/sim-startup.log` and `sim-health` events. Use boot uptime before clock sync.
- Python releases the file lock before launching the recovery script but retains its asyncio lock. The script owns the process lock. Exit 75 means busy, 3 skipped and 2 card unready. Always verify actual state. Delayed dialing checks registration, SIM, airplane mode and data guards. Arrange alternate connectivity and verify the queue, database and disk sync before interrupting a router's DNS server.
- **Hardware compatibility.** Some 410 dongles may have electrical compatibility issues with certain SIM cards. Software cannot guarantee reliable detection for every combination. Avoid repeated slot power cycles.
- See the [optional system compatibility patch](FLASH_AND_RECOVERY.md#mm-uim). The Python deployment leaves the distribution daemon intact. Use this build only for confirmed DMS error 37 with UIM ready. The launcher falls back to the packaged executable if either binary changes. Recheck compatibility after upgrades.

### 2026-12-25 Roaming SMS diagnostics, QMI fallback & AdGuard host DNS

> Historical notes. The 2026-12-26 policy supersedes earlier multi-cycle retries, resets in status reads and shutdown sequences.

- **Roaming registration & SMS timeout boundary (zero data used)**:
  - Verified `roam_guard_enabled=true`, `mobile_data_enabled=false`, `wwan0` `DOWN`, and `rx_bytes`/`tx_bytes` both `0` throughout diagnostics.
  - With a `45507` SIM roaming on `46011` LTE, scanning found no 2G/3G fallback networks (`46000`/`46001` forbidden). The `UFI103_CT 20220801` modem firmware lacks VoLTE/IMS and CDMA2000 1x. Debug logging confirmed `ModemManager` sent `QMI WMS Raw Send (0x0020)` (`gsm-wcdma-point-to-point`) and timed out after 45 s with no `RP-ACK` or error TLV (`Timeout was reached`). Cross-test roaming SIMs needing SMS in a VoLTE-capable handset to verify carrier account status and IMS dependency.
- **Modem state & recovery fixes (`ufi-manager/modem_ctl.py`)**:
  - Added `get_qmi_serving_system()` fallback so `registration_state`, `is_roaming`, `operator_code`, `operator_name`, and `access_tech` stay accurate (with `qmi_reg_fallback=True`) whenever `ModemManager` lags on `enabling`/`--`, keeping roaming hard-lock engaged.
  - Added `45507` -> `ctnet` to `_get_active_apn()`, logged exact SMS create/send errors to `system_events`, and fixed `recover_mpss()` so `BUSY:` output is treated as failure rather than success.
- **AdGuard Home DNS diagnostics & fixes (`ufi-manager/dns_ctl.py`, `static/{index.html,app.js}`)**:
  - Confirmed `adguardhome.service` (`v1.0.2`, `104,050` `anti-AD` rules, `~52 MB` RSS) resolves and blocks ads normally. Zero queries occurred because the upstream router DHCP and IPv6 RDNSS did not point LAN clients at the device IP, and the device's own `/etc/resolv.conf` still used upstream DNS.
  - Added `_sync_host_dns()` to configure active `wlan0` WiFi profiles with `ipv4.dns "127.0.0.1 223.5.5.5"` and `ignore-auto-dns yes` when enabled (reverting on disable). Exposed `lan_ipv6`, `host_dns_self`, `host_nameservers`, `lan_clients`, and `lan_clients_count` in status API, and fixed query log classification (`reason.startswith("Filtered")`) so `NotFilteredNotFound` is no longer marked as blocked.
  - Added `dnsClientBanner` in `tab-dns` (guidance banner when 0 LAN clients, active client IP badges otherwise), updated `scripts/gen_docs_screenshots.py` mocks to match live fields, and added regression tests in `tests/test_hk_dns.py`.
  - Original device files backed up to `/root/ufi-before-hk-dns-20261225/` with `SHA256SUMS`.
- **Persistent Hardware SIM Power-Off / Stealth Mode (`sim_radio_disabled`)**:
  - Added persistent flag `/etc/ufi-manager/sim-radio-off` plus SQLite setting `sim_radio_disabled` and systemd drop-ins (`rmtfs.service.d/sim-radio-off.conf`, `ModemManager.service.d/sim-radio-off.conf` using `ConditionPathExists=!/etc/ufi-manager/sim-radio-off`) so the modem never registers on any cell across reboots while disabled.
  - Updated `ufi-sim-mux.sh`, `ufi-modem-ready.sh`, and `ufi-modem-recover.sh` to honor the flag. `modem_ctl.py` implements `set_sim_radio_disabled()` (disable order: persist flag -> drop data -> QMI `low-power` & `UIM` power off -> stop `ModemManager`/`rmtfs` -> stop `4080000.remoteproc` [never touching WiFi `a204000.remoteproc`] -> set `gpio513=1, gpio514=0`; enable reverses cleanly).
  - Silenced watchdog recovery while disabled, prevented false yellow LED alarms (green solid while upstream WiFi is healthy), added `POST /api/cellular/sim-power`, dashboard toggle, `#simOffBanner`, and cellular tab buttons.
  - Updated `scripts/gen_docs_screenshots.py` mocks, added `tests/test_sim_power.py` and flag tests in `tests/test_boot.py`; original device files backed up to `/root/ufi-before-sim-power-20261225/` with `SHA256SUMS`.
- **SIM re-enable race-condition fixes (`modem_ctl.py`, `app.py`, `ufi-sim-mux.sh`)**:
  - Added `is_sim_busy()` grace window (30–45 s after re-enable or MPSS recovery) so the 5 s watchdog never triggers `recover_mpss()` mid-initialization.
  - Serialized `get_status()` `sim-missing` self-healing behind `_recover_lock` with a bounded retry count (`<= 3`); when QMI already reports `present/ready`, only set DMS online and restart `ModemManager` instead of re-running `ufi-modem-ready.sh` (avoids redundant UIM power cycles).
  - Reordered `ufi-sim-mux.sh` pin writes to select the external slot (`gpio514=1`) before enabling the mux (`gpio513=0`).
  - Extended `ufi-modem-ready.sh` and `modem_ctl.py` UIM settle retries to `4 × 3.5 s` (initial `2.5 s`) so slow-ATR USIM/eUICC cards enumerate cleanly on the first pass.
- **SIM longevity, cross-process locking & dual-stack DNS polish (`ufi-modem-ready.sh`, `modem_ctl.py`, `app.py`, `dns_ctl.py`)**:
  - `ufi-modem-ready.sh` now polls passively for `present/ready` (3 × 2 s) before falling back to at most 2 clean ISO 7816 power cycles, eliminating unnecessary card power-cycling.
  - `modem_ctl.py` shares `/run/ufi-modem-recover.lock` (`fcntl.flock`) with `ufi-modem-recover.sh`; `reset_modem(hard=False)` stops `ModemManager` before `low-power` → UIM cycle → `online` → start `ModemManager`; `euicc_*` calls are guarded when `sim_radio_disabled=True`.
  - Watchdog ignores `BUSY` responses when counting `_watchdog_fails` (preventing false reboots); `dns_ctl.py` excludes all `wlan0` IPv6 addresses (including link-local) from `lan_clients`.
  - Added a `0.5 s` mux settle delay before starting MPSS, expanded `ufi-modem-ready.sh` fallback power cycles to `3 × 4.0 s`, and checked `/dev/wwan0qmi0` immediately after `get_status()` restarts `ModemManager` to escalate Linux 6.4 `rpmsg` port drops without waiting out the grace timer.
- **Historical hybrid SIM toggle (`modem_ctl.py`, `ufi-modem-recover.sh`, `ufi-modem-ready.sh`)**:
  - Repeated runtime `4080000.remoteproc` stop/start cycles caused stale `qmi-proxy` handles and UIM `power-down (1)` latches (40–120 s recovery). Runtime disable now performs clean 3GPP `IMSI Detach` + RF off (`mmcli --disable`, `--set-power-state-low`, `DMS low-power`, no explicit UIM power-off) while keeping `/etc/ufi-manager/sim-radio-off` + systemd `ConditionPathExists` + `gpio513=1` for full hardware isolation across cold reboots.
  - `ufi-modem-recover.sh` kills stale `qmi-proxy` on stop; `ufi-modem-ready.sh` wraps `qmicli` with `timeout 6` and logs via `logger`. Three consecutive hardware OFF→ON cycles verified `0.7–0.8 s` to `low-power / detached` and `5.0–5.4 s` back to registered roaming with hard-lock active.

### 2026-12-22 Single selector for cleaned subscriptions

- Eight AI rules used to take priority and route traffic through an independent selector whose first option determined the default region. In `sub_cleaner.py`, `_build_routing()` now builds one main selector. The built-in rules keep `GEOSITE,private`, `GEOSITE,cn` and `GEOIP,CN` direct, followed by `MATCH,🚀 节点选择`. The builder normalizes custom proxy targets and preserves direct and block actions. Stored settings, probes, ranking, regional grouping and scheduling are unchanged.
- For an existing deployment, back up and verify the generator, console page and both subscription copies. Update `sub_cleaner.py` and `static/index.html`, then restart the console service. Update the existing subscription or rerun the cleaner. Refresh the client, select the group in rule mode and reconnect. See section 9 of the [user manual](USER_MANUAL.md).
- Verified a scheduled run, Mihomo configuration validation and identical content from the local endpoint and Gist raw URL. The device ran the actual rules and groups with simulated exits in a loopback-only network namespace. Nine domains followed US failover and each of two manual Japanese selections in all 27 checks. This tests route selection without measuring the provider's physical exit location. See `tests/test_sub_cleaner.py` for regression coverage.

### 2026-12-21 boot investigation

- During the prolonged pale blue LED state, Debian and USB networking were up. ext4 replayed its journal and reported zero errors. Read-only SQLite integrity and foreign key checks passed. No firmware or disk image was restored.
- Network setup waited synchronously for AdGuard Home, which was ordered after network setup. The console started at 352 s after manual intervention. `ufi-net-apply.sh` now restarts dnsmasq before queuing AdGuard Home and Avahi via `systemctl --no-block start`. Keep `After=ufi-net-init.service` for AdGuard Home and `port=0` for DHCP-only dnsmasq when filtering is enabled.
- `nmcli --wait 0` lets the script poll for an upstream connection. Failed AP startup still configures USB DHCP. Both `ufi-net-init` and `ufi-modem-ready` now have individual 60 s timeouts. Networking failures remain visible while `Wants=` allows the console to start.
- SQLite WAL in `db.py` now defaults to `synchronous=FULL`. Frequent traffic samples retain `NORMAL`. In `modem_ctl.py`, `ForwardEngine.receive_sms()` commits the inbox row and matching deliveries together before hooks and optional modem deletion. Simulating a failure on the second channel verified rollback, modem copy retention and a successful retry. No test messages were sent.
- The eight changed device files were backed up under `/root/ufi-before-boot-fix-20261221/` and installed using verified, synced temporary files and same-directory atomic renames. The on-device automation README was left intact. Run `python -m unittest discover -s tests -v` for boot and storage tests. The network tests require Bash. A temporary database test passed on the device.
- The external SIM also reported intermittent `no-atr-received` and `possibly-removed` errors. Registration recovered after cycling slot power. `ufi-sim-mux.sh` now selects the initial GPIO level directly and skips pins already in position. Writing `out` could pulse GPIO 514 low. Slot 1 stayed `present/ready` across two repeated applications on hardware. An unused second slot may report a separate error.
- **Wall adapter cold boot passed**. After `sync`, moving from USB to the adapter produced a new kernel boot ID. Network setup ran from 20.74 to 22.50 s on the monotonic boot clock. The console started at 22.54 s, AdGuard Home at 22.57 s and LAN health was confirmed by 26.58 s. The SIM registered on its home network and WiFi remained the preferred route. ext4 recovered with zero recorded errors. SQLite integrity and foreign key checks passed. SMS, settings, forwarding rules and channel counts matched. The login page rendered by LAN IP. Unavailable WiFi and queue write failures were tested in simulation.
- **LAN naming**. Avahi selected `ufi-2.local` after a conflict on this boot. After restoring `ufi.local`, Bonjour and direct mDNS queries worked, while the Windows resolver still timed out. Prefer the router-assigned IPv4 address. A subsequent `--retry-mdns-name` change retries once about 125 seconds after network setup and respects custom names and live responders. The timer was tested separately on hardware and conflict cases in simulation.

- **M0–M7**: Win11 HVCI driver repair, EFS/aboot extraction, 9008 Debian 12 flashing, RNDIS/SSH/lpac/Avahi provisioning, core `UFI-Manager`, eUICC switching, roaming hard-lock, two-way SMS, and multi-SMTP forwarding.
- **M8**: TSENS 5-sensor thermal governor, 24/7 MPSS hot-recovery, eMMC wear protection, NITZ+NTP+HTTP clock recovery, LTE band locking, USSD, Web Root Shell, `/opt/ufi-automations` framework, and unified Shadcn UI / Vercel Geist responsive SPA with astronomical sunrise/sunset theme switching.
- **M9**: Native ARM64 AdGuard Home (`*:53` + 100k rules + RAM query log) and zero-idle-RAM on-demand Mihomo multi-subscription cleaner with AI unlock, IP purity caching, and GitHub Secret Gist sync.
- **M10**: Multi-account Bilibili 65-EXP (2026 WBI + `buvid3`) and TiebaLite 2-stage all-forum daily auto check-in.
- **M11**: Pure-Python Codex-style AI Agent (`ufi-agent`) with `direct_only` protection & Git snapshots, pure-SVG 90D market charts + pure HTML/CSS email trends + SGOV ex-dividend monitor, low-cost swappable-LLM AI frontier brief, and real-GPIO 7-color RGB LED engine.
- **M12 & M12.1**: Dashboard 12h/24h/48h schedule preview + live service/process manager, full bilingual documentation, zero-stick-load local 29-shot UI screenshot generator (`scripts/gen_docs_screenshots.py`), and automated zero-secret GitHub Release pipeline (`scripts/release.py` + `.github/workflows/release.yml`).

---

### 2026-12-21 USB return and v1.1.3 verification

| Stage | Observed result |
|---|---|
| Cold boot after returning from the wall adapter to USB | Network setup finished at 18.73 s. The console and AdGuard Home started at 18.76 and 18.79 s. Avahi used `ufi.local`. Its delayed check exited successfully at 148 s. |
| Composite USB | The kernel returned EBUSY when changing addresses after linking RNDIS. Reproduced in a temporary unbound configfs gadget and removed it. The standalone script disables the controller, unlinks RNDIS, sets the addresses, restores the link and then adds ADB. It handles stale FunctionFS mounts, waits for ADB endpoints and corrects the effective MAC before bringing up the interface. With verified WiFi SSH as a fallback, repeated connections assigned the PC `192.168.69.10`. |
| SMS reliability | Reproduced premature multipart handling, clock rollback and cross-SIM suppression. Process only `received` messages. With deduplication enabled, use the SIM, sender, content and valid network timestamp for replays. Bound both ends of the local time window when no reliable timestamp is available. |
| Final orderly reboot | Synced with no deliveries pending. Verified a new boot ID. Network setup took 22.62–24.40 s on the boot clock. Console and AdGuard Home started at 24.42 and 24.45 s. USB and LAN health were confirmed by about 29 s. Slot 1 was ready, LTE registered at home, WiFi had priority and green GPIO was active. ext4 recorded zero errors. SQLite integrity and foreign keys passed. SMS, settings, channel and rule counts were preserved. |

**Coverage.** Sixteen boot, USB and SMS tests ran in a temporary directory on the device. Host deployment and release tests brought the total to 20. Lost upstream WiFi, modem replay, queue failure and truncated upload were simulated. No test SMS was sent. Of 31 deployment targets, 30 matched and the customized on-device automation README was preserved. Both interfaces served the expected HTML, CSS, JS, health, DNS and direct mDNS replies. Bonjour found both addresses. The Windows resolver may time out. Prefer IP access. The green LED cannot confirm that writes have completed.

**Recovery.** Read the [troubleshooting guide](FLASH_AND_RECOVERY.md), then run `python -m unittest discover -s tests -v` and `python scripts/release.py --check --history`. Device backups are under `/root/ufi-before-boot-fix-20261221/`, `/root/ufi-before-rndis-20261221/`, `/root/ufi-before-sms-replay-20261221/` and `/root/ufi-before-unit-perms-20261221/`. Boot file permissions were tightened and the concrete service units passed verification. The original workstation also has a private, gitignored `build/handover-20261221/操作记录.md` with detailed procedures, hashes, recovery and publication records. Keep that directory private.

### Release privacy and compatibility

Keep private patterns in gitignored `build/keys/release_private_patterns.json`. Removed private rule text and personal commit email from public main and the four historical tags. Version names, application code and original binary release attachments were retained. The historical commit and tag IDs changed. Start with a fresh clone and avoid merging old history. Cached copies, old commit links and prior downloads may persist. Rotate previously exposed credentials with their issuers. Review images and content outside configured checks manually.

## 5. Mandatory Rules for Future AI Agents (Self-Sufficient Handover)

1. **Branch & Secret Hygiene**:
   - Public repo: `https://github.com/oukai0529/ufi410-linux-console`. Always work and release strictly on clean branch **`main`** (**NEVER push legacy `master`**).
   - Never commit real API keys, cookies, SMTP credentials, phone numbers, IMEIs/EIDs, WiFi passwords, proxy URLs, or `build/keys/github_repo_token.txt`.
2. **Bilingual Docs, Frontend Toggle, Neutral Wording & Compact Diagrams**:
   - The Web Console includes a lightweight pure-frontend **`中文 / EN`** toggle (`ufi-manager/static/i18n.js`, default `zh`, `localStorage` persisted, observer disconnected in `zh` mode for zero overhead) with zero backend string churn. Whenever adding/changing Chinese UI copy, add its English mapping to `static/i18n.js`.
   - Maintain **full English + Chinese parity across all Markdown documentation**: default `README.md` is English (linking the 29 English screenshots under `docs/screenshots/en/`), while `README_zh.md` is Chinese (linking the 29 Chinese screenshots under `docs/screenshots/`).
   - Keep wording neutral and engineering-focused across all public docs and new UI labels (avoid personal carrier names, personal locations, or private relay domains).
   - Keep architecture diagrams as **compact borderless ASCII code blocks (<= 71 columns)** rather than oversized Mermaid diagrams.
3. **Syncing `scripts/gen_docs_screenshots.py` When Modifying UI or APIs**:
   - `gen_docs_screenshots.py` runs 100% locally with bilingual synthetic zero-PII Mock APIs (`zh` + `en`, zero stick load), generating **58 screenshots** (29 ZH + 29 EN) with layered sanitization (`sanitize_demo_text()`) and an automated English-tab CJK-leak audit.
   - **Added new `/api/...` endpoints**: Add synthetic mock responses for both `zh` and `en` in `build_demo_api_payloads(lang)` so new UI cards render populated demo data.
   - **Added new top-level sidebar tabs (14+)**: Add them to the Desktop & Mobile capture lists in `gen_docs_screenshots.py` and the gallery tables in `README.md` & `README_zh.md`.
4. **Standard Test & Bilingual Release Procedure**:
   - Deploy and test on-device via `python scripts/deploy_ufi_manager.py`.
   - Release from `main` using a **bilingual summary**:
     ```bash
     python scripts/release.py --bump patch --notes "<EN summary> / <中文摘要>" --push
     ```
     (Use `--bump minor` for features; pass `--skip-screenshots` only when UI/screenshots are unchanged.) The script automatically refreshes all 29 zero-PII screenshots locally, runs dual-pass secret & 2 MB audits, bumps `VERSION`, updates both `CHANGELOG.md` and `docs/en/CHANGELOG.md`, commits & tags with the bilingual message, and pushes via gitignored `build/keys/github_repo_token.txt` to trigger GitHub Actions Release publishing.
