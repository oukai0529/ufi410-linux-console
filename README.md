<div align="center">

# UFI-410 Linux Console (`UFI-Manager`)

**English** | [简体中文](README_zh.md)

**Turn a Qualcomm Snapdragon 410 (`MSM8916`) 4G USB WiFi dongle into a 24/7 low-power Debian 12 personal communications hub, AdGuard Home DNS server, multi-subscription proxy cleaner, automation engine, and lightweight Codex-style AI Agent console.**

[![GitHub Release](https://img.shields.io/github/v/release/oukai0529/ufi410-linux-console?style=flat-square&color=10b981&label=Release)](https://github.com/oukai0529/ufi410-linux-console/releases)
[![Release CI](https://img.shields.io/github/actions/workflow/status/oukai0529/ufi410-linux-console/release.yml?style=flat-square&label=Auto%20Release)](https://github.com/oukai0529/ufi410-linux-console/actions/workflows/release.yml)
[![Platform](https://img.shields.io/badge/Platform-MSM8916%20Debian%2012%20ARM64-18181b?style=flat-square)](#hardware-compatibility--known-limitations)
[![Web UI](https://img.shields.io/badge/UI-Shadcn%20%2F%20Geist%20(EN%20%2F%20%E4%B8%AD%E6%96%87)-2563eb?style=flat-square)](#ui-gallery-all-13-modules--desktop--mobile)
[![Footprint](https://img.shields.io/badge/RAM%20RSS-~50%20MB%20Idle-f59e0b?style=flat-square)](#system-architecture)
[![License: MIT](https://img.shields.io/badge/License-MIT-6366f1?style=flat-square)](LICENSE)

<p>
  <a href="#ui-gallery-all-13-modules--desktop--mobile">UI Gallery</a> ·
  <a href="#system-architecture">Architecture</a> ·
  <a href="#core-features-13-modules">13 Modules</a> ·
  <a href="#hardware-compatibility--known-limitations">Hardware Limits</a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#local-auto-screenshot--release-pipeline">Auto Release</a> ·
  <a href="docs/en/USER_MANUAL.md">User Manual</a> ·
  <a href="docs/en/FLASH_AND_RECOVERY.md">Flashing & Rescue</a>
</p>

<br />

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/en/desktop/01_dash.png">
  <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/en/desktop/00_hero_light.png">
  <img alt="UFI-410 Linux Console Dashboard" src="docs/screenshots/en/desktop/01_dash.png" width="96%">
</picture>

<p><sub>Unified responsive <b>Shadcn UI / Vercel Geist</b> SPA (zero external frameworks/CDN) with an instant <b>EN / 中文</b> frontend toggle (`static/i18n.js`, zero dongle CPU overhead) and automatic astronomical sunrise/sunset theme switching. All 58 screenshots (29 EN + 29 ZH) are rendered locally on a PC with 100% fictional demo data.</sub></p>

</div>

---

## Documentation Index

| Document (EN) | Document (中文) | Description |
|---|---|---|
| **[README.md](README.md)** *(this page)* | **[README_zh.md](README_zh.md)** | Project overview, compact architecture, 13-module Desktop & Mobile gallery, hardware specs, quick start, and release pipeline |
| **[docs/en/FLASH_AND_RECOVERY.md](docs/en/FLASH_AND_RECOVERY.md)** | **[FLASH_AND_RECOVERY.md](FLASH_AND_RECOVERY.md)** | Full flashing & unbricking guide: EFS backup, Win11 HVCI USB driver fix, 9008 EDL / Fastboot Debian 12 install, firmware restore & recovery |
| **[docs/en/USER_MANUAL.md](docs/en/USER_MANUAL.md)** | **[USER_MANUAL.md](USER_MANUAL.md)** | Complete guide to all 13 console modules, roaming data guard, eUICC switching, forwarding, AdGuard Home, proxy cleaner, check-ins, SVG market charts, AI brief, Codex Agent & 7-color LED |
| **[docs/en/AGENT_DEV_GUIDE.md](docs/en/AGENT_DEV_GUIDE.md)** | **[AGENT_DEV_GUIDE.md](AGENT_DEV_GUIDE.md)** | Secondary development guide for AI Coding Agents (Codex / Claude Code / Antigravity): wireless HTTP ops API, `/opt/ufi-automations` hooks & services, lock & hardware safety rules |
| **[docs/en/HANDOVER.md](docs/en/HANDOVER.md)** | **[HANDOVER.md](HANDOVER.md)** | Hardware specification ledger, Linux 6.4 MSM8916 kernel pitfalls (do-not-regress list), and engineering handover state |
| **[docs/en/CHANGELOG.md](docs/en/CHANGELOG.md)** | **[CHANGELOG.md](CHANGELOG.md)** | Version history and release notes |

---

## System Architecture

```text
=======================================================================
Qualcomm Snapdragon 410 (MSM8916 · 4x A53 · 512MB RAM · 4GB eMMC)
Debian 12 Bookworm (aarch64 · Linux 6.4 · noatime · volatile journal)
=======================================================================
UFI-Manager Web Console (Python 3.11 + aiohttp · :80 · ~50MB RSS)
  ├─ Web UI     : Shadcn / Geist SPA (Zero CDN · EN/中文 Toggle)
  ├─ Cellular   : ModemManager + QMI + lpac eUICC + SIM radio control
  ├─ Forwarder  : SMTP (HTML/CID) / Webhook / Bark / TG / Feishu
  ├─ Wireless   : Smart Upstream STA + 16s AP Fallback + 2s Reset Key
  ├─ Net Stack  : AdGuard Home (:53 v4/v6) + On-Demand Mihomo (0MB)
  ├─ Automation : Multi-Bilibili + Tieba + SVG Market/SGOV + AI Brief
  ├─ AI Agent   : Lightweight Codex Web/CLI Agent + Git Auto-Snapshot
  └─ HW Guard   : TSENS 5-Sensor Thermal + MPSS Watchdog + 7-Color LED
-----------------------------------------------------------------------
Access : USB RNDIS (192.168.69.1) | LAN (http://ufi.local) | AP (.68.1)
Rescue : Native WinUSB ADB & Qualcomm 9008 EDL Firehose
=======================================================================
```

---

## UI Gallery (All 13 Modules · Desktop & Mobile)

> All **58 screenshots** (29 English + 29 Chinese) are generated locally on a PC by [`scripts/gen_docs_screenshots.py`](scripts/gen_docs_screenshots.py) using headless Chromium/Edge against the real frontend with 100% synthetic zero-PII mock APIs — **zero load on the dongle** and automatically refreshed on every release. The Web Console features a lightweight pure-frontend **`EN / 中文`** toggle (`static/i18n.js`, zero backend overhead; default `zh`).

### Featured Views (Desktop Landscape `1440×900`)

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/en/desktop/01_dash.png" alt="Dashboard Dark" />
      <br /><sub><b>01 · Dashboard (Dark)</b> — Signal, TSENS thermal, 24h schedule preview & live process manager</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/en/desktop/00_hero_light.png" alt="Dashboard Light" />
      <br /><sub><b>00 · Dashboard (Light)</b> — Zero-polling NOAA astronomical sunrise/sunset auto theme</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/en/desktop/11_intel_market.png" alt="Pure SVG Market & SGOV" />
      <br /><sub><b>11 · Pure-SVG Market & SGOV Ex-Div</b> — Zero-image interactive vector charts & alerts</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/en/desktop/12_term_agent.png" alt="Codex AI Agent" />
      <br /><sub><b>12 · Lightweight AI Agent (`Codex` Mode)</b> — Multi-model/effort hot-swap + Git rollback</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/en/desktop/09_sub.png" alt="Proxy Subscription Cleaner" />
      <br /><sub><b>09 · Proxy Subscription Cleaner</b> — On-demand Mihomo, AI unlock, IP purity & Secret Gist</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/en/desktop/10_checkin.png" alt="Daily Auto Check-in" />
      <br /><sub><b>10 · Daily Auto Check-in</b> — Multi-account Bilibili 65-EXP (WBI) & TiebaLite 2-stage sign-in</sub>
    </td>
  </tr>
</table>

<details>
<summary><b>Expand all 13 modules — Desktop Landscape (<code>1440×900</code> · 16 screenshots)</b></summary>
<br />
<table>
  <tr>
    <td width="50%" align="center"><img src="docs/screenshots/en/desktop/01_dash.png" alt="Dashboard" /><br /><sub><b>01 · Dashboard (Dark)</b></sub></td>
    <td width="50%" align="center"><img src="docs/screenshots/en/desktop/02_cell.png" alt="Cellular & Traffic" /><br /><sub><b>02 · Cellular & Traffic (SIM radio / Roam Guard / Band Lock / USSD)</b></sub></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="docs/screenshots/en/desktop/03_sms.png" alt="SMS Center" /><br /><sub><b>03 · SMS Center (Two-way UTF-8/Multipart SMS)</b></sub></td>
    <td width="50%" align="center"><img src="docs/screenshots/en/desktop/04_calls.png" alt="Call Filter & Log" /><br /><sub><b>04 · Call Auto-Reject & Log</b></sub></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="docs/screenshots/en/desktop/05_euicc.png" alt="eUICC / eSIM" /><br /><sub><b>05 · eUICC / eSIM Manager (lpac v2.3.0 Web Switching)</b></sub></td>
    <td width="50%" align="center"><img src="docs/screenshots/en/desktop/06_fwd.png" alt="Smart Forwarder" /><br /><sub><b>06 · Smart Multi-Channel Forwarder (SMTP / Webhook / Push)</b></sub></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="docs/screenshots/en/desktop/07_wifi.png" alt="WiFi & Hotspot" /><br /><sub><b>07 · WiFi & Hotspot (Smart Upstream STA + 16s AP Fallback)</b></sub></td>
    <td width="50%" align="center"><img src="docs/screenshots/en/desktop/08_dns.png" alt="AdGuard Home DNS" /><br /><sub><b>08 · AdGuard Home DNS (100k+ Rules + Dual-Stack + Local Rewrites)</b></sub></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="docs/screenshots/en/desktop/09_sub.png" alt="Proxy Sub Cleaner" /><br /><sub><b>09 · Proxy Subscription Cleaner (On-Demand Mihomo + Gist)</b></sub></td>
    <td width="50%" align="center"><img src="docs/screenshots/en/desktop/10_checkin.png" alt="Daily Auto Check-in" /><br /><sub><b>10 · Daily Auto Check-in (Multi-Bilibili + All-Tieba)</b></sub></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="docs/screenshots/en/desktop/11_intel_market.png" alt="Market & SGOV" /><br /><sub><b>11a · Market & AI Brief — Pure-SVG Trends & SGOV Ex-Div</b></sub></td>
    <td width="50%" align="center"><img src="docs/screenshots/en/desktop/11b_intel_news.png" alt="AI Frontier Brief" /><br /><sub><b>11b · Market & AI Brief — Low-Cost AI Frontier Digest</b></sub></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="docs/screenshots/en/desktop/12_term_agent.png" alt="AI Agent Codex" /><br /><sub><b>12a · AI Agent & Terminal — Codex Chat & Auto Git Snapshots</b></sub></td>
    <td width="50%" align="center"><img src="docs/screenshots/en/desktop/12b_term_shell.png" alt="Root Web Shell" /><br /><sub><b>12b · AI Agent & Terminal — Browser Root Shell</b></sub></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="docs/screenshots/en/desktop/13_sys.png" alt="System Toolbox & RGB LED" /><br /><sub><b>13 · System Toolbox (TSENS Thermal / 7-Color RGB LED / Rescue)</b></sub></td>
    <td width="50%" align="center"><img src="docs/screenshots/en/desktop/00_hero_light.png" alt="Light Theme" /><br /><sub><b>00 · Light Theme (Anti-Force-Dark Mobile Compatibility)</b></sub></td>
  </tr>
</table>
</details>

<details>
<summary><b>Expand all 13 modules — Mobile Portrait (<code>390×844</code> · 13 screenshots)</b></summary>
<br />
<table>
  <tr>
    <td width="33%" align="center"><img src="docs/screenshots/en/mobile/01_dash.png" width="240" alt="Mobile Dashboard" /><br /><sub><b>01 · Dashboard</b></sub></td>
    <td width="33%" align="center"><img src="docs/screenshots/en/mobile/02_cell.png" width="240" alt="Mobile Cellular" /><br /><sub><b>02 · Cellular & Traffic</b></sub></td>
    <td width="33%" align="center"><img src="docs/screenshots/en/mobile/03_sms.png" width="240" alt="Mobile SMS" /><br /><sub><b>03 · SMS Center</b></sub></td>
  </tr>
  <tr>
    <td width="33%" align="center"><img src="docs/screenshots/en/mobile/04_calls.png" width="240" alt="Mobile Calls" /><br /><sub><b>04 · Call Filter</b></sub></td>
    <td width="33%" align="center"><img src="docs/screenshots/en/mobile/05_euicc.png" width="240" alt="Mobile eUICC" /><br /><sub><b>05 · eUICC / eSIM</b></sub></td>
    <td width="33%" align="center"><img src="docs/screenshots/en/mobile/06_fwd.png" width="240" alt="Mobile Forwarder" /><br /><sub><b>06 · Smart Forwarder</b></sub></td>
  </tr>
  <tr>
    <td width="33%" align="center"><img src="docs/screenshots/en/mobile/07_wifi.png" width="240" alt="Mobile WiFi" /><br /><sub><b>07 · WiFi & Hotspot</b></sub></td>
    <td width="33%" align="center"><img src="docs/screenshots/en/mobile/08_dns.png" width="240" alt="Mobile DNS" /><br /><sub><b>08 · AdGuard DNS</b></sub></td>
    <td width="33%" align="center"><img src="docs/screenshots/en/mobile/09_sub.png" width="240" alt="Mobile Sub Cleaner" /><br /><sub><b>09 · Sub Cleaner</b></sub></td>
  </tr>
  <tr>
    <td width="33%" align="center"><img src="docs/screenshots/en/mobile/10_checkin.png" width="240" alt="Mobile Check-in" /><br /><sub><b>10 · Auto Check-in</b></sub></td>
    <td width="33%" align="center"><img src="docs/screenshots/en/mobile/11_intel_market.png" width="240" alt="Mobile Market" /><br /><sub><b>11 · Market & AI Brief</b></sub></td>
    <td width="33%" align="center"><img src="docs/screenshots/en/mobile/12_term_agent.png" width="240" alt="Mobile AI Agent" /><br /><sub><b>12 · AI Agent & Shell</b></sub></td>
  </tr>
  <tr>
    <td width="33%" align="center"><img src="docs/screenshots/en/mobile/13_sys.png" width="240" alt="Mobile Toolbox" /><br /><sub><b>13 · System Toolbox</b></sub></td>
    <td width="33%" align="center"><sub><i>Single Unified DOM<br />Zero Horizontal Overflow</i></sub></td>
    <td width="33%" align="center"><sub><i>100% Lucide Monochrome SVG<br />Auto Sunrise/Sunset Theme</i></sub></td>
  </tr>
</table>
</details>

---

## Core Features (13 Modules)

| Group | Module | Key Capabilities |
|---|---|---|
| **Overview** | **01 · Dashboard** | Real-time cellular RSRP/SINR/band, 5-sensor on-chip TSENS thermal telemetry, RAM/ZRAM/eMMC bars, **upcoming 12h/24h/48h task schedule preview**, and **live service & top-process manager** |
| **Cellular** | **02 · Cellular & Traffic** | **SIM radio control** (low power at runtime, disabled across cold boots), Slot 1 diagnostics with bounded recovery, **roaming data hard-lock**, permanent ICCID blocklist, LTE FDD `B1/B3/B5` band lock, manual scan, APN presets, USSD (`*100#`), quota cutoff |
| **Cellular** | **03 · SMS Center** | Two-way UTF-8 & multipart SMS send/receive directly from the browser, SQLite deduplication, auto-purge SIM SMS storage to prevent full-SIM rejection |
| **Cellular** | **04 · Call Filter & Log** | Automatic call rejection with caller-ID logging and forwarding (compatible with CSFB-capable networks; includes hardware no-VoLTE notes & carrier missed-call SMS fallback) |
| **Cellular** | **05 · eUICC / eSIM** | Bundled isolated `lpac v2.3.0` + `libqmi 1.36` to inspect GSMA SGP.22 removable eUICC card EID/profiles and switch active eSIM profiles directly from the web UI |
| **Network** | **06 · Smart Forwarder** | Multi-account **SMTP** (SSL 465 / STARTTLS 587 with HTML & inline CID support), custom Webhooks, PushPlus, Bark, Telegram, Feishu, DingTalk, ServerChan; regex filters + SQLite exponential-backoff retry queue |
| **Network** | **07 · WiFi & Hotspot** | Single-radio orchestration: connects to upstream 2.4GHz WiFi (`http://ufi.local`) for zero-cellular-cost operation, tries the `UFI-410-Manager` AP if the 16s startup poll fails. Hold Reset for 2–3 seconds once the console is running to switch to AP mode |
| **Enhancement** | **08 · AdGuard Home DNS** | Native ARM64 **AdGuard Home** on Port 53 dual-stack IPv4/IPv6 (coexisting cleanly with `dnsmasq` DHCP via `port=0`), host DNS sync, LAN client detection banner, 100k+ filter rules, encrypted DoH/DoT, RAM-only query logs & local rewrites |
| **Enhancement** | **09 · Proxy Sub Cleaner** | On-demand ARM64 **Mihomo** with multi-subscription quota tracking, latency and service checks, and 36-hour IP rating cache. All proxied traffic follows `🚀 节点选择` for regional failover or manual selection. Syncs to GitHub Secret Gist and `/sub/clean.yaml` |
| **Enhancement** | **10 · Daily Auto Check-in** | **Multi-account Bilibili daily 65-EXP** (primary + unlimited secondary accounts via 2026 WBI + `buvid3` for login/watch/share/coin/manga) + **Baidu Tieba 2-stage check-in** (`TiebaLite` `msign` + slow per-forum fallback), sharing flock & cellular-mode silence guard |
| **Enhancement** | **11 · Market & AI Brief** | **Pure-SVG Market & SGOV Ex-Div**: zero-image interactive SVG curves (`7D/30D/90D`) + pure HTML/CSS trend emails, rate-limit-free multi-source feeds (`QQQM/SPYM/BTC/ETH/SGOV`) & extensible alerts; **AI Frontier Brief**: curated RSS aggregation summarized by low-cost swappable LLMs (`24h/72h`) |
| **Ops & Dev** | **12 · AI Agent & Terminal** | Pure-Python Codex-style ops agent (0 MB idle, zero Node.js) in Web UI & SSH (`ufi-agent`): multi-provider API hot-swap, `direct_only` mainland-endpoint guard, model & reasoning-effort selector (`off/low/medium/high`), 5 safe tools, `/compact`, automatic `/opt/ufi-automations` Git snapshots & rollback + raw Root Web Shell |
| **Ops & Dev** | **13 · System Toolbox** | TSENS closed-loop dynamic CPU thermal governor, rate-limited modem recovery without rebooting the DNS server, eMMC wear protection, AT console, 1-click Fastboot reboot, and **7-color 9-tier RGB LED state machine** driving real `UFI103S_V02` GPIOs (`22/21/20`) with quiet-hours & 3-pulse SMS alert |

---

## Hardware Compatibility & Known Limitations

### Verified Hardware

| Board Model | SoC / RAM / Flash | Status | Notes |
|---|---|---|---|
| **`UFI103S_V02`** *(primary target)* | MSM8916 / 512MB / 4GB | **Tested on hardware** | SIM MUX `GPIO 0-3` (`gpio514=1` external slot), RGB LED `GPIO 22/21/20` (`gpio534/533/532`) |
| **`UFI001C` (`thwc,ufi001c`)** | MSM8916 / 512MB / 4GB | **High Compatibility** | Nearly identical pinout; `system_ctl.py` auto-falls back to sysfs LEDs if DTB binds LED GPIOs |
| **`UZ801` / OpenStick 410 boards** | MSM8916 / 512MB / 4GB | **Software Compatible** | Adjust SIM MUX GPIO in `ufi-sim-mux.sh` and LED GPIO mapping per board schematic |

### Hardware Specifications & Known Limitations

> **SIM compatibility.** Some 410 dongles may have electrical compatibility issues with certain SIM cards. Software cannot guarantee reliable detection for every combination. Check the [SIM diagnostics](docs/en/USER_MANUAL.md#sim-detection) before attempting recovery.

1. **No VoLTE / IMS Voice Firmware**: The stock modem firmware (`UFI103_CT`) supports legacy 2G/3G CSFB voice only. On LTE-only SIMs where 2G/3G CSFB is retired, incoming voice signaling cannot reach the modem (CSFB-capable networks still trigger automatic call rejection & logging).
2. **LTE RF Front-End & SISO Throughput**: `UFI103S_V02` implements FDD **`B1 / B3 / B5`** with a single **`1×1 SISO`** antenna (no TDD B38–B41 filters, no carrier aggregation). Uncongested throughput reaches `~16–22 Mbps` DL / `~30 Mbps` UL; peak-hour single-carrier FDD downlink congestion can be mitigated via built-in band locking (`B1/B3/B5`).
3. **Single-Radio 2.4GHz WiFi (`WCN3620`)**: Mainline Linux `wcn36xx` does not support concurrent AP+STA operation. Managed automatically via **Smart STA + 16s AP fallback + 2s Reset key rescue**.
4. **No Battery (RTC Lost on Power-Off)**: Time is automatically recovered via **NTP + HTTP Date + Cellular NITZ** with retroactive correction of early boot `1970` timestamps.
5. **Digital On/Off RGB LEDs**: RGB LEDs are wired to digital GPIOs (supporting 7 color combinations and multi-rhythm blinking patterns, without hardware PWM dimming).
6. **Three Strict MSM8916 Linux 6.4 Safety Boundaries (Never Violate)**:
   - Never touch `/sys/class/leds/mmc0::/*` (triggers immediate kernel panic).
   - Never read QFPROM secure rows `0x0005c000+0x00..0xBF` (triggers TrustZone XPU reset; TSENS reads only `0xD0..0xD7` and `0xEF`).
   - Never dump `/sys/kernel/debug/regmap/0-00/registers` (trips PM8916 PON/WDOG registers).

---

## Quick Start

### 1. Fresh Hardware Flashing (First Time)
Follow **[docs/en/FLASH_AND_RECOVERY.md](docs/en/FLASH_AND_RECOVERY.md)** (always back up your device's unique `modemst1` / `modemst2` / `fsg` EFS partitions first).

### 2. Deploy or Upgrade `UFI-Manager` on Debian 12
Connect the dongle via USB (`192.168.69.1` SSH reachable):

```bash
git clone https://github.com/oukai0529/ufi410-linux-console.git
cd ufi410-linux-console

# Verify SSH key/host in scripts/deploy_ufi_manager.py, then stream-deploy:
python scripts/deploy_ufi_manager.py
```

Open `http://192.168.69.1` (USB) or `http://ufi.local` (LAN). Default credentials: **`admin`** / **`admin123`** (change immediately under System Toolbox).

---

**Access and upgrades.** If local name resolution times out, use the IPv4 address assigned by your router. Console upgrades do not require reflashing. For drifting USB addresses see the [separate USB update procedure](FLASH_AND_RECOVERY.md). Historical source and tags were sanitized. Save local work and start from a fresh clone if you have an older checkout.

## Local Auto-Screenshot & Release Pipeline

All screenshot generation, secret scanning, packaging, and cloud release orchestration run **strictly on your local PC** (zero load on the dongle):

```text
1. Edit code & verify on device        -> python scripts/deploy_ufi_manager.py
2. Local 58-shot bilingual UI capture -> python scripts/gen_docs_screenshots.py
3. Dual-pass secret & 2 MB file audit  -> blocks keys / cookies / PII / binaries
4. Bump VERSION + CHANGELOG + Commit   -> annotated tag vX.Y.Z on clean `main`
5. Push `main` & tag via local PAT     -> GitHub Actions builds & publishes Release
```

### Command Reference

```bash
# Refresh all 58 bilingual Desktop & Mobile demo screenshots locally (~25s, zero stick load)
python scripts/gen_docs_screenshots.py

# Run zero-secret & file-size hygiene audit only
python -m unittest discover -s tests -v
python scripts/release.py --check --history

# Full automated minor release (auto-screenshots -> audit -> bump -> commit -> tag -> push -> GitHub Release)
python scripts/release.py --bump minor --notes "EN summary / 中文摘要" --push

# Fast backend-only patch release (skip regenerating UI screenshots)
python scripts/release.py --bump patch --notes "EN fix / 中文修复说明" --skip-screenshots --push
```

> **Pre-release checks**. The script checks current tracked text files, including itself, and enforces a 2 MB file limit. Keep private patterns only in the gitignored `build/keys/release_private_patterns.json` using `[["description", "regular expression", false]]`. The last field controls case-insensitive matching. Review changes, images and history manually. Older commits and tags can retain sensitive text removed from the current revision.

---

## Repository Structure

```text
├── README.md / README_zh.md            # Bilingual project homepages (EN / 中文)
├── docs/en/                            # Full English documentation set
├── docs/screenshots/{desktop,mobile}/    # 29 Chinese zero-PII UI screenshots
├── docs/screenshots/en/{desktop,mobile}/ # 29 English zero-PII UI screenshots
├── USER_MANUAL.md / FLASH_AND_RECOVERY.md / AGENT_DEV_GUIDE.md / HANDOVER.md
├── VERSION / CHANGELOG.md / LICENSE    # SemVer, release log & MIT License
├── .github/workflows/release.yml       # GitHub Actions CI audit & Release builder
├── scripts/                            # Host PC deployment, flashing, screenshot & release tools
└── ufi-manager/                        # On-device Python 3.11 + aiohttp console & systemd units
```

---

## Acknowledgments

Built on the shoulders of great open-source projects: OpenStick / `msm8916-mainline`, `bkerler/edl`, `estkme-group/lpac`, AdGuard Home, Mihomo (`MetaCubeX`), `zzc10086/TiebaLite`, FlClash, and the Shadcn UI / Vercel Geist design system.
