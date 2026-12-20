#!/usr/bin/env python3
"""
Low-Cost AI & Frontier Tech News Collector + Swappable LLM Summarizer + Email Brief Engine
for UFI103S_V02 (MSM8916 Debian 12, ARM64).

Highlights:
  - Curated trusted primary sources (OpenAI, DeepMind, Hugging Face, MIT Tech Review AI,
    Hacker News High-Signal Frontpage, Ars Technica AI) stored in CLI-Agent-editable JSON
    `/opt/ufi-automations/config/news_feeds.json`.
  - Pure stdlib XML RSS/Atom parser (zero extra dependencies, tiny memory footprint).
  - GFW-Safe: Tries direct fetch first, automatically falls back to `subclean.temp_proxy_context()`
    for any blocked feeds.
  - Ultra-Low Token Cost: Caps deduplicated digest to top ~18 items (~1,000-1,700 input tokens)
    and summarizes via ANY configured LLM provider/model in SQLite `ai_providers`
    (default: DeepSeek Official `deepseek-chat`, swappable in 1 click).
"""
import asyncio
import datetime
import email.utils
import fcntl
import html as html_lib
import json
import os
import re
import ssl
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from sub_cleaner import HEAVY_LOCK_PATH, _is_on_cellular_or_hotspot

INTEL_DATA_DIR = "/var/lib/ufi-manager/intel"
NEWS_CONFIG_PATH = "/opt/ufi-automations/config/news_feeds.json"
NEWS_LAST_PATH = os.path.join(INTEL_DATA_DIR, "last_news.json")

DEFAULT_NEWS_CONFIG = {
    "feeds": [
        {"name": "OpenAI News", "url": "https://openai.com/news/rss.xml", "weight": 3, "ai_only": True, "enabled": True},
        {"name": "Google DeepMind", "url": "https://deepmind.google/blog/rss.xml", "weight": 3, "ai_only": True, "enabled": True},
        {"name": "Hugging Face", "url": "https://huggingface.co/blog/feed.xml", "weight": 3, "ai_only": True, "enabled": True},
        {"name": "MIT Tech Review AI", "url": "https://www.technologyreview.com/topic/artificial-intelligence/feed", "weight": 2, "ai_only": True, "enabled": True},
        {"name": "Hacker News Top", "url": "https://hnrss.org/frontpage?points=120", "weight": 2, "ai_only": False, "enabled": True},
        {"name": "Ars Technica AI", "url": "https://feeds.arstechnica.com/arstechnica/technology-lab", "weight": 2, "ai_only": False, "enabled": True},
    ],
    "ai_keywords": [
        "ai", "llm", "gpt", "claude", "gemini", "deepseek", "qwen", "llama", "openai", "anthropic",
        "deepmind", "nvidia", "cuda", "gpu", "tpu", "npu", "chip", "semiconductor", "agent", "codex",
        "model", "reasoning", "diffusion", "robot", "robotics", "inference", "training", "transformer",
        "benchmark", "open-source", "open weights", "multimodal", "vlm", "mcp", "quant", "silicon",
        "artificial intelligence", "machine learning", "neural", "voice", "video generation",
    ],
    "max_items_to_llm": 18,
}

HTML_TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")


def _strip_html(raw: str, max_len: int = 180) -> str:
    txt = html_lib.unescape(HTML_TAG_RE.sub(" ", raw or ""))
    txt = WS_RE.sub(" ", txt).strip()
    return txt[:max_len]


def _parse_dt(raw: str) -> float:
    s = (raw or "").strip()
    if not s:
        return 0.0
    try:
        dt = email.utils.parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.timestamp()
    except Exception:
        pass
    try:
        iso = s.replace("Z", "+00:00")
        dt = datetime.datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.timestamp()
    except Exception:
        return 0.0


def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1].lower() if "}" in tag else tag.lower()


def _fetch_feed_sync(url: str, proxy_url: str | None = None, timeout: int = 15) -> str:
    ssl_ctx = ssl.create_default_context()
    handlers = [urllib.request.HTTPSHandler(context=ssl_ctx)]
    if proxy_url:
        handlers.insert(0, urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
    opener = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; UFI-NewsBot/1.0; +http://ufi.local)",
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
        },
    )
    with opener.open(req, timeout=timeout) as resp:
        return resp.read(3 * 1024 * 1024).decode("utf-8", errors="replace")


