import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ufi-manager"))

import modem_ctl


class FakeDB:
    def __init__(self, settings=None):
        self._s = dict(settings or {})
        self.events = []

    def get_setting(self, key, default=None):
        return self._s.get(key, default)

    def set_setting(self, key, val):
        self._s[key] = val

    def log_event(self, level, category, message, detail=""):
        self.events.append((level, category, message, detail))


class SimPowerTests(unittest.IsolatedAsyncioTestCase):
    async def test_disable_and_reenable_sim_radio_fast_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            flag = Path(tmp) / "sim-radio-off"
            db = FakeDB({"roam_guard_enabled": True, "mobile_data_enabled": True})
            mc = modem_ctl.ModemController(db, mock.Mock())
            calls = []

            async def fake_run(cmd, timeout=10):
                calls.append(cmd)
                if cmd == ["mmcli", "-L", "-J"]:
                    return 0, '{"modem-list": ["/org/freedesktop/ModemManager1/Modem/0"]}', ""
                if cmd == ["mmcli", "-m", "0", "-J"]:
                    return 0, '{"modem": {"generic": {"state": "disabled"}}}', ""
                return 0, "", ""

            with mock.patch.object(modem_ctl, "SIM_RADIO_OFF_FLAG", str(flag)), \
                 mock.patch.object(modem_ctl, "run_cmd", side_effect=fake_run), \
                 mock.patch.object(modem_ctl.shutil, "which", return_value="/usr/bin/qmicli"), \
                 mock.patch.object(modem_ctl.os.path, "exists", side_effect=lambda p: (p == str(flag) and flag.exists()) or p == "/dev/wwan0qmi0"), \
                 mock.patch.object(modem_ctl.asyncio, "sleep", return_value=None):
                ok, msg = await mc.set_sim_radio_disabled(True)
                self.assertTrue(ok)
                self.assertIn("注销基站", msg)
                self.assertTrue(flag.exists())
                self.assertTrue(db.get_setting("sim_radio_disabled"))
                self.assertFalse(db.get_setting("mobile_data_enabled"))
                self.assertTrue(any(c == ["mmcli", "-m", "0", "--disable"] for c in calls))
                self.assertTrue(any(c == ["mmcli", "-m", "0", "--set-power-state-low"] for c in calls))
                self.assertTrue(any("--dms-set-operating-mode=low-power" in c for c in calls))
                self.assertFalse(any(c == ["systemctl", "stop", "ModemManager"] for c in calls))

                # Status returns sim-disabled without calling mmcli
                calls.clear()
                st = await mc.get_status()
                self.assertEqual(st["state"], "sim-disabled")
                self.assertTrue(st["sim_radio_disabled"])
                self.assertFalse(st["present"])
                self.assertEqual(calls, [])

                # Recovery and mobile data refuse while disabled
                ok_r, msg_r = await mc.recover_mpss("test")
                self.assertFalse(ok_r)
                self.assertIn("手动关闭", msg_r)
                ok_d, msg_d = await mc.apply_mobile_data(True)
                self.assertFalse(ok_d)
                self.assertIn("手动关闭", msg_d)

                # Re-enable fast path (live modem present and not failed)
                calls.clear()
                ok_on, msg_on = await mc.set_sim_radio_disabled(False)
                self.assertTrue(ok_on)
                self.assertIn("重新开启", msg_on)
                self.assertFalse(flag.exists())
                self.assertFalse(db.get_setting("sim_radio_disabled"))
                self.assertTrue(any("--dms-set-operating-mode=online" in c for c in calls))
                self.assertTrue(any(c == ["mmcli", "-m", "0", "--set-power-state-on"] for c in calls))
                self.assertTrue(any(c == ["mmcli", "-m", "0", "--enable"] for c in calls))
                self.assertFalse(any("/usr/local/sbin/ufi-modem-recover.sh" in c for c in calls))
                self.assertTrue(mc.is_sim_busy())

    async def test_reenable_cold_boot_fallback_runs_recover(self):
        with tempfile.TemporaryDirectory() as tmp:
            flag = Path(tmp) / "sim-radio-off"
            flag.write_text("1\n", encoding="utf-8")
            db = FakeDB({"sim_radio_disabled": True})
            mc = modem_ctl.ModemController(db, mock.Mock())
            calls = []

            async def fake_run(cmd, timeout=10):
                calls.append(cmd)
                return 0, "", ""

            with mock.patch.object(modem_ctl, "SIM_RADIO_OFF_FLAG", str(flag)), \
                 mock.patch.object(modem_ctl, "run_cmd", side_effect=fake_run), \
                 mock.patch.object(modem_ctl.os.path, "exists", side_effect=lambda p: (p == str(flag) and flag.exists()) or p == "/usr/local/sbin/ufi-modem-recover.sh"):
                ok_on, msg_on = await mc.set_sim_radio_disabled(False)
                self.assertTrue(ok_on)
                self.assertIn("冷休眠", msg_on)
                self.assertFalse(flag.exists())
                self.assertTrue(any("/usr/local/sbin/ufi-modem-recover.sh" in c for c in calls))
                self.assertTrue(mc.is_sim_busy())

    async def test_concurrent_sim_heal_runs_once_without_modem_ready(self):
        import asyncio
        db = FakeDB({"roam_guard_enabled": True, "mobile_data_enabled": False})
        mc = modem_ctl.ModemController(db, mock.Mock())
        mc._signal_setup_done.add("0")
        calls = []

        async def fake_mm_json(args, timeout=15):
            if args == ["-m", "0"]:
                return {
                    "modem": {
                        "generic": {"state": "failed", "state-failed-reason": "sim-missing", "sim": "--", "bearers": []},
                        "3gpp": {},
                    }
                }
            return None

        async def fake_run(cmd, timeout=10):
            calls.append(cmd)
            if "--uim-get-card-status" in cmd:
                await asyncio.sleep(0.05)
                return 0, "Slot [1]:\n\tCard state: 'present'\n\tApplication state: 'ready'\n", ""
            return 0, "", ""

        with mock.patch.object(mc, "get_modem_id", return_value="0"), \
             mock.patch.object(mc, "_mm_json", side_effect=fake_mm_json), \
             mock.patch.object(modem_ctl, "run_cmd", side_effect=fake_run), \
             mock.patch.object(modem_ctl.shutil, "which", return_value="/usr/bin/qmicli"), \
             mock.patch.object(modem_ctl.os.path, "exists", side_effect=lambda p: p != modem_ctl.SIM_RADIO_OFF_FLAG):
            await asyncio.gather(mc.get_status(), mc.get_status())

        restart_calls = [c for c in calls if c == ["systemctl", "restart", "ModemManager"]]
        ready_calls = [c for c in calls if "/usr/local/sbin/ufi-modem-ready.sh" in c]
        self.assertEqual(len(restart_calls), 1)
        self.assertEqual(len(ready_calls), 0)
        self.assertTrue(mc.is_sim_busy())

    async def test_soft_reset_stops_mm_before_uim_power_and_euicc_guarded(self):
        db = FakeDB({"sim_radio_disabled": False})
        mc = modem_ctl.ModemController(db, mock.Mock())
        calls = []

        async def fake_run(cmd, timeout=10):
            calls.append(cmd)
            return 0, "", ""

        with mock.patch.object(modem_ctl, "run_cmd", side_effect=fake_run), \
             mock.patch.object(modem_ctl.shutil, "which", return_value="/usr/bin/qmicli"), \
             mock.patch.object(modem_ctl.os.path, "exists", side_effect=lambda p: p != modem_ctl.SIM_RADIO_OFF_FLAG), \
             mock.patch.object(modem_ctl.asyncio, "sleep", return_value=None):
            ok, _ = await mc.reset_modem(hard=False)
            self.assertTrue(ok)
            self.assertTrue(mc.is_sim_busy())

        stop_idx = next(i for i, c in enumerate(calls) if c == ["systemctl", "stop", "ModemManager"])
        poff_idx = next(i for i, c in enumerate(calls) if "--uim-sim-power-off=1" in c)
        start_idx = next(i for i, c in enumerate(calls) if c == ["systemctl", "start", "ModemManager"])
        self.assertLess(stop_idx, poff_idx)
        self.assertLess(poff_idx, start_idx)

        db.set_setting("sim_radio_disabled", True)
        res_get = await mc.euicc_get_all()
        self.assertFalse(res_get["card_detected"])
        self.assertIn("手动关闭", res_get["error"])
        ok_en, msg_en = await mc.euicc_enable_profile("89000000000000000001")
        self.assertFalse(ok_en)
        self.assertIn("手动关闭", msg_en)
        ok_dis, msg_dis = await mc.euicc_disable_profile("89000000000000000001")
        self.assertFalse(ok_dis)
        self.assertIn("手动关闭", msg_dis)
        ok_nn, msg_nn = await mc.euicc_set_nickname("89000000000000000001", "test")
        self.assertFalse(ok_nn)
        self.assertIn("手动关闭", msg_nn)


if __name__ == "__main__":
    unittest.main()
