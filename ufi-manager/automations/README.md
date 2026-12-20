# UFI-410 On-Device Automation Server (`/opt/ufi-automations`)

> On-device reference for AI coding agents and automation scripts (`Codex`, `Claude Code`, `Antigravity`, etc.). See repository root `AGENT_DEV_GUIDE.md` ([中文](../../AGENT_DEV_GUIDE.md) | [English](../../docs/en/AGENT_DEV_GUIDE.md)) for full architecture details.

This directory is pre-scaffolded on the **UFI103S_V02 (Snapdragon 410 MSM8916, 4x Cortex-A53, Debian 12 aarch64)** to deploy lightweight 24/7 automations without modifying core `/opt/ufi-manager` files.

## 1. Resource Budget & Hardware Safety Rules
- **CPU**: 4x ARM Cortex-A53 (`200..1000 MHz`, idle load `~0.08`). Plenty of headroom for Python/Bash bots, webhooks, schedulers, and parsers.
- **RAM**: `~373 MB` usable Linux RAM + `256 MB` LZ4 ZRAM (`~250 MB` free). Keep each background daemon under **`60–96 MB` RSS** (avoid heavy Node.js/Chromium/JVM; prefer Python 3.11 `asyncio`/`aiohttp`/`sqlite3` or Go/Rust/Bash).
- **eMMC Flash**: `~2.4 GB` free ext4 mounted with `noatime,commit=60` and RAM-only `journald` (`Storage=volatile`). **Never write high-frequency debug logs to disk**; log to `stdout`/`stderr` (RAM journald) or `/tmp` (`tmpfs`).
- **CRITICAL HARDWARE RULE**: **NEVER** write to `/sys/class/leds/mmc0::/*` (instant Linux 6.4 kernel panic). Only touch `green:internet` / `red:os` / `blue:wifi` if controlling LEDs.

## 2. Directory Layout
- `/opt/ufi-automations/hooks/on_event.d/`:
  - Event-driven executables (`chmod +x`). Automatically invoked by `UFI-Manager` whenever an event occurs (`sms_in`, `call_in`, `boot`, `sim_change`, `quota_alert`, `thermal_alert`, `heartbeat`).
  - Receives full JSON context on **`stdin`** and environment variables: `UFI_EVENT_TYPE`, `UFI_SENDER`, `UFI_CONTENT`, `UFI_OPERATOR`, `UFI_ICCID`.
  - Timeout per hook: `25s`. Files ending in `.sample`, `.md`, or `.txt` are ignored.
- `/opt/ufi-automations/services/<name>/run.sh`:
  - Long-running daemons managed by the pre-installed resource-capped template `ufi-auto@<name>.service` (`MemoryMax=96M`, `CPUQuota=60%`, `Nice=10`):
    ```bash
    chmod +x /opt/ufi-automations/services/mybot/run.sh
    systemctl enable --now ufi-auto@mybot
    ```
- `/opt/ufi-automations/jobs/`:
  - Scheduled scripts invoked via `/etc/cron.d/` or `systemd` timers.

## 3. Built-in `ufi-cli` Helper
Any script can call `/usr/local/bin/ufi-cli`:
- `ufi-cli status` — Full JSON snapshot (modem, SIM, signal, CPU/Modem °C, WiFi, memory).
- `ufi-cli sms-list 20` — Latest 20 SMS messages from `/var/lib/ufi-manager/ufi.db` as JSON.
- `ufi-cli send-sms "+8613800138000" "Hello"` — Send SMS via ModemManager.
- `ufi-cli push "Custom Title" "Message body"` — Deliver notification via all enabled email/push channels in `UFI-Manager` (with offline retry queue).

## 4. Wireless HTTP Control API (When Stick Is Plugged Into Wall Socket)
When connected to the stick's WiFi (`http://192.168.68.1`) or same LAN (`http://ufi.local`) or USB (`http://192.168.69.1`):
1. `POST /api/auth/login` `{"username":"admin","password":"<pwd>"}` -> returns `{"data":{"token":"..."}}`.
2. Pass `Authorization: Bearer <token>` to:
   - `POST /api/system/exec` `{"cmd":"...","cwd":"/opt/ufi-automations","timeout":60}`
   - `POST /api/system/file` `{"action":"read|write|list","path":"/opt/ufi-automations/...","content":"...","mode":493}`
