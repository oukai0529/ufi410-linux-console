# Changelog

[简体中文](../../CHANGELOG.md) | **English**

All notable changes to **UFI-410 Linux Console (`UFI-Manager`)** are documented here.
Releases are published automatically via `scripts/release.py` and `.github/workflows/release.yml`.

## [v1.2.2] - 2026-12-26

- The console now checks external Slot 1 and the modem service before reporting SIM recovery. Refreshing the dashboard never resets the card. If the card repeatedly fails to respond or appears to have been removed, the startup routine may cycle slot power once per boot.
- Networking and DNS can start while the modem checks the SIM. The modem watchdog limits recovery attempts and no longer reboots the device. Automatic redial respects the mobile data and roaming settings.
- An optional ModemManager 1.20.4 source patch handles DMS error 37 when UIM already reports a ready card. The standard installer leaves the system daemon in place.
- SIM tests now use temporary lock files and a simulated modem port. All 58 tests pass on Linux with Python 3.12 and 3.14.

Some 410 dongles may have **electrical compatibility issues with certain SIM cards**. Software cannot guarantee reliable detection for every combination. Avoid repeated slot power cycles.

If you **upgrade from v1.1.3**, you also get the English and Chinese interface, SIM radio controls, QMI roaming detection, dual-stack DNS synchronization and unified proxy selection. Refresh the subscription and reconnect to apply the routing changes.

## [v1.2.1] - 2026-12-26

- This tag introduced the SIM recovery and DNS startup fixes described above. The release build stopped when a Python 3.14 test treated a temporary file as missing. Use the v1.2.2 package.

## [v1.2.0] - 2026-12-25

- This tag introduced the English and Chinese interface, 58 demo screenshots, SIM radio controls, QMI roaming detection and dual-stack DNS synchronization. These changes are included in the v1.2.2 package.
- Removed the separate AI selector and eight service-specific rules. All proxied connections follow `🚀 节点选择`. Local and Chinese direct rules, regional failover, manual selection and service probes remain available.

## [v1.1.3] - 2026-12-21

- Removed the AdGuard Home boot deadlock, bounded network and modem initialization, preserved USB management and added a single delayed mDNS retry.
- Kept the external SIM selected. Wait for complete SMS and commit messages with delivery jobs before optional modem deletion. Handle clock resets, SIM changes and modem replays.
- Stabilized USB addresses and ADB reconnects. Existing systems can install the USB script separately as described in the recovery guide. Console upgrades do not require reflashing.
- Verify uploads before installation and preserve local automation files. Release checks now cover reachable history and keep private patterns local. Earlier source history and tags were regenerated. Use a fresh clone. The original application packages were retained.

## [v1.1.2] - 2026-12-20

- Add generic regex screenshot sanitizer & complete AI Agent handover checklists / 新增通用关键词正则截图脱敏层并完善全套交接文档规范

## [v1.1.1] - 2026-12-20

- Bilingual EN/ZH docs, neutral technical wording, compact ASCII architecture & sanitized demo screenshots / 新增全套中英双语文档、规范中性技术措辞、恢复紧凑架构图与脱敏示例截图

## [v1.1.0] - 2026-12-20

### Added & Changed
- **Multi-Account Bilibili Check-in**: Added support for unlimited secondary Bilibili accounts (`bili_extra_accounts`) for daily 65-EXP and Manga check-in with isolated redacted SQLite storage.
- **Local Zero-Stick-Load UI Screenshot Generator**: Added `scripts/gen_docs_screenshots.py` (pure Python stdlib + local headless Chromium/Edge against zero-PII mock APIs) generating 29 Desktop (`1440×900`) & Mobile (`390×844`) UI gallery screenshots automatically on every release.
- **Documentation & Showcase Overhaul**: Redesigned `README` with theme-adaptive hero preview, badge bar, and full 13-module Desktop & Mobile gallery.

## [v1.0.0] - 2026-12-20

### Added
- **MSM8916 / Qualcomm 410 Debian 12 Turnkey Platform**: 9008 EDL & Fastboot flashing scripts, Win11 HVCI USB driver fix, WinUSB ADB bridge, SIM MUX, MPSS watchdog & hot-recovery, fixed USB RNDIS MAC, mDNS (`http://ufi.local`), and flash-wear protection.
- **Unified Responsive Web Console (13 Modules)**: Shadcn UI / Vercel Geist SPA with astronomical sunrise/sunset auto theme, Dashboard 24h schedule preview & process manager, roaming data hard-lock & LTE band locking, two-way SMS & call filter, `lpac v2.3.0` eUICC manager, multi-channel forwarder, Smart STA/AP WiFi, AdGuard Home DNS, on-demand Mihomo proxy cleaner + Secret Gist sync, Bilibili & Tieba daily check-in, pure-SVG market charts + SGOV ex-dividend alerts, low-cost AI frontier brief, Codex-style AI Agent (`ufi-agent`), and real-GPIO 7-color RGB LED engine.
