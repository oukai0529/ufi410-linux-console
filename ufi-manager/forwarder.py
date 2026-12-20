#!/usr/bin/env python3
"""
Multi-channel SMS / Call / System Alert Forwarding Engine (SmsForwarder-inspired).
Supports:
  - SMTP Email (SSL 465 / STARTTLS 587: QQ, 163, Gmail, Outlook, Custom)
  - Custom Webhook (GET/POST/PUT, custom headers, JSON/form/text templates)
  - PushPlus, Bark, Telegram Bot, Feishu, DingTalk, ServerChan
With rule filtering, deduplication, SQLite persistent retry queue, and delivery audit logs.
"""
import asyncio
import base64
import datetime
import glob
import json
import os
import re
import smtplib
import ssl
import subprocess
import time
import urllib.parse
import urllib.request
from email.header import Header
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr

AUTOMATION_HOOK_DIR = "/opt/ufi-automations/hooks/on_event.d"

EVENT_LABELS = {
    "sms_in": "新短信",
    "call_in": "来电拒接/记录",
    "boot": "设备上线",
    "sim_change": "SIM/eSIM 变更",
    "quota_alert": "流量告警",
    "thermal_alert": "高温过热保护",
    "watchdog_heal": "基带掉线自愈",
    "heartbeat": "定时保活心跳",
    "market_report": "每日行情简报",
    "market_alert": "行情/除息提醒",
    "news_brief": "AI 科技前沿简报",
    "checkin_report": "每日自动签到",
    "test": "通道测试",
}


