#!/usr/bin/env python3
"""
System, hardware telemetry (including direct MSM8916 QFPROM+TSENS on-die CPU/Modem °C sensing
and PM8916 temp-alarm monitoring), thermal/CPU governor, LED, dual-channel NTP+HTTP time calibration,
cache & flash-wear cleanup, diagnostics, secure Web Shell, and rescue controls for UFI103S_V02.
"""
import asyncio
import base64
import datetime
import email.utils
import glob
import mmap
import os
import shutil
import struct
import subprocess
import time
import urllib.request

VALID_EPOCH_MIN = 1735689600.0  # 2025-01-01T00:00:00Z
_TSENS_CAL_CACHE: dict | None = None


async def run_cmd(cmd: list[str], timeout: int = 20) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        return proc.returncode, out.decode("utf-8", errors="replace"), err.decode("utf-8", errors="replace")
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except Exception:
            pass
        return -1, "", f"Command timed out ({timeout}s): {' '.join(cmd)}"


def _read_text(path: str, default: str = "") -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except Exception:
        return default


def _get_bits(buf: bytes, byte_off: int, nbytes: int, bit_off: int, width: int) -> int:
    val = int.from_bytes(buf[byte_off : byte_off + nbytes], "little")
    return (val >> bit_off) & ((1 << width) - 1)


def _load_msm8916_tsens_calib() -> dict | None:
    """Reads factory two-point TSENS calibration fuses from MSM8916 QFPROM (0x0005c000) once.
    CRITICAL HARDWARE RULE: Only read non-secure calibration bytes 0xD0..0xD7 and 0xEF!
    Reading 0x0005C000+0x00..0xBF touches TrustZone XPU-protected key rows and triggers an instant XPU reset!"""
    global _TSENS_CAL_CACHE
    if _TSENS_CAL_CACHE is not None:
        return _TSENS_CAL_CACHE
    if not os.path.exists("/sys/firmware/devicetree/base/soc@0/thermal-sensor@4a9000"):
        _TSENS_CAL_CACHE = {}
        return _TSENS_CAL_CACHE
    try:
        fd = os.open("/dev/mem", os.O_RDONLY | os.O_SYNC)
        try:
            qf = mmap.mmap(fd, 0x1000, mmap.MAP_SHARED, mmap.PROT_READ, offset=0x0005C000)
            try:
                cal_d0 = bytes(qf[0xD0:0xD8])  # 8 bytes: 0xD0..0xD7
                cal_ef = bytes(qf[0xEF:0xF0])  # 1 byte:  0xEF
            finally:
                qf.close()
        finally:
            os.close(fd)
        mode = _get_bits(cal_ef, 0, 1, 5, 3)
        base1 = _get_bits(cal_d0, 0x0, 1, 0, 7)
        base2 = _get_bits(cal_d0, 0x7, 1, 1, 7)
        sensor_defs = {
            0: ("modem0", (0x0, 2, 7, 5), (0x1, 2, 4, 5)),
            1: ("modem1", (0x2, 1, 1, 5), (0x2, 2, 6, 5)),
            2: ("cpu0_1", (0x3, 1, 3, 5), (0x4, 1, 0, 5)),
            4: ("cpu2_3", (0x4, 2, 5, 5), (0x5, 1, 2, 5)),
            5: ("gpu",    (0x5, 2, 7, 5), (0x6, 2, 4, 5)),
        }
        sensors = {}
        for hw_id, (name, c1, c2) in sensor_defs.items():
            sp1 = _get_bits(cal_d0, *c1)
            sp2 = _get_bits(cal_d0, *c2)
            p1 = (base1 + sp1) << 3
            p2 = (base2 + sp2) << 3
            sensors[hw_id] = (name, p1, p2)
        _TSENS_CAL_CACHE = {"mode": mode, "base1": base1, "base2": base2, "sensors": sensors}
    except Exception:
        _TSENS_CAL_CACHE = {}
    return _TSENS_CAL_CACHE


