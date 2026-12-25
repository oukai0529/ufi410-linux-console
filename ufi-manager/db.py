#!/usr/bin/env python3
"""
SQLite storage layer (WAL mode) for UFI-Manager on UFI103S_V02 (MSM8916 Debian 12).
Designed for low RAM / low eMMC wear while keeping complete SMS, call, traffic,
forwarding rule/queue, and system configuration persistence.
"""
import datetime
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager, nullcontext

DEFAULT_DB_PATH = os.environ.get("UFI_DB_PATH", "/var/lib/ufi-manager/ufi.db")
VALID_EPOCH_MIN = 1735689600.0  # 2025-01-01T00:00:00Z (detects pre-NTP 1970 RTC clock)


DEFAULT_SETTINGS = {
    "device_name": "UFI103S-410",
    "web_auth_enabled": True,
    "web_username": "admin",
    "web_password_hash": "",  # initialized to default 'admin123' on first boot
    "roam_guard_enabled": True,  # CRITICAL: prevent expensive giffgaff roaming data leaks
    "roam_guard_blocked_iccids": [],  # extra ICCIDs where mobile data is always blocked
    "mobile_data_enabled": False,  # safe default until user explicitly turns on
    "sim_radio_disabled": False,  # persistent hardware SIM power-off / stealth mode
    "airplane_mode": False,
    "preferred_mode": "auto",  # 'auto' (2g|3g|4g pref 4g), '4g', '3g4g', '3g', '2g'
    "lte_band_lock": "all",  # 'all', 'b1', 'b3', 'b5', 'b1_b3', 'b3_b5'
    "network_mode": "ap_sta",  # 'ap_sta' (smart STA + auto-AP fallback) or 'ap_4g' (pure 4G hotspot)
    "ap_ssid": "UFI-410-Manager",
    "ap_password": "ufi12345678",
    "ap_channel": 11,
    "ap_hidden": False,
    "ap_ip": "192.168.68.1",
    "usb_ip": "192.168.69.1",
    "call_auto_reject": True,
    "call_reject_delay_ms": 500,
    "call_whitelist": [],
    "sms_auto_delete_modem": True,  # prevent SIM/NV SMS full lockup after syncing to SQLite
    "sms_dedup_seconds": 30,
    "sms_max_keep": 500,
    "call_max_keep": 300,
    "queue_max_keep": 300,
    "events_max_keep": 500,
    "traffic_keep_days": 90,
    "traffic_monthly_limit_mb": 0,  # 0 = unlimited
    "traffic_auto_cut": False,
    "traffic_reset_day": 1,
    "boot_notify_enabled": True,
    "heartbeat_enabled": False,
    "heartbeat_interval_hours": 24,
    "smart_thermal_enabled": True,
    "watchdog_enabled": True,
    "cpu_governor": "schedutil",
    "cpu_max_freq_khz": 800000,
    "led_mode": "smart",  # 'smart', 'off', 'heartbeat', 'wifi_act', or solid color ('green','cyan','blue','purple','yellow','red','white')
    "led_night_off_enabled": False,
    "led_night_start": "23:30",
    "led_night_end": "07:00",
    "auto_reboot_cron": "",  # e.g. "0 4 * * 0"
    "ntp_servers": ["ntp.aliyun.com", "ntp.tencent.com", "pool.ntp.org"],
    "adguard_enabled": True,
    "subclean_enabled": True,
    "subclean_schedule_hours": [8, 11, 14, 17, 20, 22],
    "subclean_skip_on_cellular": True,
    "subclean_concurrency": 6,
    "subclean_ip_cache_hours": 36,
    "subclean_gist_id": "",
    "subclean_gist_token": "",
    "subclean_gist_user": "",
    "subclean_gist_filename": "clean.yaml",
    "subclean_local_token": "",
    "subclean_custom_rules": "",
    "checkin_skip_on_cellular": True,
    "checkin_push_report": True,
    "bili_enabled": True,
    "bili_schedule_time": "07:35",
    "bili_sessdata": "",
    "bili_jct": "",
    "bili_uid": "",
    "bili_buvid3": "",
    "bili_coin_target": 5,
    "bili_coin_reserve": 5,
    "bili_coin_like": True,
    "bili_stop_coin_lv6": False,
    "bili_live_sign": True,
    "bili_manga_sign": True,
    "bili_extra_accounts": [],
    "tieba_enabled": True,
    "tieba_schedule_time": "07:30",
    "tieba_bduss": "",
    "tieba_stoken": "",
    "tieba_use_msign": True,
    "tieba_delay_sec": 2.0,
    "agent_provider_id": 0,
    "agent_model": "deepseek-flash",
    "agent_reasoning_effort": "off",
    "market_enabled": True,
    "market_schedule_time": "08:10",
    "market_alert_interval_min": 30,
    "market_push_email": True,
    "news_enabled": True,
    "news_schedule_time": "08:15",
    "news_window_days": 1,
    "news_provider_id": 0,
    "news_model": "deepseek-chat",
    "news_reasoning_effort": "off",
    "news_push_email": True,
    "intel_skip_on_cellular": True,
}


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt, hex_dk = stored.split("$", 2)
        if scheme != "pbkdf2_sha256":
            return False
        cand = hash_password(password, salt)
        return hmac.compare_digest(cand, stored)
    except Exception:
        return False


