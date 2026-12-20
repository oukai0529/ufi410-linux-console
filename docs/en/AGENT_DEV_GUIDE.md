# AI Agent Automation & Development Guide (`AGENT_DEV_GUIDE.md`)

[简体中文](../../AGENT_DEV_GUIDE.md) | **English**

> **Target Audience**: AI Coding Agents (**Codex**, **Claude Code**, **Antigravity**, **Cursor**, etc.) and contributors extending **UFI-410 Linux Console**.
> **Design Goal**: After reading this file and [HANDOVER.md](HANDOVER.md), any AI Agent can author automations, deploy services, and maintain the device either over **USB** or **wirelessly via HTTP APIs** while the dongle remains plugged into a wall adapter.

---

Review `git status` and explicitly stage new source files meant for publication. Run `python -m unittest discover -s tests -v` and `python scripts/release.py --check --history` on a full clone. Avoid rerunning first-time provisioning on upgrades because it writes boot partitions. Migrate older checkouts to the sanitized history.

## 1. Hardware Headroom & Development Guardrails

| Resource | Total Capacity | Steady-State Usage | **Available Headroom** | Guidelines |
|---|---|---|---|---|
| **CPU** | Snapdragon 410 (`MSM8916`) 4× Cortex-A53 `aarch64` (`200–1000 MHz`) | Idle load `~0.05–0.15` | **~85–95% free** | Ideal for async Python 3.11, webhooks, schedulers, bots, and lightweight Go/Shell tools |
| **RAM** | `512 MB` (`372.7 MB` Linux usable + `256 MB` LZ4 ZRAM) | Base OS + ModemManager + UFI-Manager `~112 MB` | **~250 MB RAM + 256 MB ZRAM** | Keep each persistent daemon under **`30–96 MB` RSS**; avoid heavy Node.js stacks, headless browsers, or JVM |
| **eMMC** | `4 GB` (`3.3 GB` ext4 rootfs) | Debian 12 + firmware + tools `~820 MB–1.0 GB` | **~2.3–2.4 GB free** | Mounted `noatime,commit=60` with RAM-only `journald` (12 MB). Write high-frequency scratch files to `/tmp` (`tmpfs`) and log to `stdout/stderr` |

---

## 2. Connecting to the Device (Wireless & USB)

### Mode A: Wireless HTTP Control API (Wall-Adapter Deployment)
- **AP Mode**: Connect to `UFI-410-Manager` → `http://192.168.68.1`
- **LAN STA Mode**: Same LAN → `http://ufi.local` (SSH also open at `ssh root@ufi.local`)

1. **Authenticate**:
   ```bash
   curl --noproxy '*' -sS -X POST http://ufi.local/api/auth/login \
     -H "Content-Type: application/json" \
     -d '{"username":"admin","password":"<web_password>"}'
   ```
2. **Execute Root Shell (`POST /api/system/exec`)**:
   ```bash
   curl --noproxy '*' -sS -X POST http://ufi.local/api/system/exec \
     -H "Authorization: Bearer <BEARER_TOKEN>" \
     -H "Content-Type: application/json" \
     -d '{"cmd":"uname -a && ls -la /opt/ufi-automations","cwd":"/opt/ufi-automations","timeout":60}'
   ```
3. **Read / Write / List Files (`POST /api/system/file`)**:
   - Write (`utf-8` or `base64`, decimal `mode`, e.g., `493` = `0o755`):
     `{"action":"write","path":"/opt/ufi-automations/hooks/on_event.d/10-custom.py","content":"...","encoding":"utf-8","mode":493}`
   - Read: `{"action":"read","path":"/opt/ufi-automations/README.md"}`
   - List: `{"action":"list","path":"/opt/ufi-automations"}`

### Mode B: Direct USB (`192.168.69.1`)
- SSH: `ssh -i build/keys/ufi_ed25519 root@192.168.69.1`
- Deploy core console: `python scripts/deploy_ufi_manager.py` (always pass `--noproxy '*'` if host runs TUN VPN)

---

## 3. On-Device Automation Framework (`/opt/ufi-automations`)

```text
/opt/ufi-automations/
├── .git/                             # Auto-committed snapshots by AI Agent (1-click rollback)
├── README.md                         # On-device quick reference
├── config/
│   ├── market_watch.json             # Watchlist, price alerts & SGOV ex-dividend config
│   └── news_feeds.json               # AI/Tech RSS sources & filter keywords
├── hooks/on_event.d/                 # Executable event hooks (auto-invoked by UFI-Manager)
├── services/<name>/run.sh            # Persistent microservices (ufi-auto@<name>.service)
├── jobs/                             # Scheduled scripts (/etc/cron.d/)
└── logs/                             # Low-frequency persistent summaries only
```