def _parse_feed_xml(xml_text: str, feed_meta: dict) -> list[dict]:
    items = []
    root = ET.fromstring(xml_text.strip().encode("utf-8", errors="ignore"))
    rtag = _local_tag(root.tag)

    if rtag == "feed":
        # Atom feed
        for ent in root:
            if _local_tag(ent.tag) != "entry":
                continue
            title, link, summary, dt_raw = "", "", "", ""
            for ch in ent:
                t = _local_tag(ch.tag)
                if t == "title" and ch.text:
                    title = _strip_html(ch.text, 200)
                elif t == "link":
                    href = ch.attrib.get("href") or (ch.text or "")
                    rel = ch.attrib.get("rel", "alternate")
                    if href and (not link or rel == "alternate"):
                        link = href.strip()
                elif t in ("summary", "content") and ch.text and not summary:
                    summary = _strip_html(ch.text, 170)
                elif t in ("published", "updated") and ch.text and not dt_raw:
                    dt_raw = ch.text.strip()
            if title:
                items.append(
                    {
                        "source": feed_meta["name"],
                        "weight": int(feed_meta.get("weight", 1)),
                        "ai_only": bool(feed_meta.get("ai_only", False)),
                        "title": title,
                        "link": link,
                        "snippet": summary,
                        "ts": _parse_dt(dt_raw),
                    }
                )
    else:
        # RSS 2.0 / RDF
        for el in root.iter():
            if _local_tag(el.tag) != "item":
                continue
            title, link, summary, dt_raw = "", "", "", ""
            for ch in el:
                t = _local_tag(ch.tag)
                if t == "title" and ch.text:
                    title = _strip_html(ch.text, 200)
                elif t == "link" and ch.text:
                    link = ch.text.strip()
                elif t in ("description", "encoded") and ch.text and not summary:
                    summary = _strip_html(ch.text, 170)
                elif t in ("pubdate", "date", "published", "updated") and ch.text and not dt_raw:
                    dt_raw = ch.text.strip()
            if title:
                items.append(
                    {
                        "source": feed_meta["name"],
                        "weight": int(feed_meta.get("weight", 1)),
                        "ai_only": bool(feed_meta.get("ai_only", False)),
                        "title": title,
                        "link": link,
                        "snippet": summary,
                        "ts": _parse_dt(dt_raw),
                    }
                )
    return items


def _markdown_to_simple_html(md_text: str) -> str:
    """Tiny safe Markdown-to-HTML converter for email rendering (headings, bold, bullets, links)."""
    lines = (md_text or "").splitlines()
    out = []
    in_ul = False

    def _inline(s: str) -> str:
        esc = html_lib.escape(s)
        esc = re.sub(
            r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
            r'<a href="\2" style="color:#2563eb;text-decoration:none;">\1</a>',
            esc,
        )
        esc = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", esc)
        esc = re.sub(r"`([^`]+)`", r'<code style="background:#f4f4f5;padding:1px 4px;border-radius:4px;font-size:12px;">\1</code>', esc)
        return esc

    for raw in lines:
        ln = raw.strip()
        if not ln:
            if in_ul:
                out.append("</ul>")
                in_ul = False
            continue
        if ln.startswith("### "):
            if in_ul:
                out.append("</ul>")
                in_ul = False
            out.append(f'<h4 style="margin:14px 0 6px;font-size:14px;color:#111827;">{_inline(ln[4:])}</h4>')
        elif ln.startswith("## "):
            if in_ul:
                out.append("</ul>")
                in_ul = False
            out.append(f'<h3 style="margin:16px 0 8px;font-size:15px;color:#09090b;border-left:3px solid #2563eb;padding-left:8px;">{_inline(ln[3:])}</h3>')
        elif ln.startswith("# "):
            if in_ul:
                out.append("</ul>")
                in_ul = False
            out.append(f'<h2 style="margin:16px 0 8px;font-size:17px;color:#09090b;">{_inline(ln[2:])}</h2>')
        elif ln.startswith(("- ", "* ", "• ")):
            if not in_ul:
                out.append('<ul style="margin:6px 0 10px 18px;padding:0;line-height:1.65;color:#27272a;font-size:13.5px;">')
                in_ul = True
            out.append(f'<li style="margin:5px 0;">{_inline(ln[2:])}</li>')
        else:
            if in_ul:
                out.append("</ul>")
                in_ul = False
            out.append(f'<p style="margin:6px 0;line-height:1.65;color:#27272a;font-size:13.5px;">{_inline(ln)}</p>')
    if in_ul:
        out.append("</ul>")
    return "\n".join(out)