class Database:
    def __init__(self, db_path: str = DEFAULT_DB_PATH):
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._lock = threading.RLock()
        self._uncalibrated: list[tuple[str, int, float]] = []
        self._init_schema()

    def track_uncalibrated(self, table: str, row_id: int | None):
        if row_id and time.time() < VALID_EPOCH_MIN:
            with self._lock:
                self._uncalibrated.append((table, int(row_id), time.monotonic()))

    @contextmanager
    def conn(self, *, durable: bool = True):
        with self._lock:
            c = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL;")
            # WAL needs FULL to sync a commit before we acknowledge it to the modem.
            c.execute("PRAGMA synchronous=FULL;" if durable else "PRAGMA synchronous=NORMAL;")
            c.execute("PRAGMA foreign_keys=ON;")
            try:
                yield c
                c.commit()
            except Exception:
                c.rollback()
                raise
            finally:
                c.close()

    def _init_schema(self):
        with self.conn() as c:
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    username TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sms_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    modem_sms_id TEXT,
                    direction TEXT NOT NULL, -- 'in' or 'out'
                    peer TEXT NOT NULL,
                    body TEXT NOT NULL,
                    sim_iccid TEXT DEFAULT '',
                    operator TEXT DEFAULT '',
                    status TEXT DEFAULT 'received', -- received, sent, failed, sending
                    sms_timestamp TEXT DEFAULT '',
                    created_at REAL NOT NULL,
                    fingerprint TEXT DEFAULT '',
                    forwarded INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_sms_created ON sms_messages(created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_sms_fp ON sms_messages(fingerprint, created_at);

                CREATE TABLE IF NOT EXISTS call_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    caller TEXT NOT NULL,
                    direction TEXT NOT NULL DEFAULT 'in',
                    action TEXT NOT NULL DEFAULT 'rejected', -- rejected, missed, answered, failed
                    sim_iccid TEXT DEFAULT '',
                    operator TEXT DEFAULT '',
                    duration_sec INTEGER DEFAULT 0,
                    note TEXT DEFAULT '',
                    created_at REAL NOT NULL,
                    forwarded INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_call_created ON call_logs(created_at DESC);

                CREATE TABLE IF NOT EXISTS forward_channels (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    channel_type TEXT NOT NULL, -- smtp, webhook, pushplus, bark, telegram, feishu, dingtalk, serverchan
                    enabled INTEGER NOT NULL DEFAULT 1,
                    config_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS forward_rules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    event_types TEXT NOT NULL DEFAULT '["sms_in","call_in"]', -- JSON list
                    channel_ids TEXT NOT NULL DEFAULT '[]', -- JSON list of channel IDs (empty = all enabled)
                    sender_filter TEXT DEFAULT '', -- regex or comma-separated match
                    include_keywords TEXT DEFAULT '', -- regex or comma-separated
                    exclude_keywords TEXT DEFAULT '',
                    title_template TEXT DEFAULT '[{{device}}] {{event_label}} - {{sender}}',
                    body_template TEXT DEFAULT '{{content}}\n\n号码: {{sender}}\n运营商: {{operator}} ({{sim_iccid}})\n时间: {{time}}',
                    priority INTEGER DEFAULT 100,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS forward_queue (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    event_ref_id INTEGER DEFAULT 0,
                    channel_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'pending', -- pending, sent, failed
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 12,
                    next_retry_at REAL NOT NULL,
                    last_error TEXT DEFAULT '',
                    created_at REAL NOT NULL,
                    sent_at REAL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_fq_status_retry ON forward_queue(status, next_retry_at);

                CREATE TABLE IF NOT EXISTS traffic_daily (
                    day TEXT NOT NULL, -- YYYY-MM-DD
                    sim_iccid TEXT NOT NULL DEFAULT 'unknown',
                    iface TEXT NOT NULL DEFAULT 'wwan0',
                    rx_bytes INTEGER NOT NULL DEFAULT 0,
                    tx_bytes INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (day, sim_iccid, iface)
                );

                CREATE TABLE IF NOT EXISTS apn_profiles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    apn TEXT NOT NULL,
                    username TEXT DEFAULT '',
                    password TEXT DEFAULT '',
                    ip_type TEXT DEFAULT 'ipv4v6', -- ipv4, ipv6, ipv4v6
                    auth_type TEXT DEFAULT 'none', -- none, pap, chap
                    mcc_mnc TEXT DEFAULT '',
                    is_active INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS system_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    level TEXT NOT NULL DEFAULT 'info',
                    category TEXT NOT NULL DEFAULT 'system',
                    message TEXT NOT NULL,
                    detail TEXT DEFAULT '',
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ev_created ON system_events(created_at DESC);

                CREATE TABLE IF NOT EXISTS proxy_subs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    url TEXT NOT NULL,
                    billing_type TEXT NOT NULL DEFAULT 'auto', -- auto, traffic, time
                    enabled INTEGER NOT NULL DEFAULT 1,
                    last_status TEXT DEFAULT '',
                    last_error TEXT DEFAULT '',
                    last_node_count INTEGER DEFAULT 0,
                    upload_bytes INTEGER DEFAULT 0,
                    download_bytes INTEGER DEFAULT 0,
                    total_bytes INTEGER DEFAULT 0,
                    expire_ts INTEGER DEFAULT 0,
                    updated_at REAL DEFAULT 0,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS ip_purity_cache (
                    ip TEXT PRIMARY KEY,
                    is_residential INTEGER DEFAULT -1, -- 1=res, 0=dc, -1=unknown
                    is_mobile INTEGER DEFAULT 0,
                    fraud_score INTEGER DEFAULT -1,
                    grade TEXT DEFAULT '', -- 优/良/中/差
                    country_code TEXT DEFAULT '',
                    org TEXT DEFAULT '',
                    source TEXT DEFAULT '',
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ipc_updated ON ip_purity_cache(updated_at);

                CREATE TABLE IF NOT EXISTS subclean_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trigger_type TEXT NOT NULL DEFAULT 'manual',
                    status TEXT NOT NULL DEFAULT 'running',
                    total_raw INTEGER DEFAULT 0,
                    alive_count INTEGER DEFAULT 0,
                    gemini_ok INTEGER DEFAULT 0,
                    gist_synced INTEGER DEFAULT 0,
                    duration_sec REAL DEFAULT 0,
                    summary TEXT DEFAULT '',
                    log_text TEXT DEFAULT '',
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_scr_created ON subclean_runs(created_at DESC);

                CREATE TABLE IF NOT EXISTS checkin_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    service TEXT NOT NULL, -- bili, tieba, all
                    trigger_type TEXT NOT NULL DEFAULT 'manual',
                    status TEXT NOT NULL DEFAULT 'ok',
                    summary TEXT DEFAULT '',
                    log_text TEXT DEFAULT '',
                    duration_sec REAL DEFAULT 0,
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ckr_created ON checkin_runs(created_at DESC);

                CREATE TABLE IF NOT EXISTS ai_providers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    provider_type TEXT NOT NULL DEFAULT 'openai', -- deepseek, openai, custom
                    base_url TEXT NOT NULL DEFAULT '',
                    api_key TEXT NOT NULL DEFAULT '',
                    default_model TEXT NOT NULL DEFAULT '',
                    models_json TEXT NOT NULL DEFAULT '[]',
                    supports_reasoning INTEGER NOT NULL DEFAULT 1,
                    direct_only INTEGER NOT NULL DEFAULT 0,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL DEFAULT 'default',
                    role TEXT NOT NULL, -- system, user, assistant, tool
                    content TEXT NOT NULL DEFAULT '',
                    reasoning TEXT DEFAULT '',
                    tool_calls_json TEXT DEFAULT '',
                    model TEXT DEFAULT '',
                    tokens_in INTEGER DEFAULT 0,
                    tokens_out INTEGER DEFAULT 0,
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_agm_sess ON agent_messages(session_id, id);

                CREATE TABLE IF NOT EXISTS market_history (
                    symbol TEXT NOT NULL,
                    day TEXT NOT NULL,
                    close_price REAL NOT NULL,
                    change_pct REAL DEFAULT 0,
                    volume REAL DEFAULT 0,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (symbol, day)
                );

                CREATE TABLE IF NOT EXISTS intel_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    service TEXT NOT NULL, -- market, market_alert, news
                    trigger_type TEXT NOT NULL DEFAULT 'manual',
                    status TEXT NOT NULL DEFAULT 'ok',
                    summary TEXT DEFAULT '',
                    log_text TEXT DEFAULT '',
                    tokens_in INTEGER DEFAULT 0,
                    tokens_out INTEGER DEFAULT 0,
                    duration_sec REAL DEFAULT 0,
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_intel_created ON intel_runs(created_at DESC);
                """
            )
            now = time.time()
            # Safe schema migration for existing installations
            prov_cols = {r["name"] for r in c.execute("PRAGMA table_info(ai_providers)").fetchall()}
            if "direct_only" not in prov_cols:
                c.execute("ALTER TABLE ai_providers ADD COLUMN direct_only INTEGER NOT NULL DEFAULT 0")
            for k, v in DEFAULT_SETTINGS.items():
                row = c.execute("SELECT key FROM settings WHERE key=?", (k,)).fetchone()
                if row is None:
                    val = hash_password("admin123") if k == "web_password_hash" else v
                    c.execute(
                        "INSERT INTO settings(key, value, updated_at) VALUES(?,?,?)",
                        (k, json.dumps(val, ensure_ascii=False), now),
                    )
            # Seed default forwarding rule if empty
            if c.execute("SELECT COUNT(*) FROM forward_rules").fetchone()[0] == 0:
                c.execute(
                    """INSERT INTO forward_rules
                    (name, enabled, event_types, channel_ids, title_template, body_template, priority, created_at)
                    VALUES (?, 1, ?, '[]', ?, ?, 10, ?)""",
                    (
                        "默认全量转发（短信+来电+系统告警）",
                        json.dumps(["sms_in", "call_in", "boot", "sim_change", "quota_alert", "heartbeat"]),
                        "[{{device}}] {{event_label}} {{sender}}",
                        "{{content}}\n\n来源: {{sender}}\n卡槽/运营商: {{operator}} | ICCID: {{sim_iccid}}\n时间: {{time}}",
                        now,
                    ),
                )
            # Seed common carrier APN presets if empty
            if c.execute("SELECT COUNT(*) FROM apn_profiles").fetchone()[0] == 0:
                presets = [
                    ("中国移动 (cmnet)", "cmnet", "", "", "ipv4v6", "none", "46000"),
                    ("中国联通 (3gnet)", "3gnet", "", "", "ipv4v6", "none", "46001"),
                    ("中国电信 (ctlte)", "ctlte", "", "", "ipv4v6", "none", "46011"),
                    ("中国电信香港 (ctnet)", "ctnet", "", "", "ipv4v6", "none", "45407"),
                    ("英国 giffgaff (谨慎开启漫游)", "giffgaff.com", "gg", "p", "ipv4", "pap", "23410"),
                    ("Roamless eSIM", "globaldata", "", "", "ipv4", "none", ""),
                ]
                c.executemany(
                    "INSERT INTO apn_profiles(name, apn, username, password, ip_type, auth_type, mcc_mnc, is_active) VALUES(?,?,?,?,?,?,?,0)",
                    presets,
                )

    def get_setting(self, key: str, default=None):
        with self.conn() as c:
            row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            if row is None:
                return default
            return json.loads(row["value"])

    def get_all_settings(self, redact_secrets: bool = True) -> dict:
        with self.conn() as c:
            rows = c.execute("SELECT key, value FROM settings").fetchall()
        out = {r["key"]: json.loads(r["value"]) for r in rows}
        if redact_secrets:
            out.pop("web_password_hash", None)
            for sk in ("subclean_gist_token", "bili_sessdata", "bili_jct", "bili_extra_accounts", "tieba_bduss", "tieba_stoken"):
                if out.get(sk):
                    out[sk] = "***REDACTED***"
        return out

    def set_setting(self, key: str, value):
        with self.conn() as c:
            c.execute(
                "INSERT INTO settings(key, value, updated_at) VALUES(?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (key, json.dumps(value, ensure_ascii=False), time.time()),
            )

    def set_settings(self, mapping: dict):
        now = time.time()
        with self.conn() as c:
            for k, v in mapping.items():
                if k == "web_password_hash":
                    continue
                c.execute(
                    "INSERT INTO settings(key, value, updated_at) VALUES(?,?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                    (k, json.dumps(v, ensure_ascii=False), now),
                )

    def create_session(self, username: str, ttl_seconds: int = 86400 * 7) -> str:
        tok = secrets.token_urlsafe(32)
        now = time.time()
        with self.conn() as c:
            c.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
            c.execute(
                "INSERT INTO sessions(token, username, created_at, expires_at) VALUES(?,?,?,?)",
                (tok, username, now, now + ttl_seconds),
            )
        return tok

    def validate_session(self, token: str) -> str | None:
        if not token:
            return None
        with self.conn() as c:
            row = c.execute(
                "SELECT username, expires_at FROM sessions WHERE token=?", (token,)
            ).fetchone()
            if not row or row["expires_at"] < time.time():
                return None
            return row["username"]

    def delete_session(self, token: str):
        with self.conn() as c:
            c.execute("DELETE FROM sessions WHERE token=?", (token,))

    def log_event(self, level: str, category: str, message: str, detail: str = ""):
        now = time.time()
        keep = max(50, int(self.get_setting("events_max_keep", 500) or 500))
        with self.conn() as c:
            cur = c.execute(
                "INSERT INTO system_events(level, category, message, detail, created_at) VALUES(?,?,?,?,?)",
                (level, category, message, detail[:2000], now),
            )
            rid = cur.lastrowid
            c.execute(
                "DELETE FROM system_events WHERE id NOT IN (SELECT id FROM system_events ORDER BY id DESC LIMIT ?)",
                (keep,),
            )
        self.track_uncalibrated("system_events", rid)

    def add_sms(
        self,
        direction: str,
        peer: str,
        body: str,
        modem_sms_id: str = "",
        sim_iccid: str = "",
        operator: str = "",
        status: str = "received",
        sms_timestamp: str = "",
        *,
        connection: sqlite3.Connection | None = None,
    ) -> tuple[int, bool]:
        """Return (id, duplicate). An incoming message can share the queue transaction."""
        now = time.time()
        fp = hashlib.sha256(f"{direction}|{peer}|{body}".encode("utf-8")).hexdigest()[:24]
        dedup_sec = int(self.get_setting("sms_dedup_seconds", 30) or 0)
        max_keep = max(50, int(self.get_setting("sms_max_keep", 500) or 500))
        with (self.conn() if connection is None else nullcontext(connection)) as c:
            if direction == "in" and dedup_sec > 0:
                # A modem copy may survive a reboot between SQLite commit and
                # deletion. Its network timestamp survives a lost local clock.
                try:
                    stamp = datetime.datetime.fromisoformat(sms_timestamp)
                except (TypeError, ValueError):
                    stamp = None
                if stamp and stamp.year >= 2000 and "T" in sms_timestamp:
                    dup = c.execute(
                        "SELECT id FROM sms_messages WHERE fingerprint=? AND sim_iccid=? AND sms_timestamp=?",
                        (fp, sim_iccid, sms_timestamp),
                    ).fetchone()
                else:
                    # With no reliable SMS timestamp, bound BOTH ends: pre-NTP
                    # 'now' may be years earlier than existing inbox records.
                    dup = c.execute(
                        """SELECT id FROM sms_messages WHERE fingerprint=? AND sim_iccid=?
                           AND created_at > ? AND created_at <= ?""",
                        (fp, sim_iccid, now - dedup_sec, now),
                    ).fetchone()
                if dup:
                    return dup["id"], True
            cur = c.execute(
                """INSERT INTO sms_messages
                (modem_sms_id, direction, peer, body, sim_iccid, operator, status, sms_timestamp, created_at, fingerprint)
                VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (modem_sms_id, direction, peer, body, sim_iccid, operator, status, sms_timestamp, now, fp),
            )
            rid = cur.lastrowid
            c.execute(
                "DELETE FROM sms_messages WHERE id NOT IN (SELECT id FROM sms_messages ORDER BY id DESC LIMIT ?)",
                (max_keep,),
            )
        if connection is None:
            self.track_uncalibrated("sms_messages", rid)
        return rid, False

    def add_call_log(
        self,
        caller: str,
        action: str = "rejected",
        sim_iccid: str = "",
        operator: str = "",
        duration_sec: int = 0,
        note: str = "",
    ) -> int:
        now = time.time()
        max_keep = max(50, int(self.get_setting("call_max_keep", 300) or 300))
        with self.conn() as c:
            cur = c.execute(
                """INSERT INTO call_logs
                (caller, direction, action, sim_iccid, operator, duration_sec, note, created_at)
                VALUES(?, 'in', ?, ?, ?, ?, ?, ?)""",
                (caller, action, sim_iccid, operator, duration_sec, note, now),
            )
            rid = cur.lastrowid
            c.execute(
                "DELETE FROM call_logs WHERE id NOT IN (SELECT id FROM call_logs ORDER BY id DESC LIMIT ?)",
                (max_keep,),
            )
        self.track_uncalibrated("call_logs", rid)
        return rid

    def add_traffic_delta(self, day: str, sim_iccid: str, iface: str, rx_delta: int, tx_delta: int):
        if rx_delta <= 0 and tx_delta <= 0:
            return
        # Five-second traffic samples can tolerate losing the latest delta.
        with self.conn(durable=False) as c:
            c.execute(
                """INSERT INTO traffic_daily(day, sim_iccid, iface, rx_bytes, tx_bytes, updated_at)
                VALUES(?,?,?,?,?,?)
                ON CONFLICT(day, sim_iccid, iface) DO UPDATE SET
                  rx_bytes = rx_bytes + excluded.rx_bytes,
                  tx_bytes = tx_bytes + excluded.tx_bytes,
                  updated_at = excluded.updated_at""",
                (day, sim_iccid or "unknown", iface, rx_delta, tx_delta, time.time()),
            )

    def calibrate_timestamps(self) -> int:
        """Backfills real wall-clock timestamps for any rows inserted while RTC was 1970 (pre-NTP)."""
        now = time.time()
        if now < VALID_EPOCH_MIN:
            return 0
        now_mono = time.monotonic()
        uptime_sec = now_mono
        try:
            with open("/proc/uptime", "r", encoding="utf-8") as f:
                uptime_sec = float(f.read().split()[0])
        except Exception:
            pass
        boot_epoch = now - uptime_sec
        fixed = 0
        allowed_tables = {"sms_messages", "call_logs", "forward_queue", "system_events"}

        with self.conn() as c:
            pending_list = list(self._uncalibrated)
            self._uncalibrated.clear()
            for tbl, rid, row_mono in pending_list:
                if tbl not in allowed_tables:
                    continue
                real_ts = max(boot_epoch, now - max(0.0, now_mono - row_mono))
                res = c.execute(
                    f"UPDATE {tbl} SET created_at=? WHERE id=? AND created_at < ?",
                    (real_ts, rid, VALID_EPOCH_MIN),
                )
                fixed += res.rowcount
                if tbl == "forward_queue":
                    c.execute(
                        "UPDATE forward_queue SET next_retry_at=? WHERE id=? AND status='pending' AND next_retry_at < ?",
                        (real_ts, rid, VALID_EPOCH_MIN),
                    )

            # Also calibrate any persisted pre-2025 rows from earlier boot seconds
            for tbl in allowed_tables:
                rows = c.execute(
                    f"SELECT id, created_at FROM {tbl} WHERE created_at < ?", (VALID_EPOCH_MIN,)
                ).fetchall()
                for r in rows:
                    old_ts = float(r["created_at"] or 0.0)
                    est_ts = (boot_epoch + old_ts) if 0 <= old_ts <= max(uptime_sec + 300, 86400) else boot_epoch
                    if est_ts < VALID_EPOCH_MIN:
                        est_ts = now
                    c.execute(f"UPDATE {tbl} SET created_at=? WHERE id=?", (est_ts, r["id"]))
                    fixed += 1

            # Merge any 1970-* traffic_daily rows into today's real date
            today = datetime.date.today().isoformat()
            bad_days = c.execute(
                "SELECT day, sim_iccid, iface, rx_bytes, tx_bytes FROM traffic_daily WHERE day < '2025-01-01'"
            ).fetchall()
            for r in bad_days:
                c.execute(
                    """INSERT INTO traffic_daily(day, sim_iccid, iface, rx_bytes, tx_bytes, updated_at)
                    VALUES(?,?,?,?,?,?)
                    ON CONFLICT(day, sim_iccid, iface) DO UPDATE SET
                      rx_bytes = rx_bytes + excluded.rx_bytes,
                      tx_bytes = tx_bytes + excluded.tx_bytes,
                      updated_at = excluded.updated_at""",
                    (today, r["sim_iccid"], r["iface"], r["rx_bytes"], r["tx_bytes"], now),
                )
                c.execute(
                    "DELETE FROM traffic_daily WHERE day=? AND sim_iccid=? AND iface=?",
                    (r["day"], r["sim_iccid"], r["iface"]),
                )
                fixed += 1
        return fixed

    def prune_and_optimize(self) -> dict:
        """Enforces user-configured retention caps and checkpoints WAL to minimize eMMC wear & bloat."""
        sms_keep = max(50, int(self.get_setting("sms_max_keep", 500) or 500))
        call_keep = max(50, int(self.get_setting("call_max_keep", 300) or 300))
        queue_keep = max(50, int(self.get_setting("queue_max_keep", 300) or 300))
        ev_keep = max(50, int(self.get_setting("events_max_keep", 500) or 500))
        traf_days = max(7, int(self.get_setting("traffic_keep_days", 90) or 90))
        now = time.time()

        stats = {
            "sms_deleted": 0,
            "calls_deleted": 0,
            "queue_deleted": 0,
            "events_deleted": 0,
            "traffic_deleted": 0,
            "calibrated": self.calibrate_timestamps(),
        }
        with self.conn() as c:
            c.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
            stats["sms_deleted"] = c.execute(
                "DELETE FROM sms_messages WHERE id NOT IN (SELECT id FROM sms_messages ORDER BY id DESC LIMIT ?)",
                (sms_keep,),
            ).rowcount
            stats["calls_deleted"] = c.execute(
                "DELETE FROM call_logs WHERE id NOT IN (SELECT id FROM call_logs ORDER BY id DESC LIMIT ?)",
                (call_keep,),
            ).rowcount
            stats["queue_deleted"] = c.execute(
                """DELETE FROM forward_queue
                WHERE status IN ('sent', 'failed')
                  AND id NOT IN (
                      SELECT id FROM forward_queue WHERE status IN ('sent', 'failed') ORDER BY id DESC LIMIT ?
                  )""",
                (queue_keep,),
            ).rowcount
            stats["events_deleted"] = c.execute(
                "DELETE FROM system_events WHERE id NOT IN (SELECT id FROM system_events ORDER BY id DESC LIMIT ?)",
                (ev_keep,),
            ).rowcount
            c.execute(
                "DELETE FROM subclean_runs WHERE id NOT IN (SELECT id FROM subclean_runs ORDER BY id DESC LIMIT 30)"
            )
            c.execute(
                "DELETE FROM checkin_runs WHERE id NOT IN (SELECT id FROM checkin_runs ORDER BY id DESC LIMIT 40)"
            )
            c.execute(
                "DELETE FROM intel_runs WHERE id NOT IN (SELECT id FROM intel_runs ORDER BY id DESC LIMIT 40)"
            )
            c.execute(
                "DELETE FROM agent_messages WHERE id NOT IN (SELECT id FROM agent_messages ORDER BY id DESC LIMIT 120)"
            )
            c.execute("DELETE FROM ip_purity_cache WHERE updated_at < ?", (now - 86400 * 7,))
            if now >= VALID_EPOCH_MIN:
                cutoff_day = (datetime.date.today() - datetime.timedelta(days=traf_days)).isoformat()
                stats["traffic_deleted"] = c.execute(
                    "DELETE FROM traffic_daily WHERE day < ?", (cutoff_day,)
                ).rowcount
            # Commit write transaction BEFORE WAL checkpoint (SQLite raises 'database table is locked' inside a txn!)
            c.commit()
            try:
                c.execute("PRAGMA wal_checkpoint(PASSIVE);")
            except sqlite3.OperationalError:
                pass
            try:
                c.execute("PRAGMA optimize;")
            except sqlite3.OperationalError:
                pass

        try:
            stats["db_size_kb"] = round(os.path.getsize(self.db_path) / 1024.0, 1)
        except Exception:
            stats["db_size_kb"] = 0.0
        return stats
