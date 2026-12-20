#!/usr/bin/env python3
"""
Daily Auto Check-in Engine for UFI103S_V02 (MSM8916 Debian 12):
  1. Baidu Tieba All-Forums Check-in (referenced from zzc10086/TiebaLite 4.0-dev):
       - Stage 1: Official Android client One-Key Batch Sign (/c/f/forum/getforumlist -> /c/c/forum/msign)
       - Stage 2: Paginated full liked-forums crawl (/c/f/forum/like + /mo/q/newmoindex) ->
                  Safe slow-mode sequential per-bar sign (/c/c/forum/sign) for all remaining bars!
  2. Bilibili Daily Full 65-EXP & Bonus Check-in (2026 WBI + buvid3 anti-risk-control):
       - Login (+5) + Watch Video Heartbeat (+5) + Share Video (+5) + Throw Coins up to 5 (+50)
       - Optional Live Room Check-in & Manga Clock-In
       - Pre-checks /x/member/web/exp/reward to avoid duplicate requests & respects coin reserve.
  3. Resource & Risk-Control Safety:
       - Runs strictly on-demand (0 MB idle RAM), serialized via /tmp/ufi-heavy.lock (flock).
       - Once-per-day staggered schedule (default Tieba 07:30, Bilibili 07:35), auto-skips on
         cellular/hotspot mode (unless forced), pushes summary & Cookie-Expired alerts via ForwardEngine.
"""
import asyncio
import datetime
import fcntl
import hashlib
import json
import os
import random
import re
import time
import urllib.parse
from functools import reduce
from pathlib import Path

import aiohttp

from sub_cleaner import HEAVY_LOCK_PATH, _is_on_cellular_or_hotspot

CHECKIN_DATA_DIR = "/var/lib/ufi-manager/checkin"
LAST_BILI_PATH = os.path.join(CHECKIN_DATA_DIR, "last_bili.json")
LAST_TIEBA_PATH = os.path.join(CHECKIN_DATA_DIR, "last_tieba.json")
CHECKIN_LOG_PATH = "/tmp/checkin.log"

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
TIEBA_ANDROID_UA = "bdtb for Android 11.10.8.6"
TIEBA_CLIENT_VER = "11.10.8.6"
TIEBA_SIGN_KEY = "tiebaclient!!!"

# Standard Bilibili WBI mixin permutation table
WBI_MIXIN_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52,
]


def _wbi_mixin_key(img_key: str, sub_key: str) -> str:
    raw = img_key + sub_key
    return reduce(lambda s, i: s + raw[i], WBI_MIXIN_TAB, "")[:32]


def _enc_wbi(params: dict, img_key: str, sub_key: str) -> dict:
    mixin = _wbi_mixin_key(img_key, sub_key)
    p = {k: str(v) for k, v in params.items()}
    p["wts"] = str(round(time.time()))
    p = dict(sorted(p.items()))
    p = {k: "".join(ch for ch in v if ch not in "!'()*") for k, v in p.items()}
    query = urllib.parse.urlencode(p)
    p["w_rid"] = hashlib.md5((query + mixin).encode("utf-8")).hexdigest()
    return p


def _tieba_sign_params(params: dict) -> dict:
    """TiebaLite SortAndSignInterceptor exact MD5 signature (sorted raw key=val + tiebaclient!!!)."""
    clean = {k: str(v) for k, v in params.items() if v is not None and k != "sign"}
    sorted_items = sorted(clean.items(), key=lambda kv: kv[0])
    raw = "".join(f"{k}={v}" for k, v in sorted_items) + TIEBA_SIGN_KEY
    clean["sign"] = hashlib.md5(raw.encode("utf-8")).hexdigest().upper()
    return clean


def _parse_cookie_string(raw: str) -> dict[str, str]:
    """Accept either a single token or a full browser Cookie header string (k=v; k2=v2)."""
    out = {}
    for part in str(raw or "").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            k = k.strip()
            v = v.strip()
            if k and v:
                out[k] = v
    return out