def _build_news_email_html(report_md: str, meta: dict, items: list[dict]) -> str:
    body_html = _markdown_to_simple_html(report_md)
    refs = "".join(
        f'<li style="margin:3px 0;"><span style="color:#6b7280;font-size:11px;">[{html_lib.escape(it["source"])}]</span> '
        f'<a href="{html_lib.escape(it["link"])}" style="color:#2563eb;text-decoration:none;">{html_lib.escape(it["title"])}</a></li>'
        for it in items[:15]
        if it.get("link")
    )
    return f"""<!doctype html>
<html><body style="margin:0;padding:16px;background:#f4f4f5;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
  <div style="max-width:740px;margin:0 auto;background:#ffffff;border:1px solid #e4e4e7;border-radius:12px;padding:22px;">
    <div style="border-bottom:1px solid #e4e4e7;padding-bottom:12px;margin-bottom:14px;">
      <div style="font-size:18px;font-weight:700;color:#09090b;">AI 与科技前沿简报（{meta['window_label']}）</div>
      <div style="font-size:12px;color:#71717a;margin-top:4px;">
        生成时间：{meta['updated_str']} · 采集条目：{meta['item_count']} 条 · 摘要模型：{html_lib.escape(meta['model'])}（{meta['tokens_in']} in / {meta['tokens_out']} out）
      </div>
    </div>
    <div>{body_html}</div>
    <div style="margin-top:20px;padding-top:12px;border-top:1px solid #e4e4e7;">
      <div style="font-size:13px;font-weight:600;color:#374151;margin-bottom:6px;">原始信源清单</div>
      <ul style="margin:0 0 0 18px;padding:0;font-size:12px;line-height:1.6;">{refs}</ul>
    </div>
    <div style="margin-top:14px;font-size:11px;color:#71717a;">
      由 UFI-410 本地采集并低成本摘要生成 · 可随时在后台一键切换 DeepSeek / GPT API Key 或编辑 <code>/opt/ufi-automations/config/news_feeds.json</code>
    </div>
  </div>
</body></html>"""


