# Changelog

[简体中文](../../CHANGELOG.md) | **English**

All notable changes to **UFI-410 Linux Console (`UFI-Manager`)** are documented here.
Releases are published automatically via `scripts/release.py` and `.github/workflows/release.yml`.

## [Unreleased]

- Fixed a cold boot deadlock with AdGuard Home enabled. Bounded modem and network startup, restored timely AP fallback, and preserved USB DHCP when AP startup fails.
- Preserved external SIM selection across repeated initialization and added a single delayed retry for transient mDNS name conflicts.
- Commit incoming SMS and delivery jobs in one durable SQLite transaction before modem deletion. Added regression tests for startup, fallback and write failures.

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
