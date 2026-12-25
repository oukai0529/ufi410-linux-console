#!/usr/bin/env python3
"""
Zero-Stick-Load Automated Demo Screenshot Generator for UFI-410 Linux Console.

Runs 100% locally on the developer's PC (NEVER touches the 410 dongle!):
  1. Launches an ephemeral local HTTP server serving the REAL `ufi-manager/static/*`
     assets while mocking all `/api/*` endpoints with rich, 100% fictional / zero-PII
     demonstration data (no real emails, keys, cookies, phone numbers, IMEIs, or URLs).
  2. Drives local Chrome / Edge Headless via pure-stdlib Chrome DevTools Protocol
     (zero third-party pip packages required!) to capture EVERY module (all 13 tabs)
     in BOTH Chinese (default) and English (`?lang=en`):
       - ZH Desktop Landscape (`1440x900`) -> `docs/screenshots/desktop/`
       - ZH Mobile Portrait   (`390x844`)  -> `docs/screenshots/mobile/`
       - EN Desktop Landscape (`1440x900`) -> `docs/screenshots/en/desktop/`
       - EN Mobile Portrait   (`390x844`)  -> `docs/screenshots/en/mobile/`
     Total: 58 PNGs (29 ZH + 29 EN), with automated CJK-leak audit on EN tabs.
  3. Invoked automatically by `scripts/release.py` on every new version release so
     GitHub documentation screenshots always stay 100% in sync with the latest UI!

Usage:
  python scripts/gen_docs_screenshots.py
"""
import base64
import datetime
import hashlib
import http.server
import json
import math
import mimetypes
import os
import re
import shutil
import socket
import socketserver
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "ufi-manager" / "static"
OUT_DESKTOP = ROOT / "docs" / "screenshots" / "desktop"
OUT_MOBILE = ROOT / "docs" / "screenshots" / "mobile"
OUT_EN_DESKTOP = ROOT / "docs" / "screenshots" / "en" / "desktop"
OUT_EN_MOBILE = ROOT / "docs" / "screenshots" / "en" / "mobile"


def _make_demo_series(base: float, amp: float, drift: float, seed: int, days: int = 90) -> list[dict]:
    today = datetime.date(2026, 12, 20)
    out = []
    val = base
    for i in range(days):
        d = today - datetime.timedelta(days=days - 1 - i)
        wave = math.sin((i + seed) * 0.27) * amp + math.cos((i * 0.61 + seed)) * (amp * 0.45)
        val = max(base * 0.65, base + drift * (i / days) + wave)
        out.append({"day": d.isoformat(), "close": round(val, 2), "vol": 1200000 + i * 15000})
    return out


