#!/usr/bin/env python3
"""
Multi-Airport Proxy Subscription Aggregator, Unlock/Purity Cleaner & GitHub Gist Sync Engine
for UFI103S_V02 (MSM8916 Debian 12, 500MB RAM / ARM64).

Architecture Highlights:
  - Zero Idle RAM: Mihomo ARM64 (/usr/local/bin/mihomo) runs strictly on-demand inside
    /tmp/subclean-mihomo and is always terminated in `finally:` after cleaning + Gist upload.
  - Concurrency Safety: Multi-slot Mihomo listeners (SLOT_0..SLOT_N on 127.0.0.1:17900+) allow
    race-free parallel probing capped at 5~8 workers, serialized globally via flock (/tmp/ufi-heavy.lock).
  - Cellular Protection: Scheduled runs auto-skip when default route is cellular (wwan0/rmnet*) or
    hostapd hotspot is active (unless manually forced).
  - Exact FlClash / subs-check Probes:
      * Connectivity delay via Mihomo API (gstatic generate_204)
      * Gemini (gemini.google.com/ 3-letter country code -> ok / region-unsupported / fail)
      * ChatGPT (api.openai.com/compliance/cookie_requirements -> ok / region / fail)
      * Claude + Exit IP (claude.ai/cdn-cgi/trace -> single 250B request gives IP + Claude region!)
      * Netflix (title 81280792 / 70143836 -> full / orig / fail)
      * Google, GitHub, YouTube Premium
      * IP Purity (my.ippure.com/v1/info with ip-api fallback + 36h SQLite exit-IP cache & in-flight dedup)
  - Strategy Groups (Anti-Ban Design):
      * Mainstream auto-failover groups use `type: fallback` (NEVER `url-test`) to keep IP sticky!
      * All regions also get full manual `type: select` groups preserving low-multiplier download nodes.
      * Top-level `🤖 AI 专用` group decouples AI traffic (Gemini/ChatGPT/Claude) from bulk downloads.
  - GFW-Proof Cloud Sync: Uploads clean.yaml to GitHub Secret Gist through the running Mihomo's
    just-verified GitHub-reachable live node (with multi-node retry + direct fallback).
"""
import asyncio
import base64
import contextlib
import copy
import datetime
import fcntl
import gzip
import http.client
import json
import os
import re
import shutil
import ssl
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

http.client._MAXLINE = 65536

import aiohttp
import yaml

MIHOMO_BIN = "/usr/local/bin/mihomo"
DATA_DIR = "/var/lib/ufi-manager/subclean"
CLEAN_YAML_PATH = os.path.join(DATA_DIR, "clean.yaml")
LAST_RESULT_PATH = os.path.join(DATA_DIR, "last_result.json")
HEAVY_LOCK_PATH = "/tmp/ufi-heavy.lock"
RUN_TMP_DIR = "/tmp/subclean-mihomo"
LIVE_LOG_PATH = "/tmp/subclean.log"

MIHOMO_API_PORT = 19090
MIHOMO_UPLOAD_PORT = 17890
MIHOMO_SLOT_BASE = 17900

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

INFO_NODE_RE = re.compile(
    r"(剩余流量|套餐到期|过期时间|距离下次|官网|失联|重置|邀请|教程|tg群|公告|频道|"
    r"防失联|更新订阅|到期|流量剩余|导航|客服|联系|说明|地址发布|最新网址|订阅转换|"
    r"expire|traffic|remaining|website|official)",
    re.IGNORECASE,
)

MULTIPLIER_RE = re.compile(r"(?:^|[\s\[\(\|\-_×xX*])(\d+(?:\.\d+)?)\s*(?:倍|[xX×])(?=$|[\s\]\)\|\-_])")

GEMINI_RE = re.compile(r',2,1,200,"([A-Z]{3})"')
GEMINI_BLOCKED_A3 = {"CHN", "RUS", "BLR", "CUB", "IRN", "PRK", "SYR", "HKG", "MAC"}
CLAUDE_BLOCKED_A2 = {"AF", "BY", "CN", "CU", "HK", "IR", "KP", "MO", "RU", "SY"}

# Alpha-3 -> Alpha-2 mapping for common Gemini regions
A3_TO_A2 = {
    "USA": "US", "TWN": "TW", "JPN": "JP", "SGP": "SG", "GBR": "GB",
    "DEU": "DE", "TUR": "TR", "KOR": "KR", "CAN": "CA", "FRA": "FR",
    "NLD": "NL", "AUS": "AU", "IND": "IN", "MYS": "MY", "THA": "TH",
    "VNM": "VN", "PHL": "PH", "IDN": "ID", "ARG": "AR", "BRA": "BR",
    "CHE": "CH", "SWE": "SE", "ITA": "IT", "ESP": "ES", "POL": "PL",
    "IRL": "IE", "FIN": "FI", "NOR": "NO", "AUT": "AT", "BEL": "BE",
    "NZL": "NZ", "ARE": "AE", "ISR": "IL", "ZAF": "ZA", "MEX": "MX",
    "CHL": "CL", "COL": "CO", "UKR": "UA", "ROU": "RO", "CZE": "CZ",
    "HUN": "HU", "PRT": "PT", "GRC": "GR", "DNK": "DK", "LUX": "LU",
}

# Region code -> (flag, full_cn_name, short_cn_name, is_mainstream)
REGIONS = {
    "TW": ("🇹🇼", "台湾", "台", True),
    "US": ("🇺🇸", "美国", "美", True),
    "JP": ("🇯🇵", "日本", "日", True),
    "SG": ("🇸🇬", "狮城", "狮", True),
    "HK": ("🇭🇰", "香港", "港", True),
    "GB": ("🇬🇧", "英国", "英", False),
    "DE": ("🇩🇪", "德国", "德", False),
    "TR": ("🇹🇷", "土耳其", "土", False),
    "KR": ("🇰🇷", "韩国", "韩", False),
    "CA": ("🇨🇦", "加拿大", "加", False),
    "FR": ("🇫🇷", "法国", "法", False),
    "NL": ("🇳🇱", "荷兰", "荷", False),
    "AU": ("🇦🇺", "澳大利亚", "澳", False),
    "IN": ("🇮🇳", "印度", "印", False),
    "MY": ("🇲🇾", "马来西亚", "马", False),
    "TH": ("🇹🇭", "泰国", "泰", False),
    "VN": ("🇻🇳", "越南", "越", False),
    "PH": ("🇵🇭", "菲律宾", "菲", False),
    "ID": ("🇮🇩", "印尼", "印尼", False),
    "AR": ("🇦🇷", "阿根廷", "阿", False),
    "BR": ("🇧🇷", "巴西", "巴", False),
    "CH": ("🇨🇭", "瑞士", "瑞", False),
    "SE": ("🇸🇪", "瑞典", "瑞典", False),
    "IT": ("🇮🇹", "意大利", "意", False),
    "ES": ("🇪🇸", "西班牙", "西", False),
    "PL": ("🇵🇱", "波兰", "波", False),
    "RU": ("🇷🇺", "俄罗斯", "俄", False),
    "IE": ("🇮🇪", "爱尔兰", "爱", False),
    "AE": ("🇦🇪", "阿联酋", "阿联", False),
    "OTHER": ("🌐", "其他", "他", False),
}

