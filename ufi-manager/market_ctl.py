#!/usr/bin/env python3
"""
Daily Market Trend Monitor, Multi-Panel Pillow PNG Chart Generator,
Extensible Price Alerts & SGOV Ex-Dividend Reminder Engine for UFI103S_V02.

Key Features:
  - Clean, CLI-Agent-friendly JSON config at `/opt/ufi-automations/config/market_watch.json`
    so the user can command `ufi-agent` or edit in Web UI to add/modify tickers,
    price alerts (`above`, `below`, `pct_drop`, `pct_rise`), or dividend reminders.
  - Default Watchlist: QQQM, SPYM, BTC-USD, ETH-USD (charted) + SGOV (monthly ex-div tracker).
  - GFW-Safe Fetching: Direct Yahoo Finance Chart API first, automatic Mihomo
    `temp_proxy_context()` fallback if blocked on China broadband.
  - High-DPI Dark Vercel-Style PNG Chart rendered with Pillow + DejaVuSans,
    embedded natively in HTML emails via MIME CID (`<img src="cid:market_chart">`)
    and previewed directly in Web UI (`/api/market/chart.png`).
  - Zero idle RAM, globally serialized via `/tmp/ufi-heavy.lock`.
"""
import asyncio
import datetime
import fcntl
import html as html_lib
import json
import math
import os
import ssl
import time
import urllib.parse
import urllib.request
from pathlib import Path

from sub_cleaner import HEAVY_LOCK_PATH, _is_on_cellular_or_hotspot

INTEL_DATA_DIR = "/var/lib/ufi-manager/intel"
MARKET_CONFIG_PATH = "/opt/ufi-automations/config/market_watch.json"
MARKET_CHART_PATH = os.path.join(INTEL_DATA_DIR, "market_chart.png")
MARKET_LAST_PATH = os.path.join(INTEL_DATA_DIR, "last_market.json")
ALERT_COOLDOWN_PATH = os.path.join(INTEL_DATA_DIR, "alert_cooldowns.json")

FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"

DEFAULT_MARKET_CONFIG = {
    "watchlist": [
        {"symbol": "QQQM", "label": "QQQM (纳指100 ETF)", "short": "QQQM", "category": "etf", "chart": True},
        {"symbol": "SPYM", "label": "SPYM (标普500 ETF)", "short": "SPYM", "category": "etf", "chart": True},
        {"symbol": "BTC-USD", "label": "BTC (比特币)", "short": "BTC-USD", "category": "crypto", "chart": True},
        {"symbol": "ETH-USD", "label": "ETH (以太坊)", "short": "ETH-USD", "category": "crypto", "chart": True},
        {"symbol": "SGOV", "label": "SGOV (美债0-3月ETF)", "short": "SGOV", "category": "bond_etf", "chart": False},
    ],
    "chart_days": 30,
    "alerts": [
        {
            "id": "btc_drop_8",
            "symbol": "BTC-USD",
            "type": "pct_drop",
            "value": 8.0,
            "cooldown_hours": 12,
            "note": "BTC 单日回调达到 8% 以上波动预警",
            "enabled": True,
        },
        {
            "id": "eth_drop_10",
            "symbol": "ETH-USD",
            "type": "pct_drop",
            "value": 10.0,
            "cooldown_hours": 12,
            "note": "ETH 单日回调达到 10% 以上波动预警",
            "enabled": True,
        },
        {
            "id": "qqqm_target_example",
            "symbol": "QQQM",
            "type": "below",
            "value": 240.0,
            "cooldown_hours": 24,
            "note": "QQQM 跌破目标价示例（可通过 AI Agent 随时修改/启用）",
            "enabled": False,
        },
    ],
    "dividend_watch": [
        {
            "symbol": "SGOV",
            "label": "SGOV 月度除息日提醒",
            "schedule": "monthly_first_biz_day",
            "remind_days_before": [3, 1, 0],
            "note": "SGOV 通常于每月第 1 个美股交易日除息（12 月另有年末加派），除息日前持有方可享当月派息",
            "enabled": True,
        }
    ],
}

US_FIXED_HOLIDAYS = {
    (1, 1),   # New Year's Day
    (6, 19),  # Juneteenth
    (7, 4),   # Independence Day
    (12, 25), # Christmas
}


def _first_us_biz_day(year: int, month: int) -> datetime.date:
    d = datetime.date(year, month, 1)
    while d.weekday() >= 5 or (d.month, d.day) in US_FIXED_HOLIDAYS:
        d += datetime.timedelta(days=1)
    return d


def _estimate_next_monthly_ex_div(today: datetime.date, last_ex_date: datetime.date | None = None) -> datetime.date:
    """Computes next monthly 1st US business day ex-dividend date (e.g. SGOV)."""
    cand = _first_us_biz_day(today.year, today.month)
    if cand < today or (last_ex_date and cand <= last_ex_date and cand.month == today.month):
        ny = today.year + (1 if today.month == 12 else 0)
        nm = 1 if today.month == 12 else today.month + 1
        cand = _first_us_biz_day(ny, nm)
    return cand


def _fmt_price(val: float) -> str:
    if val >= 10000:
        return f"${val:,.0f}"
    if val >= 1000:
        return f"${val:,.1f}"
    if val >= 10:
        return f"${val:,.2f}"
    return f"${val:,.4f}"


def _fmt_pct(val: float | None) -> str:
    if val is None:
        return "N/A"
    sign = "+" if val >= 0 else ""
    return f"{sign}{val:.2f}%"


BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _build_series_item(
    symbol: str,
    meta_cfg: dict,
    ordered: list[tuple[str, float, float]],
    chart_days: int = 30,
    live_price: float | None = None,
    last_div: dict | None = None,
    div_history: list[dict] | None = None,
    source_name: str = "",
) -> dict:
    if not ordered:
        raise RuntimeError(f"{symbol} 无有效收盘价数据")
    ordered = sorted(ordered, key=lambda x: x[0])
    latest_day, latest_close, latest_vol = ordered[-1]
    price = float(live_price) if (live_price is not None and live_price > 0) else float(latest_close)
    ordered[-1] = (latest_day, price, latest_vol)

    prev_close = ordered[-2][1] if len(ordered) >= 2 else price
    change_1d = ((price - prev_close) / prev_close * 100.0) if prev_close > 0 else 0.0

    win_pts = ordered[-max(7, chart_days):]
    prices_win = [p[1] for p in win_pts]
    p_7d = ordered[-min(len(ordered), 8)][1] if len(ordered) >= 2 else price
    p_30d = win_pts[0][1] if win_pts else price
    change_7d = ((price - p_7d) / p_7d * 100.0) if p_7d > 0 else 0.0
    change_30d = ((price - p_30d) / p_30d * 100.0) if p_30d > 0 else 0.0
    series_full = ordered[-90:]

    # Heuristic ex-div fallback for ultra-short Treasury ETFs like SGOV (price drops ~$0.25-$0.50 on ex-date)
    if last_div is None and symbol.upper() == "SGOV" and len(ordered) >= 2:
        for i in range(len(ordered) - 1, max(0, len(ordered) - 35), -1):
            drop = ordered[i - 1][1] - ordered[i][1]
            if 0.18 <= drop <= 0.70:
                last_div = {"date": ordered[i][0], "amount": round(drop, 4), "estimated": True}
                break

    return {
        "symbol": symbol,
        "short": meta_cfg.get("short") or symbol,
        "label": meta_cfg.get("label") or symbol,
        "category": meta_cfg.get("category") or "other",
        "chart": bool(meta_cfg.get("chart", True)),
        "currency": "USD",
        "source": source_name,
        "price": round(price, 4),
        "prev_close": round(prev_close, 4),
        "change_1d_pct": round(change_1d, 2),
        "change_7d_pct": round(change_7d, 2),
        "change_30d_pct": round(change_30d, 2),
        "high_30d": round(max(prices_win), 4),
        "low_30d": round(min(prices_win), 4),
        "last_day": latest_day,
        "last_div": last_div,
        "div_history": div_history or ([last_div] if last_div else []),
        "series": [{"day": d, "close": round(c, 4), "vol": v} for d, c, v in series_full],
    }