def _dispatch_automation_hooks_sync(ctx: dict):
    """Executes any executable scripts in /opt/ufi-automations/hooks/on_event.d/ with JSON stdin & env vars."""
    if not os.path.isdir(AUTOMATION_HOOK_DIR):
        return
    payload = json.dumps(ctx, ensure_ascii=False).encode("utf-8")
    env = os.environ.copy()
    env["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    env["UFI_EVENT_TYPE"] = str(ctx.get("type", ""))
    env["UFI_SENDER"] = str(ctx.get("sender", ""))
    env["UFI_CONTENT"] = str(ctx.get("content", ""))
    env["UFI_OPERATOR"] = str(ctx.get("operator", ""))
    env["UFI_ICCID"] = str(ctx.get("sim_iccid", ""))
    for script in sorted(glob.glob(os.path.join(AUTOMATION_HOOK_DIR, "*"))):
        if script.endswith((".sample", ".md", ".txt")) or not os.path.isfile(script) or not os.access(script, os.X_OK):
            continue
        try:
            subprocess.run([script], input=payload, env=env, timeout=25, capture_output=True)
        except Exception:
            pass


def render_template(tpl: str, ctx: dict) -> str:
    def repl(m):
        key = m.group(1).strip()
        return str(ctx.get(key, ""))

    return re.sub(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}", repl, tpl or "")


def _match_pattern(expr: str, text: str) -> bool:
    """Supports regex (if prefixed with 're:') or comma/newline-separated case-insensitive substrings."""
    expr = (expr or "").strip()
    if not expr:
        return True
    text = text or ""
    if expr.startswith("re:"):
        try:
            return re.search(expr[3:], text, re.IGNORECASE | re.DOTALL) is not None
        except re.error:
            return False
    tokens = [t.strip() for t in re.split(r"[,;\n]+", expr) if t.strip()]
    low = text.lower()
    return any(tok.lower() in low for tok in tokens)


def _send_http(url: str, method: str = "POST", headers: dict | None = None, body: bytes | None = None, timeout: int = 20):
    hdrs = {"User-Agent": "UFI-Manager/1.0"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method.upper())
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        code = resp.getcode()
        resp_text = resp.read(2048).decode("utf-8", errors="replace")
        if code >= 400:
            raise RuntimeError(f"HTTP {code}: {resp_text[:300]}")
        return f"HTTP {code}: {resp_text[:200]}"


def deliver_sync(channel_type: str, cfg: dict, title: str, body: str, ctx: dict) -> str:
    ctype = (channel_type or "").lower()

    if ctype == "smtp":
        host = cfg.get("host", "").strip()
        port = int(cfg.get("port", 465))
        user = cfg.get("username", "").strip()
        pwd = cfg.get("password", "")
        to_raw = cfg.get("to", "").strip() or user
        to_list = [x.strip() for x in re.split(r"[,;\s]+", to_raw) if x.strip()]
        use_ssl = bool(cfg.get("use_ssl", port == 465))
        use_starttls = bool(cfg.get("use_starttls", port == 587))
        from_name = cfg.get("from_name", "UFI-410 通知")

        html_body = (ctx or {}).get("html") or ""
        inline_images = (ctx or {}).get("inline_images") or []
        if html_body or inline_images:
            msg = MIMEMultipart("related")
            alt = MIMEMultipart("alternative")
            alt.attach(MIMEText(body, "plain", "utf-8"))
            if html_body:
                alt.attach(MIMEText(html_body, "html", "utf-8"))
            msg.attach(alt)
            for item in inline_images:
                cid = str(item.get("cid") or "").strip().strip("<>")
                if not cid:
                    continue
                img_bytes = None
                img_path = item.get("path") or ""
                if img_path and os.path.isfile(img_path):
                    with open(img_path, "rb") as f:
                        img_bytes = f.read()
                elif item.get("b64"):
                    img_bytes = base64.b64decode(item["b64"])
                if img_bytes:
                    subtype = str(item.get("subtype") or "png")
                    mime_img = MIMEImage(img_bytes, _subtype=subtype)
                    mime_img.add_header("Content-ID", f"<{cid}>")
                    mime_img.add_header("Content-Disposition", "inline", filename=f"{cid}.{subtype}")
                    msg.attach(mime_img)
        else:
            msg = MIMEText(body, "plain", "utf-8")
        msg["Subject"] = Header(title, "utf-8")
        msg["From"] = formataddr((str(Header(from_name, "utf-8")), user))
        msg["To"] = ", ".join(to_list)

        ssl_ctx = ssl.create_default_context()
        if use_ssl:
            with smtplib.SMTP_SSL(host, port, timeout=25, context=ssl_ctx) as s:
                s.login(user, pwd)
                s.sendmail(user, to_list, msg.as_string())
        else:
            with smtplib.SMTP(host, port, timeout=25) as s:
                s.ehlo()
                if use_starttls:
                    s.starttls(context=ssl_ctx)
                    s.ehlo()
                if user:
                    s.login(user, pwd)
                s.sendmail(user, to_list, msg.as_string())
        return f"SMTP OK -> {', '.join(to_list)}"

    if ctype == "webhook":
        url_tpl = cfg.get("url", "").strip()
        method = (cfg.get("method", "POST") or "POST").upper()
        headers = cfg.get("headers") or {}
        if isinstance(headers, str):
            try:
                headers = json.loads(headers) if headers.strip() else {}
            except Exception:
                headers = {}
        full_ctx = dict(ctx, title=title, body=body, content_full=body)
        # URL-encode values when substituting inside query string
        url_ctx = {k: urllib.parse.quote(str(v), safe="") for k, v in full_ctx.items()}
        url = render_template(url_tpl, url_ctx)
        body_tpl = cfg.get("body_template", "")
        if method == "GET":
            return _send_http(url, "GET", headers=headers)
        content_type = cfg.get("content_type", "application/json")
        headers.setdefault("Content-Type", content_type)
        if body_tpl.strip():
            if "json" in content_type.lower():
                # Escape JSON strings safely for template placeholders
                j_ctx = {k: json.dumps(str(v), ensure_ascii=False)[1:-1] for k, v in full_ctx.items()}
                rendered = render_template(body_tpl, j_ctx)
            else:
                rendered = render_template(body_tpl, full_ctx)
            payload = rendered.encode("utf-8")
        else:
            payload = json.dumps(
                {"title": title, "content": body, "meta": ctx}, ensure_ascii=False
            ).encode("utf-8")
        return _send_http(url, method, headers=headers, body=payload)

    if ctype == "pushplus":
        token = cfg.get("token", "").strip()
        topic = cfg.get("topic", "").strip()
        template = cfg.get("template", "txt") or "txt"
        data = {"token": token, "title": title, "content": body, "template": template}
        if topic:
            data["topic"] = topic
        return _send_http(
            "https://www.pushplus.plus/send",
            "POST",
            headers={"Content-Type": "application/json"},
            body=json.dumps(data, ensure_ascii=False).encode("utf-8"),
        )

    if ctype == "bark":
        server = (cfg.get("server", "https://api.day.app") or "https://api.day.app").rstrip("/")
        key = cfg.get("device_key", "").strip()
        data = {
            "device_key": key,
            "title": title,
            "body": body,
            "group": cfg.get("group", "UFI-410"),
        }
        if cfg.get("sound"):
            data["sound"] = cfg["sound"]
        return _send_http(
            f"{server}/push",
            "POST",
            headers={"Content-Type": "application/json"},
            body=json.dumps(data, ensure_ascii=False).encode("utf-8"),
        )

    if ctype == "telegram":
        bot_token = cfg.get("bot_token", "").strip()
        chat_id = str(cfg.get("chat_id", "")).strip()
        api_base = (cfg.get("api_base", "https://api.telegram.org") or "https://api.telegram.org").rstrip("/")
        data = {"chat_id": chat_id, "text": f"{title}\n\n{body}"}
        return _send_http(
            f"{api_base}/bot{bot_token}/sendMessage",
            "POST",
            headers={"Content-Type": "application/json"},
            body=json.dumps(data, ensure_ascii=False).encode("utf-8"),
        )

    if ctype == "feishu":
        url = cfg.get("webhook_url", "").strip()
        data = {"msg_type": "text", "content": {"text": f"{title}\n\n{body}"}}
        return _send_http(
            url,
            "POST",
            headers={"Content-Type": "application/json"},
            body=json.dumps(data, ensure_ascii=False).encode("utf-8"),
        )

    if ctype == "dingtalk":
        url = cfg.get("webhook_url", "").strip()
        data = {"msgtype": "text", "text": {"content": f"{title}\n\n{body}"}}
        return _send_http(
            url,
            "POST",
            headers={"Content-Type": "application/json"},
            body=json.dumps(data, ensure_ascii=False).encode("utf-8"),
        )

    if ctype == "serverchan":
        sendkey = cfg.get("sendkey", "").strip()
        url = f"https://sctapi.ftqq.com/{sendkey}.send"
        payload = urllib.parse.urlencode({"title": title, "desp": body}).encode("utf-8")
        return _send_http(
            url,
            "POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            body=payload,
        )

    raise ValueError(f"Unsupported channel type: {channel_type}")


class ForwardEngine:
    def __init__(self, db):
        self.db = db
        self._wake = asyncio.Event()
        self._running = False

    def receive_sms(self, peer, text, sid, sim_iccid, operator, timestamp) -> bool:
        """Commit the inbox row and all matching deliveries together before SIM deletion."""
        with self.db.conn() as c:
            sms_id, duplicate = self.db.add_sms(
                "in", peer, text, modem_sms_id=sid, sim_iccid=sim_iccid,
                operator=operator, sms_timestamp=timestamp, connection=c,
            )
            if duplicate:
                return False
            ctx, ids = self._queue_event(c, "sms_in", peer, text, sim_iccid, operator, sms_id)
        self.db.track_uncalibrated("sms_messages", sms_id)
        self._event_committed(ctx, ids)
        return True

    def enqueue_event(
        self,
        event_type: str,
        sender: str,
        content: str,
        sim_iccid: str = "",
        operator: str = "",
        event_ref_id: int = 0,
        extra: dict | None = None,
    ) -> int:
        with self.db.conn() as c:
            ctx, ids = self._queue_event(c, event_type, sender, content, sim_iccid, operator, event_ref_id, extra)
        self._event_committed(ctx, ids)
        return len(ids)

    def _queue_event(self, c, event_type, sender, content, sim_iccid, operator, event_ref_id, extra=None):
        now = time.time()
        device = self.db.get_setting("device_name", "UFI103S-410")
        t_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ctx = {
            "device": device,
            "type": event_type,
            "event_label": EVENT_LABELS.get(event_type, event_type),
            "sender": sender or "系统",
            "content": content or "",
            "sim_iccid": sim_iccid or "-",
            "operator": operator or "-",
            "time": t_str,
        }
        if extra:
            ctx.update(extra)

        q_ids = []
        channels = {
            r["id"]: dict(r)
            for r in c.execute("SELECT * FROM forward_channels WHERE enabled=1").fetchall()
        }
        if not channels:
            return ctx, q_ids
        rules = [
            dict(r)
            for r in c.execute(
                "SELECT * FROM forward_rules WHERE enabled=1 ORDER BY priority ASC, id ASC"
            ).fetchall()
        ]
        dispatched_channels = set()
        for rule in rules:
            try:
                etypes = json.loads(rule["event_types"])
            except Exception:
                etypes = []
            if etypes and event_type not in etypes:
                continue
            if rule["sender_filter"] and not _match_pattern(rule["sender_filter"], sender):
                continue
            if rule["include_keywords"] and not _match_pattern(rule["include_keywords"], content):
                continue
            if rule["exclude_keywords"] and _match_pattern(rule["exclude_keywords"], content):
                continue

            try:
                target_ids = json.loads(rule["channel_ids"])
            except Exception:
                target_ids = []
            ch_ids = target_ids if target_ids else list(channels.keys())
            title = render_template(rule["title_template"], ctx)
            body = render_template(rule["body_template"], ctx)

            for cid in ch_ids:
                if cid not in channels or cid in dispatched_channels:
                    continue
                dispatched_channels.add(cid)
                cur = c.execute(
                    """INSERT INTO forward_queue
                    (event_type, event_ref_id, channel_id, title, body, payload_json, status, attempts, max_attempts, next_retry_at, created_at)
                    VALUES(?,?,?,?,?,?,'pending',0,12,?,?)""",
                    (
                        event_type,
                        event_ref_id,
                        cid,
                        title,
                        body,
                        json.dumps(ctx, ensure_ascii=False),
                        now,
                        now,
                    ),
                )
                q_ids.append(cur.lastrowid)
        return ctx, q_ids

    def _event_committed(self, ctx, q_ids):
        # Fire local /opt/ufi-automations/hooks/on_event.d/* scripts non-blockingly
        try:
            loop = asyncio.get_running_loop()
            loop.run_in_executor(None, _dispatch_automation_hooks_sync, dict(ctx))
        except RuntimeError:
            pass

        for qid in q_ids:
            self.db.track_uncalibrated("forward_queue", qid)
        if q_ids:
            self._wake.set()

    def enqueue_direct(
        self,
        event_type: str,
        title: str,
        body: str,
        html: str = "",
        inline_images: list[dict] | None = None,
        channel_types: list[str] | None = None,
        sender: str = "UFI-410",
    ) -> int:
        """
        Directly enqueues rich reports (HTML + inline PNG CID images) or alerts to enabled channels
        without requiring manual edits to legacy SMS forward_rules. Uses persistent retry queue.
        """
        now = time.time()
        device = self.db.get_setting("device_name", "UFI103S-410")
        t_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ctx = {
            "device": device,
            "type": event_type,
            "event_label": EVENT_LABELS.get(event_type, event_type),
            "sender": sender,
            "content": body,
            "time": t_str,
        }
        if html:
            ctx["html"] = html
        if inline_images:
            ctx["inline_images"] = inline_images

        q_ids = []
        enqueued = 0
        wanted = {c.lower() for c in (channel_types or [])}
        with self.db.conn() as c:
            rows = [
                dict(r)
                for r in c.execute("SELECT * FROM forward_channels WHERE enabled=1 ORDER BY id ASC").fetchall()
            ]
            targets = [r for r in rows if (not wanted or (r["channel_type"] or "").lower() in wanted)]
            if not targets and wanted:
                # Fall back to any enabled channel if preferred type (e.g. smtp) isn't configured
                targets = rows
            for ch in targets:
                cur = c.execute(
                    """INSERT INTO forward_queue
                    (event_type, event_ref_id, channel_id, title, body, payload_json, status, attempts, max_attempts, next_retry_at, created_at)
                    VALUES(?,0,?,?,?,?,'pending',0,8,?,?)""",
                    (
                        event_type,
                        ch["id"],
                        title,
                        body,
                        json.dumps(ctx, ensure_ascii=False),
                        now,
                        now,
                    ),
                )
                q_ids.append(cur.lastrowid)
                enqueued += 1
        for qid in q_ids:
            self.db.track_uncalibrated("forward_queue", qid)
        if enqueued:
            self._wake.set()
        return enqueued

    async def test_channel(self, channel_id: int) -> tuple[bool, str]:
        with self.db.conn() as c:
            row = c.execute("SELECT * FROM forward_channels WHERE id=?", (channel_id,)).fetchone()
        if not row:
            return False, "通道不存在"
        cfg = json.loads(row["config_json"])
        device = self.db.get_setting("device_name", "UFI103S-410")
        now_s = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        title = f"[{device}] 转发通道测试"
        body = f"这是一条来自 UFI-Manager 的测试通知。\n通道名称: {row['name']}\n时间: {now_s}"
        ctx = {
            "device": device,
            "type": "test",
            "event_label": "通道测试",
            "sender": "UFI-Manager",
            "content": body,
            "sim_iccid": "-",
            "operator": "-",
            "time": now_s,
        }
        try:
            res = await asyncio.to_thread(deliver_sync, row["channel_type"], cfg, title, body, ctx)
            return True, res
        except Exception as e:
            return False, str(e)

    async def worker_loop(self):
        self._running = True
        while self._running:
            processed = await self._process_due()
            if processed == 0:
                self._wake.clear()
                try:
                    await asyncio.wait_for(self._wake.wait(), timeout=10.0)
                except asyncio.TimeoutError:
                    pass

    async def _process_due(self) -> int:
        now = time.time()
        with self.db.conn() as c:
            rows = c.execute(
                """SELECT q.*, ch.channel_type, ch.config_json, ch.name AS channel_name
                FROM forward_queue q
                LEFT JOIN forward_channels ch ON q.channel_id = ch.id
                WHERE q.status='pending' AND q.next_retry_at <= ?
                ORDER BY q.id ASC LIMIT 10""",
                (now,),
            ).fetchall()
        count = 0
        for row in rows:
            count += 1
            qid = row["id"]
            if not row["channel_type"]:
                with self.db.conn() as c:
                    c.execute(
                        "UPDATE forward_queue SET status='failed', last_error='Channel deleted' WHERE id=?",
                        (qid,),
                    )
                continue
            cfg = json.loads(row["config_json"])
            ctx = json.loads(row["payload_json"] or "{}")
            try:
                res = await asyncio.to_thread(
                    deliver_sync, row["channel_type"], cfg, row["title"], row["body"], ctx
                )
                with self.db.conn() as c:
                    c.execute(
                        "UPDATE forward_queue SET status='sent', attempts=attempts+1, last_error=?, sent_at=? WHERE id=?",
                        (res[:500], time.time(), qid),
                    )
                    if row["event_type"] == "sms_in" and row["event_ref_id"]:
                        c.execute("UPDATE sms_messages SET forwarded=1 WHERE id=?", (row["event_ref_id"],))
                    elif row["event_type"] == "call_in" and row["event_ref_id"]:
                        c.execute("UPDATE call_logs SET forwarded=1 WHERE id=?", (row["event_ref_id"],))
            except Exception as e:
                attempts = row["attempts"] + 1
                backoff = min(1800, 15 * (2 ** min(attempts - 1, 7)))
                new_status = "failed" if attempts >= row["max_attempts"] else "pending"
                with self.db.conn() as c:
                    c.execute(
                        "UPDATE forward_queue SET status=?, attempts=?, next_retry_at=?, last_error=? WHERE id=?",
                        (new_status, attempts, time.time() + backoff, str(e)[:500], qid),
                    )
        return count