NAME_REGION_PATTERNS = [
    ("HK", r"(香港|港|🇭🇰|\bHK\b|\bHKG\b|Hong\s*Kong)"),
    ("TW", r"(台湾|台灣|台北|高雄|彰化|台|🇹🇼|\bTW\b|\bTWN\b|Taiwan|Taipei)"),
    ("JP", r"(日本|东京|東京|大阪|日|🇯🇵|\bJP\b|\bJPN\b|Japan|Tokyo|Osaka)"),
    ("SG", r"(新加坡|狮城|獅城|坡县|🇸🇬|\bSG\b|\bSGP\b|Singapore)"),
    ("US", r"(美国|美國|洛杉矶|圣何塞|硅谷|西雅图|纽约|达拉斯|芝加哥|美|🇺🇸|\bUS\b|\bUSA\b|United\s*States|America)"),
    ("GB", r"(英国|英國|伦敦|🇬🇧|\bUK\b|\bGB\b|\bGBR\b|Britain|London)"),
    ("DE", r"(德国|德國|法兰克福|🇩🇪|\bDE\b|\bDEU\b|Germany|Frankfurt)"),
    ("TR", r"(土耳其|伊斯坦布尔|🇹🇷|\bTR\b|\bTUR\b|Turkey|Istanbul)"),
    ("KR", r"(韩国|韓國|首尔|🇰🇷|\bKR\b|\bKOR\b|Korea|Seoul)"),
    ("CA", r"(加拿大|多伦多|温哥华|🇨🇦|\bCA\b|\bCAN\b|Canada)"),
    ("FR", r"(法国|法國|巴黎|🇫🇷|\bFR\b|\bFRA\b|France|Paris)"),
    ("NL", r"(荷兰|荷蘭|阿姆斯特丹|🇳🇱|\bNL\b|\bNLD\b|Netherlands)"),
    ("AU", r"(澳大利亚|澳洲|悉尼|🇦🇺|\bAU\b|\bAUS\b|Australia|Sydney)"),
    ("IN", r"(印度|孟买|🇮🇳|\bIN\b|\bIND\b|India)"),
    ("MY", r"(马来西亚|马来|吉隆坡|🇲🇾|\bMY\b|\bMYS\b|Malaysia)"),
    ("TH", r"(泰国|曼谷|🇹🇭|\bTH\b|\bTHA\b|Thailand)"),
    ("VN", r"(越南|🇻🇳|\bVN\b|\bVNM\b|Vietnam)"),
    ("PH", r"(菲律宾|🇵🇭|\bPH\b|\bPHL\b|Philippines)"),
    ("ID", r"(印尼|印度尼西亚|雅加达|🇮🇩|\bID\b|\bIDN\b|Indonesia)"),
    ("AR", r"(阿根廷|🇦🇷|\bAR\b|\bARG\b|Argentina)"),
    ("BR", r"(巴西|圣保罗|🇧🇷|\bBR\b|\bBRA\b|Brazil)"),
    ("CH", r"(瑞士|苏黎世|🇨🇭|\bCH\b|\bCHE\b|Switzerland)"),
    ("SE", r"(瑞典|🇸🇪|\bSE\b|\bSWE\b|Sweden)"),
    ("IT", r"(意大利|米兰|🇮🇹|\bIT\b|\bITA\b|Italy)"),
    ("ES", r"(西班牙|🇪🇸|\bES\b|\bESP\b|Spain)"),
    ("PL", r"(波兰|🇵🇱|\bPL\b|\bPOL\b|Poland)"),
    ("RU", r"(俄罗斯|莫斯科|🇷🇺|\bRU\b|\bRUS\b|Russia)"),
    ("IE", r"(爱尔兰|都柏林|🇮🇪|\bIE\b|\bIRL\b|Ireland)"),
    ("AE", r"(阿联酋|迪拜|🇦🇪|\bAE\b|\bARE\b|Dubai|UAE)"),
]

MAINSTREAM_ORDER = ["TW", "US", "JP", "SG", "HK"]


def _detect_region_from_name(name: str) -> str:
    for code, pat in NAME_REGION_PATTERNS:
        if re.search(pat, name, re.IGNORECASE):
            return code
    return "OTHER"


def _extract_multiplier(name: str) -> str:
    m = MULTIPLIER_RE.search(name or "")
    if not m:
        return ""
    try:
        val = float(m.group(1))
        if val == 1.0 or val <= 0 or val > 50:
            return ""
        s = f"{val:g}x"
        return s
    except Exception:
        return ""


def _parse_userinfo(header: str) -> dict:
    out = {"upload": 0, "download": 0, "total": 0, "expire": 0}
    if not header:
        return out
    for part in header.split(";"):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        k = k.strip().lower()
        v = v.strip()
        if k in out and v:
            try:
                out[k] = int(float(v))
            except Exception:
                pass
    return out


