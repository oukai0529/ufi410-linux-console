# Changelog

**English** | [简体中文](CHANGELOG.md) *(Bilingual Release Log / 中英双语变更日志)*

All notable changes to **UFI-410 Linux Console (`UFI-Manager`)** are documented here.
Releases are published automatically via `scripts/release.py` and `.github/workflows/release.yml`.

## [Unreleased]

- 修复外置 SIM 冷启动、重复复位与开关误报，分离 DNS 与识卡启动顺序，基带看门狗不再重启整机。附可选 ModemManager 1.20.4 源码补丁，用于 UIM 就绪但 DMS 报错 37 的情况。底层卡片未应答仍需单独排查。
- Verify the external SIM and radio after startup, cap power interventions, separate DNS startup from card detection and keep the modem watchdog from rebooting the host. Include an optional ModemManager 1.20.4 source patch for DMS error 37 with a ready UIM. A missing ATR still requires separate diagnosis.
- 清洗订阅移除独立 AI 组及八条站点分流规则。所有代理连接跟随 `🚀 节点选择`。保留局域网和国内直连、地区内故障切换、手动选点和服务检测。更新订阅后请重连。
- Removed the separate AI selector and eight service-specific rules. All proxied connections follow `🚀 节点选择`. Local and Chinese direct rules, regional failover, manual selection and service probes remain available. Refresh the subscription and reconnect.

## [v1.2.0] - 2026-12-25

- Add lightweight pure-frontend EN/ZH toggle (static/i18n.js, zero device overhead), 58 bilingual demo screenshots (29 EN + 29 ZH), hybrid zero-wear SIM stealth toggle (0.7s off / 5s on), QMI NAS roaming fallback, and dual-stack AdGuard Home host DNS sync / 新增纯前端轻量级中英双语切换（static/i18n.js，设备零额外开销）、58 张双语脱敏截图（29 EN + 29 ZH）、混合式零磨损 SIM 隐身开关（关闭 0.7s / 开启 5s）、QMI NAS 漫游兜底及 AdGuard Home 双栈本机 DNS 同步

## [v1.1.3] - 2026-12-21

- 解除启用 AdGuard Home 后的冷启动互等，限制网络及基带初始化时间，保留 USB 管理，短时域名冲突只延迟重试一次。
- 重复初始化时保持外置 SIM 选通。仅处理完整短信，收件与转发任务一起提交，再按设置删除卡内副本。改进断电后时钟回退、换卡和重复读取的去重判断。
- 固定 USB 两端地址，修复 ADB 重连。既有设备可单独更新 USB 脚本，操作见刷机与恢复指南。常规管理台升级无需重新刷机。
- 部署前校验完整上传，保留本机自动化文件。发布工具检查可达历史，个人规则留在本地。旧版源码历史及标签已重新生成，请从干净副本继续开发。应用安装附件保留原版本。

### English

- Removed the AdGuard Home boot deadlock, bounded network and modem initialization, preserved USB management and added a single delayed mDNS retry.
- Kept the external SIM selected. Wait for complete SMS and commit messages with delivery jobs before optional modem deletion. Handle clock resets, SIM changes and modem replays.
- Stabilized USB addresses and ADB reconnects. Existing systems can install the USB script separately as described in the recovery guide. Console upgrades do not require reflashing.
- Verify uploads before installation and preserve local automation files. Release checks now cover reachable history and keep private patterns local. Earlier source history and tags were regenerated. Use a fresh clone. The original application packages were retained.

## [v1.1.2] - 2026-12-20

- Add generic regex screenshot sanitizer & complete AI Agent handover checklists / 新增通用关键词正则截图脱敏层并完善全套交接文档规范

## [v1.1.1] - 2026-12-20

- Bilingual EN/ZH docs, neutral technical wording, compact ASCII architecture & sanitized demo screenshots / 新增全套中英双语文档、规范中性技术措辞、恢复紧凑架构图与脱敏示例截图

## [v1.1.0] - 2026-12-20

- **Multi-Account Bilibili Check-in**: Added support for unlimited secondary Bilibili accounts (`bili_extra_accounts`) for daily 65-EXP & Manga check-in with isolated redacted storage. / 新增 Bilibili 多账号每日 65 经验与漫画自动签到（凭据独立脱敏存储）。
- **Zero-Stick-Load Local UI Screenshot Pipeline**: Added `scripts/gen_docs_screenshots.py` (pure Python stdlib + local headless browser against mocked zero-PII data) generating 29 Desktop (`1440×900`) & Mobile (`390×844`) gallery PNGs automatically on every release. / 新增电脑本地零棒子负载全 13 模块横屏/竖屏脱敏界面截图生成器并集成至一键发版流。
- **Documentation & Showcase Overhaul**: Redesigned `README` with theme-adaptive hero preview, badge bar, and complete 13-module Desktop & Mobile screenshot gallery. / 重构 README 视觉排版并补充全部 13 模块横竖屏脱敏画廊。

## [v1.0.0] - 2026-12-20

### Added
- **Complete MSM8916 / Qualcomm 410 Debian 12 Turnkey Platform**:
  - 9008 EDL Firehose & Fastboot flashing toolchains (`scripts/flash_debian_9008.py`, `prepare_debian_flash.py`, `provision_step1_base.py`) with Win11 HVCI-compatible USB driver repair (`fix_win11_usb_drivers.ps1`) and native WinUSB ADB bridge (`ufi_adb.py`).
  - Hardware SIM MUX (`ufi-sim-mux.sh`), MPSS 24/7 Watchdog & Hot-Recovery (`ufi-modem-recover.sh`), fixed USB RNDIS MAC + non-hijacking DHCP (`192.168.69.1`), mDNS (`http://ufi.local`), and flash-wear protection (`noatime,commit=60` + volatile RAM `journald`).
- **Shadcn UI / Vercel Geist Unified Responsive Web Console (13 Modules)**:
  - **Dashboard**: Real-time signal/RSRP/band, traffic, TSENS 5-sensor on-chip temperature, 24h upcoming script schedule preview, live service & process manager.
  - **Cellular & Roam Guard**: Roaming hard-lock (zero cellular data consumption for roaming keep-alive SIMs), LTE FDD B1/B3/B5 band locking, manual carrier scan, APN presets, USSD (`*100#`), per-SIM monthly traffic quota guard.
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
