#!/usr/bin/env python3
"""
UFI-Manager Web Server (aiohttp) for UFI103S_V02 (MSM8916 Debian 12).
Lightweight, mobile-first API & static SPA host with background loops for:
  - SMS ingestion & forwarding
  - Incoming call auto-reject & logging
  - Roaming data hard-guard enforcement
  - Cellular traffic accounting (per-SIM daily/monthly) & quota guard
  - Forwarder retry queue & scheduled keep-alive heartbeat
"""
import asyncio
import datetime
import json
import os
import time
from pathlib import Path

from aiohttp import web

from agent_ctl import AgentController
from checkin_ctl import CheckinController
from db import Database, hash_password, verify_password
from dns_ctl import AGH_MIRROR_DIR, DnsController
from forwarder import ForwardEngine
from market_ctl import MARKET_CHART_PATH, MarketController
from modem_ctl import ModemController
from news_ctl import NewsBriefController
from sub_cleaner import CLEAN_YAML_PATH, SubCleaner
from system_ctl import (
    RGB_COLORS,
    RGB_HEX,
    VALID_EPOCH_MIN,
    apply_cpu_tuning,
    apply_led_mode,
    apply_rgb_led,
    clean_system_caches,
    control_system_service,
    exec_shell_command,
    get_runtime_services_and_procs,
    get_system_metrics,
    manage_file_sync,
    read_net_dev_counters,
    run_cmd,
    run_diagnostic,
    set_auto_reboot_cron,
    set_rgb_raw,
    sync_ntp_time,
    trigger_reboot,
)
from wifi_ctl import WifiNetworkController

STATIC_DIR = Path(__file__).parent / "static"
COOKIE_NAME = "ufi_session"


def _json_ok(data=None, message: str = "ok"):
    return web.json_response({"ok": True, "message": message, "data": data})


def _json_err(message: str, status: int = 400):
    return web.json_response({"ok": False, "message": message}, status=status)


