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
    async def test_disable_and_reenable_sim_radio(self):
        with tempfile.TemporaryDirectory() as tmp:
            flag = Path(tmp) / "sim-radio-off"
            state_file = Path(tmp) / "state"
            state_file.write_text("running\n", encoding="utf-8")
            db = FakeDB({"roam_guard_enabled": True, "mobile_data_enabled": True})
            mc = modem_ctl.ModemController(db, mock.Mock())
            calls = []

            async def fake_run(cmd, timeout=10):
                calls.append(cmd)
                if cmd == ["mmcli", "-L"]:
                    return 0, "/org/freedesktop/ModemManager1/Modem/0\n", ""
                return 0, "", ""

            with mock.patch.object(modem_ctl, "SIM_RADIO_OFF_FLAG", str(flag)), \
                 mock.patch.object(modem_ctl, "run_cmd", side_effect=fake_run), \
                 mock.patch.object(modem_ctl.shutil, "which", return_value="/usr/bin/qmicli"), \
                 mock.patch.object(modem_ctl.os.path, "exists", side_effect=lambda p: p == str(flag) and flag.exists() or p in ("/dev/wwan0qmi0", str(state_file), "/usr/local/sbin/ufi-sim-mux.sh", "/usr/local/sbin/ufi-modem-ready.sh")), \
                 mock.patch.object(mc, "_find_mpss_state_path", return_value=str(state_file)), \
                 mock.patch.object(modem_ctl.asyncio, "sleep", return_value=None):
                ok, msg = await mc.set_sim_radio_disabled(True)
                self.assertTrue(ok)
                self.assertIn("物理关闭", msg)
                self.assertTrue(flag.exists())
                self.assertTrue(db.get_setting("sim_radio_disabled"))
                self.assertFalse(db.get_setting("mobile_data_enabled"))
                self.assertEqual(state_file.read_text(encoding="utf-8").strip(), "stop")
                self.assertTrue(any("--dms-set-operating-mode=low-power" in c for c in calls))
                self.assertTrue(any("--uim-sim-power-off=1" in c for c in calls))
                self.assertTrue(any(c == ["systemctl", "stop", "ModemManager"] for c in calls))
                self.assertTrue(any(c == ["systemctl", "stop", "rmtfs"] for c in calls))

                # Verify status returns sim-disabled without calling mmcli
                calls.clear()
                st = await mc.get_status()
                self.assertEqual(st["state"], "sim-disabled")
                self.assertTrue(st["sim_radio_disabled"])
                self.assertFalse(st["present"])
                self.assertEqual(calls, [])

                # Verify watchdog/recovery/mobile-data refuse while disabled
                ok_r, msg_r = await mc.recover_mpss("test")
                self.assertFalse(ok_r)
                self.assertIn("手动关闭", msg_r)
                ok_d, msg_d = await mc.apply_mobile_data(True)
                self.assertFalse(ok_d)
                self.assertIn("手动关闭", msg_d)

                # Re-enable
                state_file.write_text("offline\n", encoding="utf-8")
                ok_on, msg_on = await mc.set_sim_radio_disabled(False)
                self.assertTrue(ok_on)
                self.assertIn("重新开启", msg_on)
                self.assertFalse(flag.exists())
                self.assertFalse(db.get_setting("sim_radio_disabled"))
                self.assertEqual(state_file.read_text(encoding="utf-8").strip(), "start")
                self.assertTrue(any(c == ["systemctl", "start", "rmtfs"] for c in calls))
                self.assertTrue(any(c == ["systemctl", "start", "ModemManager"] for c in calls))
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


if __name__ == "__main__":
    unittest.main()