class NewsBriefController:
    def __init__(self, db, agent, forwarder=None, proxy_provider=None):
        self.db = db
        self.agent = agent
        self.forwarder = forwarder
        self.proxy_provider = proxy_provider
        self._running = False
        self._ensure_config()

    def _ensure_config(self) -> dict:
        os.makedirs(os.path.dirname(NEWS_CONFIG_PATH), exist_ok=True)
        os.makedirs(INTEL_DATA_DIR, exist_ok=True)
        if not os.path.isfile(NEWS_CONFIG_PATH):
            Path(NEWS_CONFIG_PATH).write_text(
                json.dumps(DEFAULT_NEWS_CONFIG, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            return json.loads(json.dumps(DEFAULT_NEWS_CONFIG))
        try:
            return json.loads(Path(NEWS_CONFIG_PATH).read_text(encoding="utf-8"))
        except Exception:
            return json.loads(json.dumps(DEFAULT_NEWS_CONFIG))

    def load_feeds_config(self) -> dict:
        return self._ensure_config()

    def save_feeds_config(self, cfg: dict):
        if not isinstance(cfg, dict) or not isinstance(cfg.get("feeds"), list):
            raise ValueError("news_feeds.json 必须包含 feeds 数组")
        os.makedirs(os.path.dirname(NEWS_CONFIG_PATH), exist_ok=True)
        tmp = NEWS_CONFIG_PATH + ".tmp"
        Path(tmp).write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, NEWS_CONFIG_PATH)

    def save_settings(self, data: dict):
        updates = {}
        for k in ("news_enabled", "news_push_email", "intel_skip_on_cellular"):
            if k in data:
                updates[k] = bool(data[k])
        if "news_schedule_time" in data:
            t = str(data["news_schedule_time"] or "08:15").strip()
            if len(t) == 5 and t[2] == ":":
                updates["news_schedule_time"] = t
        if "news_window_days" in data:
            wd = int(data["news_window_days"] or 1)
            updates["news_window_days"] = 3 if wd >= 3 else 1
        if "news_provider_id" in data:
            updates["news_provider_id"] = int(data["news_provider_id"] or 0)
        if "news_model" in data:
            updates["news_model"] = str(data["news_model"] or "deepseek-chat").strip()
        if "news_reasoning_effort" in data:
            eff = str(data["news_reasoning_effort"] or "off").strip().lower()
            if eff in ("off", "low", "medium", "high"):
                updates["news_reasoning_effort"] = eff
        if updates:
            self.db.set_settings(updates)
        if "feeds_config" in data and isinstance(data["feeds_config"], dict):
            self.save_feeds_config(data["feeds_config"])

    def get_status(self) -> dict:
        last = {}
        if os.path.isfile(NEWS_LAST_PATH):
            try:
                last = json.loads(Path(NEWS_LAST_PATH).read_text(encoding="utf-8"))
            except Exception:
                pass
        with self.db.conn() as c:
            runs = [
                dict(r)
                for r in c.execute(
                    "SELECT id, service, trigger_type, status, summary, tokens_in, tokens_out, duration_sec, created_at "
                    "FROM intel_runs WHERE service='news' ORDER BY id DESC LIMIT 15"
                ).fetchall()
            ]
        return {
            "running": self._running,
            "config_path": NEWS_CONFIG_PATH,
            "settings": {
                "news_enabled": bool(self.db.get_setting("news_enabled", True)),
                "news_schedule_time": self.db.get_setting("news_schedule_time", "08:15") or "08:15",
                "news_window_days": int(self.db.get_setting("news_window_days", 1) or 1),
                "news_provider_id": int(self.db.get_setting("news_provider_id", 0) or 0),
                "news_model": self.db.get_setting("news_model", "deepseek-chat") or "deepseek-chat",
                "news_reasoning_effort": self.db.get_setting("news_reasoning_effort", "off") or "off",
                "news_push_email": bool(self.db.get_setting("news_push_email", True)),
                "intel_skip_on_cellular": bool(self.db.get_setting("intel_skip_on_cellular", True)),
            },
            "feeds_config": self.load_feeds_config(),
            "last": last,
            "runs": runs,
        }

    async def run(
        self,
        trigger_type: str = "manual",
        window_days: int | None = None,
        send_email: bool = True,
        force: bool = False,
    ) -> dict:
        if self._running:
            return {"ok": False, "message": "AI 科技简报正在生成中，请稍候"}
        if not force and trigger_type == "scheduled" and self.db.get_setting("intel_skip_on_cellular", True):
            on_cell, reason = _is_on_cellular_or_hotspot()
            if on_cell:
                return {"ok": True, "skipped": True, "message": f"蜂窝/热点模式下已跳过定时研报: {reason}"}

        self._running = True
        t0 = time.monotonic()
        logs = []
        lock_fd = None
        try:
            lock_fd = open(HEAVY_LOCK_PATH, "w")
            await asyncio.to_thread(fcntl.flock, lock_fd, fcntl.LOCK_EX)

            cfg = self.load_feeds_config()
            feeds = [f for f in (cfg.get("feeds") or []) if f.get("enabled", True) and f.get("url")]
            if not feeds:
                raise RuntimeError("未启用任何 RSS 新闻源")

            wd = int(window_days or self.db.get_setting("news_window_days", 1) or 1)
            wd = 3 if wd >= 3 else 1
            keywords = [str(k).lower() for k in (cfg.get("ai_keywords") or [])]
            max_items = max(6, min(28, int(cfg.get("max_items_to_llm", 18) or 18)))

            all_items = []
            failed_feeds = []

            # Phase 1: Try direct fetch
            for fm in feeds:
                try:
                    xml_txt = await asyncio.to_thread(_fetch_feed_sync, fm["url"], None, 10)
                    parsed = _parse_feed_xml(xml_txt, fm)
                    all_items.extend(parsed)
                    logs.append(f"[直连] {fm['name']}: {len(parsed)} 条")
                except Exception as e:
                    failed_feeds.append((fm, str(e)))

            # Phase 2: GFW Proxy fallback for blocked feeds (OpenAI / DeepMind / HF / HN)
            if failed_feeds and self.proxy_provider:
                logs.append(f"有 {len(failed_feeds)} 个海外源直连受阻，启动瞬时代理批量拉取...")
                async with self.proxy_provider(max_nodes=5) as proxy_url:
                    if proxy_url:
                        for fm, _ in failed_feeds:
                            try:
                                xml_txt = await asyncio.to_thread(_fetch_feed_sync, fm["url"], proxy_url, 15)
                                parsed = _parse_feed_xml(xml_txt, fm)
                                all_items.extend(parsed)
                                logs.append(f"[代理] {fm['name']}: {len(parsed)} 条")
                            except Exception as e2:
                                logs.append(f"[失败] {fm['name']}: {e2}")
                    else:
                        for fm, err in failed_feeds:
                            logs.append(f"[失败] {fm['name']}: {err}")

            if not all_items:
                raise RuntimeError("未能从任何 RSS 源获取到文章")

            # Filter by AI/tech relevance + deduplicate + time window
            now_ts = time.time()
            seen_titles = set()
            relevant = []
            for it in all_items:
                norm_t = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", it["title"].lower())[:48]
                if not norm_t or norm_t in seen_titles:
                    continue
                if not it["ai_only"] and keywords:
                    hay = (it["title"] + " " + it.get("snippet", "")).lower()
                    if not any(kw in hay for kw in keywords):
                        continue
                seen_titles.add(norm_t)
                relevant.append(it)

            # Time window filter (gracefully widen 1d -> 3d -> 7d if weekend has too few items)
            used_window_days = wd
            filtered = [it for it in relevant if it["ts"] == 0 or (now_ts - it["ts"]) <= wd * 86400 + 3600]
            if len(filtered) < 4 and wd == 1:
                used_window_days = 3
                filtered = [it for it in relevant if it["ts"] == 0 or (now_ts - it["ts"]) <= 3 * 86400 + 3600]
            if len(filtered) < 4:
                used_window_days = 7
                filtered = [it for it in relevant if it["ts"] == 0 or (now_ts - it["ts"]) <= 7 * 86400 + 3600]
            if not filtered:
                filtered = relevant

            # Sort by recency + official source weight
            filtered.sort(key=lambda x: (x["ts"] + x["weight"] * 10800), reverse=True)
            selected = filtered[:max_items]
            logs.append(f"去重与 AI 相关性筛选后保留 {len(selected)} 条高信号条目（窗口 {used_window_days} 天）")

            # Build ultra-compact digest to keep input tokens super cheap (~1,000-1,600 tokens)
            digest_lines = []
            for idx, it in enumerate(selected, 1):
                d_str = datetime.datetime.fromtimestamp(it["ts"]).strftime("%m-%d") if it["ts"] > 0 else "近期"
                snip = it["snippet"][:120]
                digest_lines.append(f"{idx}. [{it['source']}|{d_str}] {it['title']} ({it['link']}) :: {snip}")

            win_label = "今日 24h" if used_window_days == 1 else f"近 {used_window_days} 天"
            sys_prompt = (
                "你是精干的 AI 与前沿科技情报分析师。请基于下方权威信源列表，输出一份高信息密度的中文简报前瞻（Markdown 格式，总字数控制在 600~900 字，省流直给重点）：\n"
                "## 一、核心风向（3 句话速览）\n"
                "## 二、重磅动态与技术突破（精选 5~7 条，每条用 `- **标题**：1~2 句核心影响 [原文](链接)` 格式）\n"
                "## 三、前沿趋势前瞻（2~3 条值得关注的方向或开发者建议）\n"
                "要求：严格基于所给信源，不编造事实，不输出废话。"
            )
            user_prompt = f"时间窗口：{win_label}（当前时间 {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}）\n\n" + "\n".join(digest_lines)

            pid = int(self.db.get_setting("news_provider_id", 0) or 0) or None
            use_model = (self.db.get_setting("news_model", "deepseek-chat") or "deepseek-chat").strip()
            use_effort = (self.db.get_setting("news_reasoning_effort", "off") or "off").strip().lower()

            llm_res = await self.agent.call_llm(
                [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}],
                provider_id=pid,
                model=use_model,
                reasoning_effort=use_effort,
                max_tokens=1200,
                temperature=0.3,
                timeout=90,
            )
            report_md = (llm_res.get("content") or "").strip()
            if not report_md:
                raise RuntimeError("LLM 返回摘要为空")

            updated_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            meta = {
                "updated_at": time.time(),
                "updated_str": updated_str,
                "window_days": used_window_days,
                "window_label": win_label,
                "item_count": len(selected),
                "provider_name": llm_res.get("provider_name", ""),
                "model": llm_res.get("model", use_model),
                "tokens_in": llm_res.get("tokens_in", 0),
                "tokens_out": llm_res.get("tokens_out", 0),
            }
            report_html = _build_news_email_html(report_md, meta, selected)
            result_obj = {
                **meta,
                "report_md": report_md,
                "items": selected,
            }
            os.makedirs(INTEL_DATA_DIR, exist_ok=True)
            Path(NEWS_LAST_PATH + ".tmp").write_text(json.dumps(result_obj, ensure_ascii=False), encoding="utf-8")
            os.replace(NEWS_LAST_PATH + ".tmp", NEWS_LAST_PATH)

            pushed = 0
            if send_email and self.forwarder and self.db.get_setting("news_push_email", True):
                title = f"[AI前沿简报·{win_label}] {datetime.date.today().isoformat()} 精选 {len(selected)} 条动态"
                pushed = self.forwarder.enqueue_direct(
                    "news_brief",
                    title,
                    report_md,
                    html=report_html,
                    channel_types=["smtp"],
                    sender="AI前沿研报",
                )
                logs.append(f"AI 科技前沿简报邮件已入队推送（{pushed} 个通道）")

            dur = round(time.monotonic() - t0, 1)
            summary = (
                f"{win_label} 精选 {len(selected)} 条 · 模型 {meta['model']} "
                f"({meta['tokens_in']}in/{meta['tokens_out']}out tokens)"
            )
            with self.db.conn() as c:
                c.execute(
                    """INSERT INTO intel_runs
                    (service, trigger_type, status, summary, log_text, tokens_in, tokens_out, duration_sec, created_at)
                    VALUES('news',?,?,?,?,?,?,?,?)""",
                    (trigger_type, "ok", summary, "\n".join(logs), meta["tokens_in"], meta["tokens_out"], dur, time.time()),
                )
            self.db.log_event("info", "news", f"AI 简报完成 ({dur}s): {summary}")
            return {"ok": True, "summary": summary, "pushed": pushed, "data": result_obj, "logs": logs}

        except Exception as e:
            dur = round(time.monotonic() - t0, 1)
            err_msg = f"AI 科技简报生成失败 ({dur}s): {e}"
            logs.append(err_msg)
            with self.db.conn() as c:
                c.execute(
                    """INSERT INTO intel_runs(service, trigger_type, status, summary, log_text, duration_sec, created_at)
                    VALUES('news',?,'error',?,?,0,0,?,?)""",
                    (trigger_type, err_msg, "\n".join(logs), dur, time.time()),
                )
            self.db.log_event("error", "news", err_msg)
            return {"ok": False, "message": err_msg, "logs": logs}
        finally:
            if lock_fd:
                try:
                    fcntl.flock(lock_fd, fcntl.LOCK_UN)
                    lock_fd.close()
                except Exception:
                    pass
            self._running = False