class UfiApp:
    def __init__(self):
        self.db = Database()
        self.forwarder = ForwardEngine(self.db)
        self.modem = ModemController(self.db, self.forwarder)
        self.wifi = WifiNetworkController(self.db)
        self.dns = DnsController(self.db)
        self.subclean = SubCleaner(self.db, self.forwarder)
        self.checkin = CheckinController(self.db, self.forwarder)
        self.agent = AgentController(self.db, proxy_provider=self.subclean.temp_proxy_context)
        self.market = MarketController(self.db, self.forwarder, proxy_provider=self.subclean.temp_proxy_context)
        self.news = NewsBriefController(self.db, self.agent, self.forwarder, proxy_provider=self.subclean.temp_proxy_context)
        self._last_subclean_slot: str = ""
        self._last_bili_day: str = ""
        self._last_tieba_day: str = ""
        self._last_market_day: str = ""
        self._last_market_alert_ts: float = time.time()
        self._last_news_day: str = ""
        self._restore_daily_run_marks()
        self._last_net_counters: dict[str, tuple[int, int]] = {}
        self._wwan_qmi_initialized: bool = False
        self._last_speed: dict[str, dict] = {}
        self._last_net_ts: float = 0.0
        self._last_heartbeat_ts: float = time.time()
        self._missing_modem_ticks: int = 0
        self._dropped_data_ticks: int = 0
        self._last_watchdog_heal_ts: float = float("-inf")
        self._watchdog_fails: int = 0
        self._last_applied_thermal: tuple[str, int] | None = None
        self._last_thermal_alert_ts: float = 0.0
        self._last_led_tuple: tuple | None = None
        self._led_test_until: float = 0.0
        self._led_target: tuple = ("green", "solid", 0, 0)
        self._led_wake: asyncio.Event | None = None
        self._last_seen_sms_id: int = 0
        self._current_led_info: dict = {
            "mode": "smart",
            "color": "green",
            "pattern": "solid",
            "label": "初始化中...",
            "hex": "#10b981",
        }
        self._last_prune_ts: float = 0.0
        self._last_clock_sync_try: float = 0.0
        self._boot_clock_synced: bool = False
        self._bg_tasks: list[asyncio.Task] = []

    def _restore_daily_run_marks(self):
        """Prevents duplicate daily pushes when ufi-manager restarts on the same day."""
        try:
            with self.db.conn() as c:
                for svc, attr in (("market", "_last_market_day"), ("news", "_last_news_day")):
                    row = c.execute(
                        "SELECT created_at FROM intel_runs WHERE service=? AND status='ok' ORDER BY id DESC LIMIT 1",
                        (svc,),
                    ).fetchone()
                    if row and row["created_at"] >= VALID_EPOCH_MIN:
                        setattr(self, attr, datetime.datetime.fromtimestamp(row["created_at"]).strftime("%Y-%m-%d"))
                for svc, attr in (("bili", "_last_bili_day"), ("tieba", "_last_tieba_day")):
                    row = c.execute(
                        "SELECT created_at FROM checkin_runs WHERE service IN (?, 'all') AND status='ok' ORDER BY id DESC LIMIT 1",
                        (svc,),
                    ).fetchone()
                    if row and row["created_at"] >= VALID_EPOCH_MIN:
                        setattr(self, attr, datetime.datetime.fromtimestamp(row["created_at"]).strftime("%Y-%m-%d"))
        except Exception:
            pass

    def _check_auth(self, request: web.Request) -> bool:
        if not self.db.get_setting("web_auth_enabled", True):
            return True
        tok = request.cookies.get(COOKIE_NAME, "")
        if not tok:
            auth = request.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                tok = auth[7:].strip()
        return self.db.validate_session(tok) is not None

    @web.middleware
    async def auth_middleware(self, request: web.Request, handler):
        path = request.path
        if path.startswith("/api/") and path not in ("/api/auth/login", "/api/auth/status", "/api/health"):
            if path.startswith("/api/dns/mirror/") and request.remote in ("127.0.0.1", "::1"):
                pass
            elif not self._check_auth(request):
                return _json_err("未登录或会话已过期", status=401)
        resp = await handler(request)
        if path == "/" or path.startswith("/static/"):
            resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            resp.headers["Pragma"] = "no-cache"
        return resp

    async def start_background(self, app):
        # Apply saved hardware tuning on boot
        apply_cpu_tuning(
            self.db.get_setting("cpu_governor", "schedutil"),
            self.db.get_setting("cpu_max_freq_khz", 1000000),
        )
        apply_led_mode(self.db.get_setting("led_mode", "smart"))

        self._led_wake = asyncio.Event()
        self._bg_tasks = [
            asyncio.create_task(self.forwarder.worker_loop(), name="forwarder"),
            asyncio.create_task(self._call_watch_loop(), name="call_watch"),
            asyncio.create_task(self._sms_and_guard_loop(), name="sms_guard"),
            asyncio.create_task(self._traffic_and_heartbeat_loop(), name="traffic_hb"),
            asyncio.create_task(self._maintenance_and_thermal_loop(), name="maint_thermal"),
            asyncio.create_task(self._subclean_and_dns_loop(), name="subclean_dns"),
            asyncio.create_task(self._reset_button_loop(), name="reset_btn"),
            asyncio.create_task(self._boot_notify_once(), name="boot_notify"),
            asyncio.create_task(self._led_pattern_loop(), name="led_pattern"),
        ]

    async def stop_background(self, app):
        self.forwarder._running = False
        for t in self._bg_tasks:
            t.cancel()
        await asyncio.gather(*self._bg_tasks, return_exceptions=True)

    async def _boot_notify_once(self):
        await asyncio.sleep(25)
        if not self.db.get_setting("boot_notify_enabled", True):
            return
        try:
            # /run is cleared on kernel boot. Restarting only this service must
            # not send duplicate "device restarted" notifications.
            try:
                Path("/run/ufi-boot-notified").touch(mode=0o600, exist_ok=False)
            except FileExistsError:
                return
            st = await self.modem.get_status()
            wf = await self.wifi.get_wifi_status()
            sysm = get_system_metrics()
            cpu_str = f"{sysm['cpu_temp_c']}°C" if sysm.get("cpu_temp_c") is not None else f"{sysm.get('cpu_cur_mhz', '--')} MHz"
            body = (
                f"设备已重启并上线\n"
                f"管理热点: {wf['ap_ssid']} ({wf['ap_ip']})\n"
                f"上级 WiFi: {wf['sta'].get('ssid') or '未连接'} ({wf['sta'].get('ip') or '-'})\n"
                f"运营商: {st.get('operator_name') or '无卡/搜网中'} ({st.get('registration_state') or '-'})\n"
                f"信号: {st.get('signal_percent', 0)}% | CPU: {cpu_str}"
            )
            self.forwarder.enqueue_event(
                "boot",
                "系统启动",
                body,
                sim_iccid=st.get("sim", {}).get("iccid", ""),
                operator=st.get("operator_name", ""),
            )
        except Exception as e:
            self.db.log_event("warn", "boot", "上线通知失败", str(e))

    async def _reset_button_loop(self):
        """Monitor physical Reset pinhole button (/dev/input/event0) non-blockingly:
        - Hold 2..7s: Force switch to local AP hotspot (192.168.68.1) immediately
        - Hold >=8s: Reset Web admin password (admin123) + AP password (ufi12345678) + switch to AP hotspot"""
        import struct
        dev = "/dev/input/event0"
        if not os.path.exists(dev):
            return
        try:
            fd = os.open(dev, os.O_RDONLY | os.O_NONBLOCK)
        except Exception:
            return
        loop = asyncio.get_running_loop()
        q: asyncio.Queue[bytes] = asyncio.Queue()

        def _on_readable():
            try:
                data = os.read(fd, 240)
                if data:
                    q.put_nowait(data)
            except BlockingIOError:
                pass
            except Exception:
                pass

        loop.add_reader(fd, _on_readable)
        pressed_at = None
        buf = bytearray()
        try:
            while True:
                chunk = await q.get()
                buf.extend(chunk)
                while len(buf) >= 24:
                    raw = bytes(buf[:24])
                    del buf[:24]
                    sec, usec, etype, ecode, val = struct.unpack("<qqHHi", raw)
                    if etype == 1:  # EV_KEY
                        if val == 1:
                            pressed_at = time.time()
                        elif val == 0 and pressed_at is not None:
                            dur = time.time() - pressed_at
                            pressed_at = None
                            if dur >= 8.0:
                                self.db.set_setting("web_password_hash", hash_password("admin123"))
                                self.db.set_settings({"ap_password": "ufi12345678", "network_mode": "ap_4g"})
                                self.db.log_event("warn", "button", f"长按 Reset ({dur:.1f}s)：已重置密码并切换本地热点模式")
                                await self.wifi.apply_network_topology()
                            elif dur >= 2.0:
                                self.db.set_setting("network_mode", "ap_4g")
                                self.db.log_event("info", "button", f"短按 Reset ({dur:.1f}s)：已强制切回本地管理热点模式")
                                await self.wifi.apply_network_topology()
        except asyncio.CancelledError:
            pass
        finally:
            loop.remove_reader(fd)
            os.close(fd)

    async def _call_watch_loop(self):
        while True:
            try:
                await self.modem.poll_and_handle_calls()
            except Exception as e:
                self.db.log_event("warn", "voice", "来电监测异常", str(e))
            await asyncio.sleep(1.2)

    async def _sms_and_guard_loop(self):
        while True:
            try:
                st = await self.modem.get_status()
                await self.modem.enforce_roam_guard(st)
                await self.modem.maintain_sim(st)
                await self.modem.poll_incoming_sms()
                # Instant 3-pulse LED notification when a new incoming SMS arrives (silent during night quiet hours)
                try:
                    with self.db.conn() as c:
                        row_s = c.execute("SELECT MAX(id) AS mx FROM sms_messages WHERE direction='in'").fetchone()
                        mx_id = int(row_s["mx"] or 0) if row_s else 0
                    if self._last_seen_sms_id == 0:
                        self._last_seen_sms_id = mx_id
                    elif mx_id > self._last_seen_sms_id:
                        self._last_seen_sms_id = mx_id
                        if not self._is_night_quiet_time() and str(self.db.get_setting("led_mode", "smart")) in ("smart", "auto", "green_beacon"):
                            self._trigger_led_flash("cyan", pulses=3)
                except Exception:
                    pass

                await self._watch_cellular(st)
                # Update smart multi-color RGB LED indicator cleanly (only writes sysfs on state change)
                self._sync_led_indicator(st)
            except Exception as e:
                self.db.log_event("warn", "modem", "基带/短信轮询异常", str(e))
            await asyncio.sleep(5.0)

    async def _watch_cellular(self, st: dict):
        # A cellular fault must never reboot the LAN DNS server. Only a
        # missing QMI device justifies a processor restart; a missing
        # SIM or an unresponsive mmcli is not evidence that MPSS died.
        if (self.modem.is_sim_radio_disabled() or self.modem.is_sim_busy()
                or not self.db.get_setting("watchdog_enabled", True)
                or self.db.get_setting("airplane_mode", False)):
            self._missing_modem_ticks = self._dropped_data_ticks = 0
        else:
            qmi_missing = not os.path.exists("/dev/wwan0qmi0")
            if qmi_missing or not st.get("present"):
                self._missing_modem_ticks += 1
                self._dropped_data_ticks = 0
                now = time.monotonic()
                if (self._missing_modem_ticks >= 4 and self._watchdog_fails < 2
                        and now - self._last_watchdog_heal_ts >= 300):
                    self._last_watchdog_heal_ts = now
                    self._missing_modem_ticks = 0
                    if qmi_missing:
                        ok_h, msg_h = await self.modem.recover_mpss("看门狗检测到 QMI 端口掉线")
                    else:
                        ok_h, msg_h = await self.modem.reset_modem(hard=False)
                    if ok_h:
                        self._watchdog_fails = 0
                    elif "BUSY:" not in msg_h:
                        self._watchdog_fails += 1
                        if self._watchdog_fails == 2:
                            self.db.log_event("error", "watchdog", "基带连续恢复失败，暂停自动复位，网络与 DNS 保持运行")
            else:
                self._missing_modem_ticks = 0
                self._watchdog_fails = 0
                # Auto-redial dropped cellular PDN session if mobile data is enabled & allowed
                if self.modem.can_redial(st):
                    self._dropped_data_ticks += 1
                    if self._dropped_data_ticks >= 6:
                        self._dropped_data_ticks = 0
                        if self.modem.can_redial(await self.modem.get_status()):
                            await run_cmd(["nmcli", "connection", "up", "ufi-cellular"], timeout=25)
                else:
                    self._dropped_data_ticks = 0

    def _is_night_quiet_time(self) -> bool:
        if not self.db.get_setting("led_night_off_enabled", False):
            return False
        if time.time() < VALID_EPOCH_MIN:
            return False
        start_s = str(self.db.get_setting("led_night_start", "23:30") or "23:30").strip()
        end_s = str(self.db.get_setting("led_night_end", "07:00") or "07:00").strip()
        cur = datetime.datetime.now().strftime("%H:%M")
        if start_s <= end_s:
            return start_s <= cur < end_s
        return cur >= start_s or cur < end_s

    def _sync_led_indicator(self, modem_st: dict | None = None, force: bool = False):
        """Evaluates 7-color RGB LED state cleanly without touching mmc0:: or churning sysfs."""
        now = time.time()
        if not force and now < self._led_test_until:
            return

        mode = str(self.db.get_setting("led_mode", "smart") or "smart").strip().lower()
        if mode == "auto":
            mode = "smart"

        color, pattern, d_on, d_off, label = "green", "solid", 0, 0, "系统运行正常"
        if mode != "smart":
            if mode == "off":
                color, pattern, label = "off", "solid", "手动熄灯（零光污染）"
            elif mode == "green_beacon":
                color, pattern, d_on, d_off, label = "green", "beacon", 80, 3920, "绿灯省眼信标（每4秒轻闪1下）"
            elif mode == "heartbeat":
                color, pattern, label = "green", "heartbeat", "手动绿色脉搏双闪"
            elif mode == "wifi_act":
                color, pattern, label = "green", "wifi_act", "WiFi 收发活动闪烁"
            elif mode in ("on", "white"):
                color, pattern, label = "white", "solid", "手动白色常亮"
            elif mode in RGB_HEX:
                cn_map = {
                    "red": "红色", "green": "绿色", "blue": "蓝色",
                    "yellow": "黄色", "purple": "紫色", "cyan": "青色",
                }
                color, pattern, label = mode, "solid", f"手动固定{cn_map.get(mode, mode)}常亮"
        else:
            st = modem_st if modem_st is not None else (self.modem._last_status or {})
            sysm = get_system_metrics()
            soc_t = sysm.get("soc_max_temp_c") or sysm.get("cpu_temp_c")
            pmic_stage = int(sysm.get("pmic_temp_stage", 0) or 0)
            busy_task = (
                self.agent._busy
                or self.subclean._running
                or self.checkin._running
                or self.market._running
                or self.news._running
            )
            sta_online = False
            try:
                with open("/proc/net/route", "r", encoding="utf-8") as f:
                    for ln in f.readlines()[1:]:
                        cols = ln.split()
                        if len(cols) >= 2 and cols[0] == "wlan0" and cols[1] == "00000000":
                            sta_online = True
                            break
            except Exception:
                pass
            cell_online = bool((st.get("bearer") or {}).get("connected"))
            sim_off = bool(st.get("sim_radio_disabled")) or self.modem.is_sim_radio_disabled()
            modem_bad = (not sim_off) and ((not st.get("present")) or (self._missing_modem_ticks >= 2))
            sim_missing = (not sim_off) and st.get("present") and not (st.get("sim") or {}).get("present", True)
            has_pending_fwd = False
            try:
                with self.db.conn() as c:
                    has_pending_fwd = c.execute(
                        "SELECT 1 FROM forward_queue WHERE status='pending' AND attempts >= 1 LIMIT 1"
                    ).fetchone() is not None
            except Exception:
                pass

            # Priority 1: Emergency Thermal Alert (fast red alarm, ignores night quiet hours!)
            if (soc_t is not None and soc_t >= 70.0) or pmic_stage >= 1:
                color, pattern, d_on, d_off = "red", "blink", 140, 140
                label = f"红灯急闪 · 高温告警保护 ({soc_t}°C)"
            # Priority 2: Night Quiet Hours (unless critical red thermal alert)
            elif self._is_night_quiet_time():
                color, pattern, label = "off", "solid", "夜间自动熄灯中（告警仍会亮红灯）"
            # Priority 3: SIM Missing or Modem Recovering (calm slow yellow blink)
            elif modem_bad or sim_missing:
                color, pattern, d_on, d_off = "yellow", "blink", 700, 700
                label = "黄灯慢闪 · 基带自愈中" if modem_bad else "黄灯慢闪 · 未检测到 SIM 卡"
            # Priority 4: Pending Forward Retry (red-blue alternating)
            elif has_pending_fwd:
                color, pattern, d_on, d_off = "red", "alt_rb", 380, 380
                label = "红蓝交替 · 通知/短信转发重试中"
            # Priority 5: Active AI / Sub-Cleaner / Check-in / Market / News Task (purple double-beat)
            elif busy_task:
                color, pattern = "purple", "heartbeat"
                label = "紫灯脉搏双闪 · AI / 自动化任务运行中"
            # Priority 6: Roaming Data Hard-Lock Active (calm solid purple)
            elif st.get("roam_guard_active"):
                color, pattern = "purple", "solid"
                label = "紫灯常亮 · 漫游防扣费硬锁守卫中"
            # Priority 7: Upstream WiFi STA Online (calm solid green)
            elif sta_online:
                color, pattern = "green", "solid"
                label = "绿灯常亮 · 上级 WiFi 在线（SIM 已隐身关闭）" if sim_off else "绿灯常亮 · 上级 WiFi 在线健康"
            # Priority 8: Pure 4G Hotspot Online (solid cyan)
            elif cell_online:
                color, pattern = "cyan", "solid"
                label = "青灯常亮 · 4G 移动热点联网中"
            # Priority 9: Local AP Management Only (slow blue blink)
            else:
                color, pattern, d_on, d_off = "blue", "blink", 900, 900
                label = "蓝灯慢闪 · 本地管理热点待机（未联网）"

        tup = (color, pattern, d_on, d_off)
        self._current_led_info = {
            "mode": mode,
            "color": color,
            "pattern": pattern,
            "label": label,
            "hex": RGB_HEX.get(color, "#10b981"),
        }
        if force or tup != self._last_led_tuple:
            self._led_target = tup
            self._last_led_tuple = tup
            apply_rgb_led(color, pattern, delay_on=d_on, delay_off=d_off)
            if self._led_wake:
                self._led_wake.set()

    def _trigger_led_flash(self, color: str = "cyan", pulses: int = 3):
        """Briefly flashes LED for instant event feedback (e.g. incoming SMS), then restores state."""
        dur = max(0.8, pulses * 0.32)
        self._led_test_until = time.time() + dur
        self._last_led_tuple = None
        self._led_target = (color, "blink", 140, 140)
        if self._led_wake:
            self._led_wake.set()

    async def _led_pattern_loop(self):
        """Ultra-low-overhead GPIO RGB animation loop (0% CPU wakeup when solid/off)."""
        last_wlan_bytes = 0
        while True:
            try:
                color, pattern, d_on, d_off = self._led_target
                r, g, b = RGB_COLORS.get(color, (0, 1, 0))
                if pattern == "solid" or color == "off":
                    set_rgb_raw(r, g, b)
                    if self._led_wake:
                        self._led_wake.clear()
                        await self._led_wake.wait()
                    else:
                        await asyncio.sleep(5.0)
                elif pattern in ("blink", "beacon", "slow_blink", "fast_blink"):
                    on_s = max(0.06, (d_on or 450) / 1000.0)
                    off_s = max(0.08, (d_off or 450) / 1000.0)
                    set_rgb_raw(r, g, b)
                    if await self._led_sleep(on_s):
                        continue
                    set_rgb_raw(0, 0, 0)
                    await self._led_sleep(off_s)
                elif pattern == "alt_rb":
                    # Distinct dual-color Red <-> Blue alternating flash
                    step_s = max(0.15, (d_on or 380) / 1000.0)
                    set_rgb_raw(1, 0, 0)
                    if await self._led_sleep(step_s):
                        continue
                    set_rgb_raw(0, 0, 1)
                    await self._led_sleep(step_s)
                elif pattern == "heartbeat":
                    # Authentic Linux double-beat pulse (lub-dub ... pause)
                    set_rgb_raw(r, g, b)
                    if await self._led_sleep(0.11):
                        continue
                    set_rgb_raw(0, 0, 0)
                    if await self._led_sleep(0.13):
                        continue
                    set_rgb_raw(r, g, b)
                    if await self._led_sleep(0.11):
                        continue
                    set_rgb_raw(0, 0, 0)
                    await self._led_sleep(0.95)
                elif pattern == "wifi_act":
                    ctrs = read_net_dev_counters()
                    wb = sum(ctrs.get("wlan0", (0, 0)))
                    active = (wb - last_wlan_bytes) > 512
                    last_wlan_bytes = wb
                    set_rgb_raw(0, 1, 0)
                    if active:
                        if await self._led_sleep(0.10):
                            continue
                        set_rgb_raw(0, 0, 0)
                        await self._led_sleep(0.12)
                    else:
                        await self._led_sleep(0.35)
                else:
                    set_rgb_raw(r, g, b)
                    await self._led_sleep(2.0)
            except asyncio.CancelledError:
                raise
            except Exception:
                await asyncio.sleep(2.0)

    async def _led_sleep(self, seconds: float) -> bool:
        """Sleeps for `seconds`; returns True early if LED target changed."""
        if not self._led_wake:
            await asyncio.sleep(seconds)
            return False
        self._led_wake.clear()
        try:
            await asyncio.wait_for(self._led_wake.wait(), timeout=seconds)
            return True
        except asyncio.TimeoutError:
            return False

    async def _maintenance_and_thermal_loop(self):
        """10s closed-loop hardware TSENS thermal/load balancer + timestamp calibration + hourly flash/DB pruning."""
        await asyncio.sleep(8.0)
        # Initial timestamp calibration if clock is already valid
        if time.time() >= VALID_EPOCH_MIN:
            fixed0 = self.db.calibrate_timestamps()
            if fixed0:
                self.db.log_event("info", "clock", f"已自动回溯校准启动早期时间戳 ({fixed0} 条记录)")
                self.forwarder._wake.set()

        while True:
            try:
                now = time.time()
                # 1. 3-channel (NTP / HTTP Date / 4G NITZ) clock sync once after boot & whenever RTC < 2025
                if (now < VALID_EPOCH_MIN or not self._boot_clock_synced) and (now - self._last_clock_sync_try) >= 45:
                    self._last_clock_sync_try = now
                    ok_t, msg_t = await sync_ntp_time()
                    if ok_t and ("已同步" in msg_t or "校准" in msg_t):
                        self._boot_clock_synced = True
                        fixed = self.db.calibrate_timestamps()
                        if fixed > 0:
                            self.db.log_event("info", "clock", f"{msg_t}，已自动回溯校准 {fixed} 条早期时间戳")
                            self.forwarder._wake.set()

                # 2. Closed-loop MSM8916 TSENS Thermal & Load Protection
                sysm = get_system_metrics()
                soc_t = sysm.get("soc_max_temp_c") or sysm.get("cpu_temp_c")
                pmic_stage = int(sysm.get("pmic_temp_stage", 0) or 0)
                total_bps = sum(
                    (v.get("rx_bps", 0) + v.get("tx_bps", 0))
                    for k, v in self._last_speed.items()
                    if k != "lo"
                )

                if (soc_t is not None and soc_t >= 84.0) or pmic_stage >= 1:
                    if self._last_applied_thermal != ("powersave", 400000):
                        apply_cpu_tuning("powersave", 400000)
                        self._last_applied_thermal = ("powersave", 400000)
                    if self.db.get_setting("mobile_data_enabled", False):
                        await self.modem.apply_mobile_data(False)
                    if (now - self._last_thermal_alert_ts) > 900:
                        self._last_thermal_alert_ts = now
                        msg = f"检测到芯片高温 ({soc_t}°C / PMIC Stage {pmic_stage})，已自动降频至 400MHz 并断开高功耗蜂窝数据保护硬件与 SIM 卡！"
                        self.db.log_event("error", "thermal", msg)
                        self.forwarder.enqueue_event("thermal_alert", "温控守护", msg)
                elif self.db.get_setting("smart_thermal_enabled", True):
                    user_gov = self.db.get_setting("cpu_governor", "schedutil") or "schedutil"
                    user_cap = int(self.db.get_setting("cpu_max_freq_khz", 800000) or 800000)
                    if soc_t is not None and soc_t >= 72.0:
                        target = ("powersave", 400000)
                    elif soc_t is not None and soc_t >= 62.0:
                        target = ("schedutil", min(user_cap, 800000))
                    elif total_bps >= 153600:  # >= 150 KB/s active traffic -> boost to 1.0 GHz
                        target = (user_gov, 1000000)
                    else:
                        # Cool 24/7 standby (caps peak spikes at <=800MHz while idling at 200MHz)
                        target = ("schedutil" if user_gov == "performance" else user_gov, min(user_cap, 800000))
                    if target != self._last_applied_thermal:
                        apply_cpu_tuning(target[0], target[1])
                        self._last_applied_thermal = target

                # 3. Hourly DB retention pruning + WAL truncate + tmp/log cache cleanup
                if (now - self._last_prune_ts) >= 3600:
                    self._last_prune_ts = now
                    await asyncio.to_thread(self.db.prune_and_optimize)
                    await clean_system_caches(aggressive_ram=False)
            except Exception as e:
                self.db.log_event("warn", "maintenance", "智能温控/闪存维护循环异常", str(e))
            await asyncio.sleep(10.0)

    async def _traffic_and_heartbeat_loop(self):
        while True:
            try:
                now = time.time()
                cur = read_net_dev_counters()
                # MSM8916 bam-dmux leaves /proc/net/dev wwan0 at 0; read real hardware modem byte counters via QMI WDS
                st_cur = self.modem._last_status or {}
                w_iface = st_cur.get("bearer", {}).get("interface") or "wwan0"
                skip_wwan_delta = False
                if st_cur.get("bearer", {}).get("connected") and cur.get(w_iface, (0, 0)) == (0, 0):
                    qstats = await self.modem.get_qmi_wds_stats()
                    if qstats is not None:
                        cur[w_iface] = qstats
                        if not self._wwan_qmi_initialized:
                            self._wwan_qmi_initialized = True
                            skip_wwan_delta = True
                elif not st_cur.get("bearer", {}).get("connected"):
                    self._wwan_qmi_initialized = False
                dt = max(0.5, now - self._last_net_ts) if self._last_net_ts else 0
                day = datetime.date.today().isoformat()
                iccid = st_cur.get("sim", {}).get("iccid", "") or "unknown"

                for iface, (rx, tx) in cur.items():
                    if iface in self._last_net_counters and dt > 0:
                        if skip_wwan_delta and iface == w_iface:
                            continue
                        prx, ptx = self._last_net_counters[iface]
                        drx = (rx - prx) if rx >= prx else rx
                        dtx = (tx - ptx) if tx >= ptx else tx
                        self._last_speed[iface] = {
                            "rx_bps": round(drx / dt, 1),
                            "tx_bps": round(dtx / dt, 1),
                            "rx_total": rx,
                            "tx_total": tx,
                        }
                        if iface.startswith(("wwan", "rmnet", "ppp")) and (drx or dtx):
                            self.db.add_traffic_delta(day, iccid, iface, drx, dtx)
                self._last_net_counters = cur
                self._last_net_ts = now

                # Check monthly traffic cap
                limit_mb = float(self.db.get_setting("traffic_monthly_limit_mb", 0) or 0)
                if limit_mb > 0 and iccid != "unknown":
                    used_mb = self._get_month_usage_mb(iccid)
                    if used_mb >= limit_mb and self.db.get_setting("mobile_data_enabled", False):
                        if self.db.get_setting("traffic_auto_cut", False):
                            await self.modem.apply_mobile_data(False)
                            self.forwarder.enqueue_event(
                                "quota_alert",
                                "流量守护",
                                f"本月流量已达 {used_mb:.1f} MB（限额 {limit_mb:.0f} MB），已自动断开移动数据！",
                                sim_iccid=iccid,
                                operator=(self.modem._last_status or {}).get("operator_name", ""),
                            )

                # Heartbeat check
                if self.db.get_setting("heartbeat_enabled", False):
                    hrs = max(1, int(self.db.get_setting("heartbeat_interval_hours", 24) or 24))
                    if now - self._last_heartbeat_ts >= hrs * 3600:
                        self._last_heartbeat_ts = now
                        st = self.modem._last_status or {}
                        sysm = get_system_metrics()
                        cpu_str = f"{sysm['cpu_temp_c']}°C" if sysm.get("cpu_temp_c") is not None else f"{sysm.get('cpu_cur_mhz', '--')} MHz"
                        self.forwarder.enqueue_event(
                            "heartbeat",
                            "定时心跳",
                            f"运行正常 | 运营商: {st.get('operator_name','-')} | 信号: {st.get('signal_percent',0)}% | "
                            f"CPU: {cpu_str} | 内存: {sysm.get('mem_pct')}% | 运行: {sysm.get('uptime_sec',0)//3600}h",
                            sim_iccid=st.get("sim", {}).get("iccid", ""),
                            operator=st.get("operator_name", ""),
                        )
            except Exception as e:
                self.db.log_event("warn", "traffic", "流量统计循环异常", str(e))
            await asyncio.sleep(5.0)

    def _get_month_usage_mb(self, iccid: str | None = None) -> float:
        ym = datetime.date.today().strftime("%Y-%m")
        with self.db.conn() as c:
            if iccid:
                r = c.execute(
                    "SELECT COALESCE(SUM(rx_bytes + tx_bytes), 0) FROM traffic_daily WHERE day LIKE ? AND sim_iccid=?",
                    (f"{ym}%", iccid),
                ).fetchone()
            else:
                r = c.execute(
                    "SELECT COALESCE(SUM(rx_bytes + tx_bytes), 0) FROM traffic_daily WHERE day LIKE ?",
                    (f"{ym}%",),
                ).fetchone()
        return round((r[0] or 0) / 1048576.0, 2)

    # ---------------- ROUTES ----------------

    async def handle_index(self, request):
        return web.FileResponse(STATIC_DIR / "index.html")

    async def handle_health(self, request):
        return _json_ok({"time": time.time()})

    async def handle_auth_status(self, request):
        return _json_ok(
            {
                "auth_enabled": bool(self.db.get_setting("web_auth_enabled", True)),
                "logged_in": self._check_auth(request),
                "username": self.db.get_setting("web_username", "admin"),
            }
        )

    async def handle_login(self, request):
        body = await request.json()
        u = str(body.get("username", "")).strip()
        p = str(body.get("password", ""))
        if u != self.db.get_setting("web_username", "admin"):
            return _json_err("用户名或密码错误", status=401)
        stored = self.db.get_setting("web_password_hash", "")
        if not verify_password(p, stored):
            return _json_err("用户名或密码错误", status=401)
        tok = self.db.create_session(u)
        resp = _json_ok({"token": tok, "username": u}, "登录成功")
        resp.set_cookie(COOKIE_NAME, tok, max_age=86400 * 7, httponly=True, samesite="Lax")
        return resp

    async def handle_logout(self, request):
        tok = request.cookies.get(COOKIE_NAME, "")
        if tok:
            self.db.delete_session(tok)
        resp = _json_ok(message="已退出登录")
        resp.del_cookie(COOKIE_NAME)
        return resp

    async def handle_change_password(self, request):
        body = await request.json()
        old_p = str(body.get("old_password", ""))
        new_p = str(body.get("new_password", ""))
        if len(new_p) < 6:
            return _json_err("新密码长度至少 6 位")
        stored = self.db.get_setting("web_password_hash", "")
        if not verify_password(old_p, stored):
            return _json_err("原密码错误", status=400)
        self.db.set_setting("web_password_hash", hash_password(new_p))
        return _json_ok(message="管理密码已修改")

    async def handle_dashboard(self, request):
        modem_st = await self.modem.get_status()
        wifi_st = await self.wifi.get_wifi_status()
        sys_m = get_system_metrics()
        settings = self.db.get_all_settings(redact_secrets=True)
        settings["sim_radio_disabled"] = self.modem.is_sim_radio_disabled()
        with self.db.conn() as c:
            sms_in_cnt = c.execute("SELECT COUNT(*) FROM sms_messages WHERE direction='in'").fetchone()[0]
            call_cnt = c.execute("SELECT COUNT(*) FROM call_logs").fetchone()[0]
            q_pending = c.execute("SELECT COUNT(*) FROM forward_queue WHERE status='pending'").fetchone()[0]
            q_sent = c.execute("SELECT COUNT(*) FROM forward_queue WHERE status='sent'").fetchone()[0]
            q_failed = c.execute("SELECT COUNT(*) FROM forward_queue WHERE status='failed'").fetchone()[0]

        iccid = modem_st.get("sim", {}).get("iccid", "")
        return _json_ok(
            {
                "modem": modem_st,
                "wifi": wifi_st,
                "system": sys_m,
                "led_status": self._current_led_info,
                "speeds": self._last_speed,
                "traffic_month_mb": self._get_month_usage_mb(iccid if iccid else None),
                "counts": {
                    "sms_in": sms_in_cnt,
                    "calls": call_cnt,
                    "queue_pending": q_pending,
                    "queue_sent": q_sent,
                    "queue_failed": q_failed,
                },
                "settings": settings,
            }
        )

    # --- Cellular ---
    async def handle_mobile_data(self, request):
        body = await request.json()
        if not isinstance(body, dict) or not isinstance(body.get("enabled"), bool):
            return _json_err("请明确指定移动数据开关状态")
        ok, msg = await self.modem.apply_mobile_data(body["enabled"])
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_roam_guard(self, request):
        body = await request.json()
        self.db.set_setting("roam_guard_enabled", bool(body.get("enabled", True)))
        if "blocked_iccids" in body and isinstance(body["blocked_iccids"], list):
            self.db.set_setting("roam_guard_blocked_iccids", body["blocked_iccids"])
        await self.modem.enforce_roam_guard()
        return _json_ok(message="漫游保护设置已更新")

    async def handle_preferred_mode(self, request):
        body = await request.json()
        ok, msg = await self.modem.set_preferred_mode(str(body.get("mode", "auto")))
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_scan_operators(self, request):
        ok, res = await self.modem.scan_operators()
        return _json_ok(res) if ok else _json_err(str(res))

    async def handle_register_operator(self, request):
        body = await request.json()
        ok, msg = await self.modem.register_operator(str(body.get("code", "auto")))
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_airplane(self, request):
        body = await request.json()
        if not isinstance(body, dict) or not isinstance(body.get("on"), bool):
            return _json_err("请明确指定飞行模式状态")
        ok, msg = await self.modem.set_airplane_mode(body["on"])
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_sim_power(self, request):
        try:
            body = await request.json()
        except ValueError:
            return _json_err("请明确指定 SIM 开关状态")
        if (not isinstance(body, dict) or ("enabled" in body) == ("disabled" in body)
                or not isinstance(body.get("disabled", body.get("enabled")), bool)):
            return _json_err("请明确指定 SIM 开关状态")
        disabled = body["disabled"] if "disabled" in body else not body["enabled"]
        ok, msg = await self.modem.set_sim_radio_disabled(disabled)
        self._sync_led_indicator(force=True)
        return _json_ok({"sim_radio_disabled": self.modem.is_sim_radio_disabled()}, msg) if ok else _json_err(msg)

    async def handle_modem_reset(self, request):
        try:
            body = await request.json()
        except Exception:
            return _json_err("请明确指定基带复位方式")
        if not isinstance(body, dict) or not isinstance(body.get("hard"), bool):
            return _json_err("请明确指定基带复位方式")
        ok, msg = await self.modem.reset_modem(hard=body["hard"])
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_band_lock(self, request):
        body = await request.json()
        ok, msg = await self.modem.set_lte_bands(str(body.get("preset", "all")))
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_ussd(self, request):
        body = await request.json()
        ok, out = await self.modem.send_ussd(str(body.get("code", "")), bool(body.get("cancel", False)))
        return _json_ok({"output": out}, out) if ok else _json_err(out)

    # --- APNs ---
    async def handle_apn_list(self, request):
        with self.db.conn() as c:
            rows = [dict(r) for r in c.execute("SELECT * FROM apn_profiles ORDER BY is_active DESC, id ASC").fetchall()]
        return _json_ok(rows)

    async def handle_apn_save(self, request):
        b = await request.json()
        aid = b.get("id")
        with self.db.conn() as c:
            if aid:
                c.execute(
                    "UPDATE apn_profiles SET name=?, apn=?, username=?, password=?, ip_type=?, auth_type=?, mcc_mnc=? WHERE id=?",
                    (b["name"], b["apn"], b.get("username", ""), b.get("password", ""), b.get("ip_type", "ipv4v6"), b.get("auth_type", "none"), b.get("mcc_mnc", ""), aid),
                )
            else:
                c.execute(
                    "INSERT INTO apn_profiles(name, apn, username, password, ip_type, auth_type, mcc_mnc, is_active) VALUES(?,?,?,?,?,?,?,0)",
                    (b["name"], b["apn"], b.get("username", ""), b.get("password", ""), b.get("ip_type", "ipv4v6"), b.get("auth_type", "none"), b.get("mcc_mnc", "")),
                )
        return _json_ok(message="APN 已保存")

    async def handle_apn_activate(self, request):
        aid = int(request.match_info["id"])
        with self.db.conn() as c:
            c.execute("UPDATE apn_profiles SET is_active=0")
            c.execute("UPDATE apn_profiles SET is_active=1 WHERE id=?", (aid,))
        if self.db.get_setting("mobile_data_enabled", False):
            ok, msg = await self.modem.apply_mobile_data(True)
            return _json_ok(message=msg) if ok else _json_err(msg)
        return _json_ok(message="已设为默认 APN（开启移动数据时生效）")

    async def handle_apn_delete(self, request):
        aid = int(request.match_info["id"])
        with self.db.conn() as c:
            c.execute("DELETE FROM apn_profiles WHERE id=?", (aid,))
        return _json_ok(message="已删除 APN")

    # --- Traffic ---
    async def handle_traffic(self, request):
        days = int(request.query.get("days", "31"))
        since = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
        with self.db.conn() as c:
            daily = [
                dict(r)
                for r in c.execute(
                    "SELECT day, sim_iccid, iface, rx_bytes, tx_bytes FROM traffic_daily WHERE day >= ? ORDER BY day DESC",
                    (since,),
                ).fetchall()
            ]
        return _json_ok(
            {
                "daily": daily,
                "month_total_mb": self._get_month_usage_mb(),
                "limit_mb": self.db.get_setting("traffic_monthly_limit_mb", 0),
                "auto_cut": self.db.get_setting("traffic_auto_cut", False),
                "speeds": self._last_speed,
            }
        )

    async def handle_traffic_config(self, request):
        b = await request.json()
        self.db.set_settings(
            {
                "traffic_monthly_limit_mb": max(0, float(b.get("limit_mb", 0) or 0)),
                "traffic_auto_cut": bool(b.get("auto_cut", False)),
            }
        )
        return _json_ok(message="流量限额设置已保存")

    # --- SMS ---
    async def handle_sms_list(self, request):
        q = request.query.get("q", "").strip()
        direction = request.query.get("direction", "").strip()
        limit = min(500, int(request.query.get("limit", "100")))
        sql = "SELECT * FROM sms_messages WHERE 1=1"
        params = []
        if direction in ("in", "out"):
            sql += " AND direction=?"
            params.append(direction)
        if q:
            sql += " AND (peer LIKE ? OR body LIKE ?)"
            params += [f"%{q}%", f"%{q}%"]
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        with self.db.conn() as c:
            rows = [dict(r) for r in c.execute(sql, params).fetchall()]
        return _json_ok(rows)

    async def handle_sms_send(self, request):
        b = await request.json()
        ok, msg, sms_id = await self.modem.send_sms(str(b.get("number", "")), str(b.get("text", "")))
        return _json_ok({"id": sms_id}, msg) if ok else _json_err(msg)

    async def handle_sms_sync(self, request):
        cnt = await self.modem.poll_incoming_sms()
        return _json_ok({"new_count": cnt}, f"已同步，新增 {cnt} 条短信")

    async def handle_sms_delete(self, request):
        sid = int(request.match_info["id"])
        with self.db.conn() as c:
            c.execute("DELETE FROM sms_messages WHERE id=?", (sid,))
        return _json_ok(message="已删除")

    # --- Calls ---
    async def handle_calls_list(self, request):
        with self.db.conn() as c:
            rows = [dict(r) for r in c.execute("SELECT * FROM call_logs ORDER BY id DESC LIMIT 200").fetchall()]
        return _json_ok(
            {
                "logs": rows,
                "auto_reject": bool(self.db.get_setting("call_auto_reject", True)),
                "delay_ms": int(self.db.get_setting("call_reject_delay_ms", 500)),
                "whitelist": self.db.get_setting("call_whitelist", []),
            }
        )

    async def handle_calls_config(self, request):
        b = await request.json()
        wl = b.get("whitelist", [])
        if isinstance(wl, str):
            wl = [x.strip() for x in wl.replace(",", "\n").splitlines() if x.strip()]
        self.db.set_settings(
            {
                "call_auto_reject": bool(b.get("auto_reject", True)),
                "call_reject_delay_ms": max(0, min(5000, int(b.get("delay_ms", 500)))),
                "call_whitelist": wl,
            }
        )
        return _json_ok(message="来电拦截配置已更新")

    async def handle_calls_delete(self, request):
        cid = int(request.match_info["id"])
        with self.db.conn() as c:
            c.execute("DELETE FROM call_logs WHERE id=?", (cid,))
        return _json_ok(message="已删除通话记录")

    # --- Forwarding ---
    async def handle_channels_list(self, request):
        with self.db.conn() as c:
            rows = []
            for r in c.execute("SELECT * FROM forward_channels ORDER BY id ASC").fetchall():
                d = dict(r)
                d["config"] = json.loads(d.pop("config_json", "{}"))
                rows.append(d)
        return _json_ok(rows)

    async def handle_channels_save(self, request):
        b = await request.json()
        cid = b.get("id")
        now = time.time()
        cfg_json = json.dumps(b.get("config", {}), ensure_ascii=False)
        with self.db.conn() as c:
            if cid:
                c.execute(
                    "UPDATE forward_channels SET name=?, channel_type=?, enabled=?, config_json=?, updated_at=? WHERE id=?",
                    (b["name"], b["channel_type"], int(bool(b.get("enabled", True))), cfg_json, now, cid),
                )
            else:
                cur = c.execute(
                    "INSERT INTO forward_channels(name, channel_type, enabled, config_json, created_at, updated_at) VALUES(?,?,?,?,?,?)",
                    (b["name"], b["channel_type"], int(bool(b.get("enabled", True))), cfg_json, now, now),
                )
                cid = cur.lastrowid
        return _json_ok({"id": cid}, "转发通道已保存")

    async def handle_channels_delete(self, request):
        cid = int(request.match_info["id"])
        with self.db.conn() as c:
            c.execute("DELETE FROM forward_channels WHERE id=?", (cid,))
        return _json_ok(message="转发通道已删除")

    async def handle_channels_test(self, request):
        cid = int(request.match_info["id"])
        ok, msg = await self.forwarder.test_channel(cid)
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_rules_list(self, request):
        with self.db.conn() as c:
            rows = []
            for r in c.execute("SELECT * FROM forward_rules ORDER BY priority ASC, id ASC").fetchall():
                d = dict(r)
                d["event_types"] = json.loads(d["event_types"])
                d["channel_ids"] = json.loads(d["channel_ids"])
                rows.append(d)
        return _json_ok(rows)

    async def handle_rules_save(self, request):
        b = await request.json()
        rid = b.get("id")
        et = json.dumps(b.get("event_types", ["sms_in", "call_in"]), ensure_ascii=False)
        ch = json.dumps(b.get("channel_ids", []), ensure_ascii=False)
        with self.db.conn() as c:
            if rid:
                c.execute(
                    """UPDATE forward_rules SET name=?, enabled=?, event_types=?, channel_ids=?,
                    sender_filter=?, include_keywords=?, exclude_keywords=?, title_template=?, body_template=?, priority=? WHERE id=?""",
                    (
                        b["name"], int(bool(b.get("enabled", True))), et, ch,
                        b.get("sender_filter", ""), b.get("include_keywords", ""), b.get("exclude_keywords", ""),
                        b.get("title_template", ""), b.get("body_template", ""), int(b.get("priority", 100)), rid,
                    ),
                )
            else:
                c.execute(
                    """INSERT INTO forward_rules(name, enabled, event_types, channel_ids, sender_filter,
                    include_keywords, exclude_keywords, title_template, body_template, priority, created_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        b["name"], int(bool(b.get("enabled", True))), et, ch,
                        b.get("sender_filter", ""), b.get("include_keywords", ""), b.get("exclude_keywords", ""),
                        b.get("title_template", ""), b.get("body_template", ""), int(b.get("priority", 100)), time.time(),
                    ),
                )
        return _json_ok(message="转发规则已保存")

    async def handle_rules_delete(self, request):
        rid = int(request.match_info["id"])
        with self.db.conn() as c:
            c.execute("DELETE FROM forward_rules WHERE id=?", (rid,))
        return _json_ok(message="转发规则已删除")

    async def handle_queue_list(self, request):
        with self.db.conn() as c:
            rows = [
                dict(r)
                for r in c.execute(
                    """SELECT q.*, ch.name AS channel_name, ch.channel_type
                    FROM forward_queue q LEFT JOIN forward_channels ch ON q.channel_id=ch.id
                    ORDER BY q.id DESC LIMIT 100"""
                ).fetchall()
            ]
        return _json_ok(rows)

    async def handle_queue_retry(self, request):
        qid = int(request.match_info["id"])
        with self.db.conn() as c:
            c.execute("UPDATE forward_queue SET status='pending', attempts=0, next_retry_at=? WHERE id=?", (time.time(), qid))
        self.forwarder._wake.set()
        return _json_ok(message="已重新加入发送队列")

    # --- eUICC / eSIM ---
    async def handle_euicc_status(self, request):
        res = await self.modem.euicc_get_all()
        return _json_ok(res)

    async def handle_euicc_enable(self, request):
        b = await request.json()
        ok, msg = await self.modem.euicc_enable_profile(str(b.get("iccid", "")), bool(b.get("refresh_modem", True)))
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_euicc_disable(self, request):
        b = await request.json()
        ok, msg = await self.modem.euicc_disable_profile(str(b.get("iccid", "")))
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_euicc_nickname(self, request):
        b = await request.json()
        ok, msg = await self.modem.euicc_set_nickname(str(b.get("iccid", "")), str(b.get("nickname", "")))
        return _json_ok(message=msg) if ok else _json_err(msg)

    # --- WiFi & Network ---
    async def handle_wifi_status(self, request):
        return _json_ok(await self.wifi.get_wifi_status())

    async def handle_wifi_scan(self, request):
        ok, res = await self.wifi.scan_wifi()
        return _json_ok(res) if ok else _json_err(str(res))

    async def handle_wifi_connect(self, request):
        b = await request.json()
        ok, msg = await self.wifi.connect_upstream_wifi(str(b.get("ssid", "")), str(b.get("password", "")))
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_wifi_forget(self, request):
        b = await request.json()
        ok, msg = await self.wifi.forget_upstream_wifi(str(b.get("name", "")))
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_wifi_ap_save(self, request):
        b = await request.json()
        ok, msg = await self.wifi.update_ap_settings(
            str(b.get("ap_ssid", "")),
            str(b.get("ap_password", "")),
            int(b.get("ap_channel", 11)),
            bool(b.get("ap_hidden", False)),
            str(b.get("network_mode", "ap_sta")),
        )
        return _json_ok(message=msg) if ok else _json_err(msg)

    # --- System & Geek Tools ---
    async def handle_system_runtime(self, request):
        """Returns upcoming scheduled jobs within next N hours + live tasks + services + top processes."""
        try:
            hours = max(1, min(72, int(request.query.get("hours", "24") or 24)))
        except Exception:
            hours = 24
        proc_info = await asyncio.to_thread(get_runtime_services_and_procs)
        upcoming = self._build_upcoming_schedule(hours=hours)
        active_tasks = [
            {"id": "agent", "name": "AI Agent (Codex)", "running": bool(self.agent._busy), "detail": "工具执行中" if self.agent._busy else "空闲 (0 MB)"},
            {"id": "subclean", "name": "代理订阅清洗 (Mihomo)", "running": bool(self.subclean._running), "detail": self.subclean.progress.get("message", "空闲") if self.subclean._running else "按需待命 (0 MB)"},
            {"id": "checkin", "name": "B站 / 贴吧自动签到", "running": bool(self.checkin._running), "detail": self.checkin.progress.get("message", "空闲") if self.checkin._running else "空闲"},
            {"id": "market", "name": "行情与 SGOV 监控", "running": bool(self.market._running), "detail": "拉取中" if self.market._running else "空闲"},
            {"id": "news", "name": "AI 科技前沿简报", "running": bool(self.news._running), "detail": "采集摘要中" if self.news._running else "空闲"},
        ]
        return _json_ok({
            "hours": hours,
            "now_str": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "upcoming": upcoming,
            "active_tasks": active_tasks,
            **proc_info,
        })

    async def handle_system_service(self, request):
        b = await request.json()
        ok, msg = await control_system_service(str(b.get("unit", "")), str(b.get("action", "restart")))
        return _json_ok(message=msg) if ok else _json_err(msg)

    def _build_upcoming_schedule(self, hours: int = 24) -> list[dict]:
        """Builds chronologically sorted preview of all scripts/jobs scheduled in the next `hours`."""
        from sub_cleaner import _is_on_cellular_or_hotspot

        now_dt = datetime.datetime.now()
        now_ts = now_dt.timestamp()
        horizon_ts = now_ts + hours * 3600
        on_cell, _ = _is_on_cellular_or_hotspot()
        items: list[dict] = []

        def _fmt_cd(sec: float) -> str:
            s = max(0, int(sec))
            h, rem = divmod(s, 3600)
            m = rem // 60
            if h >= 24:
                return f"{h // 24}天 {h % 24}小时后"
            if h > 0:
                return f"{h}小时 {m}分后"
            if m > 0:
                return f"{m}分钟后"
            return "即将执行"

        def _fmt_when(dt: datetime.datetime) -> str:
            d_diff = (dt.date() - now_dt.date()).days
            prefix = "今天" if d_diff == 0 else ("明天" if d_diff == 1 else dt.strftime("%m-%d"))
            return f"{prefix} {dt.strftime('%H:%M')}"

        def _add_daily_hm(task_id: str, name: str, cat: str, hm_str: str, last_day: str, skip_cell: bool, running: bool = False):
            try:
                hh, mm = [int(x) for x in str(hm_str).strip().split(":", 1)]
            except Exception:
                return
            for day_off in (0, 1, 2, 3):
                cand = (now_dt + datetime.timedelta(days=day_off)).replace(hour=hh, minute=mm, second=0, microsecond=0)
                ts = cand.timestamp()
                if day_off == 0 and last_day == now_dt.strftime("%Y-%m-%d"):
                    continue
                if now_ts - 60 <= ts <= horizon_ts:
                    items.append({
                        "id": task_id,
                        "name": name,
                        "category": cat,
                        "next_ts": ts,
                        "next_str": _fmt_when(cand),
                        "countdown": "执行中" if running else _fmt_cd(ts - now_ts),
                        "muted": bool(skip_cell and on_cell),
                        "running": running,
                    })
                    break

        # 1. Sub-Cleaner multi-slot hours (runs at :05)
        if self.db.get_setting("subclean_enabled", True):
            hrs = sorted({int(x) for x in (self.db.get_setting("subclean_schedule_hours", [8, 11, 14, 17, 20, 22]) or []) if 0 <= int(x) <= 23})
            skip_c = bool(self.db.get_setting("subclean_skip_on_cellular", True))
            added_sc = 0
            for day_off in (0, 1, 2, 3):
                for hh in hrs:
                    cand = (now_dt + datetime.timedelta(days=day_off)).replace(hour=hh, minute=5, second=0, microsecond=0)
                    slot = cand.strftime("%Y-%m-%d-%H")
                    if slot == self._last_subclean_slot:
                        continue
                    ts = cand.timestamp()
                    if now_ts - 60 <= ts <= horizon_ts:
                        items.append({
                            "id": f"subclean_{slot}",
                            "name": "多机场代理订阅清洗 + Gist 同步",
                            "category": "subclean",
                            "next_ts": ts,
                            "next_str": _fmt_when(cand),
                            "countdown": "执行中" if (self.subclean._running and added_sc == 0) else _fmt_cd(ts - now_ts),
                            "muted": bool(skip_c and on_cell),
                            "running": bool(self.subclean._running and added_sc == 0),
                        })
                        added_sc += 1
                        if added_sc >= 4:
                            break
                if added_sc >= 4:
                    break

        # 2. Tieba & Bilibili daily check-ins
        ck_skip = bool(self.db.get_setting("checkin_skip_on_cellular", True))
        if self.db.get_setting("tieba_enabled", True) and self.db.get_setting("tieba_bduss", ""):
            _add_daily_hm("tieba", "百度贴吧全吧签到 (TiebaLite)", "checkin", self.db.get_setting("tieba_schedule_time", "07:30"), self._last_tieba_day, ck_skip, self.checkin._running)
        if self.db.get_setting("bili_enabled", True) and self.db.get_setting("bili_sessdata", ""):
            _add_daily_hm("bili", "Bilibili 每日 65 经验 + 漫画签到", "checkin", self.db.get_setting("bili_schedule_time", "07:35"), self._last_bili_day, ck_skip, self.checkin._running)

        # 3. Market daily report + silent price/SGOV alert check + AI Frontier News
        intel_skip = bool(self.db.get_setting("intel_skip_on_cellular", True))
        if self.db.get_setting("market_enabled", True):
            _add_daily_hm("market", "每日行情简报与走势推送 (QQQM/SPYM/BTC/ETH)", "market", self.db.get_setting("market_schedule_time", "08:10"), self._last_market_day, intel_skip, self.market._running)
            iv_min = max(10, int(self.db.get_setting("market_alert_interval_min", 30) or 30))
            next_al = max(now_ts + 30, (self._last_market_alert_ts or now_ts) + iv_min * 60)
            if next_al <= horizon_ts:
                dt_al = datetime.datetime.fromtimestamp(next_al)
                items.append({
                    "id": "market_alert",
                    "name": f"行情价格报警 & SGOV 除息静默轮询 (每 {iv_min} 分)",
                    "category": "market",
                    "next_ts": next_al,
                    "next_str": _fmt_when(dt_al),
                    "countdown": _fmt_cd(next_al - now_ts),
                    "muted": bool(intel_skip and on_cell),
                    "running": False,
                })
        if self.db.get_setting("news_enabled", True):
            wd = int(self.db.get_setting("news_window_days", 1) or 1)
            _add_daily_hm("news", f"AI 科技前沿简报 ({'今日24h' if wd == 1 else '近3天'}摘要)", "news", self.db.get_setting("news_schedule_time", "08:15"), self._last_news_day, intel_skip, self.news._running)

        # 4. Hourly DB/flash pruning & optional heartbeat
        next_prune = max(now_ts + 60, (self._last_prune_ts or now_ts) + 3600)
        if next_prune <= horizon_ts:
            dt_p = datetime.datetime.fromtimestamp(next_prune)
            items.append({
                "id": "prune",
                "name": "SQLite 历史定量裁剪 & 闪存免磨损优化",
                "category": "system",
                "next_ts": next_prune,
                "next_str": _fmt_when(dt_p),
                "countdown": _fmt_cd(next_prune - now_ts),
                "muted": False,
                "running": False,
            })

        if self.db.get_setting("heartbeat_enabled", False):
            hb_h = max(1, int(self.db.get_setting("heartbeat_interval_hours", 24) or 24))
            next_hb = max(now_ts + 60, (self._last_heartbeat_ts or now_ts) + hb_h * 3600)
            if next_hb <= horizon_ts:
                dt_hb = datetime.datetime.fromtimestamp(next_hb)
                items.append({
                    "id": "heartbeat",
                    "name": f"定时设备保活心跳通知 (每 {hb_h} 小时)",
                    "category": "system",
                    "next_ts": next_hb,
                    "next_str": _fmt_when(dt_hb),
                    "countdown": _fmt_cd(next_hb - now_ts),
                    "muted": False,
                    "running": False,
                })

        # 5. Auto-reboot cron & any user /etc/cron.d/ufi-* simple daily/weekly entries
        reb_cron = str(self.db.get_setting("auto_reboot_cron", "") or "").strip()
        if reb_cron:
            parts = reb_cron.split()
            if len(parts) == 5 and parts[0].isdigit() and parts[1].isdigit():
                mm_c, hh_c = int(parts[0]), int(parts[1])
                dow_c = parts[4]
                for day_off in range(0, 4):
                    cand = (now_dt + datetime.timedelta(days=day_off)).replace(hour=hh_c, minute=mm_c, second=0, microsecond=0)
                    # Python weekday Mon=0..Sun=6; cron Sun=0/7, Mon=1..Sat=6
                    cron_dow = (cand.weekday() + 1) % 7
                    if dow_c != "*" and str(cron_dow) not in dow_c.split(",") and not (cron_dow == 0 and "7" in dow_c.split(",")):
                        continue
                    ts = cand.timestamp()
                    if now_ts <= ts <= horizon_ts:
                        items.append({
                            "id": "auto_reboot",
                            "name": f"系统定时计划重启 ({reb_cron})",
                            "category": "system",
                            "next_ts": ts,
                            "next_str": _fmt_when(cand),
                            "countdown": _fmt_cd(ts - now_ts),
                            "muted": False,
                            "running": False,
                        })
                        break

        items.sort(key=lambda x: x["next_ts"])
        return items

    async def handle_system_settings(self, request):
        b = await request.json()
        allowed = [
            "device_name", "sms_auto_delete_modem", "sms_dedup_seconds",
            "sms_max_keep", "call_max_keep", "queue_max_keep", "events_max_keep", "traffic_keep_days",
            "smart_thermal_enabled", "watchdog_enabled",
            "boot_notify_enabled", "heartbeat_enabled", "heartbeat_interval_hours",
            "cpu_governor", "cpu_max_freq_khz", "led_mode",
            "led_night_off_enabled", "led_night_start", "led_night_end",
            "auto_reboot_cron", "lpac_apdu_driver", "web_auth_enabled",
        ]
        updates = {k: b[k] for k in allowed if k in b}
        if "auto_reboot_cron" in updates:
            ok_c, msg_c = await set_auto_reboot_cron(str(updates["auto_reboot_cron"]))
            if not ok_c:
                return _json_err(msg_c)
        self.db.set_settings(updates)
        if "cpu_governor" in updates or "cpu_max_freq_khz" in updates or "smart_thermal_enabled" in updates:
            self._last_applied_thermal = None
            apply_cpu_tuning(
                updates.get("cpu_governor", self.db.get_setting("cpu_governor", "schedutil")),
                updates.get("cpu_max_freq_khz", self.db.get_setting("cpu_max_freq_khz", 800000)),
            )
        if any(k in updates for k in ("led_mode", "led_night_off_enabled", "led_night_start", "led_night_end")):
            self._led_test_until = 0.0
            self._sync_led_indicator(force=True)
        return _json_ok(message="系统设置已生效")

    async def handle_led_test(self, request):
        b = await request.json()
        color = str(b.get("color", "green")).strip().lower()
        pattern = str(b.get("pattern", "solid")).strip().lower()
        dur = max(3, min(30, int(b.get("seconds", 8) or 8)))
        if pattern == "fast_blink":
            d_on, d_off = 140, 140
        elif pattern == "slow_blink":
            d_on, d_off = 700, 700
        elif pattern == "beacon":
            d_on, d_off = 80, 1920
        elif pattern == "alt_rb":
            d_on, d_off = 380, 380
        else:
            d_on = int(b.get("delay_on", 400) or 400)
            d_off = int(b.get("delay_off", 400) or 400)
        self._led_test_until = time.time() + dur
        self._last_led_tuple = None
        self._led_target = (color, pattern, d_on, d_off)
        apply_rgb_led(color, pattern, delay_on=d_on, delay_off=d_off)
        if self._led_wake:
            self._led_wake.set()
        return _json_ok(
            {"color": color, "pattern": pattern, "seconds": dur},
            f"已试灯 {color} ({pattern}) {dur} 秒，随后自动恢复状态指示",
        )

    async def handle_maintenance(self, request):
        ok_t, msg_t = await sync_ntp_time()
        db_stats = await asyncio.to_thread(self.db.prune_and_optimize)
        cache_stats = await clean_system_caches(aggressive_ram=True)
        summary = (
            f"缓存清理完成：释放闪存 {cache_stats['freed_disk_kb']} KB，"
            f"数据库 {db_stats['db_size_kb']} KB（校准时间戳 {db_stats['calibrated']} 条），"
            f"当前可用内存 {cache_stats['mem_avail_mb']} MB"
        )
        self.db.log_event("info", "maintenance", summary)
        return _json_ok({"time_sync": msg_t, "db": db_stats, "cache": cache_stats}, summary)

    async def handle_shell_exec(self, request):
        b = await request.json()
        cmd = str(b.get("cmd", ""))
        cwd = str(b.get("cwd", "/root"))
        timeout = int(b.get("timeout", 30) or 30)
        res = await exec_shell_command(cmd, cwd=cwd, timeout=timeout)
        return _json_ok(res, "ok" if res["ok"] else f"exit {res['exit_code']}")

    async def handle_file_manage(self, request):
        b = await request.json()
        ok, res = await asyncio.to_thread(
            manage_file_sync,
            str(b.get("action", "read")),
            str(b.get("path", "")),
            str(b.get("content", "")),
            str(b.get("encoding", "utf-8")),
            b.get("mode"),
        )
        return _json_ok(res) if ok else _json_err(str(res))

    async def handle_ntp_sync(self, request):
        ok, msg = await sync_ntp_time()
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_diag(self, request):
        b = await request.json()
        ok, out = await run_diagnostic(str(b.get("action", "")), str(b.get("target", "")))
        return _json_ok({"output": out, "success": ok})

    async def handle_events(self, request):
        with self.db.conn() as c:
            rows = [dict(r) for r in c.execute("SELECT * FROM system_events ORDER BY id DESC LIMIT 100").fetchall()]
        return _json_ok(rows)

    async def handle_reboot(self, request):
        b = await request.json()
        mode = str(b.get("mode", "normal"))
        asyncio.create_task(trigger_reboot(mode))
        return _json_ok(message="正在重启至 Fastboot 救砖模式..." if mode == "bootloader" else "设备正在重启...")

    async def handle_backup_export(self, request):
        with self.db.conn() as c:
            data = {
                "exported_at": datetime.datetime.now().isoformat(),
                "settings": self.db.get_all_settings(redact_secrets=True),
                "apn_profiles": [dict(r) for r in c.execute("SELECT * FROM apn_profiles").fetchall()],
                "forward_channels": [dict(r) for r in c.execute("SELECT * FROM forward_channels").fetchall()],
                "forward_rules": [dict(r) for r in c.execute("SELECT * FROM forward_rules").fetchall()],
            }
        return web.json_response(
            data,
            headers={"Content-Disposition": 'attachment; filename="ufi-manager-backup.json"'},
        )

    async def _subclean_and_dns_loop(self):
        """Background staggered scheduler for Proxy Sub-Cleaner + AdGuard self-rewrite sync."""
        await asyncio.sleep(20)
        try:
            await self.dns.sync_self_rewrites()
        except Exception:
            pass
        while True:
            try:
                now = time.time()
                if now >= VALID_EPOCH_MIN:
                    dt = datetime.datetime.now()
                    today_str = dt.strftime("%Y-%m-%d")
                    cur_hm = dt.strftime("%H:%M")

                    # 1. Staggered Sub-Cleaner schedule
                    if self.db.get_setting("subclean_enabled", True):
                        hours = self.db.get_setting("subclean_schedule_hours", [8, 11, 14, 17, 20, 22]) or []
                        slot = dt.strftime("%Y-%m-%d-%H")
                        if dt.hour in hours and dt.minute >= 5 and slot != self._last_subclean_slot:
                            self._last_subclean_slot = slot
                            if not self.subclean._running:
                                self.subclean.start_run_async(trigger_type="scheduled", force=False)

                    # 2. Once-daily Baidu Tieba check-in (default 07:30)
                    tieba_t = str(self.db.get_setting("tieba_schedule_time", "07:30") or "07:30")
                    if (
                        self.db.get_setting("tieba_enabled", True)
                        and self.db.get_setting("tieba_bduss", "")
                        and cur_hm >= tieba_t
                        and self._last_tieba_day != today_str
                        and not self.checkin._running
                    ):
                        self._last_tieba_day = today_str
                        self.checkin.start_run_async(target="tieba", trigger_type="scheduled", force=False)

                    # 3. Once-daily Bilibili 65-EXP check-in (default 07:35)
                    bili_t = str(self.db.get_setting("bili_schedule_time", "07:35") or "07:35")
                    if (
                        self.db.get_setting("bili_enabled", True)
                        and self.db.get_setting("bili_sessdata", "")
                        and cur_hm >= bili_t
                        and self._last_bili_day != today_str
                        and not self.checkin._running
                    ):
                        self._last_bili_day = today_str
                        self.checkin.start_run_async(target="bili", trigger_type="scheduled", force=False)

                    # 4. Once-daily Market Trend Report + Chart Email (default 08:10)
                    mkt_t = str(self.db.get_setting("market_schedule_time", "08:10") or "08:10")
                    if (
                        self.db.get_setting("market_enabled", True)
                        and cur_hm >= mkt_t
                        and self._last_market_day != today_str
                        and not self.market._running
                    ):
                        self._last_market_day = today_str
                        self._last_market_alert_ts = now
                        asyncio.create_task(self.market.run(trigger_type="scheduled", send_report=True, alerts_only=False))

                    # 5. Periodic Market Price & SGOV Ex-Div Alert Check (silent unless triggered)
                    alert_iv_sec = max(600, int(self.db.get_setting("market_alert_interval_min", 30) or 30) * 60)
                    if (
                        self.db.get_setting("market_enabled", True)
                        and (now - self._last_market_alert_ts) >= alert_iv_sec
                        and not self.market._running
                    ):
                        self._last_market_alert_ts = now
                        asyncio.create_task(self.market.run(trigger_type="scheduled", send_report=False, alerts_only=True))

                    # 6. Once-daily AI & Tech Frontier News Brief (default 08:15)
                    news_t = str(self.db.get_setting("news_schedule_time", "08:15") or "08:15")
                    if (
                        self.db.get_setting("news_enabled", True)
                        and cur_hm >= news_t
                        and self._last_news_day != today_str
                        and not self.news._running
                    ):
                        self._last_news_day = today_str
                        asyncio.create_task(self.news.run(trigger_type="scheduled", send_email=True))

                await self.dns.sync_self_rewrites()
            except Exception as e:
                self.db.log_event("warn", "subclean", "定时调度轮询异常", str(e))
            await asyncio.sleep(180)

    # -------- AdGuard Home DNS Endpoints --------
    async def handle_dns_status(self, request):
        return _json_ok(await self.dns.get_status())

    async def handle_dns_service(self, request):
        b = await request.json()
        ok, msg = await self.dns.enable_service(bool(b.get("enabled", True)))
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_dns_protection(self, request):
        b = await request.json()
        ok, msg = await self.dns.set_protection(bool(b.get("enabled", True)))
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_dns_upstream(self, request):
        b = await request.json()
        ok, msg = await self.dns.save_upstream(b)
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_dns_filters(self, request):
        b = await request.json()
        ok, msg = await self.dns.manage_filter(
            str(b.get("action", "add")),
            str(b.get("name", "")),
            str(b.get("url", "")),
            bool(b.get("enabled", True)),
        )
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_dns_filters_refresh(self, request):
        ok, msg = await self.dns.refresh_filters(proxy_provider=self.subclean.temp_proxy_context)
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_dns_rewrites(self, request):
        b = await request.json()
        ok, msg = await self.dns.manage_rewrite(
            str(b.get("action", "add")),
            str(b.get("domain", "")),
            str(b.get("answer", "")),
        )
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_dns_user_rules(self, request):
        b = await request.json()
        ok, msg = await self.dns.save_user_rules(str(b.get("rules", "")))
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_dns_test(self, request):
        b = await request.json()
        res = await self.dns.test_query(str(b.get("domain", "ad.doubleclick.net")))
        return _json_ok(res) if res.get("ok") else _json_err(res.get("error", "DNS 测试失败"))

    async def handle_dns_mirror(self, request):
        fname = os.path.basename(request.match_info["fname"])
        fpath = os.path.join(AGH_MIRROR_DIR, fname)
        if not os.path.isfile(fpath):
            return web.Response(status=404, text="not found")
        return web.FileResponse(fpath, headers={"Content-Type": "text/plain; charset=utf-8"})

    # -------- Proxy Subscription Cleaner Endpoints --------
    async def handle_subclean_status(self, request):
        return _json_ok(self.subclean.get_status())

    async def handle_subclean_sub_save(self, request):
        b = await request.json()
        try:
            sid = self.subclean.save_sub(b)
            return _json_ok({"id": sid}, "订阅源已保存")
        except Exception as e:
            return _json_err(str(e))

    async def handle_subclean_sub_delete(self, request):
        self.subclean.delete_sub(int(request.match_info["id"]))
        return _json_ok(message="已删除订阅源")

    async def handle_subclean_config(self, request):
        b = await request.json()
        self.subclean.save_config(b)
        return _json_ok(message="清洗策略与 Gist 同步配置已保存")

    async def handle_subclean_run(self, request):
        b = {}
        try:
            b = await request.json()
        except Exception:
            pass
        ok, msg = self.subclean.start_run_async(trigger_type="manual", force=bool(b.get("force", True)))
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_subclean_log(self, request):
        rid = request.query.get("run_id")
        return _json_ok(self.subclean.get_run_log(int(rid) if (rid and rid.isdigit()) else None))

    async def handle_subclean_yaml(self, request):
        req_tok = (self.db.get_setting("subclean_local_token", "") or "").strip()
        if req_tok and request.query.get("token", "") != req_tok:
            return web.Response(status=403, text="Forbidden: invalid token")
        if not os.path.exists(CLEAN_YAML_PATH):
            return web.Response(status=404, text="# clean.yaml not generated yet; run Sub-Cleaner first.\n")
        subs = [s for s in self.subclean.list_subs(redact_url=False) if s["enabled"]]
        up = sum(int(s.get("upload_bytes") or 0) for s in subs)
        dn = sum(int(s.get("download_bytes") or 0) for s in subs)
        tot = sum(int(s.get("total_bytes") or 0) for s in subs)
        headers = {
            "Content-Type": "text/yaml; charset=utf-8",
            "Content-Disposition": 'inline; filename="UFI-410-Clean.yaml"',
            "Profile-Update-Interval": "3",
            "Cache-Control": "no-cache, no-store, must-revalidate",
        }
        if tot > 0:
            headers["Subscription-Userinfo"] = f"upload={up}; download={dn}; total={tot}; expire=0"
        return web.FileResponse(CLEAN_YAML_PATH, headers=headers)

    # -------- Daily Auto Check-in (Bilibili + Baidu Tieba) Endpoints --------
    async def handle_checkin_status(self, request):
        return _json_ok(self.checkin.get_status())

    async def handle_checkin_config(self, request):
        b = await request.json()
        self.checkin.save_config(b)
        return _json_ok(message="每日签到凭据与策略已安全保存")

    async def handle_checkin_run(self, request):
        b = {}
        try:
            b = await request.json()
        except Exception:
            pass
        target = str(b.get("target", "all"))
        ok, msg = self.checkin.start_run_async(target=target, trigger_type="manual", force=bool(b.get("force", True)))
        return _json_ok(message=msg) if ok else _json_err(msg)

    async def handle_checkin_log(self, request):
        rid = request.query.get("run_id")
        return _json_ok(self.checkin.get_run_log(int(rid) if (rid and rid.isdigit()) else None))

    # -------- Lightweight AI Agent & Provider Endpoints --------
    async def handle_agent_status(self, request):
        sid = request.query.get("session", "default") or "default"
        return _json_ok(self.agent.get_status(session_id=sid))

    async def handle_agent_prefs(self, request):
        b = await request.json()
        self.agent.save_agent_prefs(b)
        return _json_ok(message="AI Agent 模型与推理配置已保存")

    async def handle_agent_provider_save(self, request):
        b = await request.json()
        try:
            pid = self.agent.save_provider(b)
            return _json_ok({"id": pid}, "AI 服务商配置已保存")
        except Exception as e:
            return _json_err(str(e))

    async def handle_agent_provider_delete(self, request):
        self.agent.delete_provider(int(request.match_info["id"]))
        return _json_ok(message="已删除 AI 服务商")

    async def handle_agent_provider_models(self, request):
        pid = int(request.match_info["id"])
        ok, res = await self.agent.fetch_provider_models(pid)
        return _json_ok({"models": res}, f"已拉取 {len(res)} 个可用模型") if ok else _json_err(str(res))

    async def handle_agent_chat(self, request):
        b = await request.json()
        try:
            res = await self.agent.chat(
                user_text=str(b.get("message") or ""),
                session_id=str(b.get("session") or "default"),
                provider_id=int(b["provider_id"]) if b.get("provider_id") else None,
                model=str(b.get("model") or "").strip() or None,
                reasoning_effort=str(b.get("reasoning_effort") or "").strip() or None,
            )
            return _json_ok(res, "ok")
        except Exception as e:
            return _json_err(str(e))

    async def handle_agent_compact(self, request):
        b = {}
        try:
            b = await request.json()
        except Exception:
            pass
        try:
            res = await self.agent.compact_session(
                session_id=str(b.get("session") or "default"),
                provider_id=int(b["provider_id"]) if b.get("provider_id") else None,
                model=str(b.get("model") or "").strip() or None,
            )
            return _json_ok(res, res.get("message", "已压缩"))
        except Exception as e:
            return _json_err(str(e))

    async def handle_agent_reset(self, request):
        b = {}
        try:
            b = await request.json()
        except Exception:
            pass
        self.agent.reset_session(str(b.get("session") or "default"))
        return _json_ok(message="已清空 AI Agent 对话记录")

    async def handle_agent_rollback(self, request):
        ok, msg = await self.agent.rollback_last_snapshot()
        return _json_ok(message=msg) if ok else _json_err(msg)

    # -------- Market Monitor & Chart Endpoints --------
    async def handle_market_status(self, request):
        return _json_ok(self.market.get_status())

    async def handle_market_config(self, request):
        b = await request.json()
        try:
            self.market.save_schedule_settings(b)
            return _json_ok(message="行情监控与提醒配置已保存")
        except Exception as e:
            return _json_err(str(e))

    async def handle_market_run(self, request):
        b = {}
        try:
            b = await request.json()
        except Exception:
            pass
        res = await self.market.run(
            trigger_type="manual",
            send_report=bool(b.get("send_report", True)),
            alerts_only=bool(b.get("alerts_only", False)),
            force=True,
        )
        return _json_ok(res, res.get("summary", "行情更新完成")) if res.get("ok") else _json_err(res.get("message", "行情更新失败"))

    async def handle_market_chart(self, request):
        if not os.path.isfile(MARKET_CHART_PATH):
            return web.Response(status=404, text="chart not generated yet")
        return web.FileResponse(
            MARKET_CHART_PATH,
            headers={"Content-Type": "image/png", "Cache-Control": "no-cache, no-store, must-revalidate"},
        )

    # -------- AI Frontier News Brief Endpoints --------
    async def handle_news_status(self, request):
        return _json_ok(self.news.get_status())

    async def handle_news_config(self, request):
        b = await request.json()
        try:
            self.news.save_settings(b)
            return _json_ok(message="AI 科技前沿简报配置已保存")
        except Exception as e:
            return _json_err(str(e))

    async def handle_news_run(self, request):
        b = {}
        try:
            b = await request.json()
        except Exception:
            pass
        wd = int(b["window_days"]) if b.get("window_days") else None
        res = await self.news.run(
            trigger_type="manual",
            window_days=wd,
            send_email=bool(b.get("send_email", True)),
            force=True,
        )
        return _json_ok(res, res.get("summary", "AI 简报已生成")) if res.get("ok") else _json_err(res.get("message", "AI 简报生成失败"))

    def build_app(self) -> web.Application:
        app = web.Application(middlewares=[self.auth_middleware])
        app.on_startup.append(self.start_background)
        app.on_cleanup.append(self.stop_background)

        app.router.add_get("/", self.handle_index)
        app.router.add_get("/api/health", self.handle_health)
        app.router.add_get("/api/auth/status", self.handle_auth_status)
        app.router.add_post("/api/auth/login", self.handle_login)
        app.router.add_post("/api/auth/logout", self.handle_logout)
        app.router.add_post("/api/auth/password", self.handle_change_password)

        app.router.add_get("/api/dashboard", self.handle_dashboard)

        app.router.add_post("/api/cellular/data", self.handle_mobile_data)
        app.router.add_post("/api/cellular/roam-guard", self.handle_roam_guard)
        app.router.add_post("/api/cellular/mode", self.handle_preferred_mode)
        app.router.add_post("/api/cellular/scan", self.handle_scan_operators)
        app.router.add_post("/api/cellular/register", self.handle_register_operator)
        app.router.add_post("/api/cellular/airplane", self.handle_airplane)
        app.router.add_post("/api/cellular/sim-power", self.handle_sim_power)
        app.router.add_post("/api/cellular/reset", self.handle_modem_reset)
        app.router.add_post("/api/cellular/bands", self.handle_band_lock)
        app.router.add_post("/api/cellular/ussd", self.handle_ussd)

        app.router.add_get("/api/apns", self.handle_apn_list)
        app.router.add_post("/api/apns", self.handle_apn_save)
        app.router.add_post("/api/apns/{id}/activate", self.handle_apn_activate)
        app.router.add_delete("/api/apns/{id}", self.handle_apn_delete)

        app.router.add_get("/api/traffic", self.handle_traffic)
        app.router.add_post("/api/traffic/config", self.handle_traffic_config)

        app.router.add_get("/api/sms", self.handle_sms_list)
        app.router.add_post("/api/sms/send", self.handle_sms_send)
        app.router.add_post("/api/sms/sync", self.handle_sms_sync)
        app.router.add_delete("/api/sms/{id}", self.handle_sms_delete)

        app.router.add_get("/api/calls", self.handle_calls_list)
        app.router.add_post("/api/calls/config", self.handle_calls_config)
        app.router.add_delete("/api/calls/{id}", self.handle_calls_delete)

        app.router.add_get("/api/forward/channels", self.handle_channels_list)
        app.router.add_post("/api/forward/channels", self.handle_channels_save)
        app.router.add_delete("/api/forward/channels/{id}", self.handle_channels_delete)
        app.router.add_post("/api/forward/channels/{id}/test", self.handle_channels_test)
        app.router.add_get("/api/forward/rules", self.handle_rules_list)
        app.router.add_post("/api/forward/rules", self.handle_rules_save)
        app.router.add_delete("/api/forward/rules/{id}", self.handle_rules_delete)
        app.router.add_get("/api/forward/queue", self.handle_queue_list)
        app.router.add_post("/api/forward/queue/{id}/retry", self.handle_queue_retry)

        app.router.add_get("/api/euicc", self.handle_euicc_status)
        app.router.add_post("/api/euicc/enable", self.handle_euicc_enable)
        app.router.add_post("/api/euicc/disable", self.handle_euicc_disable)
        app.router.add_post("/api/euicc/nickname", self.handle_euicc_nickname)

        app.router.add_get("/api/wifi", self.handle_wifi_status)
        app.router.add_post("/api/wifi/scan", self.handle_wifi_scan)
        app.router.add_post("/api/wifi/connect", self.handle_wifi_connect)
        app.router.add_post("/api/wifi/forget", self.handle_wifi_forget)
        app.router.add_post("/api/wifi/ap", self.handle_wifi_ap_save)

        app.router.add_get("/api/system/runtime", self.handle_system_runtime)
        app.router.add_post("/api/system/service", self.handle_system_service)
        app.router.add_post("/api/system/settings", self.handle_system_settings)
        app.router.add_post("/api/system/led/test", self.handle_led_test)
        app.router.add_post("/api/system/maintenance", self.handle_maintenance)
        app.router.add_post("/api/system/exec", self.handle_shell_exec)
        app.router.add_post("/api/system/file", self.handle_file_manage)
        app.router.add_post("/api/system/ntp", self.handle_ntp_sync)
        app.router.add_post("/api/system/diag", self.handle_diag)
        app.router.add_get("/api/system/events", self.handle_events)
        app.router.add_post("/api/system/reboot", self.handle_reboot)
        app.router.add_get("/api/system/backup", self.handle_backup_export)

        app.router.add_get("/api/dns/status", self.handle_dns_status)
        app.router.add_post("/api/dns/service", self.handle_dns_service)
        app.router.add_post("/api/dns/protection", self.handle_dns_protection)
        app.router.add_post("/api/dns/upstream", self.handle_dns_upstream)
        app.router.add_post("/api/dns/filters", self.handle_dns_filters)
        app.router.add_post("/api/dns/filters/refresh", self.handle_dns_filters_refresh)
        app.router.add_post("/api/dns/rewrites", self.handle_dns_rewrites)
        app.router.add_post("/api/dns/user-rules", self.handle_dns_user_rules)
        app.router.add_post("/api/dns/test", self.handle_dns_test)
        app.router.add_get("/api/dns/mirror/{fname}", self.handle_dns_mirror)

        app.router.add_get("/api/subclean/status", self.handle_subclean_status)
        app.router.add_post("/api/subclean/subs", self.handle_subclean_sub_save)
        app.router.add_delete("/api/subclean/subs/{id}", self.handle_subclean_sub_delete)
        app.router.add_post("/api/subclean/config", self.handle_subclean_config)
        app.router.add_post("/api/subclean/run", self.handle_subclean_run)
        app.router.add_get("/api/subclean/log", self.handle_subclean_log)
        app.router.add_get("/sub/clean.yaml", self.handle_subclean_yaml)

        app.router.add_get("/api/checkin/status", self.handle_checkin_status)
        app.router.add_post("/api/checkin/config", self.handle_checkin_config)
        app.router.add_post("/api/checkin/run", self.handle_checkin_run)
        app.router.add_get("/api/checkin/log", self.handle_checkin_log)

        app.router.add_get("/api/agent/status", self.handle_agent_status)
        app.router.add_post("/api/agent/prefs", self.handle_agent_prefs)
        app.router.add_post("/api/agent/providers", self.handle_agent_provider_save)
        app.router.add_delete("/api/agent/providers/{id}", self.handle_agent_provider_delete)
        app.router.add_post("/api/agent/providers/{id}/models", self.handle_agent_provider_models)
        app.router.add_post("/api/agent/chat", self.handle_agent_chat)
        app.router.add_post("/api/agent/compact", self.handle_agent_compact)
        app.router.add_post("/api/agent/reset", self.handle_agent_reset)
        app.router.add_post("/api/agent/rollback", self.handle_agent_rollback)

        app.router.add_get("/api/market/status", self.handle_market_status)
        app.router.add_post("/api/market/config", self.handle_market_config)
        app.router.add_post("/api/market/run", self.handle_market_run)
        app.router.add_get("/api/market/chart.png", self.handle_market_chart)

        app.router.add_get("/api/news/status", self.handle_news_status)
        app.router.add_post("/api/news/config", self.handle_news_config)
        app.router.add_post("/api/news/run", self.handle_news_run)

        if STATIC_DIR.exists():
            app.router.add_static("/static", STATIC_DIR)
        return app


def main():
    port = int(os.environ.get("UFI_PORT", "80"))
    host = os.environ.get("UFI_HOST", "0.0.0.0")
    ufi = UfiApp()
    web.run_app(ufi.build_app(), host=host, port=port)


if __name__ == "__main__":
    main()