def _short_sub_label(sub: dict) -> str:
    """Compact airport + billing + remaining quota/days tag, e.g. 吹雪(量881G) / STC(时337天)."""
    raw_name = (sub.get("name") or "Sub").strip()
    # Shorten common suffixes cleanly for FlClash 2-column cards
    short = raw_name
    if short.upper().startswith("STC"):
        short = "STC"
    else:
        for suf in ("机场", "云", "网络", "加速", ".yaml", ".yml"):
            if short.endswith(suf) and len(short) > len(suf) + 1:
                short = short[: -len(suf)]
                break
    short = short[:6]

    btype = sub.get("billing_type") or "auto"
    exp = int(sub.get("expire_ts") or 0)
    tot = int(sub.get("total_bytes") or 0)
    used = int(sub.get("upload_bytes") or 0) + int(sub.get("download_bytes") or 0)
    rem_gb = max(0, round((tot - used) / (1024 ** 3))) if tot > 0 else None

    if btype == "auto":
        btype = "time" if exp > 0 else "traffic"

    if btype == "time" and exp > 0:
        days = max(0, int((exp - time.time()) // 86400))
        if rem_gb is not None:
            return f"{short}(时{days}天/{rem_gb}G)"
        return f"{short}(时{days}天)"
    if rem_gb is not None:
        return f"{short}(量{rem_gb}G)"
    return short


def _score_to_grade(fraud_score: int) -> str:
    if fraud_score < 0:
        return ""
    if fraud_score <= 25:
        return "优"
    if fraud_score <= 45:
        return "良"
    if fraud_score <= 65:
        return "中"
    return "差"


def _is_on_cellular_or_hotspot() -> tuple[bool, str]:
    """Detect whether the stick is currently using cellular data (wwan0/rmnet*) or running AP hotspot."""
    try:
        out = subprocess.check_output(["ip", "route", "show", "default"], text=True, timeout=3)
        if re.search(r"\bdev\s+(wwan\d+|rmnet\w+)", out):
            return True, "当前默认出口为蜂窝流量 (wwan0)"
    except Exception:
        pass
    try:
        rc = subprocess.run(["pgrep", "-f", "hostapd.*/etc/ufi-manager/hostapd.conf"], capture_output=True, timeout=3).returncode
        if rc == 0:
            return True, "当前处于本地 WiFi 热点模式 (hostapd 运行中)"
    except Exception:
        pass
    return False, ""


def _proxy_dedup_key(p: dict) -> tuple:
    t = str(p.get("type", "")).lower()
    srv = str(p.get("server", "")).lower().strip()
    port = str(p.get("port", "")).strip()
    auth = str(p.get("uuid") or p.get("password") or "").strip()
    sni = str(p.get("servername") or p.get("sni") or "").lower().strip()
    ws_path = ""
    if isinstance(p.get("ws-opts"), dict):
        ws_path = str(p["ws-opts"].get("path", ""))
    elif isinstance(p.get("grpc-opts"), dict):
        ws_path = str(p["grpc-opts"].get("grpc-service-name", ""))
    return (t, srv, port, auth, sni, ws_path)


def _extract_proxies_from_text(text: str) -> list[dict]:
    """Parse Clash YAML proxies list (supports full Clash YAML or proxies-only snippet)."""
    try:
        doc = yaml.safe_load(text)
        if isinstance(doc, dict) and isinstance(doc.get("proxies"), list):
            return [p for p in doc["proxies"] if isinstance(p, dict) and p.get("server") and p.get("type")]
        if isinstance(doc, list):
            return [p for p in doc if isinstance(p, dict) and p.get("server") and p.get("type")]
    except Exception:
        pass
    # Fallback: try extracting just the `proxies:` block if airport rules contain broken YAML
    m = re.search(r"(?m)^proxies:\s*\n", text)
    if m:
        sub = text[m.start():]
        m_end = re.search(r"(?m)^(proxy-groups|rules|rule-providers|dns):", sub)
        if m_end:
            sub = sub[:m_end.start()]
        try:
            doc = yaml.safe_load(sub)
            if isinstance(doc, dict) and isinstance(doc.get("proxies"), list):
                return [p for p in doc["proxies"] if isinstance(p, dict) and p.get("server") and p.get("type")]
        except Exception:
            pass
    return []


class SubCleaner:
    def __init__(self, db, forwarder=None):
        self.db = db
        self.forwarder = forwarder
        self._task: asyncio.Task | None = None
        self._running: bool = False
        self.progress: dict = {
            "running": False,
            "phase": "idle",
            "done": 0,
            "total": 0,
            "message": "就绪",
            "started_at": 0,
            "logs": [],
        }

    def _log(self, msg: str):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        self.progress["message"] = msg
        self.progress["logs"].append(line)
        if len(self.progress["logs"]) > 200:
            self.progress["logs"] = self.progress["logs"][-200:]
        try:
            with open(LIVE_LOG_PATH, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

    # -------- Subscription CRUD --------
    def list_subs(self, redact_url: bool = False) -> list[dict]:
        with self.db.conn() as c:
            rows = [dict(r) for r in c.execute("SELECT * FROM proxy_subs ORDER BY id ASC").fetchall()]
        for r in rows:
            r["enabled"] = bool(r["enabled"])
            r["short_tag"] = _short_sub_label(r)
            tot = int(r.get("total_bytes") or 0)
            used = int(r.get("upload_bytes") or 0) + int(r.get("download_bytes") or 0)
            r["used_gb"] = round(used / (1024 ** 3), 2)
            r["total_gb"] = round(tot / (1024 ** 3), 2) if tot > 0 else 0.0
            r["remain_gb"] = round(max(0, tot - used) / (1024 ** 3), 2) if tot > 0 else 0.0
            exp = int(r.get("expire_ts") or 0)
            r["expire_days"] = max(0, int((exp - time.time()) // 86400)) if exp > 0 else None
            r["expire_date"] = datetime.date.fromtimestamp(exp).isoformat() if exp > 0 else ""
            if redact_url and r.get("url"):
                u = urllib.parse.urlparse(r["url"])
                r["url_masked"] = f"{u.scheme}://{u.netloc}/***"
        return rows

    def save_sub(self, data: dict) -> int:
        name = str(data.get("name", "")).strip()
        url = str(data.get("url", "")).strip()
        btype = str(data.get("billing_type", "auto")).strip()
        if btype not in ("auto", "traffic", "time"):
            btype = "auto"
        enabled = 1 if data.get("enabled", True) else 0
        if not name or not url:
            raise ValueError("名称与订阅链接不能为空")
        now = time.time()
        sid = data.get("id")
        with self.db.conn() as c:
            if sid:
                c.execute(
                    "UPDATE proxy_subs SET name=?, url=?, billing_type=?, enabled=? WHERE id=?",
                    (name, url, btype, enabled, int(sid)),
                )
                return int(sid)
            cur = c.execute(
                "INSERT INTO proxy_subs(name, url, billing_type, enabled, created_at) VALUES(?,?,?,?,?)",
                (name, url, btype, enabled, now),
            )
            return int(cur.lastrowid)

    def delete_sub(self, sid: int):
        with self.db.conn() as c:
            c.execute("DELETE FROM proxy_subs WHERE id=?", (int(sid),))

    # -------- Config & Status --------
    def get_status(self) -> dict:
        subs = self.list_subs(redact_url=True)
        last_res = {}
        if os.path.exists(LAST_RESULT_PATH):
            try:
                last_res = json.loads(Path(LAST_RESULT_PATH).read_text(encoding="utf-8"))
            except Exception:
                last_res = {}
        with self.db.conn() as c:
            runs = [
                dict(r)
                for r in c.execute(
                    "SELECT id, trigger_type, status, total_raw, alive_count, gemini_ok, gist_synced, duration_sec, summary, created_at "
                    "FROM subclean_runs ORDER BY id DESC LIMIT 12"
                ).fetchall()
            ]
            cache_cnt = c.execute("SELECT COUNT(*) FROM ip_purity_cache").fetchone()[0]

        gist_user = self.db.get_setting("subclean_gist_user", "") or ""
        gist_id = self.db.get_setting("subclean_gist_id", "") or ""
        gist_file = self.db.get_setting("subclean_gist_filename", "clean.yaml") or "clean.yaml"
        gist_token = self.db.get_setting("subclean_gist_token", "") or ""
        raw_url = (
            f"https://gist.githubusercontent.com/{gist_user}/{gist_id}/raw/{gist_file}"
            if (gist_user and gist_id)
            else ""
        )
        local_tok = self.db.get_setting("subclean_local_token", "") or ""
        cell_flag, cell_reason = _is_on_cellular_or_hotspot()
        return {
            "mihomo_installed": os.path.exists(MIHOMO_BIN),
            "running": self._running,
            "progress": self.progress,
            "subs": subs,
            "config": {
                "enabled": bool(self.db.get_setting("subclean_enabled", True)),
                "schedule_hours": self.db.get_setting("subclean_schedule_hours", [8, 11, 14, 17, 20, 22]),
                "skip_on_cellular": bool(self.db.get_setting("subclean_skip_on_cellular", True)),
                "concurrency": int(self.db.get_setting("subclean_concurrency", 6) or 6),
                "ip_cache_hours": int(self.db.get_setting("subclean_ip_cache_hours", 36) or 36),
                "gist_user": gist_user,
                "gist_id": gist_id,
                "gist_filename": gist_file,
                "gist_token_set": bool(gist_token),
                "gist_raw_url": raw_url,
                "local_token": local_tok,
                "custom_rules": self.db.get_setting("subclean_custom_rules", "") or "",
            },
            "ip_cache_count": cache_cnt,
            "clean_yaml_exists": os.path.exists(CLEAN_YAML_PATH),
            "clean_yaml_mtime": os.path.getmtime(CLEAN_YAML_PATH) if os.path.exists(CLEAN_YAML_PATH) else 0,
            "on_cellular_or_hotspot": cell_flag,
            "cellular_reason": cell_reason,
            "last_result": last_res,
            "runs": runs,
        }

    def save_config(self, b: dict):
        updates = {}
        if "enabled" in b:
            updates["subclean_enabled"] = bool(b["enabled"])
        if "skip_on_cellular" in b:
            updates["subclean_skip_on_cellular"] = bool(b["skip_on_cellular"])
        if "concurrency" in b:
            updates["subclean_concurrency"] = max(2, min(8, int(b["concurrency"] or 6)))
        if "ip_cache_hours" in b:
            updates["subclean_ip_cache_hours"] = max(6, min(168, int(b["ip_cache_hours"] or 36)))
        if "schedule_hours" in b:
            raw = b["schedule_hours"]
            if isinstance(raw, str):
                hrs = sorted({int(x.strip()) for x in raw.split(",") if x.strip().isdigit() and 0 <= int(x.strip()) <= 23})
            elif isinstance(raw, list):
                hrs = sorted({int(x) for x in raw if 0 <= int(x) <= 23})
            else:
                hrs = [8, 11, 14, 17, 20, 22]
            updates["subclean_schedule_hours"] = hrs
        for k, sk in (
            ("gist_user", "subclean_gist_user"),
            ("gist_id", "subclean_gist_id"),
            ("gist_filename", "subclean_gist_filename"),
            ("local_token", "subclean_local_token"),
            ("custom_rules", "subclean_custom_rules"),
        ):
            if k in b:
                updates[sk] = str(b[k] or "").strip()
        if "gist_token" in b and str(b["gist_token"] or "").strip() not in ("", "***REDACTED***"):
            updates["subclean_gist_token"] = str(b["gist_token"]).strip()
        if updates:
            self.db.set_settings(updates)

    def get_run_log(self, run_id: int | None = None) -> dict:
        if run_id:
            with self.db.conn() as c:
                r = c.execute("SELECT * FROM subclean_runs WHERE id=?", (int(run_id),)).fetchone()
                return dict(r) if r else {}
        return {
            "running": self._running,
            "progress": self.progress,
            "live_log": "\n".join(self.progress.get("logs", [])),
        }

    # -------- Reusable Transient Proxy Context (for DNS Filter Mirror Fallback etc.) --------
    @contextlib.asynccontextmanager
    async def temp_proxy_context(self, max_nodes: int = 6):
        """Temporarily spin up Mihomo with top already-cleaned nodes, yield proxy URL, then kill Mihomo."""
        if not os.path.exists(MIHOMO_BIN) or not os.path.exists(CLEAN_YAML_PATH) or self._running:
            yield None
            return
        tmp_dir = "/tmp/subclean-temp-proxy"
        proc = None
        try:
            doc = yaml.safe_load(Path(CLEAN_YAML_PATH).read_text(encoding="utf-8"))
            proxies = (doc or {}).get("proxies") or []
            if not proxies:
                yield None
                return
            top = proxies[:max_nodes]
            names = [p["name"] for p in top]
            cfg = {
                "mixed-port": 17899,
                "allow-lan": False,
                "mode": "rule",
                "log-level": "silent",
                "geodata-mode": False,
                "proxies": top,
                "proxy-groups": [
                    {"name": "P", "type": "fallback", "proxies": names, "url": "https://www.gstatic.com/generate_204", "interval": 60}
                ],
                "rules": ["MATCH,P"],
            }
            os.makedirs(tmp_dir, exist_ok=True)
            cfg_path = os.path.join(tmp_dir, "cfg.yaml")
            Path(cfg_path).write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
            proc = await asyncio.create_subprocess_exec(
                MIHOMO_BIN, "-d", tmp_dir, "-f", cfg_path,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.sleep(1.8)
            yield "http://127.0.0.1:17899"
        except Exception:
            yield None
        finally:
            if proc and proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=4)
                except Exception:
                    proc.kill()
            shutil.rmtree(tmp_dir, ignore_errors=True)

    # -------- Launch Run Asynchronously --------
    def start_run_async(self, trigger_type: str = "manual", force: bool = False) -> tuple[bool, str]:
        if self._running:
            return False, "清洗任务正在运行中，请稍候查看实时日志"
        if not os.path.exists(MIHOMO_BIN):
            return False, f"未找到 Mihomo 内核 ({MIHOMO_BIN})"
        self._task = asyncio.create_task(self.run_pipeline(trigger_type=trigger_type, force=force))
        return True, "代理订阅清洗任务已启动"

    # -------- Core Cleaning Pipeline --------
    async def run_pipeline(self, trigger_type: str = "manual", force: bool = False) -> dict:
        if self._running:
            return {"ok": False, "message": "已有清洗任务正在运行"}

        # Check cellular/hotspot guard for scheduled runs
        if not force and trigger_type == "scheduled" and self.db.get_setting("subclean_skip_on_cellular", True):
            on_cell, reason = _is_on_cellular_or_hotspot()
            if on_cell:
                summary = f"定时清洗已自动跳过：{reason}（防跑 SIM 流量）"
                with self.db.conn() as c:
                    c.execute(
                        "INSERT INTO subclean_runs(trigger_type, status, summary, log_text, created_at) VALUES(?,?,?,?,?)",
                        (trigger_type, "skipped", summary, summary, time.time()),
                    )
                self.db.log_event("info", "subclean", summary)
                return {"ok": True, "skipped": True, "message": summary}

        self._running = True
        t0 = time.monotonic()
        self.progress = {
            "running": True,
            "phase": "lock",
            "done": 0,
            "total": 0,
            "message": "获取全局串行锁 (/tmp/ufi-heavy.lock)...",
            "started_at": time.time(),
            "logs": [],
        }
        try:
            Path(LIVE_LOG_PATH).write_text("", encoding="utf-8")
        except Exception:
            pass

        with self.db.conn() as c:
            cur = c.execute(
                "INSERT INTO subclean_runs(trigger_type, status, summary, created_at) VALUES(?, 'running', '清洗任务运行中...', ?)",
                (trigger_type, time.time()),
            )
            run_id = int(cur.lastrowid)

        lock_fd = None
        mihomo_proc = None
        try:
            lock_fd = open(HEAVY_LOCK_PATH, "w")
            self._log("等待/获取全局重任务排他锁 (/tmp/ufi-heavy.lock)...")
            await asyncio.to_thread(fcntl.flock, lock_fd, fcntl.LOCK_EX)
            self._log("排他锁已就绪，开始拉取订阅源...")

            subs = [s for s in self.list_subs(redact_url=False) if s["enabled"]]
            if not subs:
                raise RuntimeError("尚未配置启用的机场订阅链接")

            # -------- Phase 1: Fetch Subscriptions --------
            self.progress["phase"] = "fetch"
            self.progress["total"] = len(subs)
            raw_entries = []  # list of (proxy_dict, sub_dict, multiplier)
            failed_subs = []

            async def _fetch_all(proxy_url: str | None = None, only_subs=None):
                targets = only_subs if only_subs is not None else subs
                to = aiohttp.ClientTimeout(total=25)
                async with aiohttp.ClientSession(timeout=to) as sess:
                    for idx, sub in enumerate(targets):
                        try:
                            headers = {"User-Agent": "clash-verge/v2.2.3", "Accept": "*/*"}
                            async with sess.get(sub["url"], headers=headers, proxy=proxy_url, ssl=False) as r:
                                body = await r.text(errors="replace")
                                if r.status >= 400:
                                    raise RuntimeError(f"HTTP {r.status}")
                                uinfo = _parse_userinfo(r.headers.get("Subscription-Userinfo", ""))
                                proxies = _extract_proxies_from_text(body)
                                if not proxies:
                                    raise RuntimeError("未解析到任何有效节点")
                                now_ts = time.time()
                                with self.db.conn() as c:
                                    c.execute(
                                        """UPDATE proxy_subs SET
                                        last_status='ok', last_error='', last_node_count=?,
                                        upload_bytes=?, download_bytes=?, total_bytes=?, expire_ts=?, updated_at=?
                                        WHERE id=?""",
                                        (
                                            len(proxies),
                                            uinfo["upload"],
                                            uinfo["download"],
                                            uinfo["total"],
                                            uinfo["expire"],
                                            now_ts,
                                            sub["id"],
                                        ),
                                    )
                                sub.update({
                                    "upload_bytes": uinfo["upload"],
                                    "download_bytes": uinfo["download"],
                                    "total_bytes": uinfo["total"],
                                    "expire_ts": uinfo["expire"],
                                })
                                sub["short_tag"] = _short_sub_label(sub)
                                kept = 0
                                for p in proxies:
                                    pname = str(p.get("name", ""))
                                    if INFO_NODE_RE.search(pname):
                                        continue
                                    mult = _extract_multiplier(pname)
                                    raw_entries.append((p, sub, mult))
                                    kept += 1
                                via = "（代理兜底）" if proxy_url else ""
                                self._log(f"拉取成功{via}: {sub['name']} -> {kept}/{len(proxies)} 节点 | {sub['short_tag']}")
                                self.progress["done"] = idx + 1
                        except Exception as e:
                            if proxy_url is None:
                                failed_subs.append((sub, str(e)))
                                self._log(f"直连拉取失败: {sub['name']} ({e})")
                            else:
                                with self.db.conn() as c:
                                    c.execute(
                                        "UPDATE proxy_subs SET last_status='error', last_error=?, updated_at=? WHERE id=?",
                                        (str(e)[:300], time.time(), sub["id"]),
                                    )
                                self._log(f"代理兜底拉取仍失败: {sub['name']} ({e})")

            await _fetch_all(proxy_url=None)

            # Retry failed subscriptions via previously cleaned nodes if available
            if failed_subs and os.path.exists(CLEAN_YAML_PATH):
                self._log(f"尝试通过上次已清洗活节点兜底拉取 {len(failed_subs)} 个失败订阅...")
                retry_list = [s for s, _ in failed_subs]
                still_failed = []
                async with self.temp_proxy_context() as p_url:
                    if p_url:
                        before = len(raw_entries)
                        await _fetch_all(proxy_url=p_url, only_subs=retry_list)
                        if len(raw_entries) == before:
                            still_failed = failed_subs
                    else:
                        still_failed = failed_subs
                # Mark any still-failed subs in DB
                with self.db.conn() as c:
                    for sub, err in still_failed:
                        row = c.execute("SELECT last_status FROM proxy_subs WHERE id=?", (sub["id"],)).fetchone()
                        if not row or row["last_status"] != "ok":
                            c.execute(
                                "UPDATE proxy_subs SET last_status='error', last_error=?, updated_at=? WHERE id=?",
                                (err[:300], time.time(), sub["id"]),
                            )
            elif failed_subs:
                with self.db.conn() as c:
                    for sub, err in failed_subs:
                        c.execute(
                            "UPDATE proxy_subs SET last_status='error', last_error=?, updated_at=? WHERE id=?",
                            (err[:300], time.time(), sub["id"]),
                        )

            # Push airport domain failure alert via ForwardEngine if any subscription failed
            with self.db.conn() as c:
                err_rows = c.execute(
                    "SELECT name, last_error FROM proxy_subs WHERE enabled=1 AND last_status='error'"
                ).fetchall()
            if err_rows and self.forwarder:
                detail = "\n".join(f"- {r['name']}: {r['last_error']}" for r in err_rows)
                self.forwarder.enqueue_event(
                    "sub_alert",
                    "订阅清洗",
                    f"以下机场订阅拉取失败，可能已更换域名或失效，请前往后台更新：\n{detail}",
                )

            if not raw_entries:
                raise RuntimeError("所有订阅源均未获取到可用节点，请检查网络或订阅链接")

            # -------- Phase 2: Deduplicate & Spawn Transient Mihomo --------
            dedup_map = {}
            for p, sub, mult in raw_entries:
                k = _proxy_dedup_key(p)
                if k not in dedup_map:
                    dedup_map[k] = (p, sub, mult)
            candidates = list(dedup_map.values())
            total_raw = len(candidates)
            self._log(f"合并去重完成：{len(raw_entries)} -> {total_raw} 个唯一候选节点")

            concurrency = max(2, min(8, int(self.db.get_setting("subclean_concurrency", 6) or 6)))
            internal_proxies = []
            meta_by_id = {}
            for idx, (p, sub, mult) in enumerate(candidates):
                iid = f"n{idx}"
                pcopy = copy.deepcopy(p)
                pcopy["name"] = iid
                internal_proxies.append(pcopy)
                meta_by_id[iid] = {
                    "iid": iid,
                    "orig_name": str(p.get("name", "")),
                    "proxy": p,
                    "sub": sub,
                    "mult": mult,
                }

            all_iids = [p["name"] for p in internal_proxies]
            listeners = [
                {
                    "name": f"slot-{i}",
                    "type": "mixed",
                    "port": MIHOMO_SLOT_BASE + i,
                    "listen": "127.0.0.1",
                    "proxy": f"SLOT_{i}",
                }
                for i in range(concurrency)
            ]
            pgroups = [
                {"name": f"SLOT_{i}", "type": "select", "proxies": all_iids}
                for i in range(concurrency)
            ]
            pgroups.append({"name": "UPLOAD_PROXY", "type": "select", "proxies": all_iids + ["DIRECT"]})

            probe_cfg = {
                "mixed-port": MIHOMO_UPLOAD_PORT,
                "allow-lan": False,
                "mode": "rule",
                "log-level": "warning",
                "geodata-mode": False,
                "geodata-loader": "memconservative",
                "external-controller": f"127.0.0.1:{MIHOMO_API_PORT}",
                "listeners": listeners,
                "proxies": internal_proxies,
                "proxy-groups": pgroups,
                "rules": ["MATCH,UPLOAD_PROXY"],
            }

            shutil.rmtree(RUN_TMP_DIR, ignore_errors=True)
            os.makedirs(RUN_TMP_DIR, exist_ok=True)
            probe_cfg_path = os.path.join(RUN_TMP_DIR, "probe.yaml")
            Path(probe_cfg_path).write_text(
                yaml.safe_dump(probe_cfg, allow_unicode=True, sort_keys=False), encoding="utf-8"
            )

            self.progress["phase"] = "mihomo_start"
            self._log(f"拉起瞬时 Mihomo 内核（{concurrency} 并发槽位，{total_raw} 节点）...")
            mihomo_log = open(os.path.join(RUN_TMP_DIR, "mihomo.log"), "w", encoding="utf-8")
            mihomo_proc = await asyncio.create_subprocess_exec(
                MIHOMO_BIN, "-d", RUN_TMP_DIR, "-f", probe_cfg_path,
                stdout=mihomo_log, stderr=mihomo_log,
            )

            # Wait for Mihomo REST API ready
            api_base = f"http://127.0.0.1:{MIHOMO_API_PORT}"
            ready = False
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=3)) as sess:
                for _ in range(30):
                    if mihomo_proc.returncode is not None:
                        break
                    try:
                        async with sess.get(f"{api_base}/version") as r:
                            if r.status == 200:
                                ready = True
                                break
                    except Exception:
                        pass
                    await asyncio.sleep(0.3)
            if not ready:
                err_tail = ""
                try:
                    mihomo_log.flush()
                    err_tail = Path(os.path.join(RUN_TMP_DIR, "mihomo.log")).read_text(errors="ignore")[-400:]
                except Exception:
                    pass
                raise RuntimeError(f"Mihomo 内核启动失败: {err_tail}")
            self._log("Mihomo 就绪，开始第 1 轮：批量连通性延迟初筛...")

            # -------- Phase 3: Stage 1 Connectivity Delay Pre-Screen --------
            self.progress["phase"] = "delay"
            self.progress["done"] = 0
            self.progress["total"] = total_raw
            alive_nodes = []
            sem_delay = asyncio.Semaphore(12)

            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as api_sess:
                async def _test_delay(iid: str):
                    async with sem_delay:
                        url = f"{api_base}/proxies/{iid}/delay?url=https%3A%2F%2Fwww.gstatic.com%2Fgenerate_204&timeout=4500"
                        try:
                            async with api_sess.get(url) as r:
                                if r.status == 200:
                                    j = await r.json()
                                    d = int(j.get("delay", 0) or 0)
                                    if d > 0:
                                        meta_by_id[iid]["delay_ms"] = d
                                        alive_nodes.append(meta_by_id[iid])
                        except Exception:
                            pass
                        finally:
                            self.progress["done"] += 1

                await asyncio.gather(*(_test_delay(iid) for iid in all_iids))

            alive_nodes.sort(key=lambda x: x["delay_ms"])
            self._log(f"第 1 轮完成：{len(alive_nodes)}/{total_raw} 个节点连通通过，剔除 {total_raw - len(alive_nodes)} 个超时死节点")

            if not alive_nodes:
                raise RuntimeError("连通性初筛后 0 个节点存活，请检查当前网络连通性或订阅有效性")

            # -------- Phase 4: Stage 2 Unlock + Stage 3 Cached IP Purity --------
            self.progress["phase"] = "probe"
            self.progress["done"] = 0
            self.progress["total"] = len(alive_nodes)
            self._log(f"开始第 2/3 轮：{concurrency} 并发检测网站解锁（Gemini/GPT/Claude/NF/Google/GH/YT）+ 出口 IP 纯净度缓存...")

            cache_ttl_sec = max(6, int(self.db.get_setting("subclean_ip_cache_hours", 36) or 36)) * 3600
            ip_inflight: dict[str, asyncio.Future] = {}
            ip_cache_hits = 0
            ip_cache_misses = 0

            async def _lookup_ip_purity(sess: aiohttp.ClientSession, proxy_url: str, ip: str) -> dict:
                nonlocal ip_cache_hits, ip_cache_misses
                if not ip:
                    return {}
                # 1. Check SQLite cache
                now_ts = time.time()
                with self.db.conn() as c:
                    row = c.execute("SELECT * FROM ip_purity_cache WHERE ip=?", (ip,)).fetchone()
                if row and (now_ts - float(row["updated_at"])) < cache_ttl_sec:
                    ip_cache_hits += 1
                    return dict(row)

                # 2. Deduplicate concurrent lookups for the same exit IP across workers
                if ip in ip_inflight:
                    try:
                        return await ip_inflight[ip]
                    except Exception:
                        return {}

                fut = asyncio.get_running_loop().create_future()
                ip_inflight[ip] = fut
                info = {}
                try:
                    ip_cache_misses += 1
                    # Primary: my.ippure.com/v1/info (exact FlClash source!)
                    try:
                        async with sess.get(
                            "https://my.ippure.com/v1/info",
                            proxy=proxy_url,
                            headers={"User-Agent": BROWSER_UA, "Accept": "application/json"},
                            timeout=aiohttp.ClientTimeout(total=8),
                            ssl=False,
                        ) as r:
                            if r.status == 200:
                                j = await r.json(content_type=None)
                                if isinstance(j, dict) and j.get("ip"):
                                    fscore = int(j.get("fraudScore", -1)) if j.get("fraudScore") is not None else -1
                                    is_res = 1 if j.get("isResidential") is True else (0 if j.get("isResidential") is False else -1)
                                    info = {
                                        "ip": ip,
                                        "is_residential": is_res,
                                        "is_mobile": 0,
                                        "fraud_score": fscore,
                                        "grade": _score_to_grade(fscore) or ("优" if is_res == 1 else "中"),
                                        "country_code": str(j.get("countryCode", "")).upper(),
                                        "org": str(j.get("asOrganization", ""))[:64],
                                        "source": "ippure",
                                        "updated_at": time.time(),
                                    }
                    except Exception:
                        pass

                    # Fallback: ip-api.com (free, fast, no auth)
                    if not info:
                        try:
                            async with sess.get(
                                f"http://ip-api.com/json/{ip}?fields=status,countryCode,org,hosting,mobile,proxy",
                                proxy=proxy_url,
                                timeout=aiohttp.ClientTimeout(total=7),
                            ) as r:
                                if r.status == 200:
                                    j = await r.json(content_type=None)
                                    if isinstance(j, dict) and j.get("status") == "success":
                                        hosting = bool(j.get("hosting"))
                                        mobile = bool(j.get("mobile"))
                                        is_proxy = bool(j.get("proxy"))
                                        is_res = 0 if hosting else 1
                                        fscore = 60 if is_proxy else (40 if hosting else 15)
                                        info = {
                                            "ip": ip,
                                            "is_residential": is_res,
                                            "is_mobile": 1 if mobile else 0,
                                            "fraud_score": fscore,
                                            "grade": _score_to_grade(fscore),
                                            "country_code": str(j.get("countryCode", "")).upper(),
                                            "org": str(j.get("org", ""))[:64],
                                            "source": "ip-api",
                                            "updated_at": time.time(),
                                        }
                        except Exception:
                            pass

                    if info:
                        with self.db.conn() as c:
                            c.execute(
                                """INSERT INTO ip_purity_cache
                                (ip, is_residential, is_mobile, fraud_score, grade, country_code, org, source, updated_at)
                                VALUES(?,?,?,?,?,?,?,?,?)
                                ON CONFLICT(ip) DO UPDATE SET
                                  is_residential=excluded.is_residential, is_mobile=excluded.is_mobile,
                                  fraud_score=excluded.fraud_score, grade=excluded.grade,
                                  country_code=excluded.country_code, org=excluded.org,
                                  source=excluded.source, updated_at=excluded.updated_at""",
                                (
                                    info["ip"], info["is_residential"], info["is_mobile"],
                                    info["fraud_score"], info["grade"], info["country_code"],
                                    info["org"], info["source"], info["updated_at"],
                                ),
                            )
                    fut.set_result(info)
                    return info
                except Exception as e:
                    if not fut.done():
                        fut.set_result({})
                    return {}
                finally:
                    ip_inflight.pop(ip, None)

            async def _probe_single_node(sess: aiohttp.ClientSession, slot_idx: int, item: dict):
                proxy_url = f"http://127.0.0.1:{MIHOMO_SLOT_BASE + slot_idx}"
                slot_name = f"SLOT_{slot_idx}"
                # Select node into this worker's exclusive slot
                async with sess.put(
                    f"{api_base}/proxies/{slot_name}",
                    json={"name": item["iid"]},
                    timeout=aiohttp.ClientTimeout(total=4),
                ) as r:
                    if r.status >= 400:
                        return

                async def _p_claude_and_ip():
                    for u in ("https://claude.ai/cdn-cgi/trace", "https://1.1.1.1/cdn-cgi/trace"):
                        try:
                            async with sess.get(u, proxy=proxy_url, headers={"User-Agent": BROWSER_UA}, timeout=aiohttp.ClientTimeout(total=6), ssl=False) as r:
                                txt = await r.text(errors="ignore")
                                m_ip = re.search(r"ip=([^\s]+)", txt)
                                m_loc = re.search(r"loc=([A-Z]{2})", txt)
                                ip = m_ip.group(1).strip() if m_ip else ""
                                loc = m_loc.group(1).strip() if m_loc else ""
                                if "claude.ai" in u:
                                    if loc and loc not in CLAUDE_BLOCKED_A2 and r.status == 200:
                                        return ("ok", loc, ip)
                                    elif loc:
                                        return ("region", loc, ip)
                                else:
                                    return ("fail", loc, ip)
                        except Exception:
                            continue
                    return ("fail", "", "")

                async def _p_google():
                    try:
                        async with sess.get("https://www.google.com/generate_204", proxy=proxy_url, timeout=aiohttp.ClientTimeout(total=6), ssl=False) as r:
                            return "ok" if r.status in (200, 204) else "fail"
                    except Exception:
                        return "fail"

                async def _p_github():
                    try:
                        async with sess.get("https://api.github.com/zen", proxy=proxy_url, headers={"User-Agent": "UFI-Cleaner"}, timeout=aiohttp.ClientTimeout(total=6), ssl=False) as r:
                            return "ok" if r.status in (200, 403) else "fail"
                    except Exception:
                        return "fail"

                def _p_gemini_sync():
                    try:
                        ctx = ssl.create_default_context()
                        ctx.check_hostname = False
                        ctx.verify_mode = ssl.CERT_NONE
                        opener = urllib.request.build_opener(
                            urllib.request.ProxyHandler({"https": proxy_url, "http": proxy_url}),
                            urllib.request.HTTPSHandler(context=ctx),
                        )
                        req = urllib.request.Request(
                            "https://gemini.google.com/",
                            headers={
                                "User-Agent": BROWSER_UA,
                                "Accept-Language": "en-US,en;q=0.9",
                                "Accept-Encoding": "gzip",
                            },
                        )
                        with opener.open(req, timeout=10) as r:
                            raw = r.read(1572864)
                            if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
                                try:
                                    raw = gzip.decompress(raw)
                                except Exception:
                                    pass
                            txt = raw.decode("utf-8", errors="ignore")
                            m = GEMINI_RE.search(txt)
                            if m:
                                a3 = m.group(1)
                                if a3 in GEMINI_BLOCKED_A3:
                                    return ("region", a3)
                                return ("ok", A3_TO_A2.get(a3, a3))
                            low = txt.lower()
                            if "not supported in your country" in low or "isn't currently supported" in low:
                                return ("region", "")
                            return ("fail", "")
                    except Exception:
                        return ("fail", "")

                async def _p_gemini():
                    return await asyncio.to_thread(_p_gemini_sync)

                async def _p_chatgpt():
                    try:
                        async with sess.get(
                            "https://api.openai.com/compliance/cookie_requirements",
                            proxy=proxy_url,
                            headers={"User-Agent": BROWSER_UA},
                            timeout=aiohttp.ClientTimeout(total=7),
                            ssl=False,
                        ) as r:
                            txt = (await r.content.read(8192)).decode("utf-8", errors="ignore").lower()
                            if "unsupported_country" in txt:
                                return "region"
                            if r.status == 200 and ("cookie" in txt or "region" in txt or "{" in txt):
                                return "ok"
                            if r.status == 403:
                                return "fail"
                            return "fail"
                    except Exception:
                        return "fail"

                async def _p_netflix():
                    try:
                        async with sess.get(
                            "https://www.netflix.com/title/81280792",
                            proxy=proxy_url,
                            headers={"User-Agent": BROWSER_UA},
                            allow_redirects=False,
                            timeout=aiohttp.ClientTimeout(total=7),
                            ssl=False,
                        ) as r:
                            if r.status in (200, 301, 302):
                                return "ok"
                            if r.status == 403:
                                return "fail"
                            if r.status == 404:
                                async with sess.get(
                                    "https://www.netflix.com/title/70143836",
                                    proxy=proxy_url,
                                    headers={"User-Agent": BROWSER_UA},
                                    allow_redirects=False,
                                    timeout=aiohttp.ClientTimeout(total=6),
                                    ssl=False,
                                ) as r2:
                                    return "orig" if r2.status in (200, 301, 302) else "fail"
                            return "fail"
                    except Exception:
                        return "fail"

                async def _p_youtube():
                    try:
                        async with sess.get(
                            "https://www.youtube.com/premium?hl=en",
                            proxy=proxy_url,
                            headers={"User-Agent": BROWSER_UA, "Accept-Language": "en-US,en;q=0.9"},
                            timeout=aiohttp.ClientTimeout(total=7),
                            ssl=False,
                        ) as r:
                            chunk = await r.content.read(131072)
                            txt = chunk.decode("utf-8", errors="ignore")
                            if "www.google.cn" in txt or "premium is not available in your country" in txt.lower():
                                return "region"
                            return "ok" if r.status == 200 else "fail"
                    except Exception:
                        return "fail"

                (cl_st, cl_loc, exit_ip), g_st, gh_st, (gem_st, gem_reg), gpt_st, nf_st, yt_st = await asyncio.gather(
                    _p_claude_and_ip(),
                    _p_google(),
                    _p_github(),
                    _p_gemini(),
                    _p_chatgpt(),
                    _p_netflix(),
                    _p_youtube(),
                )

                purity = await _lookup_ip_purity(sess, proxy_url, exit_ip) if exit_ip else {}
                item["exit_ip"] = exit_ip
                item["purity"] = purity
                item["checks"] = {
                    "google": g_st,
                    "github": gh_st,
                    "youtube": yt_st,
                    "gemini": gem_st,
                    "gemini_region": gem_reg,
                    "chatgpt": gpt_st,
                    "claude": cl_st,
                    "netflix": nf_st,
                }
                # Determine final region code (real exit country code preferred when known & non-CN, else node name)
                cc = (purity.get("country_code") or cl_loc or "").upper()
                if cc == "UK":
                    cc = "GB"
                name_cc = _detect_region_from_name(item["orig_name"])
                if cc and cc in REGIONS and cc != "OTHER":
                    item["region"] = cc
                else:
                    item["region"] = name_cc

            queue: asyncio.Queue = asyncio.Queue()
            for it in alive_nodes:
                queue.put_nowait(it)

            conn_limit = aiohttp.TCPConnector(limit=concurrency * 8, ssl=False, force_close=True)
            async with aiohttp.ClientSession(connector=conn_limit) as probe_sess:
                async def _worker(slot_idx: int):
                    while True:
                        try:
                            it = queue.get_nowait()
                        except asyncio.QueueEmpty:
                            break
                        try:
                            await _probe_single_node(probe_sess, slot_idx, it)
                        except Exception:
                            it.setdefault("checks", {})
                            it.setdefault("purity", {})
                            it.setdefault("region", _detect_region_from_name(it["orig_name"]))
                        finally:
                            self.progress["done"] += 1
                            if self.progress["done"] % 15 == 0 or self.progress["done"] == len(alive_nodes):
                                self._log(f"检测进度: {self.progress['done']}/{len(alive_nodes)}（IP缓存命中 {ip_cache_hits} / 新查 {ip_cache_misses}）")
                            queue.task_done()

                await asyncio.gather(*(_worker(i) for i in range(concurrency)))

            # -------- Phase 5: Scoring, Grouping, FlClash-Compact Naming & YAML Build --------
            self.progress["phase"] = "build"
            self._log("检测全部完成，开始按地区分组、纯净度+解锁排序并生成标准 Mihomo YAML...")

            def _node_score(it: dict) -> float:
                chk = it.get("checks") or {}
                pur = it.get("purity") or {}
                reg = it.get("region", "OTHER")
                score = 0.0
                if reg == "HK":
                    # HK naturally lacks Gemini/OpenAI/Claude -> prioritize Google/GH/YT/NF + purity + latency
                    score += 350 if chk.get("google") == "ok" else 0
                    score += 350 if chk.get("github") == "ok" else 0
                    score += 200 if chk.get("youtube") == "ok" else 0
                    score += 180 if chk.get("netflix") == "ok" else (80 if chk.get("netflix") == "orig" else 0)
                    score += 100 if chk.get("gemini") == "ok" else 0
                else:
                    score += 1200 if chk.get("gemini") == "ok" else 0
                    score += 500 if chk.get("chatgpt") == "ok" else 0
                    score += 300 if chk.get("claude") == "ok" else 0
                    score += 150 if chk.get("netflix") == "ok" else (60 if chk.get("netflix") == "orig" else 0)
                    score += 80 if chk.get("google") == "ok" else 0
                    score += 80 if chk.get("github") == "ok" else 0
                    score += 60 if chk.get("youtube") == "ok" else 0

                is_res = pur.get("is_residential", -1)
                if is_res == 1:
                    score += 220
                grade = pur.get("grade", "")
                score += {"优": 160, "良": 100, "中": 40, "差": 0}.get(grade, 20)
                delay = int(it.get("delay_ms") or 999)
                score += max(0.0, 120.0 - delay / 8.0)
                return score

            def _purity_tag(it: dict) -> str:
                pur = it.get("purity") or {}
                if not pur:
                    return "未检"
                kind = "宅" if pur.get("is_residential") == 1 else ("移" if pur.get("is_mobile") == 1 else "机")
                grade = pur.get("grade") or "?"
                return f"{kind}·{grade}"

            def _unlock_tag(it: dict) -> str:
                chk = it.get("checks") or {}
                reg = it.get("region", "OTHER")
                if reg == "HK":
                    miss = []
                    if chk.get("google") != "ok":
                        miss.append("Goo")
                    if chk.get("github") != "ok":
                        miss.append("GH")
                    if chk.get("netflix") not in ("ok", "orig"):
                        miss.append("NF")
                    if chk.get("gemini") == "ok":
                        return "全通" if not miss else "Gem通"
                    return "常规通" if not miss else "缺" + "/".join(miss[:2])
                miss = []
                if chk.get("gemini") == "region":
                    miss.append("Gem区限")
                elif chk.get("gemini") != "ok":
                    miss.append("缺Gem")
                if chk.get("chatgpt") != "ok":
                    miss.append("缺GPT")
                if chk.get("claude") != "ok":
                    miss.append("缺Cla")
                if chk.get("netflix") not in ("ok", "orig"):
                    miss.append("缺NF")
                if not miss:
                    return "全通"
                if len(miss) >= 3 and chk.get("google") == "ok" and chk.get("github") == "ok":
                    return "缺AI" if "缺NF" not in miss else "仅常规"
                # Compact join: e.g. "缺Gem/GPT" or "Gem区限/缺NF"
                if all(m.startswith("缺") for m in miss[:2]):
                    return "缺" + "/".join(m[1:] for m in miss[:2])
                return "/".join(miss[:2])

            by_region: dict[str, list[dict]] = {}
            for it in alive_nodes:
                it["score"] = _node_score(it)
                by_region.setdefault(it["region"], []).append(it)

            # Sort regions: mainstream first, then minor regions by count desc
            ordered_regions = [r for r in MAINSTREAM_ORDER if r in by_region]
            minor_regions = sorted(
                [r for r in by_region if r not in MAINSTREAM_ORDER and r != "OTHER"],
                key=lambda r: -len(by_region[r]),
            )
            ordered_regions.extend(minor_regions)
            if "OTHER" in by_region:
                ordered_regions.append("OTHER")

            final_proxies = []
            used_names = set()
            manual_groups = []
            fallback_groups = []
            ai_fallback_names = []
            all_fallback_names = []
            nodes_report = []

            for reg in ordered_regions:
                flag, cn_full, cn_short, is_main = REGIONS.get(reg, REGIONS["OTHER"])
                items = sorted(by_region[reg], key=lambda x: (-x["score"], x["delay_ms"]))
                reg_names = []
                strict_names = []
                relaxed_names = []

                for rank, it in enumerate(items, 1):
                    ptag = _purity_tag(it)
                    utag = _unlock_tag(it)
                    sub_tag = it["sub"].get("short_tag") or it["sub"].get("name", "Sub")
                    mult_str = f" {it['mult']}" if it.get("mult") else ""
                    base_name = f"{flag} {cn_short}{rank:02d} | {ptag} | {utag} | {sub_tag}{mult_str}"
                    final_name = base_name
                    dup = 2
                    while final_name in used_names:
                        final_name = f"{base_name} #{dup}"
                        dup += 1
                    used_names.add(final_name)

                    p_out = copy.deepcopy(it["proxy"])
                    p_out["name"] = final_name
                    final_proxies.append(p_out)
                    reg_names.append(final_name)

                    chk = it.get("checks") or {}
                    pur = it.get("purity") or {}
                    grade = pur.get("grade", "")
                    if reg == "HK":
                        if chk.get("google") == "ok" and chk.get("github") == "ok":
                            strict_names.append(final_name)
                    else:
                        if chk.get("gemini") == "ok" and chk.get("chatgpt") == "ok" and grade in ("优", "良", "中", ""):
                            strict_names.append(final_name)
                        elif chk.get("gemini") == "ok":
                            relaxed_names.append(final_name)

                    nodes_report.append({
                        "name": final_name,
                        "orig_name": it["orig_name"],
                        "sub": it["sub"]["name"],
                        "region": reg,
                        "region_cn": cn_full,
                        "delay_ms": it["delay_ms"],
                        "exit_ip": it.get("exit_ip", ""),
                        "purity_tag": ptag,
                        "fraud_score": pur.get("fraud_score", -1),
                        "org": pur.get("org", ""),
                        "unlock_tag": utag,
                        "checks": chk,
                        "mult": it.get("mult", ""),
                        "score": round(it["score"], 1),
                    })

                manual_groups.append({
                    "name": f"{flag} {cn_full}-手动",
                    "type": "select",
                    "proxies": reg_names,
                })

                if is_main:
                    fb_list = strict_names if strict_names else (relaxed_names if relaxed_names else (reg_names[:5] if reg == "HK" else []))
                    if fb_list:
                        fb_name = f"{flag} {cn_full}-稳连"
                        fallback_groups.append({
                            "name": fb_name,
                            "type": "fallback",
                            "proxies": fb_list,
                            "url": "https://www.gstatic.com/generate_204",
                            "interval": 300,
                        })
                        all_fallback_names.append(fb_name)
                        if reg != "HK":
                            ai_fallback_names.append(fb_name)

            manual_group_names = [g["name"] for g in manual_groups]
            if not ai_fallback_names:
                ai_fallback_names = all_fallback_names[:3] or manual_group_names[:3] or ["DIRECT"]

            top_groups = [
                {
                    "name": "🚀 节点选择",
                    "type": "select",
                    "proxies": ["🤖 AI 专用"] + all_fallback_names + manual_group_names + ["DIRECT"],
                },
                {
                    "name": "🤖 AI 专用",
                    "type": "select",
                    "proxies": ai_fallback_names + [n for n in manual_group_names if "香港" not in n][:4],
                },
            ]

            custom_rules = [
                line.strip()
                for line in str(self.db.get_setting("subclean_custom_rules", "") or "").splitlines()
                if line.strip() and not line.strip().startswith("#")
            ]
            rules = (
                custom_rules
                + [
                    # 1. AI Services -> Sticky Clean Auto-Failover Group
                    "GEOSITE,google-gemini,🤖 AI 专用",
                    "DOMAIN-SUFFIX,gemini.google.com,🤖 AI 专用",
                    "DOMAIN-SUFFIX,generativelanguage.googleapis.com,🤖 AI 专用",
                    "DOMAIN-SUFFIX,aistudio.google.com,🤖 AI 专用",
                    "DOMAIN-SUFFIX,labs.google,🤖 AI 专用",
                    "GEOSITE,openai,🤖 AI 专用",
                    "GEOSITE,anthropic,🤖 AI 专用",
                    "DOMAIN-SUFFIX,claude.ai,🤖 AI 专用",
                    # 2. Private LAN & China Direct (Zero Proxy Overhead)
                    "GEOSITE,private,DIRECT",
                    "GEOSITE,cn,DIRECT",
                    "GEOIP,CN,DIRECT,no-resolve",
                    # 3. Catch-all
                    "MATCH,🚀 节点选择",
                ]
            )

            clean_doc = {
                "mixed-port": 7890,
                "allow-lan": True,
                "mode": "rule",
                "log-level": "info",
                "ipv6": False,
                "unified-delay": True,
                "tcp-concurrent": True,
                "geodata-mode": True,
                "geo-auto-update": True,
                "geo-update-interval": 24,
                "proxies": final_proxies,
                "proxy-groups": top_groups + fallback_groups + manual_groups,
                "rules": rules,
            }

            gen_time = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            gemini_ok_cnt = sum(1 for n in nodes_report if (n.get("checks") or {}).get("gemini") == "ok")
            yaml_header = (
                f"# UFI-410 Cleaned Clash/Mihomo Subscription\n"
                f"# Generated: {gen_time} | Alive: {len(final_proxies)}/{total_raw} | Gemini OK: {gemini_ok_cnt}\n"
                f"# Strategy: Mainstream fallback (sticky IP) + Full-region manual select + AI split rules\n"
            )
            yaml_body = yaml_header + yaml.safe_dump(clean_doc, allow_unicode=True, sort_keys=False)

            os.makedirs(DATA_DIR, exist_ok=True)
            tmp_out = CLEAN_YAML_PATH + ".tmp"
            Path(tmp_out).write_text(yaml_body, encoding="utf-8")
            os.replace(tmp_out, CLEAN_YAML_PATH)

            # -------- Phase 6: Push to GitHub Secret Gist via Verified Live Node! --------
            gist_synced = False
            gist_msg = "未配置 GitHub Gist，仅保存本地订阅"
            gist_id = (self.db.get_setting("subclean_gist_id", "") or "").strip()
            gist_token = (self.db.get_setting("subclean_gist_token", "") or "").strip()
            gist_file = (self.db.get_setting("subclean_gist_filename", "clean.yaml") or "clean.yaml").strip()

            if gist_id and gist_token:
                self.progress["phase"] = "gist"
                self._log("开始通过刚测通的活节点推送 clean.yaml 至 GitHub Secret Gist...")
                gh_candidates = [
                    it["iid"] for it in sorted(alive_nodes, key=lambda x: x["delay_ms"])
                    if (it.get("checks") or {}).get("github") == "ok"
                ][:4]
                if not gh_candidates:
                    gh_candidates = [it["iid"] for it in alive_nodes[:3]]
                # Add DIRECT as final fallback
                attempts = [(iid, f"http://127.0.0.1:{MIHOMO_UPLOAD_PORT}") for iid in gh_candidates] + [("DIRECT", None)]

                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25)) as up_sess:
                    for cand_iid, p_url in attempts:
                        try:
                            if p_url:
                                await up_sess.put(f"{api_base}/proxies/UPLOAD_PROXY", json={"name": cand_iid})
                            payload = {
                                "description": f"UFI-410 Cleaned Subscription ({gen_time} | {len(final_proxies)} alive | {gemini_ok_cnt} Gemini OK)",
                                "files": {gist_file: {"content": yaml_body}},
                            }
                            headers = {
                                "Authorization": f"token {gist_token}",
                                "Accept": "application/vnd.github+json",
                                "User-Agent": "UFI-410-SubCleaner",
                            }
                            async with up_sess.patch(
                                f"https://api.github.com/gists/{gist_id}",
                                json=payload,
                                headers=headers,
                                proxy=p_url,
                                ssl=False,
                            ) as r:
                                if r.status == 200:
                                    gist_synced = True
                                    via_lbl = "直连" if p_url is None else f"代理节点 {cand_iid}"
                                    gist_msg = f"已推送至 GitHub Secret Gist（{via_lbl}）"
                                    self._log(gist_msg)
                                    break
                                else:
                                    err_txt = (await r.text())[:160]
                                    self._log(f"Gist 上传尝试({cand_iid}) HTTP {r.status}: {err_txt}")
                        except Exception as e:
                            self._log(f"Gist 上传尝试({cand_iid}) 失败: {e}")

                if not gist_synced:
                    gist_msg = "GitHub Gist 推送失败（本地 clean.yaml 已更新）"
                    self._log(gist_msg)

            duration = round(time.monotonic() - t0, 1)
            summary = (
                f"清洗完成（耗时 {duration}s）：存活 {len(final_proxies)}/{total_raw}，"
                f"Gemini 解锁 {gemini_ok_cnt}，分组 {len(fallback_groups)} 稳连 + {len(manual_groups)} 手动；{gist_msg}"
            )
            self._log(summary)

            # Save rich JSON report for Web UI
            result_obj = {
                "updated_at": time.time(),
                "updated_str": gen_time,
                "duration_sec": duration,
                "total_raw": total_raw,
                "alive_count": len(final_proxies),
                "gemini_ok": gemini_ok_cnt,
                "chatgpt_ok": sum(1 for n in nodes_report if (n.get("checks") or {}).get("chatgpt") == "ok"),
                "claude_ok": sum(1 for n in nodes_report if (n.get("checks") or {}).get("claude") == "ok"),
                "residential_count": sum(1 for n in nodes_report if "宅" in (n.get("purity_tag") or "")),
                "fallback_groups": [g["name"] for g in fallback_groups],
                "manual_groups": [g["name"] for g in manual_groups],
                "gist_synced": gist_synced,
                "gist_msg": gist_msg,
                "summary": summary,
                "nodes": nodes_report,
            }
            Path(LAST_RESULT_PATH + ".tmp").write_text(
                json.dumps(result_obj, ensure_ascii=False), encoding="utf-8"
            )
            os.replace(LAST_RESULT_PATH + ".tmp", LAST_RESULT_PATH)

            with self.db.conn() as c:
                c.execute(
                    """UPDATE subclean_runs SET
                    status='ok', total_raw=?, alive_count=?, gemini_ok=?, gist_synced=?,
                    duration_sec=?, summary=?, log_text=?
                    WHERE id=?""",
                    (
                        total_raw, len(final_proxies), gemini_ok_cnt, 1 if gist_synced else 0,
                        duration, summary, "\n".join(self.progress["logs"]), run_id,
                    ),
                )
            self.db.log_event("info", "subclean", summary)
            return {"ok": True, "summary": summary, "result": result_obj}

        except Exception as e:
            duration = round(time.monotonic() - t0, 1)
            err_msg = f"订阅清洗失败 ({duration}s): {e}"
            self._log(err_msg)
            with self.db.conn() as c:
                c.execute(
                    "UPDATE subclean_runs SET status='error', duration_sec=?, summary=?, log_text=? WHERE id=?",
                    (duration, err_msg, "\n".join(self.progress["logs"]), run_id),
                )
            self.db.log_event("error", "subclean", err_msg)
            return {"ok": False, "message": err_msg}

        finally:
            # GUARANTEED Mihomo shutdown -> 0 MB idle RAM!
            if mihomo_proc and mihomo_proc.returncode is None:
                mihomo_proc.terminate()
                try:
                    await asyncio.wait_for(mihomo_proc.wait(), timeout=5)
                except Exception:
                    mihomo_proc.kill()
            shutil.rmtree(RUN_TMP_DIR, ignore_errors=True)
            if lock_fd:
                try:
                    fcntl.flock(lock_fd, fcntl.LOCK_UN)
                    lock_fd.close()
                except Exception:
                    pass
            self._running = False
            self.progress["running"] = False
            self.progress["phase"] = "idle"