def build_demo_api_payloads(lang: str = "zh") -> dict:
    """100% fictional, zero-PII rich demo dataset covering all 13 UFI-Manager modules."""
    is_en = lang == "en"
    now = time.time()
    s_qqqm = _make_demo_series(268.0, 7.5, 12.4, 2)
    s_spym = _make_demo_series(83.2, 2.2, 2.8, 5)
    s_btc = _make_demo_series(88500.0, 4200.0, 6800.0, 9)
    s_eth = _make_demo_series(3120.0, 190.0, 240.0, 13)
    s_sgov = _make_demo_series(100.45, 0.14, 0.05, 1)

    return {
        "/api/auth/status": {"auth_enabled": True, "logged_in": True, "username": "admin"},
        "/api/dashboard": {
            "modem": {
                "present": True,
                "sim_radio_disabled": False,
                "imei": "860012345678901",
                "own_numbers": ["+86 138 0013 8000"],
                "operator_name": "CMCC",
                "operator_code": "46000",
                "registration_state": "home",
                "access_tech": "lte",
                "signal_percent": 92,
                "roam_guard_active": False,
                "band_lock": "b1_b3",
                "signal_detail": {"rsrp": -84, "rsrq": -7, "snr": 18.2, "rssi": -57},
                "rf_band": {"band": "LTE FDD B3 (1800MHz)", "channel": 1650},
                "sim": {"present": True, "iccid": "89860000000000000001", "imsi": "460000000000001"},
                "bearer": {"connected": False, "interface": "wwan0", "ipv4": {}},
            },
            "wifi": {
                "network_mode": "ap_sta",
                "ap_ssid": "UFI-410-Manager",
                "ap_ip": "192.168.68.1",
                "ap_channel": 11,
                "ap_iface": "",
                "sta": {"connected": True, "ssid": "Home-WiFi-2.4G", "ip": "192.168.10.10", "rssi_dbm": -48},
                "wan_iface": "wlan0 (192.168.10.10)",
                "usb_ip": "192.168.69.1",
                "clients": [],
            },
            "system": {
                "hostname": "ufi-410",
                "time_now": "2026-12-25 18:30:00",
                "clock_synced": True,
                "uptime_sec": 348240,
                "load_avg": ["0.18", "0.21", "0.19"],
                "cpu_temp_c": 42.8,
                "modem_temp_c": 43.9,
                "soc_max_temp_c": 43.9,
                "cpu_cur_mhz": 400,
                "cpu_max_mhz": 800,
                "cpu_governor": "schedutil",
                "mem_total_mb": 372.7,
                "mem_used_mb": 168.4,
                "mem_avail_mb": 204.3,
                "mem_pct": 45.2,
                "swap_total_mb": 256.0,
                "swap_used_mb": 18.0,
                "disk_total_mb": 3379.0,
                "disk_used_mb": 985.0,
                "disk_free_mb": 2394.0,
                "disk_pct": 29.1,
            },
            "led_status": {
                "mode": "smart",
                "color": "green",
                "pattern": "solid",
                "label": "Green solid · Upstream WiFi healthy" if is_en else "绿灯常亮 · 上级 WiFi 在线健康",
                "hex": "#10b981",
            },
            "speeds": {"wwan0": {"rx_bps": 0, "tx_bps": 0}, "wlan0": {"rx_bps": 14800, "tx_bps": 4200}},
            "traffic_month_mb": 124.6,
            "counts": {"sms_in": 18, "calls": 3, "queue_pending": 0, "queue_sent": 42, "queue_failed": 0},
            "settings": {
                "device_name": "UFI103S-410",
                "roam_guard_enabled": True,
                "sim_radio_disabled": False,
                "mobile_data_enabled": False,
                "call_auto_reject": True,
                "preferred_mode": "auto",
                "lte_band_lock": "b1_b3",
                "roam_guard_blocked_iccids": ["89440000000000000002"],
                "cpu_governor": "schedutil",
                "cpu_max_freq_khz": 800000,
                "led_mode": "smart",
                "led_night_off_enabled": True,
                "led_night_start": "23:30",
                "led_night_end": "07:00",
                "smart_thermal_enabled": True,
                "watchdog_enabled": True,
                "boot_notify_enabled": True,
                "heartbeat_enabled": False,
                "heartbeat_interval_hours": 24,
                "sms_auto_delete_modem": True,
                "sms_max_keep": 500,
                "call_max_keep": 300,
                "queue_max_keep": 300,
                "traffic_keep_days": 90,
                "auto_reboot_cron": "0 4 * * 0",
                "traffic_monthly_limit_mb": 5120,
                "traffic_auto_cut": True,
                "traffic_reset_day": 1,
                "call_reject_delay_ms": 500,
                "call_whitelist": ["+8613800000001"],
            },
        },
        "/api/system/runtime": {
            "hours": 24,
            "now_str": "2026-12-25 18:30:00",
            "upcoming": [
                {"id": "ma", "name": "Market Price & SGOV Ex-Div Poll (every 30m)" if is_en else "行情价格报警 & SGOV 除息静默轮询 (每 30 分)", "next_str": "Today 19:00" if is_en else "今天 19:00", "countdown": "in 30m" if is_en else "30分钟后", "muted": False, "running": False},
                {"id": "sc1", "name": "Subscription Clean + Gist Sync" if is_en else "多机场代理订阅清洗 + Gist 同步", "next_str": "Today 20:05" if is_en else "今天 20:05", "countdown": "in 1h 35m" if is_en else "1小时 35分后", "muted": False, "running": False},
                {"id": "sc2", "name": "Subscription Clean + Gist Sync" if is_en else "多机场代理订阅清洗 + Gist 同步", "next_str": "Today 22:05" if is_en else "今天 22:05", "countdown": "in 3h 35m" if is_en else "3小时 35分后", "muted": False, "running": False},
                {"id": "tb", "name": "Tieba Full Check-in (TiebaLite)" if is_en else "百度贴吧全吧签到 (TiebaLite)", "next_str": "Tomorrow 07:30" if is_en else "明天 07:30", "countdown": "in 13h 0m" if is_en else "13小时 0分后", "muted": False, "running": False},
                {"id": "bl", "name": "Bilibili Daily 65-EXP + Manga (2 accts)" if is_en else "Bilibili 每日 65 经验 + 漫画签到 (2 账号)", "next_str": "Tomorrow 07:35" if is_en else "明天 07:35", "countdown": "in 13h 5m" if is_en else "13小时 5分后", "muted": False, "running": False},
                {"id": "mk", "name": "Daily Market Digest (QQQM/SPYM/BTC/ETH)" if is_en else "每日行情简报与走势推送 (QQQM/SPYM/BTC/ETH)", "next_str": "Tomorrow 08:10" if is_en else "明天 08:10", "countdown": "in 13h 40m" if is_en else "13小时 40分后", "muted": False, "running": False},
                {"id": "nw", "name": "AI & Tech Digest (24h summary)" if is_en else "AI 科技前沿简报 (今日24h摘要)", "next_str": "Tomorrow 08:15" if is_en else "明天 08:15", "countdown": "in 13h 45m" if is_en else "13小时 45分后", "muted": False, "running": False},
            ],
            "active_tasks": [
                {"id": "agent", "name": "AI Agent (Codex)", "running": False, "detail": "Idle (0 MB)" if is_en else "空闲 (0 MB)"},
                {"id": "subclean", "name": "Sub Cleaner (Mihomo)" if is_en else "代理订阅清洗 (Mihomo)", "running": False, "detail": "On-demand (0 MB)" if is_en else "按需待命 (0 MB)"},
                {"id": "checkin", "name": "Bilibili / Tieba Check-in" if is_en else "B站 / 贴吧自动签到", "running": False, "detail": "Idle" if is_en else "空闲"},
                {"id": "market", "name": "Market & SGOV Monitor" if is_en else "行情与 SGOV 监控", "running": False, "detail": "Idle" if is_en else "空闲"},
                {"id": "news", "name": "AI & Tech Digest" if is_en else "AI 科技前沿简报", "running": False, "detail": "Idle" if is_en else "空闲"},
            ],
            "services": [
                {"unit": "ufi-manager", "label": "UFI-Manager Web Console" if is_en else "UFI-Manager Web 主控", "state": "active", "sub": "running", "pid": 1420, "rss_mb": 48.2, "perm": "restart_only"},
                {"unit": "adguardhome", "label": "AdGuard Home DNS", "state": "active", "sub": "running", "pid": 980, "rss_mb": 44.6, "perm": "manage"},
                {"unit": "ModemManager", "label": "ModemManager Cellular" if is_en else "ModemManager 基带", "state": "active", "sub": "running", "pid": 462, "rss_mb": 8.5, "perm": "restart_only"},
                {"unit": "NetworkManager", "label": "NetworkManager" if is_en else "NetworkManager 网络", "state": "active", "sub": "running", "pid": 310, "rss_mb": 11.4, "perm": "readonly"},
                {"unit": "avahi-daemon", "label": "Avahi mDNS (ufi.local)", "state": "active", "sub": "running", "pid": 520, "rss_mb": 2.4, "perm": "manage"},
                {"unit": "mihomo", "label": "Mihomo Core (on-demand)" if is_en else "Mihomo 代理内核（按需）", "state": "inactive", "sub": "idle (0 MB)", "pid": 0, "rss_mb": 0.0, "perm": "readonly"},
            ],
            "top_procs": [
                {"pid": 1420, "comm": "python3", "cmd": "/usr/bin/python3 /opt/ufi-manager/app.py", "cpu_pct": 1.2, "rss_mb": 48.2},
                {"pid": 980, "comm": "AdGuardHome", "cmd": "/opt/AdGuardHome/AdGuardHome -c /etc/ufi-manager/AdGuardHome.yaml", "cpu_pct": 0.4, "rss_mb": 44.6},
                {"pid": 310, "comm": "NetworkManager", "cmd": "/usr/sbin/NetworkManager --no-daemon", "cpu_pct": 0.1, "rss_mb": 11.4},
                {"pid": 462, "comm": "ModemManager", "cmd": "/usr/sbin/ModemManager", "cpu_pct": 0.2, "rss_mb": 8.5},
            ],
            "custom_hooks": [],
        },
        "/api/apns": [
            {"id": 1, "name": "CMCC (cmnet)" if is_en else "中国移动 (cmnet)", "apn": "cmnet", "ip_type": "ipv4v6", "auth_type": "none", "mcc_mnc": "46000", "is_active": 1},
            {"id": 2, "name": "Unicom (3gnet)" if is_en else "中国联通 (3gnet)", "apn": "3gnet", "ip_type": "ipv4v6", "auth_type": "none", "mcc_mnc": "46001", "is_active": 0},
            {"id": 3, "name": "Telecom (ctlte)" if is_en else "中国电信 (ctlte)", "apn": "ctlte", "ip_type": "ipv4v6", "auth_type": "none", "mcc_mnc": "46011", "is_active": 0},
            {"id": 4, "name": "Roaming SIM APN (guarded)" if is_en else "国际漫游保号 APN (漫游慎开)", "apn": "internet.roam", "ip_type": "ipv4", "auth_type": "none", "mcc_mnc": "00101", "is_active": 0},
        ],
        "/api/traffic": {
            "month_total_mb": 124.6,
            "limit_mb": 5120,
            "auto_cut": True,
            "reset_day": 1,
            "daily": [
                {"day": "2026-12-25", "sim_iccid": "898600...0001", "iface": "wwan0", "rx_bytes": 18400000, "tx_bytes": 4200000},
                {"day": "2026-12-24", "sim_iccid": "898600...0001", "iface": "wwan0", "rx_bytes": 46200000, "tx_bytes": 9800000},
                {"day": "2026-12-23", "sim_iccid": "898600...0001", "iface": "wwan0", "rx_bytes": 38900000, "tx_bytes": 7100000},
            ],
        },
        "/api/sms": [
            {"id": 18, "direction": "in", "peer": "10690000", "body": "[Cloud Auth] Your one-time sign-in code is 482910 (valid for 5 minutes). Do not share it." if is_en else "【云端安全验证】您的登录验证码是 482910，5 分钟内有效，请勿泄露他人。", "operator": "CMCC", "status": "received", "forwarded": 1, "created_at": now - 420},
            {"id": 17, "direction": "in", "peer": "10086", "body": "Account update: 48.26 GB remaining data this month, balance 126.50 CNY." if is_en else "尊敬的客户，截至 12 月 25 日您本月剩余通用流量 48.26 GB，话费余额 126.50 元。", "operator": "CMCC", "status": "received", "forwarded": 1, "created_at": now - 7200},
            {"id": 16, "direction": "out", "peer": "10086", "body": "CXLL", "operator": "CMCC", "status": "sent", "forwarded": 0, "created_at": now - 7230},
        ],
        "/api/calls": [
            {"id": 3, "caller": "+12025550199", "action": "rejected", "operator": "RoamSim-A", "note": "Auto-rejected & emailed" if is_en else "自动拒接并推送邮箱", "forwarded": 1, "created_at": now - 86400},
            {"id": 2, "caller": "+8613800138999", "action": "rejected", "operator": "CMCC", "note": "Auto-rejected & emailed" if is_en else "自动拒接并推送邮箱", "forwarded": 1, "created_at": now - 259200},
        ],
        "/api/euicc": {
            "available": True,
            "eid": "89049032000000000000000012345678",
            "free_nvram_kb": 984.5,
            "sgp22_version": "2.2.2",
            "profiles": [
                {"iccid": "89010000000000000011", "state": "enabled", "nickname": "TravelGo Dual-IMSI", "provider": "TravelGo", "name": "Global-Data-01"},
                {"iccid": "89010000000000000022", "state": "disabled", "nickname": "RoamLite Global", "provider": "RoamLite", "name": "PayAsYouGo-eSIM"},
            ],
        },
        "/api/forward/channels": [
            {"id": 1, "name": "Primary Email (SMTP SSL)" if is_en else "主接收邮箱 (SMTP SSL)", "channel_type": "smtp", "enabled": 1, "config": {"host": "smtp.example.com", "port": 465, "username": "alerts@example.com", "to": "alerts@example.com", "use_ssl": True}},
            {"id": 2, "name": "Bark iOS Push" if is_en else "Bark iPhone 强提醒", "channel_type": "bark", "enabled": 1, "config": {"server": "https://api.day.app", "group": "UFI-410"}},
        ],
        "/api/forward/rules": [
            {"id": 1, "name": "All SMS + Calls + Alerts" if is_en else "全量短信 + 来电 + 告警转发", "enabled": 1, "event_types": ["sms_in", "call_in", "boot", "sim_change", "quota_alert"], "channel_ids": [], "priority": 10},
        ],
        "/api/forward/queue": [
            {"id": 42, "event_type": "sms_in", "channel_name": "Primary Email (SMTP SSL)" if is_en else "主接收邮箱 (SMTP SSL)", "title": "[UFI103S-410] New SMS 10690000" if is_en else "[UFI103S-410] 新短信 10690000", "status": "sent", "last_error": "SMTP OK -> alerts@example.com", "created_at": now - 418},
            {"id": 41, "event_type": "market_report", "channel_name": "Primary Email (SMTP SSL)" if is_en else "主接收邮箱 (SMTP SSL)", "title": "[UFI-410 Market] QQQM $279.05(+1.53%) · BTC $94,280" if is_en else "[UFI-410 每日行情] QQQM $279.05(+1.53%) · BTC $94,280", "status": "sent", "last_error": "SMTP OK -> alerts@example.com", "created_at": now - 36000},
        ],
        "/api/wifi": {
            "network_mode": "ap_sta",
            "ap_ssid": "UFI-410-Manager",
            "ap_password": "********",
            "ap_channel": 11,
            "ap_hidden": False,
            "ap_ip": "192.168.68.1",
            "sta": {"connected": True, "ssid": "Home-WiFi-2.4G", "ip": "192.168.10.10", "rssi_dbm": -48},
            "saved_connections": [{"name": "Home-WiFi-2.4G", "type": "802-11-wireless", "active": True}],
            "clients": [{"name": "Demo-Phone", "ip": "192.168.68.42", "mac": "AA:BB:CC:DD:EE:01"}],
        },
        "/api/dns/status": {
            "installed": True,
            "running": True,
            "protection_enabled": True,
            "version": "v1.0.2",
            "rss_mb": 44.6,
            "lan_ip": "192.168.10.10",
            "lan_ipv6": "fe80::200:c2ff:fea7:5c17",
            "host_dns_self": True,
            "lan_clients": ["192.168.10.4", "192.168.10.22"],
            "lan_clients_count": 2,
            "stats": {"queries": 18420, "blocked": 5230, "blocked_pct": 28.4, "avg_ms": 1.6},
            "total_rules": 103240,
            "dns_config": {
                "upstream_dns": ["https://dns.alidns.com/dns-query", "https://doh.pub/dns-query", "tls://dot.pub"],
                "bootstrap_dns": ["223.5.5.5", "119.29.29.29"],
                "fallback_dns": ["223.5.5.5", "119.29.29.29"],
                "upstream_mode": "parallel",
                "dnssec_enabled": False,
                "cache_size": 4194304,
            },
            "filters": [
                {"id": 1, "name": "anti-AD (primary filter)" if is_en else "anti-AD (中文主力去广告)", "url": "https://anti-ad.net/adguard.txt", "rules_count": 103240, "enabled": True},
            ],
            "rewrites": [
                {"domain": "ufi.local", "answer": "192.168.10.10", "enabled": True},
                {"domain": "nas.lan", "answer": "192.168.10.20", "enabled": True},
            ],
            "user_rules": ["@@||s3.amazonaws.com^"],
            "recent_logs": [
                {"domain": "ad.doubleclick.net", "qtype": "A", "client": "192.168.10.4", "blocked": True, "reason": "FilteredBlackList", "elapsed_ms": 1.2},
                {"domain": "api.github.com", "qtype": "A", "client": "192.168.10.22", "blocked": False, "reason": "NotFilteredNotFound", "elapsed_ms": 2.4},
                {"domain": "ufi.local", "qtype": "A", "client": "192.168.10.4", "blocked": False, "reason": "Rewrite", "elapsed_ms": 0.6},
            ],
        },
        "/api/subclean/status": {
            "running": False,
            "mihomo_installed": True,
            "on_cellular_or_hotspot": False,
            "ip_cache_count": 64,
            "local_sub_url": "http://ufi.local/sub/clean.yaml",
            "config": {
                "enabled": True,
                "skip_on_cellular": True,
                "schedule_hours": [8, 11, 14, 17, 20, 22],
                "concurrency": 6,
                "ip_cache_hours": 36,
                "gist_user": "demo-user",
                "gist_id": "00000000000000000000000000000000",
                "gist_filename": "clean.yaml",
                "gist_raw_url": "https://gist.githubusercontent.com/demo-user/00000000000000000000000000000000/raw/clean.yaml",
                "gist_token_set": True,
                "local_token": "",
                "custom_rules": "",
            },
            "subs": [
                {"id": 1, "name": "Source A (Quota)" if is_en else "机场 A (按量)", "billing_type": "traffic", "enabled": 1, "last_status": "ok", "last_node_count": 48, "upload_bytes": 21474836480, "download_bytes": 150323855360, "total_bytes": 1073741824000, "expire_ts": 0},
                {"id": 2, "name": "Source B (Annual)" if is_en else "机场 B (包年)", "billing_type": "time", "enabled": 1, "last_status": "ok", "last_node_count": 62, "upload_bytes": 10737418240, "download_bytes": 85899345920, "total_bytes": 536870912000, "expire_ts": int(now + 280 * 86400)},
            ],
            "last_result": {
                "updated_str": "2026-12-25 17:06:12",
                "duration_sec": 181,
                "total_raw": 160,
                "alive_count": 138,
                "gemini_ok": 42,
                "chatgpt_ok": 118,
                "claude_ok": 115,
                "residential_count": 16,
                "gist_synced": True,
                "gist_msg": "Pushed to Secret Gist" if is_en else "已推送至 Secret Gist",
                "nodes": [
                    {"clean_name": "TW-01 · Res · Gem · GPT · Cla" if is_en else "🇹🇼 台01·宅优·Gem·GPT·Cla", "region": "TW", "delay_ms": 68, "exit_ip": "114.32.x.x", "purity_tag": "Res·A" if is_en else "宅·优", "checks": {"gemini": "ok", "chatgpt": "ok", "claude": "ok", "netflix": "full", "google": "ok", "github": "ok"}, "sub_name": "Source A" if is_en else "机场 A"},
                    {"clean_name": "US-01 · Res · Gem · GPT · Cla" if is_en else "🇺🇸 美01·宅优·Gem·GPT·Cla", "region": "US", "delay_ms": 142, "exit_ip": "73.15.x.x", "purity_tag": "Res·A" if is_en else "宅·优", "checks": {"gemini": "ok", "chatgpt": "ok", "claude": "ok", "netflix": "full", "google": "ok", "github": "ok"}, "sub_name": "Source B" if is_en else "机场 B"},
                    {"clean_name": "JP-01 · DC · Gem · GPT · Cla" if is_en else "🇯🇵 日01·机良·Gem·GPT·Cla", "region": "JP", "delay_ms": 84, "exit_ip": "45.76.x.x", "purity_tag": "DC·B" if is_en else "机·良", "checks": {"gemini": "ok", "chatgpt": "ok", "claude": "ok", "netflix": "orig", "google": "ok", "github": "ok"}, "sub_name": "Source A" if is_en else "机场 A"},
                    {"clean_name": "HK-01 · 0.5x · Fast DL" if is_en else "🇭🇰 港01·0.5x·高速下载", "region": "HK", "delay_ms": 38, "exit_ip": "103.21.x.x", "purity_tag": "DC·B" if is_en else "机·良", "checks": {"gemini": "region", "chatgpt": "region", "claude": "region", "netflix": "full", "google": "ok", "github": "ok"}, "sub_name": "Source B" if is_en else "机场 B"},
                ],
            },
            "runs": [{"id": 12, "trigger_type": "scheduled", "status": "ok", "alive_count": 138, "gemini_ok": 42, "gist_synced": 1, "duration_sec": 74.2, "created_at": now - 4800}],
            "progress": {"running": False, "logs": ["[17:05:01] Lock acquired, fetching 2 subscription feeds..." if is_en else "[17:05:01] 获取全局排他锁成功，开始拉取 2 个订阅源...", "[17:06:12] Done: 138/160 alive, 42 Gemini unlocked, pushed to Secret Gist." if is_en else "[17:06:12] 清洗完成：存活 138/160，Gemini 解锁 42，已推送 Secret Gist！"]},
        },
        "/api/checkin/status": {
            "running": False,
            "on_cellular_or_hotspot": False,
            "config": {
                "skip_on_cellular": True,
                "push_report": True,
                "bili_enabled": True,
                "bili_time": "07:35",
                "bili_sessdata_set": True,
                "bili_jct_set": True,
                "bili_uid": "10000001",
                "bili_coin_target": 5,
                "bili_coin_reserve": 5,
                "bili_coin_like": True,
                "bili_stop_coin_lv6": False,
                "bili_live_sign": False,
                "bili_manga_sign": True,
                "bili_extra_accounts": [
                    {"id": "bili_2", "label": "Alt #2" if is_en else "副账号 #2", "username": "DemoAlt_Bili", "uid": "10000002", "enabled": True, "sessdata_set": True, "jct_set": True},
                ],
                "tieba_enabled": True,
                "tieba_time": "07:30",
                "tieba_bduss_set": True,
                "tieba_stoken_set": True,
                "tieba_use_msign": True,
                "tieba_delay_sec": 2.0,
            },
            "last_bili": {
                "ok": True,
                "username": "DemoMain_Bili",
                "level": 6,
                "money": 482.5,
                "today_exp": 65,
                "updated_str": "2026-12-25 07:35:22",
                "tasks": {"login": True, "watch": True, "share": True, "coins": 5, "live": "Off" if is_en else "未启用", "manga": "Signed" if is_en else "今日已签"},
                "accounts": [
                    {"ok": True, "label": "Primary" if is_en else "主账号", "username": "DemoMain_Bili", "level": 6, "today_exp": 65},
                    {"ok": True, "label": "Alt #2" if is_en else "副账号 #2", "username": "DemoAlt_Bili", "level": 5, "today_exp": 65},
                ],
            },
            "last_tieba": {"total_bars": 96, "done_total": 96, "msign_count": 32, "single_count": 64, "failed_count": 0, "bonus_exp": 512},
            "runs": [
                {"id": 9, "service": "bili", "status": "ok", "summary": "Bilibili 2/2 OK: DemoMain_Bili(Lv.6) 65/65 · DemoAlt_Bili(Lv.5) 65/65" if is_en else "B站 2/2 账号完成：DemoMain_Bili(Lv.6) 65/65 · DemoAlt_Bili(Lv.5) 65/65", "created_at": now - 39000},
                {"id": 8, "service": "tieba", "status": "ok", "summary": "Tieba check-in 96/96 (batch 32 + single 64)" if is_en else "贴吧全吧签到完成 96/96（一键签 32 + 补签 64）", "created_at": now - 39300},
            ],
            "progress": {"running": False, "logs": ["[07:35:02] [Primary] DemoMain_Bili (Lv.6) 65/65 EXP done" if is_en else "[07:35:02] [主账号] DemoMain_Bili (Lv.6) 65/65 EXP 完成", "[07:35:18] [Alt #2] DemoAlt_Bili (Lv.5) 65/65 EXP done" if is_en else "[07:35:18] [副账号 #2] DemoAlt_Bili (Lv.5) 65/65 EXP 完成"]},
        },
        "/api/market/status": {
            "running": False,
            "has_chart": True,
            "config_path": "/opt/ufi-automations/config/market_watch.json",
            "settings": {"market_enabled": True, "market_schedule_time": "08:10", "market_alert_interval_min": 30, "market_push_email": True, "intel_skip_on_cellular": True},
            "watch_config": {
                "watchlist": [
                    {"symbol": "QQQM", "label": "QQQM (Nasdaq-100 ETF)" if is_en else "QQQM (纳指100 ETF)", "short": "QQQM", "category": "etf", "chart": True},
                    {"symbol": "SPYM", "label": "SPYM (S&P 500 ETF)" if is_en else "SPYM (标普500 ETF)", "short": "SPYM", "category": "etf", "chart": True},
                    {"symbol": "BTC-USD", "label": "BTC (Bitcoin)" if is_en else "BTC (比特币)", "short": "BTC-USD", "category": "crypto", "chart": True},
                    {"symbol": "ETH-USD", "label": "ETH (Ethereum)" if is_en else "ETH (以太坊)", "short": "ETH-USD", "category": "crypto", "chart": True},
                    {"symbol": "SGOV", "label": "SGOV (0-3m T-Bill ETF)" if is_en else "SGOV (美债0-3月ETF)", "short": "SGOV", "category": "bond_etf", "chart": False},
                ],
                "chart_days": 30,
                "alerts": [{"id": "btc_drop_8", "symbol": "BTC-USD", "type": "pct_drop", "value": 8.0, "cooldown_hours": 12, "enabled": True}],
                "dividend_watch": [{"symbol": "SGOV", "label": "SGOV Monthly Ex-Dividend Alert" if is_en else "SGOV 月度除息日提醒", "schedule": "monthly_first_biz_day", "remind_days_before": [3, 1, 0], "enabled": True}],
            },
            "last": {
                "updated_str": "2026-12-25 08:10:04",
                "items": [
                    {"symbol": "QQQM", "short": "QQQM", "label": "QQQM (Nasdaq-100 ETF)" if is_en else "QQQM (纳指100 ETF)", "category": "etf", "chart": True, "price": s_qqqm[-1]["close"], "change_1d_pct": 1.53, "change_7d_pct": 2.41, "change_30d_pct": 4.28, "last_day": "2026-12-24", "series": s_qqqm},
                    {"symbol": "SPYM", "short": "SPYM", "label": "SPYM (S&P 500 ETF)" if is_en else "SPYM (标普500 ETF)", "category": "etf", "chart": True, "price": s_spym[-1]["close"], "change_1d_pct": 1.48, "change_7d_pct": 1.85, "change_30d_pct": 3.12, "last_day": "2026-12-24", "series": s_spym},
                    {"symbol": "BTC-USD", "short": "BTC-USD", "label": "BTC (Bitcoin)" if is_en else "BTC (比特币)", "category": "crypto", "chart": True, "price": s_btc[-1]["close"], "change_1d_pct": 2.16, "change_7d_pct": 5.40, "change_30d_pct": 7.82, "last_day": "2026-12-25", "series": s_btc},
                    {"symbol": "ETH-USD", "short": "ETH-USD", "label": "ETH (Ethereum)" if is_en else "ETH (以太坊)", "category": "crypto", "chart": True, "price": s_eth[-1]["close"], "change_1d_pct": -0.64, "change_7d_pct": 3.18, "change_30d_pct": 6.45, "last_day": "2026-12-25", "series": s_eth},
                    {"symbol": "SGOV", "short": "SGOV", "label": "SGOV (0-3m T-Bill ETF)" if is_en else "SGOV (美债0-3月ETF)", "category": "bond_etf", "chart": False, "price": 100.29, "change_1d_pct": -0.29, "change_7d_pct": 0.08, "change_30d_pct": 0.34, "last_day": "2026-12-24", "series": s_sgov},
                ],
                "dividends": [
                    {"symbol": "SGOV", "label": "SGOV Monthly Ex-Dividend Alert" if is_en else "SGOV 月度除息日提醒", "last_div_date": "2026-12-18", "last_div_amount": 0.3340, "next_ex_date": "2027-01-04", "days_until": 10},
                ],
            },
            "runs": [{"id": 5, "service": "market", "status": "ok", "summary": "QQQM $279.05(+1.53%) · SPYM $85.55(+1.48%) · BTC $94,280 · SGOV ex-div in 10d" if is_en else "QQQM $279.05(+1.53%) · SPYM $85.55(+1.48%) · BTC $94,280 · SGOV距除息10天", "created_at": now - 36000}],
        },
        "/api/news/status": {
            "running": False,
            "config_path": "/opt/ufi-automations/config/news_feeds.json",
            "settings": {"news_enabled": True, "news_schedule_time": "08:15", "news_window_days": 1, "news_provider_id": 1, "news_model": "deepseek-chat", "news_reasoning_effort": "off", "news_push_email": True},
            "feeds_config": {"feeds": [{"name": "OpenAI News", "url": "https://openai.com/news/rss.xml", "enabled": True}, {"name": "Google DeepMind", "url": "https://deepmind.google/blog/rss.xml", "enabled": True}, {"name": "Hugging Face", "url": "https://huggingface.co/blog/feed.xml", "enabled": True}], "max_items_to_llm": 18},
            "last": {
                "updated_str": "2026-12-25 08:15:18",
                "window_label": "Today 24h" if is_en else "今日 24h",
                "model": "deepseek-chat",
                "tokens_in": 1280,
                "tokens_out": 690,
                "report_md": (
                    "## 1. Key Signals\n- **Inference cost drops further**: lightweight reasoning models expand edge usability.\n- **Open multimodal agents mature**: local tool-calling and context compaction become standard.\n- **Dedicated inference utilization peaks**: low-latency serving drives real-time voice/video.\n\n## 2. Highlights & Releases\n- **Lightweight Edge AI Agents**: zero-Node.js pure Python orchestrator runs smoothly on 512 MB ARM64 devices [Source](https://huggingface.co/blog)\n- **Open-Weight Model Milestone**: narrows coding & math gaps vs closed flagships [Source](https://deepmind.google/blog)\n\n## 3. Outlook\n- Watch low-power ARM automation agents and standardized MCP tool ecosystems."
                    if is_en else
                    "## 一、核心风向（3 句话速览）\n- **推理成本持续下探**：新一代轻量推理模型在端侧与边缘设备可用性显著提升。\n- **开源多模态 Agent 加速演进**：本地工具调用与长上下文压缩成为开发者标配。\n- **专用推理硬件利用率创新高**：低延迟高吞吐架构推动实时语音/视频交互普及。\n\n## 二、重磅动态与技术突破\n- **边缘端 AI Agent 轻量化实践**：零 Node.js 纯 Python 方案可在 512MB 内存 ARM64 设备流畅编排定时任务 [原文](https://huggingface.co/blog)\n- **新一代开放权重模型发布**：在代码与数学基准测试中缩小与闭源旗舰差距 [原文](https://deepmind.google/blog)\n\n## 三、前沿趋势前瞻\n- 建议关注低功耗 ARM 设备的本地自动化代理与 MCP 工具标准化生态。"
                ),
            },
            "runs": [{"id": 4, "service": "news", "status": "ok", "summary": "Today 24h: 16 items · deepseek-chat (1280in/690out tokens)" if is_en else "今日 24h 精选 16 条 · 模型 deepseek-chat (1280in/690out tokens)", "created_at": now - 35700}],
        },
        "/api/agent/status": {
            "busy": False,
            "providers": [
                {"id": 1, "name": "DeepSeek Official" if is_en else "DeepSeek 官方", "provider_type": "deepseek", "base_url": "https://api.deepseek.com", "default_model": "deepseek-flash", "models": ["deepseek-flash", "deepseek-v4-pro", "deepseek-chat", "deepseek-reasoner"], "direct_only": 1, "has_key": True, "api_key_masked": "sk-dem...1001"},
                {"id": 2, "name": "OpenAI / GPT Relay" if is_en else "OpenAI / GPT 中转站", "provider_type": "openai", "base_url": "https://relay.example.com/v1", "default_model": "gpt-6.3-astra", "models": ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-5.5", "codex-auto-review"], "direct_only": 1, "has_key": True, "api_key_masked": "sk-dem...2002"},
            ],
            "config": {"provider_id": 1, "model": "deepseek-flash", "reasoning_effort": "low"},
            "messages": [
                {"id": 1, "role": "user", "content": "Inspect the current market & SGOV config, and enable a QQQM alert below $250." if is_en else "帮我查看当前行情与 SGOV 除息配置，并给 QQQM 加一个跌破 250 美元的价格提醒。", "created_at": now - 180},
                {
                    "id": 2,
                    "role": "assistant",
                    "model": "deepseek-flash",
                    "tokens_in": 1820,
                    "tokens_out": 148,
                    "reasoning": "Read /opt/ufi-automations/config/market_watch.json first, inspect alerts structure, then edit cleanly and auto-commit a Git snapshot." if is_en else "先用 read_file 查看 /opt/ufi-automations/config/market_watch.json，确认现有 alerts 结构后再用 edit_file 精准更新并自动触发 Git 快照。",
                    "tool_calls": [
                        {"step": 1, "tool": "read_file", "args": {"path": "/opt/ufi-automations/config/market_watch.json"}, "result": "OK (83 lines)"},
                        {"step": 2, "tool": "edit_file", "args": {"path": "/opt/ufi-automations/config/market_watch.json", "old_text": "enabled: false", "new_text": "enabled: true"}, "result": "OK: updated & Git snapshot created" if is_en else "OK: 已精准更新并自动 Git 快照"},
                    ],
                    "content": "Updated config and created a Git snapshot:\n1. Enabled `QQQM` alert below `$250.00` (24h cooldown).\n2. `SGOV` monthly ex-dividend reminder stays active (next est. `2027-01-04`, reminders at T-3d / T-1d / T-0)." if is_en else "已完成配置更新并自动生成 Git 快照：\n1. 已启用 `QQQM` 跌破 `$250.00` 价格提醒（24 小时冷却防刷屏）。\n2. `SGOV` 月度除息日提醒保持开启（预计下次除息 `2027-01-04`，提前 3 天 / 1 天 / 当天推送）。",
                    "created_at": now - 176,
                },
            ],
            "git_snapshots": [
                {"hash": "a1b2c3d", "date": "2026-12-25", "msg": "agent(edit): config/market_watch.json"},
                {"hash": "f0e1d2c", "date": "2026-12-25", "msg": "init: default market_watch.json and news_feeds.json"},
            ],
        },
        "/api/system/events": [
            {"id": 10, "level": "info", "category": "market", "message": "Daily market digest sent" if is_en else "每日行情简报推送完成", "created_at": now - 36000},
        ],
    }


DEMO_PHRASE_REPLACES = [
    ("检测到漫游（如 giffgaff）自动禁止/切断移动数据，零流量偷跑", "检测到国际漫游状态自动禁止/切断移动数据，防止产生漫游流量费用"),
    ("例如 giffgaff 卡的 ICCID", "输入需永久禁流的漫游保号卡 ICCID"),
    ("giffgaff 余额 (*100#)", "余额查询 (*100#)"),
    ("英国 giffgaff 内地漫游发送", "支持漫游保号卡发送"),
    ("宿舍低存在感", "室内低存在感"),
    ("宿舍睡觉不晃眼，高温红灯告警仍保留", "夜间防光污染，高温红灯告警仍保留"),
    ("宿舍/内网直连秒拉", "局域网内直连拉取"),
    ("防止偷跑流量", "避免产生蜂窝流量"),
]

# Generic fallback regexes: even if future edits rephrase static HTML/JS strings,
# personal carrier or location hints are still neutralized automatically in demo screenshots.
DEMO_GENERIC_REGEXES = [
    (re.compile(r"英国\s*giffgaff", re.IGNORECASE), "国际漫游保号卡"),
    (re.compile(r"giffgaff", re.IGNORECASE), "漫游保号卡"),
    (re.compile(r"香港中国电信(?:大湾区)?蓝卡"), "国际漫游保号卡"),
    (re.compile(r"港卡"), "漫游卡"),
    (re.compile(r"家里/宿舍|家/宿舍|全屋/全宿舍"), "室内/局域网"),
    (re.compile(r"宿舍"), "室内"),
    (re.compile(r"零流量偷跑"), "零蜂窝流量消耗"),
    (re.compile(r"偷跑流量"), "消耗蜂窝流量"),
    (re.compile(r"fastaitoken\.com", re.IGNORECASE), "relay.example.com"),
]


def sanitize_demo_text(text: str) -> str:
    """Applies phrase + generic regex sanitization strictly in memory for public demo screenshots."""
    for old, new in DEMO_PHRASE_REPLACES:
        text = text.replace(old, new)
    for pat, repl in DEMO_GENERIC_REGEXES:
        text = pat.sub(repl, text)
    return text


class DemoHTTPHandler(http.server.BaseHTTPRequestHandler):
    payloads: dict = {}

    def log_message(self, fmt, *args):
        pass

    def _send_bytes(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path == "/":
            html = sanitize_demo_text((STATIC_DIR / "index.html").read_text(encoding="utf-8"))
            return self._send_bytes(200, html.encode("utf-8"), "text/html; charset=utf-8")
        if path.startswith("/static/"):
            fp = STATIC_DIR / path[len("/static/"):]
            if fp.is_file():
                ct = mimetypes.guess_type(str(fp))[0] or "application/octet-stream"
                if fp.suffix.lower() in {".js", ".html"}:
                    txt = sanitize_demo_text(fp.read_text(encoding="utf-8"))
                    return self._send_bytes(200, txt.encode("utf-8"), f"{ct}; charset=utf-8")
                return self._send_bytes(200, fp.read_bytes(), f"{ct}; charset=utf-8")
            return self._send_bytes(404, b"not found", "text/plain")
        if path in self.payloads:
            body = json.dumps({"ok": True, "message": "ok", "data": self.payloads[path]}, ensure_ascii=False).encode("utf-8")
            return self._send_bytes(200, body, "application/json; charset=utf-8")
        body = json.dumps({"ok": True, "message": "ok", "data": {}}, ensure_ascii=False).encode("utf-8")
        return self._send_bytes(200, body, "application/json; charset=utf-8")

    def do_POST(self):
        ln = int(self.headers.get("Content-Length", "0") or 0)
        if ln > 0:
            self.rfile.read(ln)
        body = json.dumps({"ok": True, "message": "Demo mode OK", "data": {}}, ensure_ascii=False).encode("utf-8")
        return self._send_bytes(200, body, "application/json; charset=utf-8")


class MiniCDPClient:
    """Tiny pure-stdlib RFC 6455 WebSocket client for Chrome/Edge DevTools Protocol (zero pip deps!)."""

    def __init__(self, ws_url: str):
        u = urllib.parse.urlparse(ws_url)
        host = u.hostname or "127.0.0.1"
        port = u.port or 80
        path = u.path + (f"?{u.query}" if u.query else "")
        self.sock = socket.create_connection((host, port), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("WebSocket handshake failed")
            buf += chunk
        self._extra = buf.split(b"\r\n\r\n", 1)[1]
        self._msg_id = 0

    def _recv_exact(self, n: int) -> bytes:
        out = bytearray()
        if self._extra:
            take = min(n, len(self._extra))
            out.extend(self._extra[:take])
            self._extra = self._extra[take:]
        while len(out) < n:
            chunk = self.sock.recv(n - len(out))
            if not chunk:
                raise RuntimeError("CDP socket closed")
            out.extend(chunk)
        return bytes(out)

    def _send_text(self, text: str):
        payload = text.encode("utf-8")
        mask = os.urandom(4)
        header = bytearray([0x81])
        ln = len(payload)
        if ln < 126:
            header.append(0x80 | ln)
        elif ln < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", ln))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", ln))
        header.extend(mask)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def _recv_frame(self) -> tuple[int, bytes]:
        b1, b2 = self._recv_exact(2)
        opcode = b1 & 0x0F
        ln = b2 & 0x7F
        if ln == 126:
            ln = struct.unpack("!H", self._recv_exact(2))[0]
        elif ln == 127:
            ln = struct.unpack("!Q", self._recv_exact(8))[0]
        if b2 & 0x80:
            mask = self._recv_exact(4)
            raw = self._recv_exact(ln)
            data = bytes(b ^ mask[i & 3] for i, b in enumerate(raw))
        else:
            data = self._recv_exact(ln)
        return opcode, data

    def call(self, method: str, params: dict | None = None) -> dict:
        self._msg_id += 1
        mid = self._msg_id
        self._send_text(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            op, data = self._recv_frame()
            if op == 8:
                raise RuntimeError("CDP closed")
            if op == 9:
                continue
            if op != 1:
                continue
            msg = json.loads(data.decode("utf-8", errors="replace"))
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method} error: {msg['error']}")
                return msg.get("result") or {}

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


def find_browser() -> str:
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        shutil.which("google-chrome") or "",
        shutil.which("chromium") or "",
        shutil.which("microsoft-edge") or "",
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    raise RuntimeError("未找到本地 Chrome / Edge 浏览器，无法生成文档截图")


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


TABS_TO_CAPTURE = [
    ("01_dash", "dash", None),
    ("02_cell", "cell", None),
    ("03_sms", "sms", None),
    ("04_calls", "calls", None),
    ("05_euicc", "euicc", None),
    ("06_fwd", "fwd", None),
    ("07_wifi", "wifi", None),
    ("08_dns", "dns", None),
    ("09_sub", "sub", None),
    ("10_checkin", "checkin", None),
    ("11_intel_market", "intel", "switchIntelMode('market')"),
    ("11b_intel_news", "intel", "switchIntelMode('news')"),
    ("12_term_agent", "term", "switchTermMode('agent')"),
    ("12b_term_shell", "term", "switchTermMode('shell')"),
    ("13_sys", "sys", None),
]


def capture_all():
    browser = find_browser()
    for d in (OUT_DESKTOP, OUT_MOBILE, OUT_EN_DESKTOP, OUT_EN_MOBILE):
        d.mkdir(parents=True, exist_ok=True)

    http_port = find_free_port()
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", http_port), DemoHTTPHandler)
    t_srv = threading.Thread(target=httpd.serve_forever, daemon=True)
    t_srv.start()

    cdp_port = find_free_port()
    prof_dir = tempfile.mkdtemp(prefix="ufi_docshot_")
    proc = subprocess.Popen(
        [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--hide-scrollbars",
            f"--remote-debugging-port={cdp_port}",
            f"--user-data-dir={prof_dir}",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    cdp = None
    cjk_leaks = {}
    try:
        ws_url = None
        for _ in range(40):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json", timeout=2) as r:
                    targets = json.loads(r.read().decode("utf-8"))
                page_t = next((t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")), None)
                if page_t:
                    ws_url = page_t["webSocketDebuggerUrl"]
                    break
            except Exception:
                time.sleep(0.25)
        if not ws_url:
            raise RuntimeError("Headless browser DevTools 未能在 10 秒内就绪")

        cdp = MiniCDPClient(ws_url)
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")

        def _snap(out_file: Path):
            res = cdp.call("Page.captureScreenshot", {"format": "png", "fromSurface": True})
            out_file.write_bytes(base64.b64decode(res["data"]))

        audit_js = r"""(function(){
          var re = /[\u4e00-\u9fff]/;
          var leaks = [];
          var w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, null);
          var n;
          while((n = w.nextNode())){
            var el = n.parentElement;
            if(!el) continue;
            if(el.closest('[data-i18n-skip="1"],script,style,svg,#btnTopLang,#termOutput,#subProgLog,#ckProgLog')) continue;
            var style = window.getComputedStyle(el);
            if(style.display==='none' || style.visibility==='hidden') continue;
            var rect = el.getBoundingClientRect();
            if(rect.width===0 && rect.height===0) continue;
            var t = (n.nodeValue||'').trim();
            if(t && re.test(t)) leaks.push(t.slice(0,80));
          }
          var els = document.querySelectorAll('[placeholder],[title],[aria-label]');
          for(var i=0;i<els.length;i++){
            var e = els[i];
            if(e.closest('[data-i18n-skip="1"],#btnTopLang')) continue;
            var r2 = e.getBoundingClientRect();
            if(r2.width===0 && r2.height===0) continue;
            ['placeholder','title','aria-label'].forEach(function(a){
              var v = e.getAttribute(a)||'';
              if(v && re.test(v)) leaks.push('['+a+'] '+v.slice(0,60));
            });
          }
          return JSON.stringify(Array.from(new Set(leaks)));
        })()"""

        for lang, out_desk, out_mob in [("zh", OUT_DESKTOP, OUT_MOBILE), ("en", OUT_EN_DESKTOP, OUT_EN_MOBILE)]:
            DemoHTTPHandler.payloads = build_demo_api_payloads(lang)

            # 1. Desktop Landscape (1440 x 900)
            cdp.call("Emulation.setDeviceMetricsOverride", {
                "width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False,
            })
            cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{http_port}/?lang={lang}"})
            time.sleep(1.5 if lang == "en" else 1.2)

            cdp.call("Runtime.evaluate", {"expression": "applyTheme('light', false); window.scrollTo(0,0);"})
            time.sleep(0.4)
            _snap(out_desk / "00_hero_light.png")

            cdp.call("Runtime.evaluate", {"expression": "applyTheme('dark', false); window.scrollTo(0,0);"})
            time.sleep(0.35)

            for fname, tab_id, extra_js in TABS_TO_CAPTURE:
                js = f"switchTab('{tab_id}');" + (f" {extra_js};" if extra_js else "") + " window.scrollTo(0,0);"
                cdp.call("Runtime.evaluate", {"expression": js})
                time.sleep(0.48 if lang == "en" else 0.4)
                if lang == "en":
                    res = cdp.call("Runtime.evaluate", {"expression": audit_js, "returnByValue": True})
                    val = res.get("result", {}).get("value", "[]")
                    found = json.loads(val) if isinstance(val, str) else []
                    if found:
                        cjk_leaks[fname] = found
                _snap(out_desk / f"{fname}.png")
            print(f"[{lang}/desktop] Generated {len(TABS_TO_CAPTURE) + 1} screenshots -> {out_desk}")

            # 2. Mobile Portrait (390 x 844)
            cdp.call("Emulation.setDeviceMetricsOverride", {
                "width": 390, "height": 844, "deviceScaleFactor": 1.5, "mobile": True,
            })
            time.sleep(0.35)
            mobile_cnt = 0
            for fname, tab_id, extra_js in TABS_TO_CAPTURE:
                if fname.startswith(("11b_", "12b_")):
                    continue
                js = f"switchTab('{tab_id}');" + (f" {extra_js};" if extra_js else "") + " window.scrollTo(0,0);"
                cdp.call("Runtime.evaluate", {"expression": js})
                time.sleep(0.42 if lang == "en" else 0.36)
                _snap(out_mob / f"{fname}.png")
                mobile_cnt += 1
            print(f"[{lang}/mobile]  Generated {mobile_cnt} screenshots -> {out_mob}")

        if cjk_leaks:
            print("\n[AUDIT] CJK text leaks detected in EN desktop tabs:")
            for tab, items in cjk_leaks.items():
                print(f"  {tab}: {len(items)} leak(s)")
                for it in items[:25]:
                    print(f"    - {it}")
        else:
            print("\n[AUDIT] 0 CJK leaks across all EN desktop tabs!")

    finally:
        if cdp:
            cdp.close()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        httpd.shutdown()
        shutil.rmtree(prof_dir, ignore_errors=True)


if __name__ == "__main__":
    capture_all()