class CheckinController:
    def __init__(self, db, forwarder=None):
        self.db = db
        self.forwarder = forwarder
        self._running: bool = False
        self._task: asyncio.Task | None = None
        self.progress: dict = {
            "running": False,
            "target": "",
            "message": "就绪",
            "done": 0,
            "total": 0,
            "logs": [],
        }

    def _log(self, msg: str):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        self.progress["message"] = msg
        self.progress["logs"].append(line)
        if len(self.progress["logs"]) > 250:
            self.progress["logs"] = self.progress["logs"][-250:]
        try:
            with open(CHECKIN_LOG_PATH, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

    def get_status(self) -> dict:
        last_bili = {}
        last_tieba = {}
        if os.path.exists(LAST_BILI_PATH):
            try:
                last_bili = json.loads(Path(LAST_BILI_PATH).read_text(encoding="utf-8"))
            except Exception:
                pass
        if os.path.exists(LAST_TIEBA_PATH):
            try:
                last_tieba = json.loads(Path(LAST_TIEBA_PATH).read_text(encoding="utf-8"))
            except Exception:
                pass

        with self.db.conn() as c:
            runs = [
                dict(r)
                for r in c.execute(
                    "SELECT id, service, trigger_type, status, summary, duration_sec, created_at "
                    "FROM checkin_runs ORDER BY id DESC LIMIT 20"
                ).fetchall()
            ]

        extra_raw = self.db.get_setting("bili_extra_accounts", []) or []
        extra_safe = []
        for idx, acc in enumerate(extra_raw):
            if not isinstance(acc, dict):
                continue
            extra_safe.append({
                "id": str(acc.get("id") or f"bili_{idx + 2}"),
                "label": str(acc.get("label") or f"副账号 #{idx + 2}"),
                "uid": str(acc.get("uid") or ""),
                "username": str(acc.get("username") or ""),
                "enabled": bool(acc.get("enabled", True)),
                "sessdata_set": bool((acc.get("sessdata") or "").strip()),
                "jct_set": bool((acc.get("jct") or "").strip()),
            })
        on_cell, cell_reason = _is_on_cellular_or_hotspot()
        return {
            "running": self._running,
            "progress": self.progress,
            "on_cellular_or_hotspot": on_cell,
            "cellular_reason": cell_reason,
            "config": {
                "skip_on_cellular": bool(self.db.get_setting("checkin_skip_on_cellular", True)),
                "push_report": bool(self.db.get_setting("checkin_push_report", True)),
                "bili_enabled": bool(self.db.get_setting("bili_enabled", True)),
                "bili_time": self.db.get_setting("bili_schedule_time", "07:35") or "07:35",
                "bili_sessdata_set": bool(self.db.get_setting("bili_sessdata", "")),
                "bili_jct_set": bool(self.db.get_setting("bili_jct", "")),
                "bili_uid": self.db.get_setting("bili_uid", "") or "",
                "bili_coin_target": int(self.db.get_setting("bili_coin_target", 5) or 0),
                "bili_coin_reserve": int(self.db.get_setting("bili_coin_reserve", 5) or 0),
                "bili_coin_like": bool(self.db.get_setting("bili_coin_like", True)),
                "bili_stop_coin_lv6": bool(self.db.get_setting("bili_stop_coin_lv6", False)),
                "bili_live_sign": bool(self.db.get_setting("bili_live_sign", True)),
                "bili_manga_sign": bool(self.db.get_setting("bili_manga_sign", True)),
                "bili_extra_accounts": extra_safe,
                "tieba_enabled": bool(self.db.get_setting("tieba_enabled", True)),
                "tieba_time": self.db.get_setting("tieba_schedule_time", "07:30") or "07:30",
                "tieba_bduss_set": bool(self.db.get_setting("tieba_bduss", "")),
                "tieba_stoken_set": bool(self.db.get_setting("tieba_stoken", "")),
                "tieba_use_msign": bool(self.db.get_setting("tieba_use_msign", True)),
                "tieba_delay_sec": float(self.db.get_setting("tieba_delay_sec", 2.0) or 2.0),
            },
            "last_bili": last_bili,
            "last_tieba": last_tieba,
            "runs": runs,
        }

    def save_config(self, b: dict):
        updates = {}
        # Support pasting full raw cookie string into either bili_cookie_raw or tieba_cookie_raw!
        if b.get("bili_cookie_raw"):
            ck = _parse_cookie_string(b["bili_cookie_raw"])
            if ck.get("SESSDATA"):
                updates["bili_sessdata"] = ck["SESSDATA"]
            if ck.get("bili_jct"):
                updates["bili_jct"] = ck["bili_jct"]
            if ck.get("DedeUserID"):
                updates["bili_uid"] = ck["DedeUserID"]
            if ck.get("buvid3"):
                updates["bili_buvid3"] = ck["buvid3"]
        if b.get("tieba_cookie_raw"):
            ck = _parse_cookie_string(b["tieba_cookie_raw"])
            if ck.get("BDUSS"):
                updates["tieba_bduss"] = ck["BDUSS"]
            if ck.get("STOKEN"):
                updates["tieba_stoken"] = ck["STOKEN"]

        for k, sk in (
            ("bili_sessdata", "bili_sessdata"),
            ("bili_jct", "bili_jct"),
            ("bili_uid", "bili_uid"),
            ("bili_buvid3", "bili_buvid3"),
            ("tieba_bduss", "tieba_bduss"),
            ("tieba_stoken", "tieba_stoken"),
        ):
            v = str(b.get(k, "") or "").strip()
            if v and v != "***REDACTED***":
                updates[sk] = v

        for k, sk in (
            ("skip_on_cellular", "checkin_skip_on_cellular"),
            ("push_report", "checkin_push_report"),
            ("bili_enabled", "bili_enabled"),
            ("bili_coin_like", "bili_coin_like"),
            ("bili_stop_coin_lv6", "bili_stop_coin_lv6"),
            ("bili_live_sign", "bili_live_sign"),
            ("bili_manga_sign", "bili_manga_sign"),
            ("tieba_enabled", "tieba_enabled"),
            ("tieba_use_msign", "tieba_use_msign"),
        ):
            if k in b:
                updates[sk] = bool(b[k])

        if "bili_coin_target" in b:
            updates["bili_coin_target"] = max(0, min(5, int(b["bili_coin_target"] or 0)))
        if "bili_coin_reserve" in b:
            updates["bili_coin_reserve"] = max(0, min(10000, int(b["bili_coin_reserve"] or 0)))
        if "tieba_delay_sec" in b:
            updates["tieba_delay_sec"] = max(1.0, min(10.0, float(b["tieba_delay_sec"] or 2.0)))

        for k, sk in (("bili_time", "bili_schedule_time"), ("tieba_time", "tieba_schedule_time")):
            if k in b:
                val = str(b[k] or "").strip()
                if re.match(r"^\d{2}:\d{2}$", val):
                    hh, mm = int(val[:2]), int(val[3:])
                    if 0 <= hh <= 23 and 0 <= mm <= 59:
                        updates[sk] = val

        # Multi-account Bilibili management (add / delete / toggle without exposing raw cookies)
        if b.get("bili_extra_add") or b.get("bili_extra_delete") or b.get("bili_extra_toggle"):
            extras = list(self.db.get_setting("bili_extra_accounts", []) or [])
            if b.get("bili_extra_add"):
                na = dict(b["bili_extra_add"])
                if na.get("cookie_raw"):
                    ck = _parse_cookie_string(na["cookie_raw"])
                    na["sessdata"] = ck.get("SESSDATA") or na.get("sessdata", "")
                    na["jct"] = ck.get("bili_jct") or na.get("jct", "")
                    na["uid"] = ck.get("DedeUserID") or na.get("uid", "")
                    na["buvid3"] = ck.get("buvid3") or na.get("buvid3", "")
                sd = str(na.get("sessdata") or "").strip()
                jc = str(na.get("jct") or "").strip()
                if sd and jc:
                    aid = str(na.get("id") or f"bili_{int(time.time() * 1000) % 1000000}")
                    extras = [x for x in extras if str(x.get("id")) != aid]
                    extras.append({
                        "id": aid,
                        "label": str(na.get("label") or f"副账号 #{len(extras) + 2}").strip(),
                        "sessdata": sd,
                        "jct": jc,
                        "uid": str(na.get("uid") or "").strip(),
                        "buvid3": str(na.get("buvid3") or "").strip(),
                        "username": str(na.get("username") or "").strip(),
                        "enabled": True,
                    })
            if b.get("bili_extra_delete"):
                del_id = str(b["bili_extra_delete"])
                extras = [x for x in extras if str(x.get("id")) != del_id]
            if b.get("bili_extra_toggle"):
                tg = b["bili_extra_toggle"]
                for x in extras:
                    if str(x.get("id")) == str(tg.get("id")):
                        x["enabled"] = bool(tg.get("enabled", True))
            updates["bili_extra_accounts"] = extras

        if updates:
            self.db.set_settings(updates)

    def get_run_log(self, run_id: int | None = None) -> dict:
        if run_id:
            with self.db.conn() as c:
                r = c.execute("SELECT * FROM checkin_runs WHERE id=?", (int(run_id),)).fetchone()
                return dict(r) if r else {}
        return {
            "running": self._running,
            "progress": self.progress,
            "live_log": "\n".join(self.progress.get("logs", [])),
        }

    def start_run_async(self, target: str = "all", trigger_type: str = "manual", force: bool = False) -> tuple[bool, str]:
        if target not in ("all", "bili", "tieba"):
            return False, f"无效任务目标: {target}"
        if self._running:
            return False, "签到任务正在执行中，请稍候查看实时日志"
        self._task = asyncio.create_task(self.run_jobs(target=target, trigger_type=trigger_type, force=force))
        lbl = {"all": "B站 + 百度贴吧", "bili": "B站每日经验", "tieba": "百度贴吧全吧签到"}[target]
        return True, f"{lbl}任务已启动"

    async def run_jobs(self, target: str = "all", trigger_type: str = "manual", force: bool = False) -> dict:
        if self._running:
            return {"ok": False, "message": "已有签到任务在运行"}

        if not force and trigger_type == "scheduled" and self.db.get_setting("checkin_skip_on_cellular", True):
            on_cell, reason = _is_on_cellular_or_hotspot()
            if on_cell:
                summary = f"定时签到已自动跳过：{reason}"
                with self.db.conn() as c:
                    c.execute(
                        "INSERT INTO checkin_runs(service, trigger_type, status, summary, log_text, created_at) VALUES(?,?,?,?,?,?)",
                        (target, trigger_type, "skipped", summary, summary, time.time()),
                    )
                self.db.log_event("info", "checkin", summary)
                return {"ok": True, "skipped": True, "message": summary}

        self._running = True
        self.progress = {
            "running": True,
            "target": target,
            "message": "获取全局排他锁 (/tmp/ufi-heavy.lock)...",
            "done": 0,
            "total": 0,
            "logs": [],
        }
        try:
            Path(CHECKIN_LOG_PATH).write_text("", encoding="utf-8")
        except Exception:
            pass

        lock_fd = None
        results = {}
        try:
            lock_fd = open(HEAVY_LOCK_PATH, "w")
            await asyncio.to_thread(fcntl.flock, lock_fd, fcntl.LOCK_EX)
            self._log("排他锁已就绪，开始执行每日自动签到任务...")

            if target in ("tieba", "all"):
                results["tieba"] = await self._run_tieba(trigger_type)
            if target in ("bili", "all"):
                results["bili"] = await self._run_bilibili(trigger_type)

            # Combined summary push notification if enabled
            if self.db.get_setting("checkin_push_report", True) and self.forwarder:
                parts = []
                for k, lbl in (("tieba", "百度贴吧"), ("bili", "Bilibili")):
                    if k in results:
                        parts.append(f"【{lbl}】{results[k].get('summary', '')}")
                if parts:
                    self.forwarder.enqueue_event(
                        "checkin",
                        "每日签到",
                        "\n".join(parts),
                    )
            return {"ok": True, "results": results}
        except Exception as e:
            self._log(f"任务异常: {e}")
            return {"ok": False, "message": str(e)}
        finally:
            if lock_fd:
                try:
                    fcntl.flock(lock_fd, fcntl.LOCK_UN)
                    lock_fd.close()
                except Exception:
                    pass
            self._running = False
            self.progress["running"] = False

    # =========================================================================
    # 1. BAIDU TIEBA (Two-Stage TiebaLite Protocol: msign -> per-bar sign)
    # =========================================================================
    async def _run_tieba(self, trigger_type: str) -> dict:
        t0 = time.monotonic()
        bduss = (self.db.get_setting("tieba_bduss", "") or "").strip()
        stoken = (self.db.get_setting("tieba_stoken", "") or "").strip()
        use_msign = bool(self.db.get_setting("tieba_use_msign", True))
        base_delay = max(1.0, float(self.db.get_setting("tieba_delay_sec", 2.0) or 2.0))

        if not bduss:
            msg = "未配置百度贴吧 BDUSS，跳过签到"
            self._log(msg)
            return {"ok": False, "summary": msg}

        self._log("====== 开始执行百度贴吧全吧签到（TiebaLite 两段式）======")
        cookie_hdr = f"BDUSS={bduss}" + (f"; STOKEN={stoken}" if stoken else "")
        web_headers = {
            "User-Agent": BROWSER_UA,
            "Cookie": cookie_hdr,
            "Referer": "https://tieba.baidu.com/",
        }
        app_headers = {
            "User-Agent": TIEBA_ANDROID_UA,
            "Content-Type": "application/x-www-form-urlencoded",
            "Cookie": cookie_hdr,
        }

        os.makedirs(CHECKIN_DATA_DIR, exist_ok=True)
        run_logs_start = len(self.progress["logs"])

        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=18)) as sess:
                # 1. Verify login & get tbs + uid via official Android client /c/s/login (exact TiebaLite protocol!)
                tbs = ""
                uid = ""
                uname = ""
                try:
                    p_login = _tieba_sign_params({
                        "BDUSS": bduss,
                        "_client_type": "2",
                        "_client_version": TIEBA_CLIENT_VER,
                        "bdusstoken": f"{bduss}|null",
                        "stoken": stoken or None,
                    })
                    async with sess.post("https://tiebac.baidu.com/c/s/login", data=p_login, headers=app_headers, ssl=False) as r:
                        j_lg = await r.json(content_type=None)
                    if str(j_lg.get("error_code", "")) == "0":
                        u = j_lg.get("user") or {}
                        anti = j_lg.get("anti") or {}
                        uid = str(u.get("id") or "")
                        uname = str(u.get("name_show") or u.get("name") or "")
                        tbs = str(anti.get("tbs") or "")
                except Exception as e:
                    self._log(f"客户端 /c/s/login 告警（回退 newmoindex）: {e}")

                # 2. Fetch web forum snapshot & fallback tbs via newmoindex
                forums_map: dict[str, dict] = {}  # key: forum_name -> {fid, name, level, is_sign}
                try:
                    async with sess.get("https://tieba.baidu.com/mo/q/newmoindex", headers=web_headers, ssl=False) as r:
                        j_mo = await r.json(content_type=None)
                    data_mo = j_mo.get("data") or {}
                    uid = uid or str(data_mo.get("uid") or "")
                    uname = uname or str(data_mo.get("name_show") or data_mo.get("user_name") or "")
                    tbs = tbs or str(data_mo.get("itb_tbs") or data_mo.get("tbs") or "")
                    for f in data_mo.get("like_forum") or []:
                        fname = str(f.get("forum_name") or "").strip()
                        if not fname:
                            continue
                        forums_map[fname] = {
                            "fid": str(f.get("forum_id") or ""),
                            "name": fname,
                            "level": int(f.get("user_level") or 0),
                            "is_sign": str(f.get("is_sign")) == "1",
                        }
                except Exception as e:
                    self._log(f"newmoindex 读取告警（继续用客户端接口）: {e}")

                if not tbs or not uid:
                    err = "百度贴吧 BDUSS 已失效，请在后台重新粘贴最新 BDUSS！"
                    self._log(err)
                    if self.forwarder:
                        self.forwarder.enqueue_event("checkin_alert", "贴吧登录失效", err)
                    raise RuntimeError(err)

                self._log(f"贴吧登录有效：{uname or '已登录'} (UID: {uid or '-'})，开始拉取关注列表与一键签到额度...")

                # 3. Official getforumlist (exact TiebaLite OKSigner logic: gets msign level & step limit!)
                msign_level = 7
                msign_max = 50
                can_msign_fids: set[str] = set()
                try:
                    p_gfl = _tieba_sign_params({
                        "BDUSS": bduss,
                        "_client_type": "2",
                        "_client_version": TIEBA_CLIENT_VER,
                        "user_id": uid or None,
                        "stoken": stoken or None,
                    })
                    async with sess.post("https://tiebac.baidu.com/c/f/forum/getforumlist", data=p_gfl, headers=app_headers, ssl=False) as r:
                        j_gfl = await r.json(content_type=None)
                    if str(j_gfl.get("error_code", "0")) == "0":
                        if str(j_gfl.get("level", "")).isdigit():
                            msign_level = int(j_gfl["level"])
                        if str(j_gfl.get("msign_step_num", "")).isdigit():
                            msign_max = int(j_gfl["msign_step_num"])
                        for f in j_gfl.get("forum_info") or []:
                            fname = str(f.get("forum_name") or "").strip()
                            fid = str(f.get("forum_id") or "")
                            lvl = int(f.get("level_id") or 0)
                            signed = str(f.get("is_sign_in") or f.get("is_sign") or "0") == "1"
                            if fname:
                                prev = forums_map.get(fname) or {}
                                forums_map[fname] = {
                                    "fid": fid or prev.get("fid", ""),
                                    "name": fname,
                                    "level": max(lvl, int(prev.get("level", 0))),
                                    "is_sign": signed or bool(prev.get("is_sign")),
                                }
                                if fid and not signed:
                                    can_msign_fids.add(fid)
                    self._log(f"getforumlist 成功：一键签门槛 Lv.{msign_level}，单批上限 {msign_max} 吧")
                except Exception as e:
                    self._log(f"getforumlist 异常（将继续全量拉取）: {e}")

                # 4. Paginated /c/f/forum/like (ensures ALL bars including >200 bars are captured!)
                for page_no in range(1, 20):
                    p_like = _tieba_sign_params({
                        "BDUSS": bduss,
                        "_client_type": "2",
                        "_client_version": TIEBA_CLIENT_VER,
                        "friend_uid": uid or None,
                        "page_no": str(page_no),
                        "page_size": "200",
                    })
                    try:
                        async with sess.post("https://tiebac.baidu.com/c/f/forum/like", data=p_like, headers=app_headers, ssl=False) as r:
                            j_lk = await r.json(content_type=None)
                        fl = j_lk.get("forum_list") or {}
                        batch = []
                        if isinstance(fl, dict):
                            for k in ("non-gconforum", "gconforum"):
                                v = fl.get(k)
                                if isinstance(v, list):
                                    batch.extend(v)
                        elif isinstance(fl, list):
                            batch = fl
                        for f in batch:
                            fname = str(f.get("name") or "").strip()
                            fid = str(f.get("id") or "")
                            lvl = int(f.get("level_id") or 0)
                            if fname:
                                prev = forums_map.get(fname) or {}
                                forums_map[fname] = {
                                    "fid": fid or prev.get("fid", ""),
                                    "name": fname,
                                    "level": max(lvl, int(prev.get("level", 0))),
                                    "is_sign": bool(prev.get("is_sign", False)),
                                }
                        if str(j_lk.get("has_more", "0")) != "1" or not batch:
                            break
                    except Exception as e:
                        self._log(f"拉取关注吧第 {page_no} 页失败: {e}")
                        break

                all_forums = sorted(forums_map.values(), key=lambda x: (-x["level"], x["name"]))
                total_bars = len(all_forums)
                already_bars = [f for f in all_forums if f["is_sign"]]
                unsigned_bars = [f for f in all_forums if not f["is_sign"]]
                self._log(f"共获取 {total_bars} 个关注贴吧：今日已签 {len(already_bars)} 个，待签 {len(unsigned_bars)} 个")

                msign_ok_list = []
                single_ok_list = []
                failed_list = []
                total_bonus_exp = 0

                # 5. Stage 1 — Official One-Key Batch Sign (/c/c/forum/msign)
                remaining = list(unsigned_bars)
                if use_msign and remaining:
                    eligible = [
                        f for f in remaining
                        if f["fid"] and (f["level"] >= msign_level or f["fid"] in can_msign_fids)
                    ][:msign_max]
                    if eligible:
                        self._log(f"阶段 1：尝试官方一键批量签到（{len(eligible)} 个符合条件的贴吧）...")
                        p_ms = _tieba_sign_params({
                            "BDUSS": bduss,
                            "_client_type": "2",
                            "_client_version": TIEBA_CLIENT_VER,
                            "authsid": "null",
                            "forum_ids": ",".join(f["fid"] for f in eligible),
                            "stoken": stoken or None,
                            "tbs": tbs,
                            "user_id": uid or None,
                        })
                        try:
                            async with sess.post("https://tiebac.baidu.com/c/c/forum/msign", data=p_ms, headers=app_headers, ssl=False) as r:
                                j_ms = await r.json(content_type=None)
                            ec = str(j_ms.get("error_code", ""))
                            signed_fids = set()
                            for info in j_ms.get("info") or []:
                                if str(info.get("signed")) == "1":
                                    signed_fids.add(str(info.get("forum_id")))
                            if signed_fids:
                                for f in eligible:
                                    if f["fid"] in signed_fids:
                                        f["is_sign"] = True
                                        msign_ok_list.append(f["name"])
                                remaining = [f for f in remaining if not f["is_sign"]]
                                self._log(f"阶段 1 官方一键签成功 {len(msign_ok_list)} 个吧，剩余 {len(remaining)} 个吧进入阶段 2 逐个补签")
                            else:
                                self._log(f"阶段 1 官方一键签返回 code={ec} ({j_ms.get('error_msg', '') or j_ms.get('sign_notice', '无批量额度')})，全部转入阶段 2 逐吧签到")
                        except Exception as e:
                            self._log(f"阶段 1 一键签请求异常（自动降级逐吧签到）: {e}")

                # 6. Stage 2 — Sequential Single-Bar Sign (/c/c/forum/sign) with slow-mode anti-risk jitter
                self.progress["total"] = len(remaining)
                self.progress["done"] = 0

                async def _sign_one(f: dict) -> tuple[str, int, str]:
                    p_s = _tieba_sign_params({
                        "BDUSS": bduss,
                        "_client_type": "2",
                        "_client_version": TIEBA_CLIENT_VER,
                        "fid": f["fid"] or None,
                        "kw": f["name"],
                        "tbs": tbs,
                    })
                    async with sess.post("https://tiebac.baidu.com/c/c/forum/sign", data=p_s, headers=app_headers, ssl=False) as r:
                        j = await r.json(content_type=None)
                    ec = str(j.get("error_code", ""))
                    if ec == "0":
                        uinfo = j.get("user_info") or {}
                        exp = int(uinfo.get("sign_bonus_point") or 0)
                        return ("ok", exp, f"+{exp}经验")
                    if ec == "160002":
                        return ("already", 0, "今日已签")
                    return ("fail", 0, f"code={ec} {j.get('error_msg', '')}".strip())

                retry_queue = []
                for idx, f in enumerate(remaining, 1):
                    try:
                        st, exp, note = await _sign_one(f)
                        if st == "ok":
                            f["is_sign"] = True
                            single_ok_list.append(f["name"])
                            total_bonus_exp += exp
                        elif st == "already":
                            f["is_sign"] = True
                            already_bars.append(f)
                        else:
                            retry_queue.append((f, note))
                    except Exception as e:
                        retry_queue.append((f, str(e)))
                    self.progress["done"] = idx
                    if idx % 10 == 0 or idx == len(remaining):
                        self._log(f"阶段 2 逐吧进度: {idx}/{len(remaining)}（新签 {len(single_ok_list)}，待重试 {len(retry_queue)}）")
                    if idx < len(remaining):
                        await asyncio.sleep(random.uniform(base_delay * 0.8, base_delay * 1.5))

                # Retry transient failures once after brief cooldown
                if retry_queue:
                    self._log(f"等待 4 秒后对 {len(retry_queue)} 个失败贴吧执行单次补签重试...")
                    await asyncio.sleep(4.0)
                    for f, prev_note in retry_queue:
                        if "340006" in prev_note:
                            failed_list.append({"name": f["name"], "reason": "贴吧被封/目录关闭"})
                            continue
                        try:
                            st, exp, note = await _sign_one(f)
                            if st == "ok":
                                f["is_sign"] = True
                                single_ok_list.append(f["name"])
                                total_bonus_exp += exp
                            elif st == "already":
                                f["is_sign"] = True
                                already_bars.append(f)
                            else:
                                failed_list.append({"name": f["name"], "reason": note})
                        except Exception as e:
                            failed_list.append({"name": f["name"], "reason": str(e)})
                        await asyncio.sleep(random.uniform(base_delay, base_delay * 1.6))

                dur = round(time.monotonic() - t0, 1)
                done_total = len(already_bars) + len(msign_ok_list) + len(single_ok_list)
                summary = (
                    f"{uname or '贴吧'} 共 {total_bars} 吧：已完成 {done_total}/{total_bars}"
                    f"（一键签 {len(msign_ok_list)} + 逐吧签 {len(single_ok_list)} + 原已签 {len(already_bars)}，"
                    f"失败 {len(failed_list)}，+{total_bonus_exp} 经验，耗时 {dur}s）"
                )
                self._log(summary)

                report = {
                    "ok": True,
                    "updated_at": time.time(),
                    "updated_str": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "username": uname,
                    "uid": uid,
                    "total_bars": total_bars,
                    "done_total": done_total,
                    "msign_count": len(msign_ok_list),
                    "single_count": len(single_ok_list),
                    "already_count": len(already_bars),
                    "failed_count": len(failed_list),
                    "bonus_exp": total_bonus_exp,
                    "duration_sec": dur,
                    "summary": summary,
                    "failed_bars": failed_list[:30],
                    "bars_sample": [
                        {"name": f["name"], "level": f["level"], "signed": f["is_sign"]}
                        for f in all_forums[:120]
                    ],
                }
                Path(LAST_TIEBA_PATH + ".tmp").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
                os.replace(LAST_TIEBA_PATH + ".tmp", LAST_TIEBA_PATH)

                with self.db.conn() as c:
                    c.execute(
                        "INSERT INTO checkin_runs(service, trigger_type, status, summary, log_text, duration_sec, created_at) VALUES(?,?,?,?,?,?,?)",
                        ("tieba", trigger_type, "ok", summary, "\n".join(self.progress["logs"][run_logs_start:]), dur, time.time()),
                    )
                self.db.log_event("info", "checkin", summary)
                return report
        except Exception as e:
            dur = round(time.monotonic() - t0, 1)
            err_msg = f"贴吧签到失败 ({dur}s): {e}"
            self._log(err_msg)
            with self.db.conn() as c:
                c.execute(
                    "INSERT INTO checkin_runs(service, trigger_type, status, summary, log_text, duration_sec, created_at) VALUES(?,?,?,?,?,?,?)",
                    ("tieba", trigger_type, "error", err_msg, "\n".join(self.progress["logs"][run_logs_start:]), dur, time.time()),
                )
            self.db.log_event("error", "checkin", err_msg)
            return {"ok": False, "summary": err_msg}

    # =========================================================================
    # 2. BILIBILI DAILY 65-EXP + LIVE/MANGA (2026 WBI + buvid3, Multi-Account!)
    # =========================================================================
    async def _run_bilibili(self, trigger_type: str) -> dict:
        t0 = time.monotonic()
        opts = {
            "coin_target": max(0, min(5, int(self.db.get_setting("bili_coin_target", 5) or 0))),
            "coin_reserve": max(0, int(self.db.get_setting("bili_coin_reserve", 5) or 0)),
            "coin_like": bool(self.db.get_setting("bili_coin_like", True)),
            "stop_lv6": bool(self.db.get_setting("bili_stop_coin_lv6", False)),
            "do_live": bool(self.db.get_setting("bili_live_sign", True)),
            "do_manga": bool(self.db.get_setting("bili_manga_sign", True)),
        }

        accounts = []
        p_sd = (self.db.get_setting("bili_sessdata", "") or "").strip()
        p_jct = (self.db.get_setting("bili_jct", "") or "").strip()
        if p_sd and p_jct:
            accounts.append({
                "id": "primary",
                "label": "主账号",
                "is_primary": True,
                "sessdata": p_sd,
                "jct": p_jct,
                "uid": (self.db.get_setting("bili_uid", "") or "").strip(),
                "buvid3": (self.db.get_setting("bili_buvid3", "") or "").strip(),
            })

        extras = list(self.db.get_setting("bili_extra_accounts", []) or [])
        for idx, ex in enumerate(extras):
            if not isinstance(ex, dict) or not ex.get("enabled", True):
                continue
            sd = str(ex.get("sessdata") or "").strip()
            jc = str(ex.get("jct") or "").strip()
            if sd and jc:
                accounts.append({
                    "id": str(ex.get("id") or f"bili_{idx + 2}"),
                    "label": str(ex.get("label") or f"副账号 #{idx + 2}"),
                    "is_primary": False,
                    "extra_idx": idx,
                    "sessdata": sd,
                    "jct": jc,
                    "uid": str(ex.get("uid") or "").strip(),
                    "buvid3": str(ex.get("buvid3") or "").strip(),
                })

        if not accounts:
            msg = "未配置任何 Bilibili SESSDATA/bili_jct，跳过每日经验任务"
            self._log(msg)
            return {"ok": False, "summary": msg}

        self._log(f"====== 开始执行 Bilibili 每日全量经验（共 {len(accounts)} 个账号，每号最高 65 EXP）======")
        os.makedirs(CHECKIN_DATA_DIR, exist_ok=True)
        run_logs_start = len(self.progress["logs"])

        acct_reports = []
        extras_dirty = False
        for i, acc in enumerate(accounts):
            if i > 0:
                await asyncio.sleep(random.uniform(2.5, 4.0))
            rep = await self._run_one_bilibili_account(acc, opts)
            acct_reports.append(rep)
            if not acc["is_primary"] and rep.get("ok"):
                eidx = acc["extra_idx"]
                if rep.get("uid") and extras[eidx].get("uid") != rep["uid"]:
                    extras[eidx]["uid"] = rep["uid"]
                    extras_dirty = True
                if rep.get("username") and extras[eidx].get("username") != rep["username"]:
                    extras[eidx]["username"] = rep["username"]
                    extras_dirty = True
                if rep.get("buvid3") and extras[eidx].get("buvid3") != rep["buvid3"]:
                    extras[eidx]["buvid3"] = rep["buvid3"]
                    extras_dirty = True

        if extras_dirty:
            self.db.set_setting("bili_extra_accounts", extras)

        dur = round(time.monotonic() - t0, 1)
        ok_cnt = sum(1 for r in acct_reports if r.get("ok"))
        primary_rep = acct_reports[0]
        if len(acct_reports) == 1:
            combined_summary = primary_rep.get("summary", "")
        else:
            brief_parts = []
            for r in acct_reports:
                if r.get("ok"):
                    brief_parts.append(f"{r['username']}(Lv.{r['level']}) {r['today_exp']}/65")
                else:
                    brief_parts.append(f"{r.get('label','账号')} 失败")
            combined_summary = f"B站 {ok_cnt}/{len(acct_reports)} 账号完成：" + " · ".join(brief_parts) + f" ({dur}s)"

        report = {
            **primary_rep,
            "ok": ok_cnt > 0,
            "updated_at": time.time(),
            "updated_str": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "account_count": len(acct_reports),
            "accounts_ok": ok_cnt,
            "accounts": acct_reports,
            "duration_sec": dur,
            "summary": combined_summary,
        }
        Path(LAST_BILI_PATH + ".tmp").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
        os.replace(LAST_BILI_PATH + ".tmp", LAST_BILI_PATH)

        status_s = "ok" if ok_cnt == len(acct_reports) else ("warn" if ok_cnt > 0 else "error")
        with self.db.conn() as c:
            c.execute(
                "INSERT INTO checkin_runs(service, trigger_type, status, summary, log_text, duration_sec, created_at) VALUES(?,?,?,?,?,?,?)",
                ("bili", trigger_type, status_s, combined_summary, "\n".join(self.progress["logs"][run_logs_start:]), dur, time.time()),
            )
        self.db.log_event("info" if ok_cnt > 0 else "error", "checkin", combined_summary)
        return report

    async def _run_one_bilibili_account(self, acc: dict, opts: dict) -> dict:
        t0 = time.monotonic()
        label = acc.get("label", "主账号")
        sessdata = acc["sessdata"]
        jct = acc["jct"]
        uid_cfg = acc.get("uid", "")
        buvid3 = acc.get("buvid3", "")

        coin_target = opts["coin_target"]
        coin_reserve = opts["coin_reserve"]
        coin_like = opts["coin_like"]
        stop_lv6 = opts["stop_lv6"]
        do_live = opts["do_live"]
        do_manga = opts["do_manga"]

        self._log(f"--- [{label}] 开始检查登录与每日任务 ---")
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=18)) as sess:
                # 1. Auto-fetch buvid3 fingerprint if missing (critical for 2026 anti-risk-control)
                if not buvid3:
                    try:
                        async with sess.get(
                            "https://api.bilibili.com/x/frontend/finger/spi",
                            headers={"User-Agent": BROWSER_UA, "Referer": "https://www.bilibili.com/"},
                            ssl=False,
                        ) as r:
                            j_spi = await r.json(content_type=None)
                        buvid3 = str((j_spi.get("data") or {}).get("b_3") or "")
                        if buvid3 and acc.get("is_primary"):
                            self.db.set_setting("bili_buvid3", buvid3)
                    except Exception:
                        pass

                cookie_parts = [f"SESSDATA={sessdata}", f"bili_jct={jct}"]
                if uid_cfg:
                    cookie_parts.append(f"DedeUserID={uid_cfg}")
                if buvid3:
                    cookie_parts.append(f"buvid3={buvid3}")
                headers = {
                    "User-Agent": BROWSER_UA,
                    "Referer": "https://www.bilibili.com/",
                    "Origin": "https://www.bilibili.com",
                    "Cookie": "; ".join(cookie_parts),
                }

                # 2. Verify login & read WBI keys + level/exp/coins via /x/web-interface/nav
                async with sess.get("https://api.bilibili.com/x/web-interface/nav", headers=headers, ssl=False) as r:
                    j_nav = await r.json(content_type=None)
                nav = j_nav.get("data") or {}
                if not nav.get("isLogin"):
                    err = f"[{label}] Bilibili 登录已失效（SESSDATA 过期），请在后台更新 Cookie！"
                    self._log(err)
                    if self.forwarder:
                        self.forwarder.enqueue_event("checkin_alert", f"B站登录失效({label})", err)
                    raise RuntimeError(err)

                uname = str(nav.get("uname") or "")
                mid = str(nav.get("mid") or uid_cfg)
                if mid and mid != uid_cfg and acc.get("is_primary"):
                    self.db.set_setting("bili_uid", mid)
                money = float(nav.get("money") or 0)
                lvl_info = nav.get("level_info") or {}
                cur_level = int(lvl_info.get("current_level") or 0)
                cur_exp = int(lvl_info.get("current_exp") or 0)
                next_exp = lvl_info.get("next_exp", "--")

                wbi = nav.get("wbi_img") or {}
                img_key = str(wbi.get("img_url", "")).rsplit("/", 1)[-1].split(".")[0]
                sub_key = str(wbi.get("sub_url", "")).rsplit("/", 1)[-1].split(".")[0]
                self._log(f"[{label}] B站登录有效：{uname} (Lv.{cur_level}, EXP {cur_exp}/{next_exp}, 硬币 {money})")

                # 3. Check today's reward status (/x/member/web/exp/reward)
                async with sess.get("https://api.bilibili.com/x/member/web/exp/reward", headers=headers, ssl=False) as r:
                    j_rew = await r.json(content_type=None)
                rew = j_rew.get("data") or {}
                done_login = bool(rew.get("login", True))
                done_watch = bool(rew.get("watch", False))
                done_share = bool(rew.get("share", False))
                coins_exp_done = int(rew.get("coins") or 0)
                coins_done = coins_exp_done // 10
                self._log(f"今日初始进度：登录={'已得' if done_login else '未'} | 观看={'已得' if done_watch else '待做'} | 分享={'已得' if done_share else '待做'} | 投币={coins_done}/5")

                # 4. Collect candidate videos (followed UP dynamics first, popular videos fallback)
                videos = []
                seen_aids = set()
                try:
                    async with sess.get(
                        "https://api.bilibili.com/x/polymer/web-dynamic/v1/feed/all?type=video",
                        headers=headers,
                        ssl=False,
                    ) as r:
                        j_dyn = await r.json(content_type=None)
                    for it in (j_dyn.get("data") or {}).get("items") or []:
                        arc = (((it.get("modules") or {}).get("module_dynamic") or {}).get("major") or {}).get("archive") or {}
                        aid = str(arc.get("aid") or "")
                        if aid.isdigit() and aid not in seen_aids:
                            seen_aids.add(aid)
                            videos.append({
                                "aid": int(aid),
                                "bvid": str(arc.get("bvid") or ""),
                                "cid": 0,
                                "title": str(arc.get("title") or "")[:32],
                                "source": "dynamic",
                            })
                except Exception as e:
                    self._log(f"读取关注动态告警（使用热门兜底）: {e}")

                if len(videos) < 10:
                    try:
                        pop_params = _enc_wbi({"ps": 20, "pn": 1}, img_key, sub_key) if (img_key and sub_key) else {"ps": 20, "pn": 1}
                        async with sess.get(
                            "https://api.bilibili.com/x/web-interface/popular",
                            params=pop_params,
                            headers=headers,
                            ssl=False,
                        ) as r:
                            j_pop = await r.json(content_type=None)
                        for v in (j_pop.get("data") or {}).get("list") or []:
                            aid = str(v.get("aid") or "")
                            if aid.isdigit() and aid not in seen_aids:
                                seen_aids.add(aid)
                                videos.append({
                                    "aid": int(aid),
                                    "bvid": str(v.get("bvid") or ""),
                                    "cid": int(v.get("cid") or 0),
                                    "title": str(v.get("title") or "")[:32],
                                    "source": "popular",
                                })
                    except Exception as e:
                        self._log(f"读取热门视频失败: {e}")

                if not videos:
                    raise RuntimeError("未获取到候选视频，无法执行观看/分享/投币")

                actions_log = []
                # 5. Watch video (+5 EXP)
                if not done_watch:
                    v0 = videos[0]
                    cid = v0["cid"]
                    if not cid and v0["bvid"]:
                        try:
                            async with sess.get(
                                f"https://api.bilibili.com/x/web-interface/view?bvid={v0['bvid']}",
                                headers=headers,
                                ssl=False,
                            ) as r:
                                j_v = await r.json(content_type=None)
                            cid = int((j_v.get("data") or {}).get("cid") or 0)
                        except Exception:
                            pass
                    played = random.randint(35, 95)
                    hb_data = {
                        "aid": str(v0["aid"]),
                        "cid": str(cid),
                        "mid": mid,
                        "played_time": str(played),
                        "realtime": str(played),
                        "start_ts": str(int(time.time()) - played),
                        "type": "3",
                        "dt": "2",
                        "play_type": "0",
                        "csrf": jct,
                    }
                    async with sess.post("https://api.bilibili.com/x/click-interface/web/heartbeat", data=hb_data, headers=headers, ssl=False) as r:
                        j_hb = await r.json(content_type=None)
                    if j_hb.get("code") == 0:
                        done_watch = True
                        actions_log.append(f"观看({v0['bvid']})")
                        self._log(f"每日观看视频成功 (+5 EXP): {v0['title']}")
                    else:
                        self._log(f"观看上报返回: {j_hb}")
                    await asyncio.sleep(random.uniform(2.0, 3.8))

                # 6. Share video (+5 EXP)
                if not done_share:
                    v1 = videos[min(1, len(videos) - 1)]
                    async with sess.post(
                        "https://api.bilibili.com/x/web-interface/share/add",
                        data={"aid": str(v1["aid"]), "csrf": jct},
                        headers=headers,
                        ssl=False,
                    ) as r:
                        j_sh = await r.json(content_type=None)
                    if j_sh.get("code") in (0, 71000):
                        done_share = True
                        actions_log.append(f"分享({v1['bvid']})")
                        self._log(f"每日分享视频成功 (+5 EXP): {v1['title']}")
                    else:
                        self._log(f"分享上报返回: {j_sh}")
                    await asyncio.sleep(random.uniform(2.0, 3.8))

                # 7. Throw coins (up to +50 EXP, 10 EXP per coin)
                coins_thrown_now = 0
                if stop_lv6 and cur_level >= 6:
                    self._log("当前已达 Lv.6 且开启了满级停投，跳过投币")
                else:
                    usable_coins = max(0, int(money) - coin_reserve)
                    need_coins = max(0, min(coin_target - coins_done, usable_coins))
                    if need_coins > 0:
                        self._log(f"准备投币 {need_coins} 枚（目标 {coin_target}，今日已投 {coins_done}，余额 {money}，保留底线 {coin_reserve}）...")
                    for v in videos:
                        if coins_thrown_now >= need_coins:
                            break
                        # Check if already coined this video
                        try:
                            async with sess.get(
                                f"https://api.bilibili.com/x/web-interface/archive/coins?aid={v['aid']}",
                                headers=headers,
                                ssl=False,
                            ) as r:
                                j_ac = await r.json(content_type=None)
                            if int((j_ac.get("data") or {}).get("multiply") or 0) > 0:
                                continue
                        except Exception:
                            pass

                        c_data = {
                            "aid": str(v["aid"]),
                            "multiply": "1",
                            "select_like": "1" if coin_like else "0",
                            "cross_domain": "true",
                            "eab_x": "2",
                            "ramval": "0",
                            "source": "web_normal",
                            "ga": "1",
                            "csrf": jct,
                        }
                        async with sess.post("https://api.bilibili.com/x/web-interface/coin/add", data=c_data, headers=headers, ssl=False) as r:
                            j_c = await r.json(content_type=None)
                        code = j_c.get("code")
                        if code == 0:
                            coins_thrown_now += 1
                            coins_done += 1
                            money = max(0.0, money - 1.0)
                            actions_log.append(f"投币({v['bvid']})")
                            self._log(f"投币成功 ({coins_done}/{coin_target}, +10 EXP): {v['title']}")
                            await asyncio.sleep(random.uniform(2.8, 4.8))
                        elif code in (-104, 34005):  # insufficient coins or already maxed
                            self._log(f"投币跳过 ({code}): {j_c.get('message', '')}")
                            if code == -104:
                                break
                        else:
                            self._log(f"投币异常 ({code}): {j_c.get('message', '')}")
                            await asyncio.sleep(2.5)

                # 8. Optional Live Check-in
                live_msg = "未启用"
                if do_live:
                    try:
                        async with sess.get("https://api.live.bilibili.com/xlive/web-ucenter/v1/sign/DoSign", headers=headers, ssl=False) as r:
                            j_lv = await r.json(content_type=None)
                        if j_lv.get("code") == 0:
                            d = j_lv.get("data") or {}
                            live_msg = f"签到成功({d.get('text', '')}, 连续{d.get('hadSignDays', '')}天)"
                        elif j_lv.get("code") == 1011040:
                            live_msg = "今日已签"
                        elif j_lv.get("code") == 1 or "下线" in str(j_lv.get("message", "")):
                            live_msg = "官方已下线"
                        else:
                            live_msg = f"返回 {j_lv.get('code')}: {j_lv.get('message', '')}"
                        self._log(f"B站直播签到：{live_msg}")
                    except Exception as e:
                        live_msg = f"失败({e})"

                # 9. Optional Manga Check-in
                manga_msg = "未启用"
                if do_manga:
                    try:
                        async with sess.post(
                            "https://manga.bilibili.com/twirp/activity.v1.Activity/ClockIn",
                            data={"platform": "android"},
                            headers=headers,
                            ssl=False,
                        ) as r:
                            j_mg = await r.json(content_type=None)
                        if j_mg.get("code") == 0:
                            manga_msg = "签到成功"
                        elif "clockin" in str(j_mg.get("msg", "")).lower() or j_mg.get("code") == "invalid_argument":
                            manga_msg = "今日已签"
                        else:
                            manga_msg = str(j_mg.get("msg") or j_mg.get("code"))
                        self._log(f"B站漫画签到：{manga_msg}")
                    except Exception as e:
                        manga_msg = f"失败({e})"

                # 10. Re-verify final daily reward & EXP
                await asyncio.sleep(1.5)
                try:
                    async with sess.get("https://api.bilibili.com/x/member/web/exp/reward", headers=headers, ssl=False) as r:
                        j_rew2 = await r.json(content_type=None)
                    r2 = j_rew2.get("data") or {}
                    done_login = bool(r2.get("login", done_login))
                    done_watch = bool(r2.get("watch", done_watch))
                    done_share = bool(r2.get("share", done_share))
                    coins_exp_done = int(r2.get("coins") or coins_done * 10)
                    coins_done = coins_exp_done // 10
                except Exception:
                    pass

                today_exp = (5 if done_login else 0) + (5 if done_watch else 0) + (5 if done_share else 0) + min(50, coins_done * 10)
                dur = round(time.monotonic() - t0, 1)
                summary = (
                    f"{uname} (Lv.{cur_level}) 今日经验 {today_exp}/65 "
                    f"[登{'✓' if done_login else '✗'} 观{'✓' if done_watch else '✗'} 享{'✓' if done_share else '✗'} 币{coins_done}/5] "
                    f"| 余币 {money:g} | 直播:{live_msg} | 漫画:{manga_msg} ({dur}s)"
                )
                self._log(summary)

                return {
                    "ok": True,
                    "id": acc.get("id", "primary"),
                    "label": label,
                    "username": uname,
                    "uid": mid,
                    "buvid3": buvid3,
                    "level": cur_level,
                    "cur_exp": cur_exp,
                    "next_exp": next_exp,
                    "money": money,
                    "today_exp": today_exp,
                    "tasks": {
                        "login": done_login,
                        "watch": done_watch,
                        "share": done_share,
                        "coins": coins_done,
                        "coins_thrown_now": coins_thrown_now,
                        "live": live_msg,
                        "manga": manga_msg,
                    },
                    "duration_sec": dur,
                    "summary": summary,
                }
        except Exception as e:
            dur = round(time.monotonic() - t0, 1)
            err_msg = f"[{label}] Bilibili 每日任务失败 ({dur}s): {e}"
            self._log(err_msg)
            return {"ok": False, "id": acc.get("id", "primary"), "label": label, "summary": err_msg}