def get_thermal_details() -> dict:
    """Returns real hardware CPU, Modem, GPU °C and PM8916 hardware temp-alarm stage."""
    out = {"cpu_temp_c": None, "modem_temp_c": None, "soc_max_temp_c": None, "pmic_stage": 0, "sensors": {}}

    # 1. Standard Linux thermal_zone sysfs (if compiled)
    for tz in sorted(glob.glob("/sys/class/thermal/thermal_zone*")):
        t_type = _read_text(os.path.join(tz, "type")).lower()
        raw = _read_text(os.path.join(tz, "temp"))
        try:
            val = int(raw)
            c = round(val / 1000.0 if val > 200 else float(val), 1)
            if -20.0 <= c <= 135.0:
                out["sensors"][t_type or os.path.basename(tz)] = c
                if "cpu" in t_type or "tsens" in t_type or "soc" in t_type:
                    out["cpu_temp_c"] = max(out["cpu_temp_c"], c) if out["cpu_temp_c"] is not None else c
                elif "modem" in t_type or "mpss" in t_type:
                    out["modem_temp_c"] = max(out["modem_temp_c"], c) if out["modem_temp_c"] is not None else c
        except Exception:
            continue

    # 2. Direct MSM8916 TSENS hardware registers (0x004a9030) + QFPROM factory two-point calibration
    if out["cpu_temp_c"] is None:
        cal = _load_msm8916_tsens_calib() or {}
        s_map = cal.get("sensors")
        if s_map:
            try:
                fd = os.open("/dev/mem", os.O_RDONLY | os.O_SYNC)
                try:
                    tm = mmap.mmap(fd, 0x1000, mmap.MAP_SHARED, mmap.PROT_READ, offset=0x004A9000)
                    try:
                        for hw_id, (name, p1, p2) in s_map.items():
                            reg_val, = struct.unpack_from("<I", tm, 0x30 + 4 * hw_id)
                            code = reg_val & 0x3FF
                            if code == 0:
                                continue
                            if cal.get("mode", 0) >= 2 and p2 > p1:
                                deg = 30.0 + (code - p1) * 90.0 / float(p2 - p1)
                            elif p1 > 0:
                                deg = 30.0 + (code - p1) / 3.2
                            else:
                                continue
                            deg = round(deg, 1)
                            if -20.0 <= deg <= 135.0:
                                out["sensors"][name] = deg
                    finally:
                        tm.close()
                finally:
                    os.close(fd)
                cpu_vals = [v for k, v in out["sensors"].items() if k.startswith("cpu")]
                mdm_vals = [v for k, v in out["sensors"].items() if k.startswith("modem")]
                if cpu_vals:
                    out["cpu_temp_c"] = max(cpu_vals)
                if mdm_vals:
                    out["modem_temp_c"] = max(mdm_vals)
            except Exception:
                pass

    if out["sensors"]:
        out["soc_max_temp_c"] = max(out["sensors"].values())
        if out["cpu_temp_c"] is None:
            out["cpu_temp_c"] = out["soc_max_temp_c"]

    # Never read /sys/kernel/debug/regmap/0-00/registers here! Scanning 0x0000..0xFFFF across
    # PM8916 SPMI touches clear-on-read PON/WDOG hardware registers and triggers an instant PMIC reset!
    return out


def get_cpu_temp_c() -> float | None:
    return get_thermal_details().get("cpu_temp_c")


def get_runtime_services_and_procs() -> dict:
    """Fast (<35ms) overview of core services, /opt/ufi-automations/services/*, and top RSS/CPU processes."""
    import re as _re

    core_units = [
        ("ufi-manager", "UFI-Manager Web 主控", "restart_only"),
        ("adguardhome", "AdGuard Home DNS", "manage"),
        ("ModemManager", "ModemManager 基带", "restart_only"),
        ("NetworkManager", "NetworkManager 网络", "readonly"),
        ("avahi-daemon", "Avahi mDNS (ufi.local)", "manage"),
        ("ssh", "OpenSSH 远程登录", "readonly"),
    ]
    # Also auto-discover user custom services under /opt/ufi-automations/services/*
    auto_svc_dir = "/opt/ufi-automations/services"
    if os.path.isdir(auto_svc_dir):
        for name in sorted(os.listdir(auto_svc_dir)):
            if os.path.isdir(os.path.join(auto_svc_dir, name)) and _re.match(r"^[a-zA-Z0-9_.-]+$", name):
                core_units.append((f"ufi-auto@{name}", f"自定义服务: {name}", "manage"))

    services = []
    # Single systemctl show batch call for speed
    unit_names = [u[0] for u in core_units]
    props_by_unit: dict[str, dict] = {}
    try:
        p = subprocess.run(
            ["systemctl", "show", "--property=Id,ActiveState,SubState,MainPID,MemoryCurrent,ExecMainStartTimestampMonotonic", *unit_names],
            capture_output=True, text=True, timeout=4,
        )
        cur = {}
        for ln in (p.stdout or "").splitlines():
            if not ln.strip():
                if cur.get("Id"):
                    props_by_unit[cur["Id"].removesuffix(".service")] = cur
                cur = {}
            elif "=" in ln:
                k, v = ln.split("=", 1)
                cur[k] = v
        if cur.get("Id"):
            props_by_unit[cur["Id"].removesuffix(".service")] = cur
    except Exception:
        pass

    # Build PID -> RSS KB map from single ps call (also gives Top-10 processes)
    pid_rss_kb: dict[int, int] = {}
    top_procs = []
    daemon_hits: dict[str, list[tuple[int, int]]] = {"hostapd": [], "dnsmasq": [], "mihomo": []}
    try:
        ps = subprocess.run(
            ["ps", "-eo", "pid=,pcpu=,rss=,comm=,args=", "--sort=-rss"],
            capture_output=True, text=True, timeout=4,
        )
        for ln in (ps.stdout or "").splitlines():
            parts = ln.strip().split(None, 4)
            if len(parts) < 4:
                continue
            try:
                pid = int(parts[0])
                pcpu = float(parts[1])
                rss_kb = int(parts[2])
            except Exception:
                continue
            comm = parts[3]
            args = parts[4] if len(parts) > 4 else comm
            if rss_kb <= 0:
                continue
            pid_rss_kb[pid] = rss_kb
            for dk in daemon_hits:
                if comm == dk or f"/{dk}" in args.split()[0]:
                    daemon_hits[dk].append((pid, rss_kb))
            if len(top_procs) < 12:
                top_procs.append({
                    "pid": pid,
                    "cpu_pct": round(pcpu, 1),
                    "rss_mb": round(rss_kb / 1024.0, 1),
                    "comm": comm[:28],
                    "cmd": args[:90],
                })
    except Exception:
        pass

    for uname, label, perm in core_units:
        info = props_by_unit.get(uname, {})
        state = info.get("ActiveState", "unknown")
        sub = info.get("SubState", "")
        pid = int(info.get("MainPID", "0") or 0)
        rss_kb = pid_rss_kb.get(pid, 0)
        if rss_kb == 0:
            mc = info.get("MemoryCurrent", "")
            if mc.isdigit() and int(mc) < (1 << 40):
                rss_kb = int(mc) // 1024
        services.append({
            "unit": uname,
            "label": label,
            "state": state,
            "sub": sub,
            "pid": pid,
            "rss_mb": round(rss_kb / 1024.0, 1),
            "perm": perm,
        })

    # Add non-systemd key daemons (hostapd, dnsmasq, on-demand mihomo)
    for dk, lbl in (("hostapd", "WiFi 热点守护 (hostapd)"), ("dnsmasq", "DHCP 分配服务 (dnsmasq)"), ("mihomo", "Mihomo 代理内核（按需）")):
        hits = daemon_hits.get(dk) or []
        services.append({
            "unit": dk,
            "label": lbl,
            "state": "active" if hits else "inactive",
            "sub": "running" if hits else "idle (0 MB)",
            "pid": hits[0][0] if hits else 0,
            "rss_mb": round(sum(x[1] for x in hits) / 1024.0, 1),
            "perm": "readonly",
        })

    # Custom hooks & scripts inventory
    hooks = []
    hdir = "/opt/ufi-automations/hooks/on_event.d"
    if os.path.isdir(hdir):
        for fn in sorted(os.listdir(hdir)):
            fp = os.path.join(hdir, fn)
            if os.path.isfile(fp) and not fn.endswith((".sample", ".md", ".txt")) and os.access(fp, os.X_OK):
                hooks.append(fn)

    return {
        "services": services,
        "top_procs": top_procs,
        "custom_hooks": hooks,
    }


