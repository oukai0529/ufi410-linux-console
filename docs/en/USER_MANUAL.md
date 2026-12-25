# UFI-410 Linux Console User Manual (`USER_MANUAL.md`)

[简体中文](../../USER_MANUAL.md) | **English**

> Complete operational guide covering all 13 modules of **UFI-Manager**, physical keys, 7-color RGB LED status codes, CLI tools, and day-to-day maintenance. *(Note: The on-device Web Console interface itself is kept Chinese-only to conserve eMMC space on the 4 GB device.)*

---

## Table of Contents
1. [Access Methods & Initial Login](#1-access-methods--initial-login)
2. [Dashboard, Task Schedule Preview & Process Manager](#2-dashboard-task-schedule-preview--process-manager)
3. [Cellular Network, Roaming Data Hard-Lock & Band Locking](#3-cellular-network-roaming-data-hard-lock--band-locking)
4. [SMS Center & Call Filtering](#4-sms-center--call-filtering)
5. [eUICC / eSIM Profile Switching](#5-euicc--esim-profile-switching)
6. [Smart Multi-Channel Forwarder](#6-smart-multi-channel-forwarder)
7. [WiFi Hotspot & Upstream STA Mode](#7-wifi-hotspot--upstream-sta-mode)
8. [AdGuard Home DNS Ad-Blocking & Anti-Poisoning](#8-adguard-home-dns-ad-blocking--anti-poisoning)
9. [Multi-Subscription Proxy Cleaner & GitHub Secret Gist Sync](#9-multi-subscription-proxy-cleaner--github-secret-gist-sync)
10. [Daily Auto Check-in (Bilibili Multi-Account & Baidu Tieba)](#10-daily-auto-check-in-bilibili-multi-account--baidu-tieba)
11. [Pure-SVG Market Trends, Alerts & SGOV Ex-Dividend Monitor](#11-pure-svg-market-trends-alerts--sgov-ex-dividend-monitor)
12. [Low-Cost AI Tech Frontier Brief](#12-low-cost-ai-tech-frontier-brief)
13. [AI Agent (`Codex` Mode) & Remote Root Terminal](#13-ai-agent-codex-mode--remote-root-terminal)
14. [System Toolbox, 7-Color RGB LED Signals & Physical Reset Key](#14-system-toolbox-7-color-rgb-led-signals--physical-reset-key)
15. [Power Supply, Flash Longevity & FAQ](#15-power-supply-flash-longevity--faq)

---

## 1. Access Methods & Initial Login

| Connection Mode | Web Console URL | SSH Access | Best For |
|---|---|---|---|
| **USB to PC (RNDIS)** | `http://192.168.69.1` | `ssh root@192.168.69.1` | Debugging, code deployment (never hijacks host internet) |
| **Upstream LAN WiFi (Recommended)** | `http://ufi.local` (or DHCP IP) | `ssh root@ufi.local` | 24/7 operation on a 5V 1A adapter with zero SIM data usage |
| **Onboard WiFi Hotspot (AP)** | `http://192.168.68.1` | `ssh root@192.168.68.1` | Initial setup, mobile 4G hotspot use, network recovery |

- **Default AP**: SSID `UFI-410-Manager` / Password `ufi12345678` (2.4GHz Ch 11).
- **Default Web Login**: `admin` / `admin123` (change immediately in **System Toolbox**).
- **Automatic Theme**: Supports `Auto (NOAA local sunrise/sunset)` / `Light` / `Dark` calculated purely in the browser (zero network traffic, zero device load).

---

## 2. Dashboard, Task Schedule Preview & Process Manager

- **Top KPIs**: Registered carrier, signal quality (RSRP / SINR / LTE band), monthly cellular traffic & live speed, SMS/call counts & forwarding queue status.
- **Hardware & Thermal Telemetry**: Live 5-sensor MSM8916 TSENS chip temperature (CPU + Modem), RAM + ZRAM, eMMC remaining capacity, plus one-click clock sync & cache cleanup.
- **Upcoming Schedule Preview (`12h / 24h / 48h`)**: Chronological countdown of every upcoming automated task (proxy cleaning slots, Tieba/Bilibili check-ins, market report & alert polling, AI frontier brief, SQLite maintenance, heartbeat, scheduled reboot), automatically tagging tasks muted under cellular/hotspot mode.
- **Live Service & Process Manager**: Displays live status of the 5 on-demand engines, safe restart/start/stop controls for whitelisted systemd units (`ssh` and `NetworkManager` are stop-locked against accidental lockout), and top-12 processes sorted by memory/CPU.

---

## 3. Cellular Network, Roaming Data Hard-Lock & Band Locking

<a id="sim-detection"></a>

### External SIM detection and radio control

Some 410 dongles may have electrical compatibility issues with certain SIM cards. Check the external slot status first, then check cellular network registration. A registration failure alone does not establish an electrical fault.

- Switching off disconnects mobile data, puts the radio in low power and inhibits modem startup on subsequent boots. After switching on, check the SIM, registration and data connection separately.
- **Redetect SIM** restarts ModemManager only. Dashboard refreshes never reset the card. The worker can reprobe a stale modem service once when the external card is ready. Avoid repeated toggles and MPSS resets.
- Slot 1 is the external slot. An unused Slot 2 can report a separate error. Missing, initializing, locked or unknown cards are left alone. A powered-down slot gets an ON request only. A persistent missing ATR or possible removal permits at most one automatic OFF/ON pair per boot during initialization. If readback still shows power-down, one ON-only follow-up is allowed after at least two minutes.
- For persistent absence or no response, arrange alternate DNS or a hotspot, let writes finish, then unplug before checking orientation, frame alignment and contacts. Avoid hot swapping, shims and force. Verify any requested PIN or PUK before trying it.
- Inspect `sim-health` events and the last 12 sanitized initialization summaries in `/var/lib/ufi-manager/sim-startup.log`. Use `uptime`, `elapsed` and entry order before clock sync. A slot error alone says nothing about carrier acceptance.

- **Roaming Data Hard-Lock (Recommended Always On)**:
  - Checks registration about every five seconds. When roaming is detected, the guard blocks dialing and disconnects active data bearers. Carrier billing rules still apply.
  - Supports a **permanent ICCID data-blocklist** to prevent any cellular data traffic regardless of home/roaming status.
- **LTE Band Locking (`B1 / B3 / B5`)**: Lock preferred FDD bands (`B1 2100 MHz`, `B3 1800 MHz`, `B5 850 MHz`) under congested cell conditions or weak indoor coverage.
- **USSD Queries**: Send carrier USSD codes (e.g., `*100#`, `*#21#`) directly over signaling with zero cellular data usage.
- **Per-SIM Monthly Quota Cutoff**: Tracks monthly usage per ICCID and disconnects cellular data automatically upon reaching your configured threshold.

---

## 4. SMS Center & Call Filtering

- **Two-Way SMS**: Read history, compose & send UTF-8 / multipart SMS directly from the browser, and trigger manual SIM sync.
- **SIM Storage Auto-Purge**: Deletes messages from the SIM card immediately after SQLite persistence to prevent full-SIM rejection (typical SIM capacity is only 20–30 entries).
- **Call Auto-Reject & Logging**: On CSFB-capable networks, incoming calls are automatically rejected, logged, and forwarded. On LTE-only SIMs (due to the stock `UFI103_CT` firmware lacking VoLTE/IMS), enable carrier missed-call SMS alerts so missed calls arrive via the SMS forwarder.

---

## 5. eUICC / eSIM Profile Switching

Insert any GSMA SGP.22 compliant removable eUICC card (e.g., ECP, 5ber, 9eSIM, ESTK):
1. Open **eUICC / eSIM** — bundled `lpac v2.3.0` (isolated `libqmi 1.36`) reads card EID, free memory, and installed eSIM profiles over QMI UIM without needing a phone.
2. Click **Enable** beside any profile to switch and refresh modem registration.
3. For downloading/deleting new eSIM QR codes, provision profiles on an Android device (e.g., EasyEUICC) and reinsert the card for long-term headless operation.

---

## 6. Smart Multi-Channel Forwarder

- **Channels**: Multi-account **SMTP** (SSL 465 / STARTTLS 587 with presets for QQ, 163, Gmail — use app-specific passwords/auth codes, not account login passwords), custom **Webhooks** (`{{sender}}` / `{{content}}` / `{{time}}` templates), **PushPlus**, **Bark**, **Telegram Bot**, **Feishu**, **DingTalk**, and **ServerChan**.
- **Routing Rules**: Filter by event type (`sms_in`, `call_in`, `boot`, `sim_change`, `quota_alert`, `thermal_alert`), sender pattern, and include/exclude keywords (supports `re:` regex).
- **Multipart messages and recovery.** Processing waits for the complete SMS. With deduplication enabled, the SIM, sender, content and network timestamp identify replays. Without a reliable timestamp the local receive window applies, so later repeats are possible.

- **Offline Retry Queue**: Unreachable deliveries persist in SQLite and retry automatically with exponential backoff once connectivity returns.

---

## 7. WiFi Hotspot & Upstream STA Mode

- **Smart STA + 16s AP Fallback (Recommended)**:
  1. Connect to `UFI-410-Manager` (or USB `192.168.69.1`), scan 2.4GHz networks under **WiFi & Hotspot**, and save your upstream router credentials.
  2. The single radio stops broadcasting its AP once connected. Join the same router and open **`http://ufi.local`**. If name resolution fails, use the dongle's IPv4 address from the router's client list. Disable mobile data to prevent cellular traffic.
  3. When saved WiFi is unavailable, the network script polls for about 16 seconds before attempting AP fallback. Total time from power-on also includes system and modem startup.
- **Pure 4G Hotspot Mode**: Switch to AP mode and enable cellular data on the Dashboard when using the dongle as a portable 4G WiFi hotspot.

---

## 8. AdGuard Home DNS Ad-Blocking & Anti-Poisoning

- Native ARM64 **AdGuard Home** listens on Port 53 (coexisting cleanly with `dnsmasq` DHCP via `port=0`), preloaded with 100k+ filter rules and encrypted DoH/DoT upstreams. Query logs remain strictly in RAM (`file_enabled: false`, ~45–55 MB RSS total).
- **LAN-Wide Deployment**: Point your main router's LAN DHCP Primary DNS to the dongle's LAN IP (shown on the DNS KPI card), with a public fallback Secondary DNS (e.g., `223.5.5.5` or `1.1.1.1`).
- **Local Rewrites & Proxy Fallback**: Customize LAN hostnames (e.g., `nas.lan`); `ufi.local` / `ufi.lan` / `ufi.home` stay dynamically synced. Overseas blocklists automatically borrow a live proxy node when direct download is blocked.

---

## 9. Multi-Subscription Proxy Cleaner & GitHub Secret Gist Sync

1. Add one or more Clash / FlClash / Base64 subscription URLs (quota & expiry headers are parsed automatically).
2. Optional: Configure a GitHub **Secret Gist** (`clean.yaml`) + a `gist`-scoped PAT (stored only in local SQLite) for remote syncing, or subscribe directly on LAN via `http://ufi.local/sub/clean.yaml`.
3. **Run the cleaner**. Mihomo runs on demand with six probe slots. The cleaner tests latency and service availability and caches exit IP ratings for 36 hours. Results for Gemini, ChatGPT, Claude and other services inform node labels, ranking and fallback eligibility. It builds regional groups, syncs to Gist through a working node and stops Mihomo.
4. **Choose an exit in your client**. Refresh the subscription, enable rule mode and choose a region under `🚀 节点选择`. Close existing connections and reopen the sites after switching.
   - Choose `🇺🇸 美国-稳连` for automatic failover within the US group.
   - Choose `🇯🇵 日本-手动`, then select a specific node inside that group. All new proxied connections, including AI services, use that node.
   - Local and Chinese destinations retain their default direct rules. Custom direct and block rules still apply. Any proxy targets in custom rules follow the main selector. Client-side overrides can change the result.

---

## 10. Daily Auto Check-in (Bilibili Multi-Account & Baidu Tieba)

- **Bilibili (Primary + Unlimited Secondary Accounts)**: Paste full `Cookie:` header or `SESSDATA` + `bili_jct`. Add extra accounts under **Additional Accounts**; all credentials stay redacted in local SQLite. Runs daily at `07:35` (2026 WBI + `buvid3`) for login (+5), video watch (+5), share (+5), configurable 0–5 coins (+50), and optional manga/live check-in across all configured accounts.
- **Baidu Tieba (TiebaLite 2-Stage Engine)**: Provide `BDUSS` (required) and `STOKEN` (optional). Runs daily at `07:30`: stage 1 calls official batch `msign`, stage 2 paginates all remaining forums and signs sequentially with randomized delay and single retry.
- Both share `/tmp/ufi-heavy.lock` and cellular-mode silence protection, pushing summary reports and cookie-expiry alerts via the forwarder.

---

## 11. Pure-SVG Market Trends, Alerts & SGOV Ex-Dividend Monitor

- **Zero-Image Rendering**: Browser renders interactive pure-code Vector SVG (`7D / 30D / 90D` toggle + hover/touch crosshair); emails use pure HTML/CSS trend charts with zero image attachments and zero Pillow RAM/eMMC overhead.
- **Direct Multi-Source Feeds**: US equities/ETFs (`QQQM`, `SPYM`, `SGOV`) via Sina US daily K-line and crypto (`BTC-USD`, `ETH-USD`) via Binance Vision (Yahoo + temporary proxy fallback).
- **Agent-Friendly JSON Config (`/opt/ufi-automations/config/market_watch.json`)**: Supports `below`, `above`, `pct_drop`, and `pct_rise` alerts with anti-spam `cooldown_hours`, plus `dividend_watch` tracking `SGOV` monthly ex-dividend dates (T-3, T-1, and ex-date notifications). Default daily report at `08:10`, silent alert checks every `30` minutes.

---

## 12. Low-Cost AI Tech Frontier Brief

- Aggregates high-signal feeds configured in `/opt/ufi-automations/config/news_feeds.json` (OpenAI, Google DeepMind, Hugging Face, MIT Tech Review AI, Hacker News, Ars Technica), with automatic temporary proxy fallback if blocked.
- Deduplicates and trims locally to Top 18 items (~1.0k–1.6k input tokens per run) before summarizing via any swappable low-cost LLM (DeepSeek by default). Supports `24h` or `72h` windows, scheduled daily at `08:15`.

---

## 13. AI Agent (`Codex` Mode) & Remote Root Terminal

1. **`AI Agent (Codex)`**: Switch providers, models, and reasoning effort (`off / low / medium / high`) live; equips 5 safe tools (`run_shell`, `read_file`, `edit_file`, `write_file`, `list_dir`) obeying all MSM8916 safety rules, auto-commits `/opt/ufi-automations` Git snapshots with 1-click rollback, and supports `/compact`. Also available over SSH via `ufi-agent "your instruction"` or interactive REPL.
2. **`Raw Root Shell`**: Persistent-`cwd` browser root terminal for wireless maintenance without unplugging the dongle.
3. **`AI Providers & Keys`**: Manage OpenAI-compatible endpoints, fetch live `/models`, swap API keys anytime, and enable **`direct_only`** for mainland-IP-restricted relays.

---

## 14. System Toolbox, 7-Color RGB LED Signals & Physical Reset Key

### RGB LED Priority State Machine (`UFI103S_V02` Digital GPIO 22/21/20)

| Priority | Pattern | Meaning |
|---|---|---|
| 1 (Highest) | Red fast flash (`0.14s`) | Thermal alert (`>= 70°C`, overrides quiet hours) |
| 2 | Off | Night quiet hours (default `23:30–07:00`, configurable) |
| 3 | Yellow slow flash (`0.7s`) | No SIM or modem hot-recovery in progress |
| 4 | Red/Blue alternating (`0.38s`) | Forwarder retry queue pending |
| 5 | Purple double-pulse (`lub-dub`) | Background job active (AI Agent / Sub Cleaner / Check-in / Brief) |
| 6 | Solid Purple | Roaming data hard-lock actively guarding SIM |
| 7 | Solid Green *(or 4s subtle beacon)* | Healthy on upstream LAN WiFi |
| 8 | Solid Cyan | Active 4G cellular hotspot mode |
| 9 | Blue slow flash (`0.9s`) | Local management AP standby (offline) |
| Transient | Cyan 3-pulse flash (`1.2s`) | Incoming SMS notification (muted during quiet hours) |

### Physical Reset Button
- **Hold for 2–3 seconds and release after the manager starts** to save AP mode. Connect to the hotspot and open `http://192.168.68.1`. Select Smart mode again to resume automatic upstream connections. **Holding for 8 seconds resets both the web and AP passwords.**
- **Hold while plugging into PC USB for 3 seconds**: Enters Qualcomm **9008 EDL** or **Fastboot** mode.

---

## 15. Power Supply, Flash Longevity & FAQ

- **Power Supply**: Peak draw is ~5V 0.6–0.8A; use a quality regulated **5V 1A or 5V 2A USB-A adapter** to protect the SIM slot and SoC from ripple/surges.
- **LEDs and power**. In Smart mode, green indicates an upstream WiFi default route. Writes may still be in progress. The LED may appear pale blue until the manager takes control. If the console is still unavailable after two minutes, check USB, LAN and startup jobs using the [troubleshooting guide](FLASH_AND_RECOVERY.md).
- **Changing power sources**. Wait for saves, updates and flashing to finish. Run `sync` in the web terminal or over SSH, wait for it to return, then disconnect promptly. For an orderly shutdown, run `systemctl poweroff` over SSH and allow time for shutdown before unplugging. This device has no battery. New writes after a sync can still be lost.
- **Power-loss safeguards**. The ext4 journal helps recover the filesystem. `noatime,commit=60` and volatile logs reduce writes. SQLite uses WAL with `synchronous=FULL` for settings, SMS and the delivery queue. Each incoming message and its matched deliveries commit together before optional modem deletion. Frequent traffic samples retain `NORMAL` and may lose recent increments. Power loss after an external delivery but before local acknowledgment can cause duplicate notifications on retry.
- **Host VPN/TUN Blocking `192.168.69.1`**: Bypass `192.168.69.0/24`, `192.168.68.0/24`, and `ufi.local` in your host proxy client, or pass `--noproxy '*'` with `curl`.
- **Reset Forgotten Web Password** (via USB SSH or `ufi_adb.py shell`):
  ```bash
  python3 -c 'import sys; sys.path.insert(0,"/opt/ufi-manager"); from db import Database, hash_password; Database().set_setting("web_password_hash", hash_password("admin123")); print("RESET OK")'
  ```
