# UFI-410 On-Device Automation Server (`/opt/ufi-automations`)

> On-device reference for AI coding agents (`Codex`, `Claude Code`, `Antigravity`, on-device `ufi-agent`). See repository root `AGENT_DEV_GUIDE.md` ([中文](../../AGENT_DEV_GUIDE.md) | [English](../../docs/en/AGENT_DEV_GUIDE.md)) and `HANDOVER.md` ([中文](../../HANDOVER.md) | [English](../../docs/en/HANDOVER.md)) for full architecture, screenshot sync, and release rules.

This directory is pre-scaffolded on **UFI103S_V02 (Snapdragon 410 MSM8916, 4x Cortex-A53, Debian 12 aarch64)** to deploy lightweight 24/7 automations and declarative configs without modifying core `/opt/ufi-manager` files.

## 1. Resource Budget & Hardware Safety Rules
- **CPU**: 4x ARM Cortex-A53 (`200..1000 MHz`, idle load `~0.08`). Ideal for Python 3.11 `asyncio`/`aiohttp`/`sqlite3`, Bash, or small static Go binaries.
- **RAM**: `~373 MB` usable Linux RAM + `256 MB` LZ4 ZRAM (`~190–250 MB` free). Keep each persistent daemon under **`60–96 MB` RSS**; avoid Node.js, headless Chromium, or JVM.
- **eMMC Flash**: `~2.2–2.4 GB` free ext4 mounted `noatime,commit=60` with RAM-only `journald` (`Storage=volatile`, 12 MB). Write scratch/temp files to `/tmp` (`tmpfs`) and log to `stdout`/`stderr`.
- **Global Heavy-Job Lock**: Acquire `flock /tmp/ufi-heavy.lock` for any heavy scheduled task (proxy cleaning, check-ins, market/news jobs) to serialize execution on 512 MB RAM, and skip non-urgent jobs while on cellular/hotspot mode.
- **CRITICAL HARDWARE RULES (NEVER VIOLATE)**:
  1. **NEVER** touch `/sys/class/leds/mmc0::/*` (instant Linux 6.4 kernel panic). On `UFI103S_V02`, real RGB LEDs are wired to **Red=`gpio534` (GPIO 22), Green=`gpio533` (GPIO 21), Blue=`gpio532` (GPIO 20)** — control via `system_ctl.py` / `POST /api/system/led/test`.
  2. **NEVER** read QFPROM secure rows `0x0005c000+0x00..0xBF` or dump `/sys/kernel/debug/regmap/0-00/registers` (triggers TrustZone XPU or PM8916 PON/WDOG hardware reset).
  3. **NEVER** run `iw dev wlan0 set type __ap` directly while `wcn36xx` is live — use `/usr/local/sbin/ufi-net-apply.sh` or the Web API.

## 2. Directory Layout
- `/opt/ufi-automations/.git/`: Auto-committed Git snapshots created whenever `ufi-agent` edits configs (supports 1-click rollback).
- `/opt/ufi-automations/config/`:
  - `market_watch.json` — Watchlist, price alerts (`below`/`above`/`pct_drop`/`pct_rise`), and `SGOV` monthly ex-dividend monitor.
  - `news_feeds.json` — Curated AI/Tech RSS/Atom feeds and filter keywords.
- `/opt/ufi-automations/hooks/on_event.d/`:
  - Executable event hooks (`chmod +x`; `.sample`/`.md`/`.txt` ignored), invoked asynchronously (25s timeout) on `sms_in`, `call_in`, `boot`, `sim_change`, `quota_alert`, `thermal_alert`, `heartbeat` with JSON on `stdin` and `UFI_EVENT_TYPE` / `UFI_SENDER` / `UFI_CONTENT` / `UFI_OPERATOR` / `UFI_ICCID`.
- `/opt/ufi-automations/services/<name>/run.sh`:
  - Persistent daemons managed via resource-capped `ufi-auto@<name>.service` (`MemoryMax=96M`, `CPUQuota=60%`, `Nice=10`):
    ```bash
    chmod +x /opt/ufi-automations/services/mybot/run.sh
    systemctl enable --now ufi-auto@mybot
    ```
- `/opt/ufi-automations/jobs/`: Scheduled scripts invoked via `/etc/cron.d/` or systemd timers.

## 3. Built-in On-Device CLIs (`/usr/local/bin/`)
- `ufi-cli status` / `sms-list 20` / `send-sms "<num>" "<text>"` / `push "<title>" "<body>"`
- `ufi-agent "<natural language instruction>"` (or interactive REPL) — Codex-style pure-Python local ops agent with multi-provider hot-swap, `direct_only` protection, 5 safe tools, and automatic Git snapshots.

## 4. Wireless HTTP Control API (Wall-Adapter Mode)
Reachable via AP (`http://192.168.68.1`), LAN (`http://ufi.local`), or USB (`http://192.168.69.1`):
1. `POST /api/auth/login` `{"username":"admin","password":"<pwd>"}` -> `{"data":{"token":"..."}}`.
2. Pass `Authorization: Bearer <token>` to `POST /api/system/exec` or `POST /api/system/file`.