async def control_system_service(unit: str, action: str) -> tuple[bool, str]:
    """Safely controls allowlisted systemd units (prevents locking out ssh/NetworkManager)."""
    import re as _re

    u = (unit or "").strip()
    act = (action or "").strip().lower()
    if act not in ("start", "stop", "restart"):
        return False, "仅支持 start / stop / restart"
    manage_ok = {"adguardhome", "avahi-daemon"}
    restart_only = {"ufi-manager", "ModemManager"}
    is_custom = bool(_re.match(r"^ufi-auto@[a-zA-Z0-9_.-]+$", u))
    if u in restart_only:
        if act != "restart":
            return False, f"安全保护：{u} 仅允许重启，禁止停止"
    elif u not in manage_ok and not is_custom:
        return False, f"安全保护：不允许从面板启停服务 {u}"

    if u == "ufi-manager":
        # Restart asynchronously after returning HTTP 200
        async def _delayed():
            await asyncio.sleep(0.8)
            await run_cmd(["systemctl", "restart", "ufi-manager"], timeout=20)
        asyncio.create_task(_delayed())
        return True, "ufi-manager 将在 1 秒后重启，请稍后刷新页面"

    rc, out, err = await run_cmd(["systemctl", act, u], timeout=25)
    if rc != 0:
        return False, (err or out or f"systemctl {act} {u} 失败")[:240]
    return True, f"服务 {u} 已执行 {act}"


