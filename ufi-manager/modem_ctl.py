#!/usr/bin/env python3
"""
ModemManager + QMI + NetworkManager cellular + SMS + Voice auto-reject + lpac eUICC controller
for UFI103S_V02 (MSM8916 Debian 12).
"""
import asyncio
from contextlib import contextmanager
import json
import os
import re
import shutil
import time

try:
    import fcntl
except ImportError:  # Windows host unit tests
    fcntl = None

from system_ctl import run_cmd
from sim_slot import QMI, claim_wake, radio_mode, slot_state, wake_allowed

SIM_RADIO_OFF_FLAG = "/etc/ufi-manager/sim-radio-off"
MODEM_RECOVER_LOCK_PATH = "/run/ufi-modem-recover.lock"


@contextmanager
def _file_recover_lock():
    """Share an advisory flock with ufi-modem-recover.sh when running on Linux."""
    if fcntl is None or not os.path.isdir(os.path.dirname(MODEM_RECOVER_LOCK_PATH)):
        yield True
        return
    fd = None
    try:
        fd = open(MODEM_RECOVER_LOCK_PATH, "a+")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True
    finally:
        if fd is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
                fd.close()
            except Exception:
                pass


def _mm_escape(val: str) -> str:
    """Escape characters for mmcli key=value pairs."""
    return (
        val.replace("\\", "\\\\")
        .replace("'", "\\'")
        .replace('"', '\\"')
        .replace(",", "\\,")
    )


def _clean_mm(val) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    return "" if s in ("", "--") else s