### 3.1 Event Hooks (`hooks/on_event.d/`)
Any `chmod +x` file (excluding `.sample`/`.md`/`.txt`) runs asynchronously (25s timeout) on `sms_in`, `call_in`, `boot`, `sim_change`, `quota_alert`, `thermal_alert`, and `heartbeat`, receiving full JSON on **`stdin`** plus `UFI_EVENT_TYPE`, `UFI_SENDER`, `UFI_CONTENT`, `UFI_OPERATOR`, and `UFI_ICCID` env vars.

### 3.2 Resource-Capped Background Services (`ufi-auto@<name>.service`)
Pre-installed systemd template enforces `MemoryMax=96M`, `CPUQuota=60%`, `Nice=10`, `Restart=on-failure`:
```bash
chmod +x /opt/ufi-automations/services/my_bot/run.sh
systemctl enable --now ufi-auto@my_bot
```

### 3.3 Local Helper CLI (`/usr/local/bin/ufi-cli`)
- `ufi-cli status` — Full JSON device telemetry snapshot
- `ufi-cli sms-list 20` — Latest 20 SMS records as JSON
- `ufi-cli send-sms "<number>" "<text>"` — Send SMS via ModemManager & persist to SQLite
- `ufi-cli push "<title>" "<body>"` — Dispatch through all enabled UFI-Manager forwarding channels

### 3.4 Concurrency Lock & Module Contracts
- **Global Heavy-Job Lock (`/tmp/ufi-heavy.lock`)**: Acquire `flock` on `/tmp/ufi-heavy.lock` for any heavy cron/background job (proxy cleaning, check-ins, market/news jobs) to serialize execution and prevent OOM on 512 MB RAM.
- **Cellular/Hotspot Silence Guard**: Skip non-urgent background jobs when default route is `wwan*`/`rmnet*` or `hostapd` is active (see `sub_cleaner.py:_is_on_cellular_or_hotspot()`).
- **On-Demand Engines**: Mihomo (`sub_cleaner.py`), Bilibili/Tieba check-ins (`checkin_ctl.py`), Market/SGOV (`market_ctl.py`), AI Brief (`news_ctl.py`), and `ufi-agent` (`agent_ctl.py`) all maintain **0 MB idle memory** when not actively running.
- **RGB LED Engine**: Drives real `UFI103S_V02` GPIOs `534/533/532` (falling back to `/sys/class/leds` if bound by DTB; `mmc0::` strictly excluded).

---

## 4. Mandatory Hardware Safety Rules

1. **NEVER touch `/sys/class/leds/mmc0::/*`** — instant Linux 6.4 kernel panic.
2. **NEVER read QFPROM `0x0005c000+0x00..0xBF` or dump `/sys/kernel/debug/regmap/0-00/registers`** — triggers TrustZone XPU or PM8916 PON/WDOG hardware reset (only non-secure bytes `0xD0..0xD7` and `0xEF` are safe for TSENS calibration).
3. **NEVER run `iw dev wlan0 set type __ap` directly while `wcn36xx` is live** — always switch modes via `/usr/local/sbin/ufi-net-apply.sh` or the Web API.
4. **NEVER commit secrets to Git** — `/var/lib/ufi-manager/ufi.db`, API keys, cookies, subscription URLs, GitHub tokens, SMTP credentials, and WiFi passwords belong strictly in device-local SQLite or gitignored `build/keys/`.
5. **Modem Port Recovery**: If `/dev/wwan0qmi0` disconnects under unusual base-station signaling, execute `/usr/local/sbin/ufi-modem-recover.sh` (or `POST /api/cellular/reset {"hard":true}`) to hot-reload `4080000.remoteproc` without rebooting.

---

## 5. Frontend Changes, Demo Screenshots & Bilingual Release Checklist

1. **Neutral Wording & Language Scope**:
   - Keep the on-device Web UI (`ufi-manager/static/*`) **Chinese-only** to save 4 GB eMMC space, and write neutral engineering copy without personal carrier, location, or private relay references.
   - Keep public Markdown docs **synchronized in both English and Chinese** (`README.md` + `docs/en/*.md` alongside root Chinese docs); English docs reuse the same Chinese UI gallery screenshots.
2. **Keep `scripts/gen_docs_screenshots.py` in Sync**:
   - Runs strictly on the local PC with synthetic Mock APIs (zero stick load, zero PII) and applies layered phrase + generic regex sanitization (`sanitize_demo_text()`) to `index.html` and `app.js`.
   - **New `/api/...` endpoint**: Add realistic synthetic mock data to `build_demo_payloads()` so screenshots render populated UI cards.
   - **New top-level sidebar tab**: Add it to both Desktop and Mobile shot lists in `gen_docs_screenshots.py` and the gallery tables in `README.md` & `README_zh.md`.
3. **Test & Release on `main` Only**:
   - Deploy and verify on-device via `python scripts/deploy_ufi_manager.py`.
   - Release with a **bilingual summary**: `python scripts/release.py --bump patch|minor --notes "<EN summary> / <中文摘要>" --push` (add `--skip-screenshots` only for non-UI changes).