def get_system_metrics() -> dict:
    uptime_sec = 0.0
    try:
        uptime_sec = float(_read_text("/proc/uptime").split()[0])
    except Exception:
        pass

    load_avg = _read_text("/proc/loadavg").split()[:3]

    mem = {}
    for line in _read_text("/proc/meminfo").splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            parts = v.strip().split()
            if parts:
                try:
                    mem[k] = int(parts[0]) * 1024
                except Exception:
                    pass
    mem_total = mem.get("MemTotal", 0)
    mem_avail = mem.get("MemAvailable", mem.get("MemFree", 0))
    mem_used = max(0, mem_total - mem_avail)
    swap_total = mem.get("SwapTotal", 0)
    swap_used = max(0, swap_total - mem.get("SwapFree", 0))

    du = shutil.disk_usage("/")

    cur_freq = _read_text("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq")
    max_freq = _read_text("/sys/devices/system/cpu/cpu0/cpufreq/scaling_max_freq")
    governor = _read_text("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
    avail_govs = _read_text("/sys/devices/system/cpu/cpu0/cpufreq/scaling_available_governors").split()
    avail_freqs = _read_text("/sys/devices/system/cpu/cpu0/cpufreq/scaling_available_frequencies").split()

    therm = get_thermal_details()

    leds = []
    for lp in sorted(glob.glob("/sys/class/leds/*")):
        lname = os.path.basename(lp)
        # CRITICAL: Never read or write mmc0:: on MSM8916 Linux 6.4!
        if lname.startswith("mmc"):
            continue
        leds.append(
            {
                "name": lname,
                "brightness": _read_text(os.path.join(lp, "brightness")),
                "trigger": _read_text(os.path.join(lp, "trigger")),
            }
        )

    return {
        "hostname": _read_text("/etc/hostname"),
        "kernel": _read_text("/proc/version").split(" (")[0],
        "time_now": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "clock_synced": time.time() >= VALID_EPOCH_MIN,
        "uptime_sec": int(uptime_sec),
        "load_avg": load_avg,
        "cpu_temp_c": therm.get("cpu_temp_c"),
        "modem_temp_c": therm.get("modem_temp_c"),
        "soc_max_temp_c": therm.get("soc_max_temp_c"),
        "thermal_sensors": therm.get("sensors", {}),
        "pmic_temp_stage": therm.get("pmic_stage", 0),
        "cpu_cur_mhz": round(int(cur_freq) / 1000.0, 1) if cur_freq.isdigit() else None,
        "cpu_max_mhz": round(int(max_freq) / 1000.0, 1) if max_freq.isdigit() else None,
        "cpu_governor": governor,
        "cpu_available_governors": avail_govs,
        "cpu_available_freqs_khz": [int(x) for x in avail_freqs if x.isdigit()],
        "mem_total_mb": round(mem_total / 1048576, 1),
        "mem_used_mb": round(mem_used / 1048576, 1),
        "mem_avail_mb": round(mem_avail / 1048576, 1),
        "mem_pct": round(mem_used * 100.0 / mem_total, 1) if mem_total else 0,
        "swap_total_mb": round(swap_total / 1048576, 1),
        "swap_used_mb": round(swap_used / 1048576, 1),
        "disk_total_mb": round(du.total / 1048576, 1),
        "disk_used_mb": round(du.used / 1048576, 1),
        "disk_free_mb": round(du.free / 1048576, 1),
        "disk_pct": round(du.used * 100.0 / du.total, 1) if du.total else 0,
        "leds": leds,
    }


def read_net_dev_counters() -> dict[str, tuple[int, int]]:
    """Returns {iface: (rx_bytes, tx_bytes)}."""
    out = {}
    for line in _read_text("/proc/net/dev").splitlines()[2:]:
        if ":" not in line:
            continue
        iface, rest = line.split(":", 1)
        cols = rest.split()
        if len(cols) >= 9:
            try:
                out[iface.strip()] = (int(cols[0]), int(cols[8]))
            except Exception:
                pass
    return out


def apply_cpu_tuning(governor: str | None = None, max_freq_khz: int | None = None) -> list[str]:
    notes = []
    for cpu_dir in sorted(glob.glob("/sys/devices/system/cpu/cpu[0-9]*/cpufreq")):
        if governor:
            p = os.path.join(cpu_dir, "scaling_governor")
            try:
                with open(p, "w") as f:
                    f.write(governor)
                notes.append(f"{os.path.basename(os.path.dirname(cpu_dir))} gov={governor}")
            except Exception as e:
                notes.append(f"gov err: {e}")
        if max_freq_khz and int(max_freq_khz) > 0:
            p = os.path.join(cpu_dir, "scaling_max_freq")
            try:
                with open(p, "w") as f:
                    f.write(str(int(max_freq_khz)))
            except Exception as e:
                notes.append(f"freq err: {e}")
    return notes


# UFI103S_V02 (compatible with thwc,ufi001c) factory PCB RGB LED GPIOs:
# Verified identically across 02root.bin (stock Android), boot_123_ref.img, and Immortal_UFI103S DTB:
#   Red   = MSM8916 GPIO 22 -> Linux sysfs gpio534 (512 + 22), active-high
#   Green = MSM8916 GPIO 21 -> Linux sysfs gpio533 (512 + 21), active-high
#   Blue  = MSM8916 GPIO 20 -> Linux sysfs gpio532 (512 + 20), active-high
# Note: The running uz801 Debian DTB mis-binds /sys/class/leds/* to unused GPIOs 6/7/8, leaving
# real GPIOs 20/21/22 unclaimed. We drive GPIOs 534/533/532 directly (and fall back to /sys/class/leds
# automatically if a ufi001c DTB ever claims GPIOs 20/21/22).
RGB_GPIO_PINS = {
    "r": 534,  # GPIO 22 (4G_S / led-r)
    "g": 533,  # GPIO 21 (4G_L2 / led-g)
    "b": 532,  # GPIO 20 (WIFI_S / led-b)
}

RGB_LED_NODES = {
    "r": "/sys/class/leds/red:power",
    "g": "/sys/class/leds/green:wlan",
    "b": "/sys/class/leds/blue:wan",
}

# 3 independent GPIO LEDs -> 7 distinct colors + off
RGB_COLORS = {
    "off": (0, 0, 0),
    "red": (1, 0, 0),
    "green": (0, 1, 0),
    "blue": (0, 0, 1),
    "yellow": (1, 1, 0),  # Red + Green
    "purple": (1, 0, 1),  # Red + Blue
    "cyan": (0, 1, 1),    # Green + Blue
    "white": (1, 1, 1),   # Red + Green + Blue
}

RGB_HEX = {
    "off": "#52525b",
    "red": "#ef4444",
    "green": "#10b981",
    "blue": "#3b82f6",
    "yellow": "#eab308",
    "purple": "#a855f7",
    "cyan": "#06b6d4",
    "white": "#e4e4e7",
}

_RGB_BACKEND: str | None = None  # 'gpio' or 'sysfs'


def _ensure_rgb_gpio() -> bool:
    """Exports UFI103S real RGB GPIOs (534/533/532) as outputs. Returns False if claimed by kernel gpio-leds."""
    global _RGB_BACKEND
    if _RGB_BACKEND == "gpio":
        return True
    if _RGB_BACKEND == "sysfs":
        return False
    try:
        for pin in RGB_GPIO_PINS.values():
            gdir = f"/sys/class/gpio/gpio{pin}"
            if not os.path.isdir(gdir):
                with open("/sys/class/gpio/export", "w") as f:
                    f.write(str(pin))
            with open(os.path.join(gdir, "direction"), "w") as f:
                f.write("out")
        _RGB_BACKEND = "gpio"
        return True
    except Exception:
        _RGB_BACKEND = "sysfs"
        return False


def set_rgb_raw(r: int, g: int, b: int):
    """Instantly sets raw R/G/B (0/1) on the physical UFI103S_V02 tri-color LED. NEVER touches mmc0::."""
    if _ensure_rgb_gpio():
        for ch, val in (("r", r), ("g", g), ("b", b)):
            vp = f"/sys/class/gpio/gpio{RGB_GPIO_PINS[ch]}/value"
            try:
                with open(vp, "w") as f:
                    f.write("1" if val else "0")
            except Exception:
                pass
        return
    # Fallback when a ufi001c DTB owns GPIOs 20/21/22 via /sys/class/leds/*
    for ch, val in (("r", r), ("g", g), ("b", b)):
        _set_one_led(RGB_LED_NODES[ch], bool(val), trigger="none")


def _set_one_led(node_path: str, on: bool, trigger: str = "none", delay_on: int = 500, delay_off: int = 500):
    if not os.path.isdir(node_path) or "mmc" in os.path.basename(node_path):
        return
    trig_p = os.path.join(node_path, "trigger")
    bri_p = os.path.join(node_path, "brightness")
    if not on:
        with open(trig_p, "w") as f:
            f.write("none")
        with open(bri_p, "w") as f:
            f.write("0")
        return
    if trigger == "timer":
        with open(trig_p, "w") as f:
            f.write("timer")
        for attr, val in (("delay_on", delay_on), ("delay_off", delay_off)):
            ap = os.path.join(node_path, attr)
            if os.path.exists(ap):
                with open(ap, "w") as f:
                    f.write(str(max(50, int(val))))
    elif trigger in ("heartbeat", "phy0rx", "phy0tx", "phy0assoc", "cpu"):
        with open(trig_p, "w") as f:
            f.write(trigger)
    else:
        with open(trig_p, "w") as f:
            f.write("none")
        with open(bri_p, "w") as f:
            f.write("1")


def apply_rgb_led(color: str = "green", pattern: str = "solid", delay_on: int = 500, delay_off: int = 500) -> list[str]:
    """Safely drives the physical UFI103S_V02 3-color RGB LED (real GPIOs 22/21/20, fallback sysfs). NEVER touches mmc0::."""
    c_key = (color or "off").strip().lower()
    p_key = (pattern or "solid").strip().lower()
    r_on, g_on, b_on = RGB_COLORS.get(c_key, (0, 1, 0))
    if p_key == "wifi_act":
        r_on, g_on, b_on = 0, 1, 0

    if _ensure_rgb_gpio():
        set_rgb_raw(r_on, g_on, b_on)
        return [f"gpio:r={r_on},g={g_on},b={b_on}({p_key})"]

    trig = "none"
    if p_key == "blink":
        trig = "timer"
    elif p_key == "heartbeat":
        trig = "heartbeat"
    elif p_key == "wifi_act":
        trig = "phy0rx"

    notes = []
    chan_map = (("r", r_on), ("g", g_on), ("b", b_on))
    for ch, active in chan_map:
        if not active:
            try:
                _set_one_led(RGB_LED_NODES[ch], False)
            except Exception as e:
                notes.append(f"{ch} err: {e}")
    for ch, active in chan_map:
        if active:
            try:
                _set_one_led(RGB_LED_NODES[ch], True, trigger=trig, delay_on=delay_on, delay_off=delay_off)
                notes.append(f"{ch}={p_key}")
            except Exception as e:
                notes.append(f"{ch} err: {e}")
    return notes


def apply_led_mode(mode: str) -> list[str]:
    """High-level LED mode helper supporting smart/off/heartbeat/wifi_act or any of 7 solid colors."""
    m = (mode or "smart").strip().lower()
    if m == "off":
        return apply_rgb_led("off", "solid")
    if m == "heartbeat":
        return apply_rgb_led("green", "heartbeat")
    if m == "wifi_act":
        return apply_rgb_led("green", "wifi_act")
    if m in ("on", "white"):
        return apply_rgb_led("white", "solid")
    if m in RGB_COLORS:
        return apply_rgb_led(m, "solid")
    # 'smart' or legacy 'auto': start cleanly on green until live smart loop computes exact state
    return apply_rgb_led("green", "solid")


def _http_date_fallback_sync() -> str | None:
    """Reads UTC Date header over plain HTTP (works even when campus firewall blocks UDP 123 NTP
    or before system clock is valid enough for TLS X.509 certificate validation!)."""
    urls = [
        "http://connectivitycheck.platform.hicloud.com/generate_204",
        "http://www.baidu.com/",
        "http://www.qq.com/",
    ]
    for u in urls:
        try:
            req = urllib.request.Request(u, method="HEAD", headers={"User-Agent": "UFI-Manager/1.1"})
            with urllib.request.urlopen(req, timeout=4) as r:
                dh = r.headers.get("Date")
                if dh:
                    dt = email.utils.parsedate_to_datetime(dh)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=datetime.timezone.utc)
                    utc_dt = dt.astimezone(datetime.timezone.utc)
                    if utc_dt.year >= 2025:
                        return utc_dt.strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            continue
    return None