class ModemController:
    BAND_PRESETS = {
        "all": ("全频段自动 (LTE B1/B3/B5 + 2G/3G)", "egsm|dcs|pcs|g850|utran-1|utran-2|utran-5|utran-8|eutran-1|eutran-3|eutran-5"),
        "b1": ("仅锁 LTE Band 1 (2100MHz 电信/联通)", "eutran-1"),
        "b3": ("仅锁 LTE Band 3 (1800MHz 移动/联通/电信)", "eutran-3"),
        "b5": ("仅锁 LTE Band 5 (850MHz 电信低频穿墙)", "eutran-5"),
        "b1_b3": ("锁 LTE B1 + B3 (高频双载波择优)", "eutran-1|eutran-3"),
        "b3_b5": ("锁 LTE B3 + B5", "eutran-3|eutran-5"),
    }

    def __init__(self, db, forwarder):
        self.db = db
        self.forwarder = forwarder
        self._modem_id: str | None = None
        self._seen_calls: dict[str, float] = {}
        self._last_iccid: str = ""
        self._signal_setup_done: set[str] = set()
        self._mode_applied_modems: set[str] = set()
        self._last_slot_event = ""
        self._last_enable = float("-inf")
        self._slot_checked = float("-inf")
        self._slot_state = "unknown"
        self._slot_lock = asyncio.Lock()
        self._sim_heal_attempts: int = 0
        self._sim_reenable_grace_until: float = 0.0
        self._euicc_lock = asyncio.Lock()
        self._recover_lock = asyncio.Lock()
        self._last_status: dict = {}

    async def get_modem_id(self, refresh: bool = False) -> str | None:
        if self._modem_id and not refresh:
            return self._modem_id
        rc, out, _ = await run_cmd(["mmcli", "-L", "-J"], timeout=10)
        if rc == 0 and out.strip():
            try:
                data = json.loads(out)
                modems = data.get("modem-list", [])
                if modems:
                    self._modem_id = modems[0].rstrip("/").split("/")[-1]
                    return self._modem_id
            except Exception:
                pass
        rc, out, _ = await run_cmd(["mmcli", "-L"], timeout=10)
        m = re.search(r"/org/freedesktop/ModemManager1/Modem/(\d+)", out)
        if m:
            self._modem_id = m.group(1)
            return self._modem_id
        self._modem_id = None
        return None

    async def _mm_json(self, args: list[str], timeout: int = 15) -> dict | None:
        rc, out, _ = await run_cmd(["mmcli"] + args + ["-J"], timeout=timeout)
        if rc != 0 or not out.strip():
            return None
        try:
            return json.loads(out)
        except Exception:
            return None

    async def get_qmi_rf_band(self) -> dict:
        if not shutil.which("qmicli"):
            return {}
        qmi_dev = "/dev/wwan0qmi0" if os.path.exists("/dev/wwan0qmi0") else "qrtr://0"
        cmd = ["qmicli", "-d", qmi_dev, "-p", "--nas-get-rf-band-info"] if qmi_dev.startswith("/dev/") else ["qmicli", "-d", qmi_dev, "--nas-get-rf-band-info"]
        rc, out, _ = await run_cmd(cmd, timeout=6)
        if rc != 0:
            return {}
        info = {}
        m_band = re.search(r"Active Band Class:\s*'([^']+)'", out)
        m_ch = re.search(r"Active Channel:\s*'(\d+)'", out)
        m_bw = re.search(r"Bandwidth:\s*'([^']+)'", out)
        m_ri = re.search(r"Radio Interface:\s*'([^']+)'", out)
        if m_band:
            info["band"] = m_band.group(1)
        if m_ch:
            info["channel"] = m_ch.group(1)
        if m_bw:
            info["bandwidth"] = m_bw.group(1)
        if m_ri:
            info["radio"] = m_ri.group(1)
        return info

    async def get_qmi_serving_system(self) -> dict:
        """Read serving system registration/roaming directly from QMI NAS as a fallback when ModemManager lags."""
        if not shutil.which("qmicli") or not os.path.exists("/dev/wwan0qmi0"):
            return {}
        rc, out, _ = await run_cmd(["qmicli", "-d", "/dev/wwan0qmi0", "-p", "--nas-get-serving-system"], timeout=6)
        if rc != 0 or not out:
            return {}
        info: dict = {}
        m_reg = re.search(r"Registration state:\s*'([^']+)'", out)
        m_roam = re.search(r"Roaming status:\s*'([^']+)'", out)
        m_cs = re.search(r"CS:\s*'([^']+)'", out)
        m_ps = re.search(r"PS:\s*'([^']+)'", out)
        m_mcc = re.search(r"Current PLMN:.*?MCC:\s*'(\d+)'", out, re.S)
        m_mnc = re.search(r"Current PLMN:.*?MNC:\s*'(\d+)'", out, re.S)
        m_desc = re.search(r"Current PLMN:.*?Description:\s*'([^']*)'", out, re.S)
        if m_reg:
            info["reg_state"] = m_reg.group(1)
        if m_roam and m_roam.group(1).lower() in ("on", "off"):
            info["roaming_on"] = m_roam.group(1).lower() == "on"
        if m_cs:
            info["cs"] = m_cs.group(1)
        if m_ps:
            info["ps"] = m_ps.group(1)
        if m_mcc and m_mnc:
            mnc = m_mnc.group(1).zfill(2)
            info["plmn"] = f"{m_mcc.group(1)}{mnc}"
        if m_desc and m_desc.group(1).strip():
            info["operator_name"] = m_desc.group(1).strip()
        return info

    async def get_qmi_signal_info(self) -> dict:
        if not shutil.which("qmicli") or not os.path.exists("/dev/wwan0qmi0"):
            return {}
        rc, out, _ = await run_cmd(["qmicli", "-d", "/dev/wwan0qmi0", "-p", "--nas-get-signal-info"], timeout=6)
        if rc != 0 or not out:
            return {}
        detail = {}
        for tech in ("LTE", "WCDMA", "GSM", "CDMA", "5G"):
            if f"{tech}:" in out:
                detail["tech"] = tech
                break
        for key, pat in (
            ("rssi", r"RSSI:\s*'(-?[\d.]+)"),
            ("rsrp", r"RSRP:\s*'(-?[\d.]+)"),
            ("rsrq", r"RSRQ:\s*'(-?[\d.]+)"),
            ("snr", r"SNR:\s*'(-?[\d.]+)"),
            ("rscp", r"RSCP:\s*'(-?[\d.]+)"),
            ("ecio", r"ECIO:\s*'(-?[\d.]+)"),
        ):
            m = re.search(pat, out)
            if m:
                detail[key] = m.group(1)
        return detail

    async def get_qmi_wds_stats(self) -> tuple[int, int] | None:
        """Read real cellular RX/TX byte counters from QMI WDS (needed because MSM8916 bam-dmux leaves /proc/net/dev at 0)."""
        if not shutil.which("qmicli") or not os.path.exists("/dev/wwan0qmi0"):
            return None
        rc, out, _ = await run_cmd(["qmicli", "-d", "/dev/wwan0qmi0", "-p", "--wds-get-packet-statistics"], timeout=5)
        if rc != 0 or not out:
            return None
        m_rx = re.search(r"RX bytes OK:\s*(\d+)", out)
        m_tx = re.search(r"TX bytes OK:\s*(\d+)", out)
        if m_rx and m_tx:
            return int(m_rx.group(1)), int(m_tx.group(1))
        return None

    def is_sim_radio_disabled(self) -> bool:
        return bool(self.db.get_setting("sim_radio_disabled", False)) or os.path.exists(SIM_RADIO_OFF_FLAG)

    def _is_recover_lock_held(self) -> bool:
        if fcntl is None or not os.path.exists(MODEM_RECOVER_LOCK_PATH):
            return False
        fd = None
        try:
            fd = open(MODEM_RECOVER_LOCK_PATH, "a+")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fd, fcntl.LOCK_UN)
            return False
        except BlockingIOError:
            return True
        except Exception:
            return False
        finally:
            if fd is not None:
                try:
                    fd.close()
                except Exception:
                    pass

    def is_sim_busy(self) -> bool:
        return (
            self._recover_lock.locked()
            or (time.monotonic() < self._sim_reenable_grace_until)
            or self._euicc_lock.locked()
            or self._is_recover_lock_held()
        )

    def _forget_modem(self):
        self._modem_id = None
        self._signal_setup_done.clear()
        self._mode_applied_modems.clear()
        self._last_status = {}
        self._slot_checked = float("-inf")
        self._slot_state = "unknown"

    async def _qmi_control(self, option):
        if not os.path.exists(QMI) or not shutil.which("qmicli"):
            return 127, ""
        rc, output, _ = await run_cmd(["qmicli", "-d", QMI, "-p", option], timeout=8)
        return rc, output

    async def _read_slot(self, force=False):
        async with self._slot_lock:
            if not force and time.monotonic() - self._slot_checked < 30:
                return self._slot_state
            rc, output = await self._qmi_control("--uim-get-card-status")
            self._slot_state = slot_state(output) if rc == 0 else "unknown"
            self._slot_checked = time.monotonic()
            return self._slot_state

    async def _set_radio(self, mode):
        """A command acknowledgement alone does not establish the radio state."""
        rc, _ = await self._qmi_control("--dms-set-operating-mode=" + mode)
        check, output = await self._qmi_control("--dms-get-operating-mode")
        if check == 0 and radio_mode(output) == mode:
            return True
        self.db.log_event("warn", "sim-health", f"射频状态未确认 mode={mode} set={rc} read={check}")
        return False

    async def _wake_powered_down_slot(self):
        """Caller holds both recovery locks and has already seen Slot 1 powered down."""
        if (self.is_sim_radio_disabled() or self.db.get_setting("airplane_mode", False)
                or self._euicc_lock.locked()):
            return "power-down"
        rc, mode = await self._qmi_control("--dms-get-operating-mode")
        if rc or radio_mode(mode) != "online":
            return "power-down"
        await asyncio.sleep(2)
        state = await self._read_slot(force=True)
        if (state != "power-down" or self.is_sim_radio_disabled()
                or self.db.get_setting("airplane_mode", False) or not claim_wake()):
            return state
        rc, _ = await self._qmi_control("--uim-sim-power-on=1")
        for _ in range(3):
            await asyncio.sleep(2)
            state = await self._read_slot(force=True)
            if state not in ("power-down", "initializing"):
                break
        self.db.log_event("info" if state == "ready" else "warn", "sim-health",
                          f"Slot 1 power-down，单次上电 rc={rc}，复核 {state}")
        return state

    def _sim_error(self, state):
        reason = {
            "absent": "外置卡槽未检测到卡，请断电后检查卡片方向、卡套和触点，勿反复开关",
            "locked": "SIM 需要 PIN 或 PUK，请先核对卡片状态，勿反复尝试",
            "initializing": "已检测到 SIM，卡应用仍在初始化",
            "no-atr-received": "外置卡槽未收到卡片应答，请断电后检查接触",
            "possibly-removed": "外置卡槽报告卡片可能松动，请断电后检查接触",
            "power-down": "外置卡槽仍处于掉电状态",
            "ready": "卡片已就绪，基带管理服务尚未识别",
            "disabled": "卡片已识别，蜂窝射频尚未启用",
        }.get(state, "暂时无法确认外置卡槽状态")
        self.db.log_event("warn", "sim-health", f"Slot 1 {state}，{reason}")
        return False, reason

    async def _confirm_sim(self, allow_wake=False):
        """Registration may take longer. Require both a usable UIM and an MM SIM object."""
        for n in range(5):
            if n:
                await asyncio.sleep(1.5)
            state = await self._read_slot(force=True)
            if allow_wake and state == "power-down":
                state = await self._wake_powered_down_slot()
                allow_wake = False
            if state == "ready":
                mid = await self.get_modem_id(refresh=True)
                if mid:
                    mj = await self._mm_json(["-m", mid], timeout=6)
                    gen = (mj or {}).get("modem", {}).get("generic", {})
                    if re.search(r"/SIM/\d+$", _clean_mm(gen.get("sim"))):
                        if gen.get("state") in ("enabled", "searching", "registered", "connecting", "connected"):
                            return True, "外置 SIM 已识别，驻网状态请查看仪表盘"
                        if gen.get("state") == "disabled":
                            state = "disabled"
            elif state in ("absent", "locked", "error", "unknown"):
                break
        return self._sim_error(state)

    async def set_sim_radio_disabled(self, disabled: bool) -> tuple[bool, str]:
        if self._recover_lock.locked() or self._euicc_lock.locked():
            return False, "基带或卡片正在操作，请稍后再试"
        async with self._recover_lock:
            with _file_recover_lock() as acquired:
                if not acquired:
                    return False, "BUSY: 基带恢复正在进行中"
                if disabled:
                    if self.is_sim_radio_disabled() and os.path.exists(SIM_RADIO_OFF_FLAG):
                        if not os.path.exists(QMI):
                            return True, "SIM 开关已关闭"
                        rc, output = await self._qmi_control("--dms-get-operating-mode")
                        if rc == 0 and radio_mode(output) == "low-power":
                            return True, "SIM 开关已关闭"
                    self.db.set_setting("mobile_data_enabled", False)
                    os.makedirs(os.path.dirname(SIM_RADIO_OFF_FLAG), exist_ok=True)
                    with open(SIM_RADIO_OFF_FLAG, "w", encoding="utf-8") as f:
                        f.write("1\n")
                    self.db.set_setting("sim_radio_disabled", True)
                    if hasattr(os, "sync"):
                        os.sync()
                    await self.disconnect_mobile_data()
                    mid = await self.get_modem_id(refresh=True)
                    if mid:
                        await run_cmd(["mmcli", "-m", mid, "--disable"], timeout=15)
                        await run_cmd(["mmcli", "-m", mid, "--set-power-state-low"], timeout=15)
                    self._forget_modem()
                    if not await self._set_radio("low-power"):
                        return False, "已保存关闭设置，未能确认射频处于低功耗状态"
                    self.db.log_event("info", "modem", "SIM 蜂窝射频已进入低功耗模式")
                    return True, "SIM 蜂窝射频已关闭并注销基站（重启保持关闭）"

                if self.db.get_setting("airplane_mode", False):
                    return False, "请先退出飞行模式"
                if not self.is_sim_radio_disabled():
                    return await self._confirm_sim()
                self._forget_modem()
                self._sim_reenable_grace_until = time.monotonic() + 30
                self.db.set_setting("sim_radio_disabled", False)
                if os.path.exists(SIM_RADIO_OFF_FLAG):
                    os.remove(SIM_RADIO_OFF_FLAG)
                if hasattr(os, "sync"):
                    os.sync()

                if os.path.exists(QMI):
                    if not await self._set_radio("online"):
                        return False, "无法确认射频已开启，请检查基带状态"
                    mid = await self.get_modem_id(refresh=True)
                    if mid:
                        mj = await self._mm_json(["-m", mid], timeout=6)
                        state = (mj or {}).get("modem", {}).get("generic", {}).get("state")
                        if state == "disabled":
                            await run_cmd(["mmcli", "-m", mid, "--set-power-state-on"], timeout=15)
                            await run_cmd(["mmcli", "-m", mid, "--enable"], timeout=15)
                    ok, msg = await self._confirm_sim(allow_wake=True)
                    if not ok:
                        return False, msg
                    self._sim_reenable_grace_until = time.monotonic() + 15
                    self.db.log_event("info", "modem", "已重新开启 SIM 蜂窝射频，外置卡已识别")
                    return True, "已重新开启 SIM 蜂窝射频，" + msg

            # Drop the Python flock before the child opens the same lock. Keep
            # the asyncio lock throughout. The script rechecks the flag after locking.
            return await self._run_recovery("从冷休眠开启 SIM")

    async def maintain_sim(self, status: dict):
        """Only the background worker may reconcile MM. Never cycle UIM in a status read."""
        if (self.is_sim_radio_disabled() or self.is_sim_busy() or self._euicc_lock.locked()
                or self.db.get_setting("airplane_mode", False)):
            return
        mid = status.get("modem_id")
        if not mid:
            return
        state = status.get("state")
        sim = status.get("sim") or {}
        if sim.get("present"):
            self._sim_heal_attempts = 0
            self._last_slot_event = ""
        elif state == "failed" and status.get("state_failed_reason") in ("sim-missing", "sim-failure"):
            slot = status.get("slot1_state", "unknown")
            if slot != self._last_slot_event:
                self.db.log_event("warn", "sim-health", f"外置 Slot 1 {slot}，基带 {status['state_failed_reason']}")
                self._last_slot_event = slot
            if (slot not in ("ready", "power-down") or not self.db.get_setting("watchdog_enabled", True)
                    or (slot == "power-down" and not wake_allowed()) or self._sim_heal_attempts >= 1):
                return
            async with self._recover_lock:
                with _file_recover_lock() as acquired:
                    if (not acquired or self._sim_heal_attempts or self.is_sim_radio_disabled()
                            or self.db.get_setting("airplane_mode", False)):
                        return
                    current = await self._read_slot(force=True)
                    if current == slot == "power-down":
                        current = await self._wake_powered_down_slot()
                    if current != "ready":
                        return
                    # A slow probe may already have succeeded while the slot was waking.
                    mj = await self._mm_json(["-m", mid], timeout=6)
                    gen = (mj or {}).get("modem", {}).get("generic", {})
                    if (gen.get("state") != "failed" or _clean_mm(gen.get("sim"))
                            or gen.get("state-failed-reason") not in ("sim-missing", "sim-failure")):
                        return
                    self._sim_heal_attempts += 1
                    self._forget_modem()
                    self._sim_reenable_grace_until = time.monotonic() + 30
                    rc, _, _ = await run_cmd(["systemctl", "restart", "ModemManager"], timeout=25)
                    self.db.log_event("warn" if rc else "info", "sim-health",
                                      f"外置卡已就绪，重新探测 ModemManager rc={rc}")
            return
        else:
            return

        async with self._recover_lock:
            with _file_recover_lock() as acquired:
                if (not acquired or self.is_sim_radio_disabled() or self.db.get_setting("airplane_mode", False)
                        or mid != self._modem_id):
                    return
                if mid not in self._signal_setup_done:
                    await run_cmd(["mmcli", "-m", mid, "--signal-setup=5"], timeout=6)
                    self._signal_setup_done.add(mid)
                if state == "disabled":
                    if time.monotonic() - self._last_enable >= 60:
                        self._last_enable = time.monotonic()
                        await run_cmd(["mmcli", "-m", mid, "--enable"], timeout=15)
                    return
                if state not in ("enabled", "searching", "registered", "connected") or mid in self._mode_applied_modems:
                    return
                self._mode_applied_modems.add(mid)
                band = status.get("band_lock", "all")
                if band not in self.BAND_PRESETS:
                    band = "all"
                current = status.get("current_bands") or []
                if band != "all" or (current and "egsm" not in current):
                    await run_cmd(["mmcli", "-m", mid, "--set-current-bands=" + self.BAND_PRESETS[band][1]], timeout=15)
                if band != "all":
                    await run_cmd(["mmcli", "-m", mid, "--set-allowed-modes=4g"], timeout=15)
                elif self.db.get_setting("preferred_mode", "auto") == "auto" and "2g" not in status.get("current_modes", ""):
                    await self._apply_preferred_mode("auto")

    async def get_status(self) -> dict:
        if self._recover_lock.locked() or self._is_recover_lock_held():
            return {"present": False, "state": "initializing", "sim": {"present": False}}
        if self.is_sim_radio_disabled():
            status = {
                "present": False,
                "state": "sim-disabled",
                "sim_radio_disabled": True,
                "registration_state": "off",
                "is_roaming": False,
                "roam_guard_active": False,
                "operator_name": "SIM 已关闭",
                "operator_code": "",
                "signal_percent": 0,
                "sim": {"present": False, "iccid": "", "imsi": ""},
                "bearer": {"connected": False},
            }
            self._last_status = status
            return status
        mid = await self.get_modem_id(refresh=True)
        if not mid:
            status = {"present": False, "state": "no-modem", "sim": {"present": False}}
            self._last_status = status
            return status

        mj = await self._mm_json(["-m", mid])
        if not mj or "modem" not in mj:
            return {"present": False, "state": "error", "modem_id": mid, "sim": {"present": False}}

        m = mj["modem"]
        gen = m.get("generic", {})
        g3 = m.get("3gpp", {})

        # Signal metrics (mmcli first, fallback directly to QMI NAS signal info)
        query_signal = gen.get("state") not in ("failed", "locked", "disabled", "initializing")
        sig_j = await self._mm_json(["-m", mid, "--signal-get"], timeout=6) if query_signal else None
        signal_detail = {}
        if sig_j and "modem" in sig_j and "signal" in sig_j["modem"]:
            s = sig_j["modem"]["signal"]
            for tech in ("lte", "umts", "gsm", "5g"):
                td = s.get(tech, {})
                if isinstance(td, dict) and any(v not in (None, "--", "") for v in td.values()):
                    signal_detail["tech"] = tech.upper()
                    for k in ("rsrp", "rsrq", "snr", "rssi", "rscp", "ecio"):
                        if td.get(k) not in (None, "--", ""):
                            signal_detail[k] = td[k]
                    break
        if query_signal and not signal_detail:
            signal_detail = await self.get_qmi_signal_info()

        # SIM details
        sim_path = _clean_mm(gen.get("sim", ""))
        sim_info = {"present": False, "iccid": "", "imsi": "", "operator_name": "", "operator_id": ""}
        if sim_path:
            sim_id = sim_path.rstrip("/").split("/")[-1]
            sj = await self._mm_json(["-i", sim_id], timeout=6)
            if sj and "sim" in sj:
                sp = sj["sim"].get("properties", {})
                sim_info = {
                    "present": True,
                    "sim_id": sim_id,
                    "iccid": _clean_mm(sp.get("iccid", "")),
                    "imsi": _clean_mm(sp.get("imsi", "")),
                    "operator_name": _clean_mm(sp.get("operator-name", "")),
                    "operator_id": _clean_mm(sp.get("operator-code", "") or sp.get("operator-id", "")),
                    "active": sp.get("active", "yes"),
                }

        cur_state = _clean_mm(gen.get("state", ""))
        slot = "present" if sim_info["present"] else "unknown"
        if not sim_info["present"] and cur_state in ("failed", "locked") and not self.is_sim_busy():
            slot = await self._read_slot()

        # Active bearer IP (prefer the connected bearer if multiple exist)
        bearer_info = {}
        bearers = gen.get("bearers", [])
        for bpath in bearers:
            bid = bpath.rstrip("/").split("/")[-1]
            bj = await self._mm_json(["-b", bid], timeout=6)
            if bj and "bearer" in bj:
                b = bj["bearer"]
                cand = {
                    "connected": b.get("status", {}).get("connected") == "yes",
                    "interface": _clean_mm(b.get("status", {}).get("interface", "")),
                    "ipv4": b.get("ipv4-config", {}),
                    "ipv6": b.get("ipv6-config", {}),
                    "apn": _clean_mm(b.get("properties", {}).get("apn", "")),
                }
                if cand["connected"] or not bearer_info:
                    bearer_info = cand
                if cand["connected"]:
                    break

        rf_band = await self.get_qmi_rf_band() if query_signal else {}
        reg_state = _clean_mm(g3.get("registration-state", ""))
        op_name = _clean_mm(g3.get("operator-name", "")) or sim_info.get("operator_name", "")
        op_code = _clean_mm(g3.get("operator-code", ""))
        # QMI NAS fallback: ModemManager can lag in 'unknown'/'enabling' while MPSS is already registered/roaming.
        qmi_fallback_used = False
        if (not reg_state or reg_state in ("unknown", "idle")) and sim_info["present"]:
            qss = await self.get_qmi_serving_system()
            if qss.get("reg_state") == "registered" and "roaming_on" in qss:
                reg_state = "roaming" if qss.get("roaming_on") else "home"
                qmi_fallback_used = True
                if not op_code and qss.get("plmn"):
                    op_code = qss["plmn"]
                if not op_name and qss.get("operator_name"):
                    op_name = qss["operator_name"]
                if cur_state in ("enabled", "searching"):
                    cur_state = "registered"
        is_roaming = reg_state == "roaming"

        sq = gen.get("signal-quality", {})
        sig_pct = int(sq["value"]) if isinstance(sq, dict) and str(sq.get("value", "")).isdigit() else 0

        modes = _clean_mm(gen.get("current-modes", ""))
        access_tech = gen.get("access-technologies", [])
        if isinstance(access_tech, list):
            access_tech_str = ", ".join(x for x in access_tech if _clean_mm(x))
        else:
            access_tech_str = _clean_mm(access_tech)
        if not access_tech_str and rf_band.get("radio"):
            access_tech_str = str(rf_band["radio"]).lower()

        mfr = _clean_mm(gen.get("manufacturer", ""))
        mdl = _clean_mm(gen.get("model", ""))
        if mfr in ("", "0"):
            mfr = "Qualcomm MSM8916"
        if mdl in ("", "0"):
            mdl = "UFI103S_V02"

        status = {
            "present": True,
            "sim_radio_disabled": False,
            "modem_id": mid,
            "manufacturer": mfr,
            "model": mdl,
            "revision": _clean_mm(gen.get("revision", "")),
            "imei": _clean_mm(g3.get("imei", "")) or _clean_mm(gen.get("equipment-identifier", "")),
            "state": cur_state,
            "slot1_state": slot,
            "state_failed_reason": _clean_mm(gen.get("state-failed-reason", "")),
            "power_state": _clean_mm(gen.get("power-state", "")),
            "access_tech": access_tech_str,
            "current_modes": modes,
            "current_bands": gen.get("current-bands", []),
            "band_lock": self.db.get_setting("lte_band_lock", "all") or "all",
            "signal_percent": sig_pct,
            "signal_detail": signal_detail,
            "rf_band": rf_band,
            "operator_name": op_name,
            "operator_code": op_code,
            "registration_state": reg_state,
            "is_roaming": is_roaming,
            "qmi_reg_fallback": qmi_fallback_used,
            "own_numbers": gen.get("own-numbers", []),
            "sim": sim_info,
            "bearer": bearer_info,
            "roam_guard_active": self._is_data_blocked_by_guard(is_roaming, sim_info.get("iccid", "")),
        }
        self._last_status = status

        # Detect SIM/eSIM hot change
        cur_iccid = sim_info.get("iccid", "")
        if cur_iccid and self._last_iccid and cur_iccid != self._last_iccid:
            self.db.log_event("info", "sim", f"SIM/eSIM 已变更: {self._last_iccid} -> {cur_iccid}")
            self.forwarder.enqueue_event(
                "sim_change",
                "SIM 管理",
                f"检测到 SIM/eSIM 切换\n旧 ICCID: {self._last_iccid}\n新 ICCID: {cur_iccid}\n运营商: {status['operator_name']}",
                sim_iccid=cur_iccid,
                operator=status["operator_name"],
            )
        if cur_iccid:
            self._last_iccid = cur_iccid
        return status

    def _is_data_blocked_by_guard(self, is_roaming: bool, iccid: str) -> bool:
        if self.db.get_setting("roam_guard_enabled", True) and is_roaming:
            return True
        blocked = self.db.get_setting("roam_guard_blocked_iccids", []) or []
        if iccid and iccid in blocked:
            return True
        return False

    async def enforce_roam_guard(self, status: dict | None = None):
        if self.is_sim_radio_disabled():
            return
        st = status or self._last_status
        if not st or not st.get("present"):
            return
        should_block = self._is_data_blocked_by_guard(
            bool(st.get("is_roaming")), st.get("sim", {}).get("iccid", "")
        )
        want_data = bool(self.db.get_setting("mobile_data_enabled", False))
        bearer_up = bool(st.get("bearer", {}).get("connected"))
        if (should_block or not want_data) and bearer_up:
            reason = "漫游防扣费保护" if should_block else "移动数据已关闭"
            self.db.log_event("warn", "roam_guard", f"自动断开移动数据连接 ({reason})")
            await self.disconnect_mobile_data()

    async def disconnect_mobile_data(self) -> tuple[bool, str]:
        await run_cmd(["nmcli", "connection", "modify", "ufi-cellular", "connection.autoconnect", "no"], timeout=10)
        await run_cmd(["nmcli", "connection", "down", "ufi-cellular"], timeout=15)
        mid = await self.get_modem_id()
        if mid:
            await run_cmd(["mmcli", "-m", mid, "--simple-disconnect"], timeout=15)
        return True, "已断开移动数据"

    def _radio_block(self):
        if self.is_sim_radio_disabled():
            return "SIM 卡当前处于手动关闭状态，请先开启 SIM 卡"
        if self.db.get_setting("airplane_mode", False):
            return "请先退出飞行模式"
        if self.is_sim_busy():
            return "基带或卡片正在操作，请稍后再试"
        return ""

    def can_redial(self, st):
        return (not self._radio_block() and self.db.get_setting("mobile_data_enabled", False)
                and st.get("sim", {}).get("present") and st.get("registration_state") in ("home", "roaming")
                and not self._is_data_blocked_by_guard(st["registration_state"] == "roaming",
                                                       st["sim"].get("iccid", ""))
                and not st.get("bearer", {}).get("connected"))

    async def apply_mobile_data(self, enabled: bool) -> tuple[bool, str]:
        if not enabled:
            self.db.set_setting("mobile_data_enabled", False)
            return await self.disconnect_mobile_data()
        if reason := self._radio_block():
            return False, reason
        st = await self.get_status()
        if (not st.get("sim", {}).get("present") or st.get("registration_state") not in ("home", "roaming")
                or self._radio_block()):
            return False, "尚未确认 SIM 驻网状态，已拒绝拨号"
        if self._is_data_blocked_by_guard(bool(st.get("is_roaming")), st.get("sim", {}).get("iccid", "")):
            self.db.set_setting("mobile_data_enabled", False)
            return False, "漫游防扣费锁已开启（当前处于漫游状态或该卡在禁流白名单），已拒绝开启移动数据！如需使用漫游流量请先关闭「漫游防扣费硬锁」。"

        self.db.set_setting("mobile_data_enabled", True)
        # Find active APN profile (explicit active > DB MCCMNC match > smart carrier fallback)
        mccmnc = (
            st.get("sim", {}).get("operator_id", "")
            or st.get("operator_code", "")
            or (st.get("sim", {}).get("imsi", "")[:5])
        )
        apn_cfg = self._get_active_apn(mccmnc)
        roam_guard = bool(self.db.get_setting("roam_guard_enabled", True))

        # Sync 3GPP Initial Default EPS Bearer APN so factory China Telecom 'ctlte' NV doesn't mismatch CMCC/Unicom/eSIM
        mid = st.get("modem_id") or await self.get_modem_id()
        if mid and apn_cfg.get("apn"):
            ipt_eps = apn_cfg.get("ip_type", "ipv4v6")
            await run_cmd(
                ["mmcli", "-m", mid, f"--3gpp-set-initial-eps-bearer-settings=apn={apn_cfg['apn']},ip-type={ipt_eps}"],
                timeout=10,
            )

        # Delete & recreate NM gsm profile cleanly WITHOUT autoconnect race!
        # (Creating with autoconnect=yes caused NM to auto-dial and collide with explicit `nmcli up`,
        # triggering QMI WDS IPv4 CallFailed.)
        await run_cmd(["nmcli", "connection", "delete", "ufi-cellular"], timeout=10)
        cmd = [
            "nmcli", "connection", "add", "type", "gsm",
            "ifname", "*", "con-name", "ufi-cellular",
            "gsm.home-only", "yes" if roam_guard else "no",
            "connection.autoconnect", "no",
        ]
        if apn_cfg.get("apn"):
            cmd += ["apn", apn_cfg["apn"]]
        if apn_cfg.get("username"):
            cmd += ["gsm.username", apn_cfg["username"]]
        if apn_cfg.get("password"):
            cmd += ["gsm.password", apn_cfg["password"]]
        ip_type = apn_cfg.get("ip_type", "ipv4v6")
        if ip_type == "ipv4":
            cmd += ["ipv4.method", "auto", "ipv4.may-fail", "no", "ipv6.method", "disabled"]
        elif ip_type == "ipv6":
            cmd += ["ipv4.method", "disabled", "ipv6.method", "auto", "ipv6.may-fail", "no"]
        else:
            cmd += ["ipv4.method", "auto", "ipv4.may-fail", "no", "ipv6.method", "auto", "ipv6.may-fail", "yes"]

        rc, out, err = await run_cmd(cmd, timeout=15)
        if rc != 0:
            return False, f"创建蜂窝配置失败: {err or out}"
        if self._radio_block() or not self.db.get_setting("mobile_data_enabled", False):
            return False, "已取消拨号"
        rc2, out2, err2 = await run_cmd(["nmcli", "connection", "up", "ufi-cellular"], timeout=35)
        # If dual-stack ipv4v6 failed IPv4 WDS, automatically fall back to rock-solid IPv4-only
        if rc2 != 0 and ip_type == "ipv4v6":
            await run_cmd(["nmcli", "connection", "modify", "ufi-cellular", "ipv6.method", "disabled"], timeout=10)
            await asyncio.sleep(1.0)
            if self._radio_block() or not self.db.get_setting("mobile_data_enabled", False):
                return False, "已取消拨号"
            rc2, out2, err2 = await run_cmd(["nmcli", "connection", "up", "ufi-cellular"], timeout=35)
        if rc2 != 0:
            return False, f"拨号失败: {err2 or out2}"
        # Leave autoconnect off. Only the worker can check the current SIM and guard before redial.
        if self._radio_block() or not self.db.get_setting("mobile_data_enabled", False):
            await self.disconnect_mobile_data()
            return False, "已取消拨号"
        return True, f"移动数据已连接 (APN: {apn_cfg.get('apn') or '自动'})"

    def _get_active_apn(self, mccmnc: str = "") -> dict:
        code = (mccmnc or "").strip()[:5]
        with self.db.conn() as c:
            row = c.execute("SELECT * FROM apn_profiles WHERE is_active=1 LIMIT 1").fetchone()
            if row:
                return dict(row)
            if code:
                row = c.execute("SELECT * FROM apn_profiles WHERE mcc_mnc=? LIMIT 1", (code,)).fetchone()
                if row:
                    return dict(row)
        # Smart multi-PLMN fallback for China Mobile / Unicom / Telecom / HK / UK giffgaff
        fallback_map = {
            "46000": ("cmnet", "", "", "ipv4v6"),
            "46002": ("cmnet", "", "", "ipv4v6"),
            "46004": ("cmnet", "", "", "ipv4v6"),
            "46007": ("cmnet", "", "", "ipv4v6"),
            "46008": ("cmnet", "", "", "ipv4v6"),
            "46001": ("3gnet", "", "", "ipv4v6"),
            "46006": ("3gnet", "", "", "ipv4v6"),
            "46009": ("3gnet", "", "", "ipv4v6"),
            "46003": ("ctlte", "", "", "ipv4v6"),
            "46005": ("ctlte", "", "", "ipv4v6"),
            "46011": ("ctlte", "", "", "ipv4v6"),
            "45403": ("ctnet", "", "", "ipv4v6"),
            "45407": ("ctnet", "", "", "ipv4v6"),
            "45431": ("ctnet", "", "", "ipv4v6"),
            "45507": ("ctnet", "", "", "ipv4v6"),
            "23410": ("giffgaff.com", "gg", "p", "ipv4"),
        }
        if code in fallback_map:
            apn, user, pwd, ipt = fallback_map[code]
            return {"apn": apn, "username": user, "password": pwd, "ip_type": ipt}
        return {"apn": "", "username": "", "password": "", "ip_type": "ipv4v6"}

    async def set_preferred_mode(self, mode: str) -> tuple[bool, str]:
        if reason := self._radio_block():
            return False, reason
        return await self._apply_preferred_mode(mode)

    async def _apply_preferred_mode(self, mode):
        mid = await self.get_modem_id()
        if not mid:
            return False, "未检测到基带"
        mode_map = {
            "auto": ("2g|3g|4g", "4g"),
            "4g": ("4g", "none"),
            "3g4g": ("3g|4g", "4g"),
            "3g": ("3g", "none"),
            "2g": ("2g", "none"),
        }
        if mode not in mode_map:
            return False, f"不支持的制式: {mode}"
        allowed, pref = mode_map[mode]
        cmd = ["mmcli", "-m", mid, f"--set-allowed-modes={allowed}"]
        if pref != "none":
            cmd.append(f"--set-preferred-mode={pref}")
        rc, out, err = await run_cmd(cmd, timeout=20)
        if rc != 0:
            return False, err or out
        self.db.set_setting("preferred_mode", mode)
        return True, f"已切换网络制式为 {mode}"

    async def scan_operators(self) -> tuple[bool, list | str]:
        if reason := self._radio_block():
            return False, reason
        mid = await self.get_modem_id()
        if not mid:
            return False, "未检测到基带"
        rc, out, err = await run_cmd(["mmcli", "-m", mid, "--3gpp-scan", "--timeout=120", "-J"], timeout=130)
        if rc != 0:
            return False, err or out
        try:
            data = json.loads(out)
            raw_nets = data.get("modem", {}).get("3gpp", {}).get("scan-networks", [])
            nets = []
            for item in raw_nets:
                if isinstance(item, dict):
                    nets.append(item)
                elif isinstance(item, str):
                    # ModemManager 1.20 -J returns strings like:
                    # "operator-code: 46000, operator-name: CMCC, access-technologies: lte, availability: current"
                    parsed = {}
                    for part in item.split(","):
                        if ":" in part:
                            k, v = part.split(":", 1)
                            parsed[k.strip()] = v.strip()
                    nets.append(
                        {
                            "operator-code": parsed.get("operator-code", ""),
                            "operator-long": parsed.get("operator-name", "") or parsed.get("operator-code", ""),
                            "access-technology": parsed.get("access-technologies", "") or parsed.get("access-technology", ""),
                            "availability": parsed.get("availability", ""),
                        }
                    )
            return True, nets
        except Exception as e:
            return False, str(e)

    async def register_operator(self, operator_code: str) -> tuple[bool, str]:
        if reason := self._radio_block():
            return False, reason
        mid = await self.get_modem_id()
        if not mid:
            return False, "未检测到基带"
        if not operator_code or operator_code == "auto":
            rc, out, err = await run_cmd(["mmcli", "-m", mid, "--3gpp-register-home"], timeout=35)
        else:
            rc, out, err = await run_cmd(
                ["mmcli", "-m", mid, f"--3gpp-register-in-operator={operator_code}"], timeout=45
            )
        if rc != 0:
            return False, err or out
        return True, out.strip() or "注册指令已发送"

    async def set_airplane_mode(self, on: bool) -> tuple[bool, str]:
        if self.is_sim_busy():
            return False, "基带或卡片正在操作，请稍后再试"
        async with self._recover_lock:
            with _file_recover_lock() as acquired:
                if not acquired:
                    return False, "BUSY: 基带操作正在进行中"
                return await self._set_airplane_mode(on)

    async def _set_airplane_mode(self, on):
        if self.is_sim_radio_disabled():
            if not on:
                self.db.set_setting("airplane_mode", False)
                return True, "已退出飞行模式，SIM 开关仍关闭"
            return False, "SIM 卡当前处于手动关闭状态，请先开启 SIM 卡"
        mid = await self.get_modem_id()
        if not mid:
            return False, "未检测到基带"
        if on:
            await self.disconnect_mobile_data()
            await run_cmd(["mmcli", "-m", mid, "--disable"], timeout=15)
            await run_cmd(["mmcli", "-m", mid, "--set-power-state-low"], timeout=20)
            if not await self._set_radio("low-power"):
                return False, "无法确认射频已关闭"
        else:
            if not await self._set_radio("online"):
                return False, "无法确认射频已开启，请检查基带状态"
            await run_cmd(["mmcli", "-m", mid, "--enable"], timeout=20)
        self.db.set_setting("airplane_mode", on)
        return (True, "飞行模式已开启") if on else await self._confirm_sim(allow_wake=True)

    async def set_lte_bands(self, preset: str) -> tuple[bool, str]:
        if reason := self._radio_block():
            return False, reason
        preset = (preset or "all").strip().lower()
        if preset not in self.BAND_PRESETS:
            return False, f"不支持的频段预设: {preset}"
        mid = await self.get_modem_id()
        if not mid:
            return False, "未检测到基带"
        label, bands_str = self.BAND_PRESETS[preset]
        if preset != "all":
            await run_cmd(["mmcli", "-m", mid, "--set-allowed-modes=4g"], timeout=15)
        rc, out, err = await run_cmd(["mmcli", "-m", mid, f"--set-current-bands={bands_str}"], timeout=20)
        if rc != 0:
            return False, err or out
        self.db.set_setting("lte_band_lock", preset)
        if preset == "all":
            pref = self.db.get_setting("preferred_mode", "auto") or "auto"
            await self.set_preferred_mode(pref)
        if self.db.get_setting("mobile_data_enabled", False):
            asyncio.create_task(self._redial_after_band_change())
        self.db.log_event("info", "modem", f"已应用频段策略: {label} ({bands_str})")
        return True, f"已应用频段策略：{label}"

    async def _redial_after_band_change(self):
        await asyncio.sleep(4.0)
        if self.db.get_setting("mobile_data_enabled", False) and not self._radio_block():
            if self.can_redial(await self.get_status()):
                await run_cmd(["nmcli", "connection", "up", "ufi-cellular"], timeout=25)

    async def send_ussd(self, code: str, cancel: bool = False) -> tuple[bool, str]:
        if reason := self._radio_block():
            return False, reason
        mid = await self.get_modem_id()
        if not mid:
            return False, "未检测到基带"
        if cancel:
            rc, out, err = await run_cmd(["mmcli", "-m", mid, "--3gpp-ussd-cancel"], timeout=15)
            return rc == 0, (out or err).strip() or "已取消 USSD 会话"
        code = (code or "").strip()
        if not code:
            return False, "请输入 USSD 指令（如 *100#）"
        await run_cmd(["mmcli", "-m", mid, "--3gpp-ussd-cancel"], timeout=5)
        rc, out, err = await run_cmd(["mmcli", "-m", mid, f"--3gpp-ussd-initiate={code}", "--timeout=45"], timeout=50)
        if rc != 0:
            rc, out, err = await run_cmd(["mmcli", "-m", mid, f"--3gpp-ussd-respond={code}", "--timeout=45"], timeout=50)
        return rc == 0, (out or err).strip()

    async def _run_recovery(self, reason):
        """Caller holds the asyncio lock. The shell owns the interprocess lock."""
        if self.is_sim_radio_disabled() or self.db.get_setting("airplane_mode", False):
            return False, "SIM 卡处于手动关闭或飞行模式"
        script = "/usr/local/sbin/ufi-modem-recover.sh"
        if not os.path.exists(script):
            return False, "找不到基带恢复脚本"
        self._forget_modem()
        self.db.log_event("warn", "watchdog", f"执行基带 MPSS 热恢复 ({reason})")
        rc, out, err = await run_cmd([script], timeout=220)
        lines = (out + "\n" + err).strip().splitlines()
        last = lines[-1] if lines else ""
        self._sim_reenable_grace_until = time.monotonic() + 30
        if rc == 75 or any(s.startswith("BUSY:") for s in lines):
            return False, "BUSY: 基带恢复正在进行中"
        if rc == 3 or any(s.startswith("SKIPPED:") for s in lines):
            return False, "基带恢复已跳过，请检查 SIM 开关"
        if rc == 2 and os.path.exists(QMI):
            return self._sim_error(await self._read_slot(force=True))
        if rc or not last.startswith("OK:") or not os.path.exists(QMI):
            self.db.log_event("error", "watchdog", f"基带热恢复未完成 rc={rc}")
            return False, "基带恢复未完成，请查看启动日志"
        ok, msg = await self._confirm_sim()
        if ok:
            self.db.log_event("info", "watchdog", f"{reason}，{msg}")
        return ok, msg

    async def recover_mpss(self, reason: str = "手动/看门狗恢复") -> tuple[bool, str]:
        if self.is_sim_radio_disabled():
            return False, "SIM 卡当前处于手动关闭状态，请先开启 SIM 卡"
        if self.is_sim_busy():
            return False, "BUSY: 基带或卡片操作正在进行中"
        async with self._recover_lock:
            return await self._run_recovery(reason)

    async def reset_modem(self, hard: bool = False) -> tuple[bool, str]:
        if self.is_sim_radio_disabled():
            return False, "SIM 卡当前处于手动关闭状态，请先开启 SIM 卡"
        if self.db.get_setting("airplane_mode", False):
            return False, "请先退出飞行模式"
        if self.is_sim_busy():
            return False, "BUSY: 基带或卡片操作正在进行中"
        if hard:
            return await self.recover_mpss("手动 MPSS 热恢复")
        if not os.path.exists(QMI):
            return False, "未检测到 QMI 端口，请检查基带状态"
        async with self._recover_lock:
            with _file_recover_lock() as acquired:
                if not acquired or self.is_sim_radio_disabled():
                    return False, "BUSY: 基带操作正在进行中"
                # A soft reset must not power off UIM or bounce the remote processor.
                self._forget_modem()
                self._sim_reenable_grace_until = time.monotonic() + 30
                rc, _, _ = await run_cmd(["systemctl", "restart", "ModemManager"], timeout=25)
                if rc or not os.path.exists(QMI):
                    return False, "基带管理服务重启失败或 QMI 端口未就绪"
                return await self._confirm_sim()

    # ---------------- SMS ----------------

    async def poll_incoming_sms(self) -> int:
        if (self.is_sim_radio_disabled() or self._recover_lock.locked() or self._is_recover_lock_held()
                or self._euicc_lock.locked() or self._last_status.get("state") in ("failed", "locked", "disabled")
                or self.db.get_setting("airplane_mode", False)):
            return 0
        mid = await self.get_modem_id()
        if not mid:
            return 0
        j = await self._mm_json(["-m", mid, "--messaging-list-sms"], timeout=10)
        if not j:
            return 0
        sms_list = j.get("modem.messaging.sms", [])
        if not sms_list:
            return 0

        new_count = 0
        st = self._last_status or {}
        sim_iccid = st.get("sim", {}).get("iccid", "")
        operator = st.get("operator_name", "")
        auto_del = bool(self.db.get_setting("sms_auto_delete_modem", True))

        for spath in sms_list:
            sid = spath.rstrip("/").split("/")[-1]
            sj = await self._mm_json(["-s", sid], timeout=10)
            if not sj or "sms" not in sj:
                continue
            sms = sj["sms"]
            props = sms.get("properties", {})
            content = sms.get("content", {})
            state = props.get("state", "")
            # A multipart SMS is already a "deliver" PDU while still receiving.
            # Do not commit or delete it until ModemManager has every segment.
            if state != "received":
                continue
            peer = content.get("number", "") or "未知号码"
            text = content.get("text", "")
            ts = _clean_mm(props.get("timestamp"))

            if not text and content.get("data"):
                text = f"[二进制短信] {content.get('data')}"

            # A failed commit leaves the modem copy available for the next poll.
            if self.forwarder.receive_sms(peer, text, sid, sim_iccid, operator, ts):
                new_count += 1
            if auto_del:
                await run_cmd(["mmcli", "-m", mid, f"--messaging-delete-sms={sid}"], timeout=8)
        return new_count

    async def send_sms(self, number: str, text: str) -> tuple[bool, str, int]:
        if reason := self._radio_block():
            return False, reason, 0
        mid = await self.get_modem_id()
        if not mid:
            return False, "未检测到基带", 0
        number = number.strip()
        if not number or not text:
            return False, "号码和短信内容不能为空", 0
        st = self._last_status or {}
        sim_iccid = st.get("sim", {}).get("iccid", "")
        operator = st.get("operator_name", "")

        arg = f"number='{_mm_escape(number)}',text='{_mm_escape(text)}'"
        rc, out, err = await run_cmd(["mmcli", "-m", mid, f"--messaging-create-sms={arg}"], timeout=15)
        if rc != 0:
            reason = (err or out).strip()
            self.db.log_event("error", "sms", f"创建短信失败 -> {number}", reason)
            db_id, _ = self.db.add_sms("out", number, text, sim_iccid=sim_iccid, operator=operator, status="failed")
            return False, f"创建短信失败: {reason}", db_id

        m = re.search(r"/SMS/(\d+)", out)
        if not m:
            self.db.log_event("error", "sms", f"无法解析短信对象路径 -> {number}", out.strip())
            db_id, _ = self.db.add_sms("out", number, text, sim_iccid=sim_iccid, operator=operator, status="failed")
            return False, f"无法解析短信 ID: {out}", db_id

        sid = m.group(1)
        rc2, out2, err2 = await run_cmd(["mmcli", "-s", sid, "--send"], timeout=45)
        # Clean modem outgoing slot after send attempt
        await run_cmd(["mmcli", "-m", mid, f"--messaging-delete-sms={sid}"], timeout=8)
        status = "sent" if rc2 == 0 else "failed"
        db_id, _ = self.db.add_sms("out", number, text, modem_sms_id=sid, sim_iccid=sim_iccid, operator=operator, status=status)
        if rc2 != 0:
            reason = (err2 or out2).strip()
            op_disp = st.get("operator_name", "") or operator
            reg_disp = st.get("registration_state", "")
            self.db.log_event("error", "sms", f"短信发送失败 -> {number} ({op_disp} {reg_disp})".strip(), reason)
            return False, f"发送失败: {reason}", db_id
        return True, "短信已发送", db_id

    # ---------------- VOICE AUTO-REJECT ----------------

    async def poll_and_handle_calls(self):
        if (self.is_sim_radio_disabled() or self._recover_lock.locked() or self._is_recover_lock_held()
                or self._euicc_lock.locked() or self._last_status.get("state") in ("failed", "locked", "disabled")
                or self.db.get_setting("airplane_mode", False)):
            return
        mid = await self.get_modem_id()
        if not mid:
            return
        j = await self._mm_json(["-m", mid, "--voice-list-calls"], timeout=6)
        if not j:
            return
        calls = j.get("modem.voice.call", [])
        now = time.time()
        # Prune old seen call IDs
        self._seen_calls = {k: v for k, v in self._seen_calls.items() if now - v < 300}
        if not calls:
            return

        auto_reject = bool(self.db.get_setting("call_auto_reject", True))
        delay_ms = int(self.db.get_setting("call_reject_delay_ms", 500) or 0)
        whitelist = set(self.db.get_setting("call_whitelist", []) or [])
        st = self._last_status or {}
        sim_iccid = st.get("sim", {}).get("iccid", "")
        operator = st.get("operator_name", "")

        for cpath in calls:
            cid = cpath.rstrip("/").split("/")[-1]
            cj = await self._mm_json(["-o", cid], timeout=6)
            if not cj or "call" not in cj:
                continue
            call = cj["call"]
            props = call.get("properties", {})
            state = _clean_mm(props.get("state", ""))
            direction = _clean_mm(props.get("direction", ""))
            caller = _clean_mm(props.get("number", "")) or "未知/隐藏号码"

            if state == "terminated":
                await run_cmd(["mmcli", "-m", mid, f"--voice-delete-call={cid}"], timeout=6)
                continue

            if direction == "incoming" and state in ("ringing-in", "waiting") and cid not in self._seen_calls:
                self._seen_calls[cid] = now
                action = "missed"
                note = ""
                if auto_reject:
                    if delay_ms > 0:
                        await asyncio.sleep(min(delay_ms, 5000) / 1000.0)
                    # Re-check caller number after delay in case CLIP arrived slightly after first RING
                    if caller == "未知/隐藏号码":
                        cj2 = await self._mm_json(["-o", cid], timeout=5)
                        if cj2 and "call" in cj2:
                            caller = _clean_mm(cj2["call"].get("properties", {}).get("number", "")) or caller
                    if caller in whitelist:
                        note = "白名单号码，未自动拒接"
                    else:
                        rc_h, out_h, err_h = await run_cmd(["mmcli", "-o", cid, "--hangup"], timeout=10)
                        action = "rejected" if rc_h == 0 else "reject_failed"
                        note = (out_h or err_h).strip()
                elif caller in whitelist:
                    note = "白名单号码，未自动拒接"

                log_id = self.db.add_call_log(
                    caller=caller,
                    action=action,
                    sim_iccid=sim_iccid,
                    operator=operator,
                    note=note,
                )
                content = f"收到来电：{caller}\n处理结果：{'已自动拒接' if action == 'rejected' else action}"
                if note:
                    content += f"\n备注：{note}"
                self.forwarder.enqueue_event(
                    "call_in",
                    caller,
                    content,
                    sim_iccid=sim_iccid,
                    operator=operator,
                    event_ref_id=log_id,
                )

    # ---------------- eUICC / eSIM (lpac) ----------------

    def _lpac_bin(self) -> str | None:
        for p in ("/usr/local/bin/lpac", "/usr/bin/lpac", "/opt/lpac/lpac"):
            if os.path.exists(p) and os.access(p, os.X_OK):
                return p
        return shutil.which("lpac")

    async def _run_lpac(self, args: list[str], timeout: int = 35) -> tuple[bool, dict | list | str]:
        lpac = self._lpac_bin()
        if not lpac:
            return False, "lpac 尚未安装"
        env = os.environ.copy()
        apdu_driver = self.db.get_setting("lpac_apdu_driver", "qmi")
        env["LPAC_APDU"] = apdu_driver
        env["LPAC_HTTP"] = "curl"
        env["LD_LIBRARY_PATH"] = "/opt/lpac/lib:/usr/local/lib:/usr/lib:" + env.get("LD_LIBRARY_PATH", "")
        qmi_dev = self.db.get_setting("lpac_qmi_device", "") or ("/dev/wwan0qmi0" if os.path.exists("/dev/wwan0qmi0") else "")
        if qmi_dev:
            env["LPAC_APDU_QMI_DEVICE"] = qmi_dev
            env["QMI_DEVICE"] = qmi_dev
        at_dev = self.db.get_setting("lpac_at_device", "") or ("/dev/wwan0at1" if os.path.exists("/dev/wwan0at1") else "")
        if at_dev:
            env["LPAC_APDU_AT_DEVICE"] = at_dev
            env["AT_DEVICE"] = at_dev
        env["QMI_USE_PROXY"] = "1"
        slot = str(self.db.get_setting("lpac_uim_slot", 1) or 1)
        env["LPAC_APDU_QMI_UIM_SLOT"] = slot
        env["UIM_SLOT"] = slot

        async with self._euicc_lock:
            if self.is_sim_radio_disabled() or self._recover_lock.locked() or self._is_recover_lock_held():
                return False, "基带正在恢复或已关闭"
            proc = await asyncio.create_subprocess_exec(
                lpac, *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
            )
            try:
                out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            except asyncio.TimeoutError:
                proc.kill()
                return False, "lpac 执行超时"

        out_s = out.decode("utf-8", errors="replace").strip()
        err_s = err.decode("utf-8", errors="replace").strip()
        # lpac outputs JSON lines; last lpa JSON object holds the result
        parsed = None
        for line in out_s.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                obj = json.loads(line)
                if obj.get("type") == "lpa":
                    parsed = obj
            except Exception:
                pass
        if parsed is not None:
            payload = parsed.get("payload", {})
            if payload.get("code", 0) == 0:
                return True, payload.get("data")
            return False, payload.get("message") or json.dumps(payload, ensure_ascii=False)
        if proc.returncode != 0:
            return False, err_s or out_s or f"lpac exit {proc.returncode}"
        return True, out_s

    async def euicc_get_all(self) -> dict:
        if self.is_sim_radio_disabled():
            return {"available": True, "card_detected": False, "error": "SIM 卡当前处于手动关闭状态，请先开启 SIM 卡", "chip": None, "profiles": []}
        lpac = self._lpac_bin()
        if not lpac:
            return {"available": False, "error": "lpac 未安装", "chip": None, "profiles": []}
        ok_c, chip = await self._run_lpac(["chip", "info"])
        if not ok_c:
            return {"available": True, "card_detected": False, "error": str(chip), "chip": None, "profiles": []}
        ok_p, profiles = await self._run_lpac(["profile", "list"])
        return {
            "available": True,
            "card_detected": True,
            "chip": chip,
            "profiles": profiles if ok_p and isinstance(profiles, list) else [],
            "error": "" if ok_p else str(profiles),
        }

    async def euicc_enable_profile(self, iccid: str, refresh_modem: bool = True) -> tuple[bool, str]:
        if self.is_sim_radio_disabled():
            return False, "SIM 卡当前处于手动关闭状态，请先开启 SIM 卡"
        if not re.fullmatch(r"[0-9A-Fa-f]{18,32}", iccid or ""):
            return False, "无效的 ICCID/AID 格式"
        # lpac v2.3.0 syntax: lpac profile enable <iccid> [1|0]; fallback to 0 for ECP removable eUICCs
        ok, res = await self._run_lpac(["profile", "enable", iccid, "1"])
        if not ok:
            ok, res = await self._run_lpac(["profile", "enable", iccid, "0"])
        if not ok:
            return False, f"切换 eSIM 失败: {res}"
        self.db.log_event("info", "euicc", f"已切换 eSIM Profile -> {iccid}")
        if refresh_modem:
            asyncio.create_task(self._delayed_modem_refresh())
        return True, f"已启用 eSIM ({iccid})，正在刷新基带注册..."

    async def euicc_disable_profile(self, iccid: str) -> tuple[bool, str]:
        if self.is_sim_radio_disabled():
            return False, "SIM 卡当前处于手动关闭状态，请先开启 SIM 卡"
        if not re.fullmatch(r"[0-9A-Fa-f]{18,32}", iccid or ""):
            return False, "无效的 ICCID/AID 格式"
        ok, res = await self._run_lpac(["profile", "disable", iccid, "1"])
        if not ok:
            ok, res = await self._run_lpac(["profile", "disable", iccid, "0"])
        if not ok:
            return False, f"停用失败: {res}"
        return True, f"已停用 eSIM ({iccid})"

    async def euicc_set_nickname(self, iccid: str, nickname: str) -> tuple[bool, str]:
        if self.is_sim_radio_disabled():
            return False, "SIM 卡当前处于手动关闭状态，请先开启 SIM 卡"
        if not re.fullmatch(r"[0-9A-Fa-f]{18,22}", iccid or ""):
            return False, "无效的 ICCID 格式"
        ok, res = await self._run_lpac(["profile", "nickname", iccid, nickname[:60]])
        if not ok:
            return False, f"修改备注失败: {res}"
        return True, "备注已更新"

    async def _delayed_modem_refresh(self):
        await asyncio.sleep(1.0)
        await self.reset_modem()
