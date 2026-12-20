# Changelog

All notable changes to **UFI-410 Linux Console (`UFI-Manager`)** are documented here.
Releases are published automatically via `scripts/release.py` and `.github/workflows/release.yml`.

## [v1.1.0] - 2026-12-20

- 新增 Bilibili 多账号每日 65 经验与漫画自动签到；新增电脑本地零棒子负载全 13 模块横屏/竖屏脱敏界面截图生成器并集成至一键发版流；全面重构 README（居中 Hero + 明暗自适应顶图 + GitHub 原生 Mermaid 架构与发版图 + 29 张全界面画廊）

## [v1.0.0] - 2026-12-20

### Added
- **Complete MSM8916 / Qualcomm 410 Debian 12 Turnkey Platform**:
  - 9008 EDL Firehose & Fastboot flashing toolchains (`scripts/flash_debian_9008.py`, `prepare_debian_flash.py`, `provision_step1_base.py`) with Win11 HVCI-compatible USB driver repair (`fix_win11_usb_drivers.ps1`) and native WinUSB ADB bridge (`ufi_adb.py`).
  - Hardware SIM MUX (`ufi-sim-mux.sh`), MPSS 24/7 Watchdog & Hot-Recovery (`ufi-modem-recover.sh`), fixed USB RNDIS MAC + non-hijacking DHCP (`192.168.69.1`), mDNS (`http://ufi.local`), and flash-wear protection (`noatime,commit=60` + volatile RAM `journald`).
- **Shadcn UI / Vercel Geist Unified Responsive Web Console (13 Modules)**:
  - **Dashboard**: Real-time signal/RSRP/band, traffic, TSENS 5-sensor on-chip temperature, 24h upcoming script schedule preview, live service & process manager.
  - **Cellular & Roam Guard**: Roaming hard-lock (zero data leak for overseas SIMs like giffgaff), LTE FDD B1/B3/B5 band locking, manual carrier scan, APN presets, USSD (`*100#`), per-SIM monthly traffic quota guard.
  - **SMS & Call Center**: Two-way Chinese/UTF-8 SMS send/receive, auto-delete SIM cache, call auto-reject & logging (with clear UFI103_CT no-VoLTE hardware note).
  - **Multi-Channel Smart Forwarder**: SMTP (SSL/STARTTLS with HTML & CID image support), Webhook, PushPlus, Bark, Telegram, Feishu, DingTalk, ServerChan with SQLite exponential-backoff retry queue.
  - **eUICC / eSIM Manager**: Built-in `lpac v2.3.0` (isolated `libqmi 1.36`) to read EID/profiles and switch active eSIM profiles on removable eUICC cards (e.g. ECP/5ber/9eSIM).
  - **WiFi AP & Upstream STA**: Smart STA + 16s AP fallback + 2s Reset-button rescue, wcn36xx BMPS power-save disabled + HT20 SGI + DSCP TID-0 normalization.
  - **AdGuard Home DNS Center**: ARM64 native AdGuard Home (`*:53` coexisting with `dnsmasq port=0`), 100k+ anti-AD rules, RAM-only query log, encrypted DoH/DoT, local DNS rewrites, GFW proxy mirror fallback.
  - **Multi-Airport Proxy Subscription Cleaner**: Zero-idle-RAM on-demand Mihomo ARM64, 6-slot parallel delay/AI-unlock/Netflix/IP-purity probing with 36h SQLite cache, sticky `type: fallback` groups, local `/sub/clean.yaml` + GitHub Secret Gist auto-sync.
  - **Daily Auto Check-in**: Bilibili 65-EXP (2026 WBI + `buvid3`) and Baidu Tieba 2-stage all-forums check-in (`TiebaLite` `msign` + slow per-bar `sign`).
  - **Market Trends & AI Tech Frontier Brief**: Pure-code interactive Vector SVG charts (`7D/30D/90D`, hover crosshair, zero PNG/CPU overhead), zero-attachment pure HTML/CSS trend emails, Sina US + Binance Vision zero-429 direct feeds, extensible price alerts & SGOV monthly ex-dividend countdown, plus low-cost swappable-LLM AI/Tech RSS daily/3-day brief.
  - **Lightweight Codex-Style AI Agent (`ufi-agent`)**: Pure Python multi-provider LLM ops agent inside Web Terminal & SSH CLI supporting Model + Reasoning Effort (`off/low/medium/high`), China-only `direct_only` endpoints, 5 safe tools, `/compact`, and automatic `/opt/ufi-automations` Git snapshots & rollback.
  - **7-Color Smart RGB LED Status Engine**: Direct control of real `UFI103S_V02` RGB GPIOs (`22/21/20` -> `gpio534/533/532`, strictly avoiding `mmc0::` kernel panic), 9-tier priority rhythm state machine, night quiet-hours auto-off, and instant 3-pulse incoming SMS flash.