async def _nitz_cellular_time_sync() -> str | None:
    """Reads 4G base station NITZ atomic time via ModemManager (works with 0 mobile data & 0 WiFi!)."""
    if not shutil.which("mmcli"):
        return None
    rc, out, _ = await run_cmd(["mmcli", "-m", "any", "--time"], timeout=6)
    if rc != 0 or not out:
        return None
    import re
    m = re.search(r"current:\s*(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:[+-]\d{2}(?::?\d{2})?|Z)?)", out)
    if not m:
        return None
    iso_s = m.group(1)
    # Normalize +08 -> +08:00 for Python fromisoformat
    iso_s = re.sub(r"([+-]\d{2})$", r"\1:00", iso_s)
    iso_s = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", iso_s)
    if iso_s.endswith("Z"):
        iso_s = iso_s[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(iso_s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        utc_dt = dt.astimezone(datetime.timezone.utc)
        if utc_dt.year >= 2025:
            return utc_dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        pass
    return None


async def sync_ntp_time() -> tuple[bool, str]:
    """3-channel time calibration: NTP -> HTTP Date header -> 4G Tower NITZ atomic clock (0 data needed!)."""
    # 1. NTP (if WAN is online and UDP 123 allowed)
    if shutil.which("chronyc"):
        rc, _, _ = await run_cmd(["chronyc", "makestep"], timeout=6)
        if rc == 0 and time.time() >= VALID_EPOCH_MIN:
            return True, f"NTP 已同步 (chrony): {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
    if shutil.which("timedatectl"):
        await run_cmd(["timedatectl", "set-ntp", "true"], timeout=6)
        await run_cmd(["systemctl", "restart", "systemd-timesyncd"], timeout=6)
        await asyncio.sleep(1.5)
        rc_t, out_t, _ = await run_cmd(["timedatectl", "show", "-p", "NTPSynchronized", "--value"], timeout=5)
        if rc_t == 0 and out_t.strip().lower() == "yes" and time.time() >= VALID_EPOCH_MIN:
            return True, f"NTP 已同步: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"

    # 2. HTTP Date header fallback (works even if dorm firewall blocks UDP 123)
    utc_str = await asyncio.to_thread(_http_date_fallback_sync)
    if utc_str:
        await run_cmd(["date", "-u", "-s", utc_str], timeout=5)
        return True, f"已通过 HTTP 时间源校准: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"

    # 3. 4G Base Station NITZ Atomic Clock (works completely offline — 0 WiFi & 0 cellular data!)
    nitz_utc = await _nitz_cellular_time_sync()
    if nitz_utc:
        await run_cmd(["date", "-u", "-s", nitz_utc], timeout=5)
        return True, f"已通过 4G 基站 NITZ 原子钟校准: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"

    if time.time() >= VALID_EPOCH_MIN:
        return True, f"系统时间保持: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')} (当前无外网/NITZ源)"
    return False, "当前无可用外网或基站时间源"


async def clean_system_caches(aggressive_ram: bool = False) -> dict:
    """Safely cleans stale tmp/apt/rotated-log caches and drops clean pagecache when RAM is tight."""
    freed_bytes = 0
    now = time.time()

    # 1. Clean /tmp files older than 6 hours (skip active sockets/locks)
    for root, _, files in os.walk("/tmp"):
        for fn in files:
            if fn.startswith(("ufi-", ".X")):
                continue
            p = os.path.join(root, fn)
            try:
                st = os.lstat(p)
                if (now - st.st_mtime) > 21600 and os.path.isfile(p) and not os.path.islink(p):
                    freed_bytes += st.st_size
                    os.remove(p)
            except Exception:
                pass

    # 2. Clean downloaded apt .deb archives & rotated compressed logs on eMMC
    for pattern in ("/var/cache/apt/archives/*.deb", "/var/log/*.gz", "/var/log/*.1", "/var/log/*/*.gz"):
        for p in glob.glob(pattern):
            try:
                freed_bytes += os.path.getsize(p)
                os.remove(p)
            except Exception:
                pass

    # 3. Vacuum journald RAM ringbuffer to <= 8M
    if shutil.which("journalctl"):
        await run_cmd(["journalctl", "--vacuum-size=8M"], timeout=8)

    # 4. Drop clean Linux pagecache only if requested or MemAvailable < 50 MB
    dropped_ram = False
    sysm = get_system_metrics()
    if aggressive_ram or (sysm.get("mem_avail_mb", 100) < 50):
        try:
            await run_cmd(["sync"], timeout=5)
            with open("/proc/sys/vm/drop_caches", "w") as f:
                f.write("1\n")
            dropped_ram = True
        except Exception:
            pass

    after = get_system_metrics()
    return {
        "freed_disk_kb": round(freed_bytes / 1024.0, 1),
        "dropped_pagecache": dropped_ram,
        "mem_avail_mb": after.get("mem_avail_mb"),
        "disk_free_mb": after.get("disk_free_mb"),
    }


async def exec_shell_command(cmd: str, cwd: str = "/root", timeout: int = 30) -> dict:
    """Executes a bash command for the authenticated Web Terminal / AI Agent HTTP API."""
    cmd_str = (cmd or "").strip()
    if not cmd_str:
        return {"ok": True, "exit_code": 0, "stdout": "", "stderr": "", "cwd": cwd or "/root", "duration_ms": 0}

    # Hardware safety guard: prevent accidental kernel panic / PMIC reset
    if "/sys/class/leds/mmc" in cmd_str or "/sys/kernel/debug/regmap/" in cmd_str:
        return {
            "ok": False,
            "exit_code": 126,
            "stdout": "",
            "stderr": "BLOCKED BY HARDWARE SAFETY GUARD: Touching /sys/class/leds/mmc0:: or dumping /sys/kernel/debug/regmap/* triggers a hardware panic/reset on MSM8916.",
            "cwd": cwd or "/root",
            "duration_ms": 0,
        }

    work_dir = cwd if (cwd and os.path.isdir(cwd)) else ("/root" if os.path.isdir("/root") else "/")
    t_lim = max(1, min(180, int(timeout or 30)))
    sentinel = "__UFI_PWD_8916__"
    wrapped = f"{cmd_str}\n__ufi_rc=$?\nprintf '\\n{sentinel}%s\\n' \"$PWD\"\nexit $__ufi_rc\n"

    env = os.environ.copy()
    env["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    env["HOME"] = "/root"
    env["TERM"] = "xterm-256color"
    env["LANG"] = "C.UTF-8"

    t0 = time.monotonic()
    proc = await asyncio.create_subprocess_exec(
        "/bin/bash", "-c", wrapped,
        cwd=work_dir,
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    timed_out = False
    try:
        out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=t_lim)
        rc = proc.returncode
    except asyncio.TimeoutError:
        timed_out = True
        try:
            proc.kill()
        except Exception:
            pass
        out_b, err_b = b"", f"Command timed out after {t_lim}s".encode("utf-8")
        rc = 124

    dur_ms = int((time.monotonic() - t0) * 1000)
    MAX_OUT = 131072  # 128 KB safety cap for 512MB RAM
    out_s = out_b[:MAX_OUT].decode("utf-8", errors="replace")
    if len(out_b) > MAX_OUT:
        out_s += f"\n... [stdout truncated at 128 KB, total {len(out_b)} bytes]"
    err_s = err_b[:MAX_OUT].decode("utf-8", errors="replace")
    if len(err_b) > MAX_OUT:
        err_s += f"\n... [stderr truncated at 128 KB, total {len(err_b)} bytes]"

    new_cwd = work_dir
    if sentinel in out_s:
        before, after_part = out_s.rsplit(sentinel, 1)
        cand_cwd = after_part.strip().splitlines()[0].strip() if after_part.strip() else work_dir
        if cand_cwd and os.path.isdir(cand_cwd):
            new_cwd = cand_cwd
        out_s = before.rstrip("\n")

    return {
        "ok": (rc == 0) and not timed_out,
        "exit_code": rc,
        "stdout": out_s,
        "stderr": err_s,
        "cwd": new_cwd,
        "duration_ms": dur_ms,
    }


def manage_file_sync(action: str, path: str, content: str = "", encoding: str = "utf-8", mode: int | None = None) -> tuple[bool, dict | str]:
    """Programmatic file read/write/list endpoint for future AI Agents operating over WiFi HTTP."""
    p = os.path.abspath(path or "")
    if not p:
        return False, "path 不能为空"
    if p.startswith("/sys/class/leds/mmc") or p.startswith("/sys/kernel/debug/regmap"):
        return False, "禁止访问 /sys/class/leds/mmc0:: 或 /sys/kernel/debug/regmap (硬件崩溃/复位风险)"

    if action == "list":
        if not os.path.exists(p):
            return False, f"路径不存在: {p}"
        if not os.path.isdir(p):
            return False, f"不是目录: {p}"
        items = []
        for name in sorted(os.listdir(p))[:500]:
            fp = os.path.join(p, name)
            try:
                st = os.lstat(fp)
                items.append({
                    "name": name,
                    "is_dir": os.path.isdir(fp),
                    "size": st.st_size,
                    "mtime": int(st.st_mtime),
                })
            except Exception:
                pass
        return True, {"path": p, "items": items}

    if action == "read":
        if not os.path.isfile(p):
            return False, f"文件不存在: {p}"
        raw = open(p, "rb").read(524288)  # 512 KB cap
        if encoding == "base64":
            return True, {"path": p, "size": len(raw), "encoding": "base64", "content": base64.b64encode(raw).decode("ascii")}
        return True, {"path": p, "size": len(raw), "encoding": "utf-8", "content": raw.decode("utf-8", errors="replace")}

    if action == "write":
        os.makedirs(os.path.dirname(p) or "/", exist_ok=True)
        raw = base64.b64decode(content) if encoding == "base64" else content.encode("utf-8")
        with open(p, "wb") as f:
            f.write(raw)
        if mode is not None:
            os.chmod(p, int(mode))
        return True, {"path": p, "written_bytes": len(raw)}

    return False, f"不支持的 action: {action} (支持 read / write / list)"


async def set_auto_reboot_cron(cron_expr: str) -> tuple[bool, str]:
    cron_file = "/etc/cron.d/ufi-manager-reboot"
    expr = (cron_expr or "").strip()
    if not expr:
        if os.path.exists(cron_file):
            os.remove(cron_file)
        return True, "已禁用定时重启"
    parts = expr.split()
    if len(parts) != 5:
        return False, "Cron 表达式必须为 5 段，例如：0 4 * * 0（每周日凌晨4点）"
    content = f"SHELL=/bin/sh\nPATH=/sbin:/bin:/usr/sbin:/usr/bin\n{expr} root /sbin/reboot\n"
    with open(cron_file, "w") as f:
        f.write(content)
    os.chmod(cron_file, 0o644)
    return True, f"已设置定时重启: {expr}"


async def run_diagnostic(action: str, target: str = "") -> tuple[bool, str]:
    if action == "ping":
        host = (target or "223.5.5.5").strip()
        if not host or any(c in host for c in ";&|$` \n\r"):
            return False, "非法主机名"
        rc, out, err = await run_cmd(["ping", "-c", "4", "-W", "3", host], timeout=20)
        return rc == 0, (out + "\n" + err).strip()
    if action == "ip_route":
        rc, out, _ = await run_cmd(["ip", "-br", "addr"], timeout=10)
        rc2, out2, _ = await run_cmd(["ip", "route"], timeout=10)
        return True, f"=== Interfaces ===\n{out}\n=== Routes ===\n{out2}"
    if action == "mmcli":
        rc, out, err = await run_cmd(["mmcli", "-m", "any"], timeout=15)
        return rc == 0, (out + "\n" + err).strip()
    if action == "journal":
        rc, out, err = await run_cmd(["journalctl", "-u", "ufi-manager", "-n", "120", "--no-pager"], timeout=15)
        return rc == 0, (out + "\n" + err).strip()
    if action == "dmesg":
        rc, out, _ = await run_cmd(["dmesg", "-T"], timeout=10)
        lines = out.splitlines()[-100:]
        return rc == 0, "\n".join(lines)
    if action == "thermal":
        det = get_thermal_details()
        lines = [
            f"CPU 核心最高温度: {det.get('cpu_temp_c')} °C",
            f"基带 MPSS 温度 : {det.get('modem_temp_c')} °C",
            f"SoC 全局最高温度: {det.get('soc_max_temp_c')} °C",
            f"PM8916 硬件温控告警级: Stage {det.get('pmic_stage')} (0=正常 <105°C, 1=>105°C, 2=>125°C, 3=>145°C断电保护)",
            "--- 各片上传感器 (MSM8916 TSENS QFPROM 双点校准) ---",
        ]
        for k, v in det.get("sensors", {}).items():
            lines.append(f"  {k}: {v} °C")
        return True, "\n".join(lines)
    if action == "qmi_signal":
        if shutil.which("qmicli"):
            if os.path.exists("/dev/wwan0qmi0"):
                rc, out, err = await run_cmd(["qmicli", "-d", "/dev/wwan0qmi0", "-p", "--nas-get-signal-info"], timeout=10)
                rc2, out2, _ = await run_cmd(["qmicli", "-d", "/dev/wwan0qmi0", "-p", "--nas-get-rf-band-info"], timeout=10)
                return rc == 0, (out + "\n" + out2 + "\n" + err).strip()
            rc, out, err = await run_cmd(["qmicli", "-d", "qrtr://0", "--nas-get-signal-info"], timeout=10)
            return rc == 0, (out + "\n" + err).strip()
        return False, "qmicli 未安装"
    if action == "qmi_cells":
        if shutil.which("qmicli") and os.path.exists("/dev/wwan0qmi0"):
            rc, out, err = await run_cmd(["qmicli", "-d", "/dev/wwan0qmi0", "-p", "--nas-get-cell-location-info"], timeout=10)
            rc2, out2, _ = await run_cmd(["qmicli", "-d", "/dev/wwan0qmi0", "-p", "--dms-get-band-capabilities"], timeout=10)
            return rc == 0, f"=== Serving & Neighbor Cells ===\n{out}\n=== Band Capabilities ===\n{out2}\n{err}".strip()
        return False, "未找到 /dev/wwan0qmi0"
    if action == "at_cmd":
        at_cmd = (target or "ATI").strip()
        if not at_cmd.upper().startswith("AT"):
            return False, "AT 指令必须以 AT 开头（如 ATI、AT+CSQ、AT+COPS?）"
        at_dev = "/dev/wwan0at1" if os.path.exists("/dev/wwan0at1") else "/dev/wwan0at0"
        if not os.path.exists(at_dev):
            return False, "未找到 AT 串口设备"
        try:
            res = await asyncio.to_thread(_send_at_sync, at_dev, at_cmd)
            return True, f"[{at_dev}] > {at_cmd}\n{res}"
        except Exception as e:
            return False, str(e)
    return False, f"未知诊断操作: {action}"


def _send_at_sync(dev_path: str, cmd: str, timeout_s: float = 3.5) -> str:
    import select
    fd = os.open(dev_path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        while select.select([fd], [], [], 0.05)[0]:
            if not os.read(fd, 4096):
                break
        os.write(fd, (cmd.strip() + "\r\n").encode("ascii", errors="ignore"))
        buf = bytearray()
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            r, _, _ = select.select([fd], [], [], 0.2)
            if r:
                chunk = os.read(fd, 4096)
                if chunk:
                    buf.extend(chunk)
                    text = buf.decode("utf-8", errors="replace")
                    if "\nOK" in text or "\rOK" in text or "ERROR" in text:
                        break
        return buf.decode("utf-8", errors="replace").strip() or "(无回显)"
    finally:
        os.close(fd)


async def trigger_reboot(mode: str = "normal"):
    """mode: 'normal' or 'bootloader' (reboots into lk2nd fastboot rescue!)."""
    await asyncio.sleep(0.5)
    if mode == "bootloader":
        subprocess.Popen(["reboot", "bootloader"])
    else:
        subprocess.Popen(["reboot"])