def _open_url_text(url: str, proxy_url: str | None = None, timeout: int = 12, headers: dict | None = None) -> str:
    ssl_ctx = ssl.create_default_context()
    handlers = [urllib.request.HTTPSHandler(context=ssl_ctx)]
    if proxy_url:
        handlers.insert(0, urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
    opener = urllib.request.build_opener(*handlers)
    hdrs = {"User-Agent": BROWSER_UA, "Accept": "*/*"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with opener.open(req, timeout=timeout) as resp:
        return resp.read(2 * 1024 * 1024).decode("utf-8", errors="replace")


def _fetch_binance_crypto_sync(symbol: str, meta_cfg: dict, chart_days: int = 30, proxy_url: str | None = None) -> dict:
    """Fetches real-time 24/7 daily candles from Binance Vision Public Data API (direct in China, zero 429)."""
    base = symbol.upper().replace("-USDT", "").replace("-USD", "")
    pair = f"{base}USDT"
    url = f"https://data-api.binance.vision/api/v3/klines?symbol={urllib.parse.quote(pair)}&interval=1d&limit=95"
    rows = json.loads(_open_url_text(url, proxy_url=proxy_url, timeout=12))
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"Binance empty klines for {pair}")
    ordered = []
    for r in rows:
        day = datetime.datetime.utcfromtimestamp(int(r[0]) // 1000).strftime("%Y-%m-%d")
        ordered.append((day, float(r[4]), float(r[5])))
    return _build_series_item(symbol, meta_cfg, ordered, chart_days=chart_days, source_name="binance")


def _fetch_sina_us_sync(symbol: str, meta_cfg: dict, chart_days: int = 30, proxy_url: str | None = None) -> dict:
    """Fetches US ETF/Stock daily K-lines from Sina Finance (direct in China, zero 429, no exchange prefix needed)."""
    sym_low = symbol.strip().lower()
    url = f"https://stock.finance.sina.com.cn/usstock/api/jsonp_v2.php/var=/US_MinKService.getDailyK?symbol={urllib.parse.quote(sym_low)}"
    txt = _open_url_text(url, proxy_url=proxy_url, timeout=12, headers={"Referer": "https://finance.sina.com.cn/"})
    l_idx = txt.find("[")
    r_idx = txt.rfind("]")
    if l_idx < 0 or r_idx <= l_idx:
        raise RuntimeError(f"Sina invalid JSONP for {symbol}")
    arr = json.loads(txt[l_idx : r_idx + 1])
    if not arr:
        raise RuntimeError(f"Sina empty data for {symbol}")
    tail = arr[-95:]
    ordered = []
    for row in tail:
        d = str(row.get("d") or "")[:10]
        c = float(row.get("c") or 0)
        v = float(row.get("v") or 0)
        if d and c > 0:
            ordered.append((d, c, v))
    return _build_series_item(symbol, meta_cfg, ordered, chart_days=chart_days, source_name="sina")


def _fetch_yahoo_sync(symbol: str, meta_cfg: dict, chart_days: int = 30, proxy_url: str | None = None, timeout: int = 14) -> dict:
    enc_sym = urllib.parse.quote(symbol, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{enc_sym}?range=3mo&interval=1d&events=div"
    data = json.loads(_open_url_text(url, proxy_url=proxy_url, timeout=timeout, headers={"Accept": "application/json"}))
    chart = data.get("chart") or {}
    if chart.get("error"):
        raise RuntimeError(str(chart["error"]))
    raw = (chart.get("result") or [None])[0]
    if not raw:
        raise RuntimeError("empty chart result")

    meta = raw.get("meta") or {}
    ts_list = raw.get("timestamp") or []
    quote = ((raw.get("indicators") or {}).get("quote") or [{}])[0]
    closes = quote.get("close") or []
    volumes = quote.get("volume") or []
    day_map: dict[str, tuple[float, float]] = {}
    for idx, ts in enumerate(ts_list):
        if idx >= len(closes) or closes[idx] is None:
            continue
        dt_day = datetime.datetime.utcfromtimestamp(int(ts)).strftime("%Y-%m-%d")
        vol = float(volumes[idx]) if (idx < len(volumes) and volumes[idx] is not None) else 0.0
        day_map[dt_day] = (float(closes[idx]), vol)
    ordered = [(d, v[0], v[1]) for d, v in sorted(day_map.items(), key=lambda kv: kv[0])]
    live_price = float(meta.get("regularMarketPrice") or 0) or None

    divs_raw = ((raw.get("events") or {}).get("dividends") or {})
    div_list = []
    for k, dv in divs_raw.items():
        try:
            d_ts = int(dv.get("date") or k)
            d_amt = float(dv.get("amount") or 0)
            div_list.append({"date": datetime.datetime.utcfromtimestamp(d_ts).strftime("%Y-%m-%d"), "amount": d_amt, "ts": d_ts})
        except Exception:
            pass
    div_list.sort(key=lambda x: x["ts"])
    last_div = div_list[-1] if div_list else None
    return _build_series_item(
        symbol, meta_cfg, ordered, chart_days=chart_days, live_price=live_price,
        last_div=last_div, div_history=div_list[-4:], source_name="yahoo",
    )


def _fetch_symbol_multi_sync(symbol: str, meta_cfg: dict, chart_days: int = 30, proxy_url: str | None = None) -> dict:
    """Multi-source resilient fetcher: Binance (crypto) / Sina (US ETF & Stocks) -> Yahoo fallback."""
    sym_u = symbol.upper()
    is_crypto = sym_u.endswith(("-USD", "-USDT")) or str(meta_cfg.get("category", "")).lower() == "crypto"
    errs = []
    if is_crypto:
        for name, fn in (
            ("binance", lambda: _fetch_binance_crypto_sync(sym_u, meta_cfg, chart_days, proxy_url)),
            ("yahoo", lambda: _fetch_yahoo_sync(sym_u, meta_cfg, chart_days, proxy_url)),
        ):
            try:
                return fn()
            except Exception as e:
                errs.append(f"{name}:{e}")
    else:
        for name, fn in (
            ("sina", lambda: _fetch_sina_us_sync(sym_u, meta_cfg, chart_days, proxy_url)),
            ("yahoo", lambda: _fetch_yahoo_sync(sym_u, meta_cfg, chart_days, proxy_url)),
        ):
            try:
                return fn()
            except Exception as e:
                errs.append(f"{name}:{e}")
    raise RuntimeError(" / ".join(errs))


def render_market_chart_png(items: list[dict], out_path: str, chart_days: int = 30) -> bool:
    """Renders a crisp multi-panel Vercel-dark PNG trend chart using Pillow."""
    from PIL import Image, ImageDraw, ImageFont

    chart_items = [it for it in items if it.get("chart") and len(it.get("series") or []) >= 2]
    if not chart_items:
        return False

    def _font(path, size):
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            return ImageFont.load_default()

    f_title = _font(FONT_BOLD, 24)
    f_sub = _font(FONT_REG, 14)
    f_sym = _font(FONT_BOLD, 20)
    f_price = _font(FONT_BOLD, 24)
    f_badge = _font(FONT_BOLD, 14)
    f_axis = _font(FONT_MONO, 12)

    cols = 2 if len(chart_items) > 1 else 1
    rows = math.ceil(len(chart_items) / cols)
    pad_x, pad_y = 28, 24
    header_h = 66
    gap = 18
    card_w = 540
    card_h = 288
    W = pad_x * 2 + cols * card_w + (cols - 1) * gap
    H = pad_y * 2 + header_h + rows * card_h + (rows - 1) * gap + 22

    bg = (9, 9, 11)        # #09090b
    card_bg = (17, 17, 20) # #111114
    border = (39, 39, 42)  # #27272a
    grid_c = (32, 32, 36)
    txt_hi = (244, 244, 245)
    txt_muted = (156, 163, 175)
    green = (16, 185, 129)
    red = (239, 68, 68)

    img = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(img)

    # Header
    now_s = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    draw.text((pad_x, pad_y), f"UFI-410 Market Pulse ({chart_days}D Trend)", fill=txt_hi, font=f_title)
    draw.text(
        (pad_x, pad_y + 34),
        f"Updated {now_s}  |  Auto-tracked ETF & Crypto Daily Close Curves",
        fill=txt_muted,
        font=f_sub,
    )

    for idx, it in enumerate(chart_items):
        r = idx // cols
        c = idx % cols
        cx = pad_x + c * (card_w + gap)
        cy = pad_y + header_h + r * (card_h + gap)

        draw.rounded_rectangle(
            [cx, cy, cx + card_w, cy + card_h],
            radius=12,
            fill=card_bg,
            outline=border,
            width=1,
        )

        # Symbol + price + 1D / 30D badge
        sym_txt = it.get("short") or it["symbol"]
        ch1 = float(it.get("change_1d_pct") or 0)
        ch30 = float(it.get("change_30d_pct") or 0)
        accent = green if ch30 >= 0 else red
        day_color = green if ch1 >= 0 else red
        area_tint = tuple(int(card_bg[k] * 0.84 + accent[k] * 0.16) for k in range(3))

        draw.text((cx + 18, cy + 14), sym_txt, fill=txt_hi, font=f_sym)
        draw.text((cx + 18, cy + 40), _fmt_price(it["price"]), fill=txt_hi, font=f_price)

        b1_txt = f"1D {_fmt_pct(ch1)}"
        b30_txt = f"{chart_days}D {_fmt_pct(ch30)}"
        draw.text((cx + card_w - 220, cy + 18), b1_txt, fill=day_color, font=f_badge)
        draw.text((cx + card_w - 110, cy + 18), b30_txt, fill=accent, font=f_badge)
        rng_txt = f"H {_fmt_price(it['high_30d'])}  L {_fmt_price(it['low_30d'])}"
        draw.text((cx + card_w - 220, cy + 44), rng_txt, fill=txt_muted, font=f_axis)

        # Plot region
        px0 = cx + 18
        py0 = cy + 82
        pw = card_w - 36
        ph = card_h - 116
        px1 = px0 + pw
        py1 = py0 + ph

        pts = it["series"]
        vals = [p["close"] for p in pts]
        vmin, vmax = min(vals), max(vals)
        span = vmax - vmin
        if span < 1e-6:
            span = max(abs(vmax) * 0.02, 1.0)
        vmin_pad = vmin - span * 0.12
        vmax_pad = vmax + span * 0.12
        span_pad = vmax_pad - vmin_pad

        # Compute curve coordinates
        n = len(pts)
        coords = []
        for i, p in enumerate(pts):
            x = px0 + (pw * i / max(1, n - 1))
            y = py1 - ((p["close"] - vmin_pad) / span_pad) * ph
            coords.append((x, y))

        # Subtle blended area tint under curve
        poly = [(coords[0][0], py1)] + coords + [(coords[-1][0], py1)]
        draw.polygon(poly, fill=area_tint)

        # Horizontal grid lines & Y-axis price labels clearly visible above area tint
        for g_i in range(4):
            gy = int(py0 + ph * g_i / 3.0)
            draw.line([(px0, gy), (px1, gy)], fill=grid_c, width=1)
            g_val = vmax_pad - span_pad * g_i / 3.0
            draw.text((px0 + 2, gy - 14 if g_i == 3 else gy + 2), _fmt_price(g_val), fill=(138, 138, 148), font=f_axis)

        # Crisp curve line + highlight dot on top
        draw.line(coords, fill=accent, width=3, joint="curve")
        lx, ly = coords[-1]
        draw.ellipse([lx - 4, ly - 4, lx + 4, ly + 4], fill=accent, outline=txt_hi, width=1)

        # Bottom date labels (start, mid, end)
        d_start = pts[0]["day"][5:]
        d_mid = pts[n // 2]["day"][5:]
        d_end = pts[-1]["day"][5:]
        draw.text((px0, py1 + 8), d_start, fill=txt_muted, font=f_axis)
        draw.text((px0 + pw // 2 - 20, py1 + 8), d_mid, fill=txt_muted, font=f_axis)
        draw.text((px1 - 40, py1 + 8), d_end, fill=txt_muted, font=f_axis)

    # Footer watermark
    draw.text(
        (pad_x, H - 24),
        "Generated locally on Qualcomm MSM8916 (UFI-410)  |  Config: /opt/ufi-automations/config/market_watch.json",
        fill=(113, 113, 122),
        font=f_axis,
    )

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    tmp = out_path + ".tmp.png"
    img.save(tmp, format="PNG", optimize=True)
    os.replace(tmp, out_path)
    return True


def _build_pure_html_chart_cards(items: list[dict], chart_days: int) -> str:
    """
    Renders crisp 100% pure HTML/CSS precision trend charts (zero PNG images, zero Pillow, zero CPU/flash).
    Uses inline table-column bar+cap sparklines so QQ Mail, 163 Mail, Gmail, and Apple Mail render them
    flawlessly even though email clients strip <svg> tags.
    """
    chart_items = [it for it in items if it.get("chart") and len(it.get("series") or []) >= 2]
    if not chart_items:
        return ""

    cards_html = []
    for it in chart_items:
        pts = (it.get("series") or [])[-max(7, chart_days):]
        vals = [float(p["close"]) for p in pts]
        vmin, vmax = min(vals), max(vals)
        span = (vmax - vmin) if (vmax - vmin) > 1e-6 else max(abs(vmax) * 0.02, 1.0)
        ch1 = float(it.get("change_1d_pct") or 0)
        ch30 = float(it.get("change_30d_pct") or 0)
        accent = "#10b981" if ch30 >= 0 else "#ef4444"
        tint = "#d1fae5" if ch30 >= 0 else "#fee2e2"
        c1 = "#10b981" if ch1 >= 0 else "#ef4444"

        bar_h_max = 74
        cols = []
        for idx, p in enumerate(pts):
            ratio = (float(p["close"]) - vmin) / span
            h_px = max(6, int(round(10 + ratio * (bar_h_max - 10))))
            is_last = idx == len(pts) - 1
            bg = accent if is_last else tint
            cols.append(
                f'<td style="vertical-align:bottom;padding:0 1px;height:{bar_h_max}px;">'
                f'<div style="height:{h_px}px;background:{bg};border-top:2.5px solid {accent};border-radius:2px 2px 0 0;font-size:0;line-height:0;">&nbsp;</div>'
                f'</td>'
            )

        d_start = pts[0]["day"][5:]
        d_mid = pts[len(pts) // 2]["day"][5:]
        d_end = pts[-1]["day"][5:]
        card = f"""<div style="background:#fafafa;border:1px solid #e4e4e7;border-radius:10px;padding:13px 14px;margin-bottom:12px;">
          <table style="width:100%;border-collapse:collapse;margin-bottom:8px;">
            <tr>
              <td style="text-align:left;">
                <div style="font-size:13px;font-weight:700;color:#09090b;">{html_lib.escape(it.get('short') or it['symbol'])} <span style="font-weight:400;font-size:11px;color:#71717a;">{html_lib.escape(it['label'])}</span></div>
                <div style="font-size:20px;font-weight:700;font-family:monospace;color:#09090b;margin-top:2px;">{_fmt_price(it['price'])}</div>
              </td>
              <td style="text-align:right;vertical-align:top;">
                <div style="font-size:12px;font-weight:600;color:{c1};">1D {_fmt_pct(ch1)} &nbsp; <span style="color:{accent};">{chart_days}D {_fmt_pct(ch30)}</span></div>
                <div style="font-size:11px;font-family:monospace;color:#71717a;margin-top:4px;">H {_fmt_price(vmax)} · L {_fmt_price(vmin)}</div>
              </td>
            </tr>
          </table>
          <table style="width:100%;border-collapse:collapse;table-layout:fixed;border-bottom:1px solid #e4e4e7;">
            <tr>{''.join(cols)}</tr>
          </table>
          <table style="width:100%;border-collapse:collapse;margin-top:4px;font-size:10.5px;font-family:monospace;color:#71717a;">
            <tr>
              <td style="text-align:left;">{d_start}</td>
              <td style="text-align:center;">{d_mid}</td>
              <td style="text-align:right;">{d_end}</td>
            </tr>
          </table>
        </div>"""
        cards_html.append(card)

    return f"""<div style="margin:16px 0 6px;">
      <div style="font-size:13px;font-weight:600;color:#374151;margin-bottom:8px;">近 {chart_days} 日收盘走势图（纯代码矢量级渲染 · 零图片附件）</div>
      {''.join(cards_html)}
    </div>"""


def _build_market_email_html(items: list[dict], dividends: list[dict], triggered_alerts: list[dict], chart_days: int) -> str:
    now_s = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    rows_html = []
    for it in items:
        c1 = "#10b981" if it["change_1d_pct"] >= 0 else "#ef4444"
        c7 = "#10b981" if it["change_7d_pct"] >= 0 else "#ef4444"
        c30 = "#10b981" if it["change_30d_pct"] >= 0 else "#ef4444"
        rows_html.append(
            f"""<tr style="border-bottom:1px solid #e5e7eb;">
              <td style="padding:10px 8px;font-weight:600;color:#111827;">{html_lib.escape(it['label'])}<br><span style="font-size:11px;color:#6b7280;font-weight:400;">{html_lib.escape(it['symbol'])} · {it['last_day']}</span></td>
              <td style="padding:10px 8px;text-align:right;font-weight:700;font-family:monospace;color:#111827;">{_fmt_price(it['price'])}</td>
              <td style="padding:10px 8px;text-align:right;font-weight:600;color:{c1};">{_fmt_pct(it['change_1d_pct'])}</td>
              <td style="padding:10px 8px;text-align:right;color:{c7};">{_fmt_pct(it['change_7d_pct'])}</td>
              <td style="padding:10px 8px;text-align:right;color:{c30};">{_fmt_pct(it['change_30d_pct'])}</td>
              <td style="padding:10px 8px;text-align:right;font-size:12px;color:#6b7280;font-family:monospace;">{_fmt_price(it['low_30d'])} ~ {_fmt_price(it['high_30d'])}</td>
            </tr>"""
        )

    div_cards = ""
    if dividends:
        dv_items = []
        for dv in dividends:
            last_s = f"{dv['last_div_date']} (${dv['last_div_amount']:.4f})" if dv.get("last_div_date") else "暂无"
            badge_bg = "#fef3c7" if dv["days_until"] <= 3 else "#ecfdf5"
            badge_fg = "#92400e" if dv["days_until"] <= 3 else "#065f46"
            dv_items.append(
                f"""<div style="background:#f9fafb;border:1px solid #e5e7eb;border-radius:8px;padding:12px;margin-top:8px;">
                  <div style="display:flex;justify-content:space-between;align-items:center;">
                    <strong style="color:#111827;">{html_lib.escape(dv['label'])} ({html_lib.escape(dv['symbol'])})</strong>
                    <span style="background:{badge_bg};color:{badge_fg};padding:2px 8px;border-radius:99px;font-size:12px;font-weight:600;">距下次预计除息 {dv['days_until']} 天</span>
                  </div>
                  <div style="font-size:13px;color:#374151;margin-top:6px;">
                    上次除息：<b>{last_s}</b> ｜ 下次预计除息日：<b>{dv['next_ex_date']}</b>
                  </div>
                  <div style="font-size:12px;color:#6b7280;margin-top:4px;">{html_lib.escape(dv.get('note',''))}</div>
                </div>"""
            )
        div_cards = f"""<h3 style="margin:20px 0 6px;font-size:15px;color:#111827;">派息 / 除息日提醒</h3>{''.join(dv_items)}"""

    alert_block = ""
    if triggered_alerts:
        lis = "".join(f"<li style='margin:4px 0;'>{html_lib.escape(a['message'])}</li>" for a in triggered_alerts)
        alert_block = f"""<div style="background:#fef2f2;border:1px solid #fecaca;border-radius:8px;padding:12px;margin:14px 0;color:#991b1b;">
          <strong>本次触发的提醒 ({len(triggered_alerts)})</strong>
          <ul style="margin:6px 0 0 18px;padding:0;font-size:13px;">{lis}</ul>
        </div>"""

    chart_html = _build_pure_html_chart_cards(items, chart_days)

    return f"""<!doctype html>
<html><body style="margin:0;padding:16px;background:#f4f4f5;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
  <div style="max-width:740px;margin:0 auto;background:#ffffff;border:1px solid #e4e4e7;border-radius:12px;padding:22px;">
    <div style="border-bottom:1px solid #e4e4e7;padding-bottom:12px;margin-bottom:14px;">
      <div style="font-size:18px;font-weight:700;color:#09090b;">UFI-410 每日行情与走势简报</div>
      <div style="font-size:12px;color:#71717a;margin-top:4px;">统计周期：近 {chart_days} 天收盘走势 · 生成时间：{now_s}</div>
    </div>
    {alert_block}
    <table style="width:100%;border-collapse:collapse;font-size:13px;">
      <thead>
        <tr style="background:#f9fafb;color:#52525b;border-bottom:1px solid #e4e4e7;">
          <th style="padding:8px;text-align:left;">标的</th>
          <th style="padding:8px;text-align:right;">最新价</th>
          <th style="padding:8px;text-align:right;">1日</th>
          <th style="padding:8px;text-align:right;">7日</th>
          <th style="padding:8px;text-align:right;">{chart_days}日</th>
          <th style="padding:8px;text-align:right;">区间高低</th>
        </tr>
      </thead>
      <tbody>{''.join(rows_html)}</tbody>
    </table>
    {chart_html}
    {div_cards}
    <div style="margin-top:18px;padding-top:12px;border-top:1px solid #f4f4f5;font-size:11px;color:#71717a;">
      提示：可在 UFI-Manager（<code>http://ufi.local</code>）查看无限清晰交互式矢量 SVG 曲线，或通过 AI Agent 修改 <code>/opt/ufi-automations/config/market_watch.json</code>。
    </div>
  </div>
</body></html>"""


class MarketController:
    def __init__(self, db, forwarder=None, proxy_provider=None):
        self.db = db
        self.forwarder = forwarder
        self.proxy_provider = proxy_provider
        self._running = False
        self._ensure_config()

    def _ensure_config(self) -> dict:
        os.makedirs(os.path.dirname(MARKET_CONFIG_PATH), exist_ok=True)
        os.makedirs(INTEL_DATA_DIR, exist_ok=True)
        if not os.path.isfile(MARKET_CONFIG_PATH):
            Path(MARKET_CONFIG_PATH).write_text(
                json.dumps(DEFAULT_MARKET_CONFIG, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            return json.loads(json.dumps(DEFAULT_MARKET_CONFIG))
        try:
            return json.loads(Path(MARKET_CONFIG_PATH).read_text(encoding="utf-8"))
        except Exception:
            return json.loads(json.dumps(DEFAULT_MARKET_CONFIG))

    def load_watch_config(self) -> dict:
        return self._ensure_config()

    def save_watch_config(self, cfg: dict):
        if not isinstance(cfg, dict) or not isinstance(cfg.get("watchlist"), list):
            raise ValueError("market_watch.json 必须包含 watchlist 数组")
        os.makedirs(os.path.dirname(MARKET_CONFIG_PATH), exist_ok=True)
        tmp = MARKET_CONFIG_PATH + ".tmp"
        Path(tmp).write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, MARKET_CONFIG_PATH)

    def save_schedule_settings(self, data: dict):
        updates = {}
        for key in ("market_enabled", "market_push_email", "intel_skip_on_cellular"):
            if key in data:
                updates[key] = bool(data[key])
        if "market_schedule_time" in data:
            t = str(data["market_schedule_time"] or "08:10").strip()
            if len(t) == 5 and t[2] == ":":
                updates["market_schedule_time"] = t
        if "market_alert_interval_min" in data:
            updates["market_alert_interval_min"] = max(10, min(360, int(data["market_alert_interval_min"] or 30)))
        if updates:
            self.db.set_settings(updates)
        if "watch_config" in data and isinstance(data["watch_config"], dict):
            self.save_watch_config(data["watch_config"])

    def _load_cooldowns(self) -> dict:
        if os.path.isfile(ALERT_COOLDOWN_PATH):
            try:
                return json.loads(Path(ALERT_COOLDOWN_PATH).read_text(encoding="utf-8"))
            except Exception:
                pass
        return {}

    def _save_cooldowns(self, data: dict):
        os.makedirs(INTEL_DATA_DIR, exist_ok=True)
        Path(ALERT_COOLDOWN_PATH).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def get_status(self) -> dict:
        last = {}
        if os.path.isfile(MARKET_LAST_PATH):
            try:
                last = json.loads(Path(MARKET_LAST_PATH).read_text(encoding="utf-8"))
            except Exception:
                pass
        with self.db.conn() as c:
            runs = [
                dict(r)
                for r in c.execute(
                    "SELECT id, service, trigger_type, status, summary, duration_sec, created_at "
                    "FROM intel_runs WHERE service IN ('market', 'market_alert') ORDER BY id DESC LIMIT 15"
                ).fetchall()
            ]
        return {
            "running": self._running,
            "has_chart": os.path.isfile(MARKET_CHART_PATH),
            "chart_mtime": int(os.path.getmtime(MARKET_CHART_PATH)) if os.path.isfile(MARKET_CHART_PATH) else 0,
            "config_path": MARKET_CONFIG_PATH,
            "settings": {
                "market_enabled": bool(self.db.get_setting("market_enabled", True)),
                "market_schedule_time": self.db.get_setting("market_schedule_time", "08:10") or "08:10",
                "market_alert_interval_min": int(self.db.get_setting("market_alert_interval_min", 30) or 30),
                "market_push_email": bool(self.db.get_setting("market_push_email", True)),
                "intel_skip_on_cellular": bool(self.db.get_setting("intel_skip_on_cellular", True)),
            },
            "watch_config": self.load_watch_config(),
            "last": last,
            "runs": runs,
        }

    def _evaluate_alerts_and_dividends(self, items: list[dict], cfg: dict) -> tuple[list[dict], list[dict]]:
        by_sym = {it["symbol"].upper(): it for it in items}
        cooldowns = self._load_cooldowns()
        now = time.time()
        today = datetime.date.today()
        triggered: list[dict] = []
        div_cards: list[dict] = []

        # 1. Price & % change alerts
        for al in cfg.get("alerts") or []:
            if not al.get("enabled", True):
                continue
            sym = str(al.get("symbol") or "").upper()
            it = by_sym.get(sym)
            if not it:
                continue
            al_id = str(al.get("id") or f"{sym}_{al.get('type')}_{al.get('value')}")
            cd_h = float(al.get("cooldown_hours", 12) or 12)
            if now - float(cooldowns.get(al_id, 0)) < cd_h * 3600:
                continue
            atype = str(al.get("type") or "").lower()
            val = float(al.get("value") or 0)
            hit = False
            msg = ""
            if atype == "below" and it["price"] <= val:
                hit = True
                msg = f"[{sym}] 现价 {_fmt_price(it['price'])} 已跌破目标位 {_fmt_price(val)} ({al.get('note','')})"
            elif atype == "above" and it["price"] >= val:
                hit = True
                msg = f"[{sym}] 现价 {_fmt_price(it['price'])} 已突破目标位 {_fmt_price(val)} ({al.get('note','')})"
            elif atype == "pct_drop" and it["change_1d_pct"] <= -abs(val):
                hit = True
                msg = f"[{sym}] 单日跌幅 {it['change_1d_pct']}% 触发预警线 -{abs(val)}% ({al.get('note','')})"
            elif atype == "pct_rise" and it["change_1d_pct"] >= abs(val):
                hit = True
                msg = f"[{sym}] 单日涨幅 +{it['change_1d_pct']}% 触发预警线 +{abs(val)}% ({al.get('note','')})"
            if hit:
                cooldowns[al_id] = now
                triggered.append({"kind": "price", "id": al_id, "symbol": sym, "message": msg})

        # 2. Dividend / ex-div countdown reminders (SGOV & any custom ETFs)
        for dw in cfg.get("dividend_watch") or []:
            if not dw.get("enabled", True):
                continue
            sym = str(dw.get("symbol") or "").upper()
            it = by_sym.get(sym)
            last_div = (it or {}).get("last_div")
            last_dt = None
            if last_div and last_div.get("date"):
                try:
                    last_dt = datetime.date.fromisoformat(last_div["date"])
                except Exception:
                    pass
            next_ex = _estimate_next_monthly_ex_div(today, last_dt)
            days_until = (next_ex - today).days
            div_cards.append(
                {
                    "symbol": sym,
                    "label": dw.get("label") or f"{sym} 除息提醒",
                    "last_div_date": last_div["date"] if last_div else "",
                    "last_div_amount": last_div["amount"] if last_div else 0.0,
                    "next_ex_date": next_ex.isoformat(),
                    "days_until": days_until,
                    "note": dw.get("note") or "",
                }
            )
            rem_days = [int(x) for x in (dw.get("remind_days_before") or [3, 1, 0])]
            if days_until in rem_days:
                cd_key = f"div_{sym}_{next_ex.isoformat()}_d{days_until}"
                if now - float(cooldowns.get(cd_key, 0)) >= 20 * 3600:
                    cooldowns[cd_key] = now
                    when_s = "就是今天！" if days_until == 0 else f"还有 {days_until} 天"
                    msg = f"[{sym} 除息提醒] 预计除息日 {next_ex.isoformat()}（{when_s}）· {dw.get('note','')}"
                    triggered.append({"kind": "dividend", "id": cd_key, "symbol": sym, "message": msg})

        if triggered:
            self._save_cooldowns(cooldowns)
        return triggered, div_cards

    async def run(
        self,
        trigger_type: str = "manual",
        send_report: bool = True,
        alerts_only: bool = False,
        force: bool = False,
    ) -> dict:
        if self._running:
            return {"ok": False, "message": "行情任务正在运行中，请稍候"}
        if not force and trigger_type == "scheduled" and self.db.get_setting("intel_skip_on_cellular", True):
            on_cell, reason = _is_on_cellular_or_hotspot()
            if on_cell:
                return {"ok": True, "skipped": True, "message": f"蜂窝/热点模式下已跳过定时行情: {reason}"}

        self._running = True
        t0 = time.monotonic()
        logs = []
        lock_fd = None
        try:
            lock_fd = open(HEAVY_LOCK_PATH, "w")
            await asyncio.to_thread(fcntl.flock, lock_fd, fcntl.LOCK_EX)

            cfg = self.load_watch_config()
            watchlist = cfg.get("watchlist") or []
            chart_days = max(7, min(90, int(cfg.get("chart_days", 30) or 30)))
            if not watchlist:
                raise RuntimeError("watchlist 为空")

            raw_results: dict[str, dict] = {}
            failed_syms = []

            # Phase 1: Direct multi-source fetch (Sina US + Binance Vision Crypto -> Yahoo fallback)
            for item in watchlist:
                sym = str(item.get("symbol") or "").strip().upper()
                if not sym:
                    continue
                try:
                    parsed = await asyncio.to_thread(_fetch_symbol_multi_sync, sym, item, chart_days, None)
                    raw_results[sym] = parsed
                    logs.append(f"[直连·{parsed.get('source','')}] {sym}: {_fmt_price(parsed['price'])} ({_fmt_pct(parsed['change_1d_pct'])})")
                except Exception as e:
                    failed_syms.append((sym, item, str(e)))

            # Phase 2: Fallback via Mihomo temporary proxy if any symbol failed
            if failed_syms and self.proxy_provider:
                logs.append(f"有 {len(failed_syms)} 个标的直连失败，启动瞬时代理重试...")
                async with self.proxy_provider(max_nodes=4) as proxy_url:
                    if proxy_url:
                        for sym, item, _ in failed_syms:
                            try:
                                parsed = await asyncio.to_thread(_fetch_symbol_multi_sync, sym, item, chart_days, proxy_url)
                                raw_results[sym] = parsed
                                logs.append(f"[代理·{parsed.get('source','')}] {sym}: {_fmt_price(parsed['price'])} ({_fmt_pct(parsed['change_1d_pct'])})")
                            except Exception as e2:
                                logs.append(f"[失败] {sym}: {e2}")
                    else:
                        for sym, _, err in failed_syms:
                            logs.append(f"[失败] {sym}: {err}")

            items = [raw_results[w["symbol"].upper()] for w in watchlist if w.get("symbol", "").upper() in raw_results]
            if not items:
                raise RuntimeError("所有标的拉取均失败: " + "; ".join(logs[-5:]))

            # Persist daily closes into SQLite market_history
            now_ts = time.time()
            with self.db.conn() as c:
                for it in items:
                    for pt in it["series"][-5:]:
                        c.execute(
                            """INSERT INTO market_history(symbol, day, close_price, change_pct, volume, updated_at)
                            VALUES(?,?,?,?,?,?)
                            ON CONFLICT(symbol, day) DO UPDATE SET
                              close_price=excluded.close_price, volume=excluded.volume, updated_at=excluded.updated_at""",
                            (it["symbol"], pt["day"], pt["close"], it["change_1d_pct"], pt["vol"], now_ts),
                        )

            # Evaluate price alerts & SGOV dividend reminders
            triggered_alerts, div_cards = self._evaluate_alerts_and_dividends(items, cfg)

            # Pure-code chart mode: zero Pillow RAM spike, zero disk PNG writes!
            if os.path.isfile(MARKET_CHART_PATH):
                try:
                    os.remove(MARKET_CHART_PATH)
                except Exception:
                    pass
            has_chart = any(it.get("chart") and len(it.get("series") or []) >= 2 for it in items)

            summary_parts = [f"{it['short']} {_fmt_price(it['price'])}({_fmt_pct(it['change_1d_pct'])})" for it in items[:4]]
            sgov_hint = f" | SGOV距除息{div_cards[0]['days_until']}天" if div_cards else ""
            summary = " · ".join(summary_parts) + sgov_hint

            result_obj = {
                "updated_at": now_ts,
                "updated_str": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "chart_days": chart_days,
                "has_chart": has_chart,
                "render_mode": "pure_vector_svg",
                "summary": summary,
                "items": items,
                "dividends": div_cards,
                "triggered_alerts": triggered_alerts,
            }
            os.makedirs(INTEL_DATA_DIR, exist_ok=True)
            Path(MARKET_LAST_PATH + ".tmp").write_text(json.dumps(result_obj, ensure_ascii=False), encoding="utf-8")
            os.replace(MARKET_LAST_PATH + ".tmp", MARKET_LAST_PATH)

            # Send Email / Alerts via ForwardEngine
            pushed = 0
            if self.forwarder:
                if alerts_only:
                    if triggered_alerts:
                        al_body = "\n".join(f"- {a['message']}" for a in triggered_alerts)
                        al_title = f"[UFI-410] 行情/除息触发提醒 ({len(triggered_alerts)}条)"
                        pushed = self.forwarder.enqueue_direct(
                            "market_alert",
                            al_title,
                            al_body + f"\n\n当前概览：{summary}",
                            sender="行情监控",
                        )
                        logs.append(f"已推送 {len(triggered_alerts)} 条触发提醒（入队 {pushed} 通道）")
                elif send_report and self.db.get_setting("market_push_email", True):
                    plain_lines = [f"UFI-410 每日行情简报 ({result_obj['updated_str']})", ""]
                    for it in items:
                        plain_lines.append(
                            f"{it['label']}: {_fmt_price(it['price'])} | 1日 {_fmt_pct(it['change_1d_pct'])} | "
                            f"7日 {_fmt_pct(it['change_7d_pct'])} | {chart_days}日 {_fmt_pct(it['change_30d_pct'])}"
                        )
                    if div_cards:
                        plain_lines.append("")
                        for dv in div_cards:
                            plain_lines.append(f"{dv['label']}: 预计下次除息 {dv['next_ex_date']} (剩余 {dv['days_until']} 天)")
                    if triggered_alerts:
                        plain_lines.append("\n触发提醒:")
                        for a in triggered_alerts:
                            plain_lines.append(f"- {a['message']}")
                    html_doc = _build_market_email_html(items, div_cards, triggered_alerts, chart_days)
                    title = f"[UFI-410 每日行情] {summary[:95]}"
                    pushed = self.forwarder.enqueue_direct(
                        "market_report",
                        title,
                        "\n".join(plain_lines),
                        html=html_doc,
                        channel_types=["smtp"],
                        sender="行情监控",
                    )
                    logs.append(f"每日行情纯代码 HTML 邮件已入队推送（{pushed} 个通道，零图片附件）")

            dur = round(time.monotonic() - t0, 1)
            svc_tag = "market_alert" if alerts_only else "market"
            if not alerts_only or triggered_alerts:
                with self.db.conn() as c:
                    c.execute(
                        """INSERT INTO intel_runs(service, trigger_type, status, summary, log_text, duration_sec, created_at)
                        VALUES(?,?,?,?,?,?,?)""",
                        (svc_tag, trigger_type, "ok", summary, "\n".join(logs), dur, time.time()),
                    )
                self.db.log_event("info", "market", f"行情完成 ({dur}s): {summary}")
            return {"ok": True, "summary": summary, "pushed": pushed, "data": result_obj, "logs": logs}

        except Exception as e:
            dur = round(time.monotonic() - t0, 1)
            err_msg = f"行情拉取失败 ({dur}s): {e}"
            logs.append(err_msg)
            with self.db.conn() as c:
                c.execute(
                    """INSERT INTO intel_runs(service, trigger_type, status, summary, log_text, duration_sec, created_at)
                    VALUES(?,?,?,?,?,?,?)""",
                    ("market_alert" if alerts_only else "market", trigger_type, "error", err_msg, "\n".join(logs), dur, time.time()),
                )
            self.db.log_event("error", "market", err_msg)
            return {"ok": False, "message": err_msg, "logs": logs}
        finally:
            if lock_fd:
                try:
                    fcntl.flock(lock_fd, fcntl.LOCK_UN)
                    lock_fd.close()
                except Exception:
                    pass
            self._running = False
