import sys
import ast
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ufi-manager"))

import modem_ctl
import sim_slot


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
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        lock = mock.patch.object(modem_ctl, "MODEM_RECOVER_LOCK_PATH", str(Path(tmp.name) / "recover.lock"))
        lock.start()
        self.addCleanup(lock.stop)
        marker = Path(tmp.name) / "attempt"
        patch = mock.patch.object(sim_slot, "ATTEMPT", marker)
        patch.start()
        self.addCleanup(patch.stop)
        sync = mock.patch.object(modem_ctl.os, "sync", create=True)
        sync.start()
        self.addCleanup(sync.stop)

    async def test_disable_and_reenable_sim_radio_fast_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            flag = Path(tmp) / "sim-radio-off"
            qmi = Path(tmp) / "wwan0qmi0"
            qmi.touch()
            db = FakeDB({"roam_guard_enabled": True, "mobile_data_enabled": True})
            mc = modem_ctl.ModemController(db, mock.Mock())
            calls = []

            async def fake_run(cmd, timeout=10):
                calls.append(cmd)
                if cmd == ["mmcli", "-L", "-J"]:
                    return 0, '{"modem-list": ["/org/freedesktop/ModemManager1/Modem/0"]}', ""
                if cmd == ["mmcli", "-m", "0", "-J"]:
                    state = "searching" if any("--enable" in c for c in calls) else "disabled"
                    return 0, '{"modem": {"generic": {"state": "' + state + '", "sim": "/SIM/0"}}}', ""
                if "--dms-get-operating-mode" in cmd:
                    mode = "online" if any("--dms-set-operating-mode=online" in c for c in calls) else "low-power"
                    return 0, f"Mode: '{mode}'", ""
                if "--uim-get-card-status" in cmd:
                    return 0, "Slot [1]:\nCard state: 'present'\nApplication state: 'ready'", ""
                return 0, "", ""

            with mock.patch.object(modem_ctl, "SIM_RADIO_OFF_FLAG", str(flag)), \
                 mock.patch.object(modem_ctl, "run_cmd", side_effect=fake_run), \
                 mock.patch.object(modem_ctl.shutil, "which", return_value="/usr/bin/qmicli"), \
                 mock.patch.object(modem_ctl, "QMI", str(qmi)), \
                 mock.patch.object(modem_ctl.asyncio, "sleep", return_value=None):
                ok, msg = await mc.set_sim_radio_disabled(True)
                self.assertTrue(ok)
                self.assertIn("注销基站", msg)
                self.assertTrue(flag.exists())
                self.assertEqual(flag.read_text(encoding="utf-8"), "1\n")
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
                self.assertTrue(ok_on, msg_on)
                self.assertIn("重新开启", msg_on)
                self.assertFalse(flag.exists())
                self.assertFalse(db.get_setting("sim_radio_disabled"))
                self.assertTrue(any("--dms-set-operating-mode=online" in c for c in calls))
                self.assertTrue(any(c == ["mmcli", "-m", "0", "--set-power-state-on"] for c in calls))
                self.assertTrue(any(c == ["mmcli", "-m", "0", "--enable"] for c in calls))
                self.assertFalse(any("/usr/local/sbin/ufi-modem-recover.sh" in c for c in calls))
                self.assertNotIn("uim-sim-power", str(calls))
                self.assertTrue(mc.is_sim_busy())

    async def test_reenable_cold_boot_fallback_runs_recover(self):
        with tempfile.TemporaryDirectory() as tmp:
            flag = Path(tmp) / "sim-radio-off"
            flag.write_text("1\n", encoding="utf-8")
            qmi = Path(tmp) / "wwan0qmi0"
            # Path.exists can delegate to os.path.exists. Keep the real filesystem
            # for the flag, lock and QMI port, and simulate only the installed script.
            disk_exists = modem_ctl.os.path.exists

            def exists(path):
                return path == "/usr/local/sbin/ufi-modem-recover.sh" or disk_exists(path)

            db = FakeDB({"sim_radio_disabled": True})
            mc = modem_ctl.ModemController(db, mock.Mock())
            calls = []

            async def fake_run(cmd, timeout=10):
                calls.append(cmd)
                if cmd[0].endswith("recover.sh"):
                    self.assertFalse(mc._is_recover_lock_held())
                    self.assertTrue(mc._recover_lock.locked())
                    self.assertFalse(qmi.exists())
                    qmi.touch()
                    return 0, "OK: MPSS, QMI and SIM detected", ""
                if "--uim-get-card-status" in cmd:
                    return 0, "Slot [1]:\nCard state: 'present'\nApplication state: 'ready'", ""
                if cmd == ["mmcli", "-L", "-J"]:
                    return 0, '{"modem-list": ["/Modem/0"]}', ""
                if cmd == ["mmcli", "-m", "0", "-J"]:
                    return 0, '{"modem":{"generic":{"state":"registered","sim":"/SIM/0"}}}', ""
                return 1, "", ""

            with mock.patch.object(modem_ctl, "SIM_RADIO_OFF_FLAG", str(flag)), \
                 mock.patch.object(modem_ctl, "run_cmd", side_effect=fake_run), \
                 mock.patch.object(modem_ctl.shutil, "which", return_value="/usr/bin/qmicli"), \
                 mock.patch.object(modem_ctl, "QMI", str(qmi)), \
                 mock.patch.object(modem_ctl.os.path, "exists", new=exists):
                ok_on, msg_on = await mc.set_sim_radio_disabled(False)
                self.assertTrue(ok_on, msg_on)
                self.assertIn("已识别", msg_on)
                self.assertFalse(flag.exists())
                self.assertTrue(any("/usr/local/sbin/ufi-modem-recover.sh" in c for c in calls))
                self.assertTrue(mc.is_sim_busy())

    async def test_concurrent_sim_heal_runs_once_without_modem_ready(self):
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
            a, b = await asyncio.gather(mc.get_status(), mc.get_status())
            self.assertEqual(a["slot1_state"], "ready")
            self.assertNotIn("restart", str(calls))
            self.assertNotIn("uim-sim-power", str(calls))
            await asyncio.gather(mc.maintain_sim(a), mc.maintain_sim(b))

        restart_calls = [c for c in calls if c == ["systemctl", "restart", "ModemManager"]]
        ready_calls = [c for c in calls if "/usr/local/sbin/ufi-modem-ready.sh" in c]
        self.assertEqual(len(restart_calls), 1)
        self.assertEqual(len(ready_calls), 0)
        self.assertTrue(mc.is_sim_busy())

    async def test_soft_reset_never_cycles_uim_and_euicc_guarded(self):
        db = FakeDB({"sim_radio_disabled": False})
        mc = modem_ctl.ModemController(db, mock.Mock())
        calls = []

        async def fake_run(cmd, timeout=10):
            calls.append(cmd)
            if "--uim-get-card-status" in cmd:
                return 0, "Slot [1]:\nCard state: 'absent'", ""
            return 0, "", ""

        with mock.patch.object(modem_ctl, "run_cmd", side_effect=fake_run), \
             mock.patch.object(modem_ctl.shutil, "which", return_value="/usr/bin/qmicli"), \
             mock.patch.object(modem_ctl.os.path, "exists", side_effect=lambda p: p != modem_ctl.SIM_RADIO_OFF_FLAG), \
             mock.patch.object(modem_ctl.asyncio, "sleep", return_value=None):
            ok, _ = await mc.reset_modem(hard=False)
            self.assertFalse(ok)
            self.assertTrue(mc.is_sim_busy())

        self.assertIn(["systemctl", "restart", "ModemManager"], calls)
        self.assertNotIn("uim-sim-power", str(calls))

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

    async def test_status_never_cycles_absent_slot_or_uses_second_slot(self):
        mc = modem_ctl.ModemController(FakeDB(), mock.Mock())
        calls = []

        async def run(cmd, timeout=10):
            calls.append(cmd)
            if "--uim-get-card-status" in cmd:
                return 0, "Slot [1]:\nCard state: 'absent'\nSlot [2]:\nCard state: 'present'\nApplication state: 'ready'", ""
            return 1, "", ""

        failed = {"modem": {"generic": {"state": "failed", "state-failed-reason": "sim-missing"}}}
        with mock.patch.object(mc, "get_modem_id", return_value="0"), \
             mock.patch.object(mc, "_mm_json", return_value=failed), \
             mock.patch.object(modem_ctl, "run_cmd", side_effect=run), \
             mock.patch.object(modem_ctl.shutil, "which", return_value="qmicli"), \
             mock.patch.object(modem_ctl.os.path, "exists", side_effect=lambda p: p == modem_ctl.QMI):
            for _ in range(5):
                st = await mc.get_status()
                self.assertEqual(st["slot1_state"], "absent")
                await mc.maintain_sim(st)
            self.assertEqual(sum("--uim-get-card-status" in c for c in calls), 1)
            self.assertEqual(len(mc.db.events), 1)
            self.assertNotIn("restart", str(calls))
            self.assertNotIn("uim-sim-power", str(calls))

    async def test_no_false_success_on_script_failure_or_empty_output(self):
        for rc, text in [(0, "BUSY: in progress"), (0, "SKIPPED: off"), (0, "WARN: probing"),
                         (1, "failed"), (-1, ""), (0, ""), (0, "OK: MPSS, QMI and SIM detected")]:
            with self.subTest(rc=rc, text=text):
                mc = modem_ctl.ModemController(FakeDB(), mock.Mock())
                with mock.patch.object(modem_ctl, "run_cmd", return_value=(rc, text, "")), \
                     mock.patch.object(modem_ctl.os.path, "exists", side_effect=lambda p: p != modem_ctl.SIM_RADIO_OFF_FLAG), \
                     mock.patch.object(mc, "_read_slot", return_value="absent"):
                    ok, msg = await mc.recover_mpss()
                    self.assertFalse(ok, msg)

    async def test_radio_readback_is_required(self):
        mc = modem_ctl.ModemController(FakeDB(), mock.Mock())
        with mock.patch.object(mc, "_qmi_control", side_effect=[(0, ""), (0, "Mode: 'online'")]):
            self.assertFalse(await mc._set_radio("low-power"))

    async def test_live_modem_missing_sim_does_not_bounce_mpss(self):
        mc = modem_ctl.ModemController(FakeDB({"sim_radio_disabled": True}), mock.Mock())
        with mock.patch.object(modem_ctl.os.path, "exists", side_effect=lambda p: p == modem_ctl.QMI), \
             mock.patch.object(mc, "_set_radio", return_value=True), \
             mock.patch.object(mc, "get_modem_id", return_value="0"), \
             mock.patch.object(mc, "_mm_json", return_value={"modem":{"generic":{"state":"failed"}}}), \
             mock.patch.object(mc, "_read_slot", return_value="absent"), \
             mock.patch.object(modem_ctl, "run_cmd") as commands:
            ok, msg = await mc.set_sim_radio_disabled(False)
            self.assertFalse(ok)
            self.assertIn("未检测到卡", msg)
            commands.assert_not_awaited()


    async def test_real_sequence_absent_then_down_then_stale_mm(self):
        db = FakeDB()
        mc = modem_ctl.ModemController(db, mock.Mock())
        failed = {"modem": {"generic": {"state": "failed", "state-failed-reason": "sim-missing", "sim": "--"}}}
        status = {"modem_id": "0", "state": "failed", "state_failed_reason": "sim-missing",
                  "slot1_state": "absent", "sim": {"present": False}}
        with mock.patch.object(mc, "_mm_json", return_value=failed), \
             mock.patch.object(mc, "_read_slot", side_effect=["power-down", "power-down", "ready"]), \
             mock.patch.object(mc, "_qmi_control", side_effect=[(0, "Mode: 'online'"), (0, "")]) as qmi, \
             mock.patch.object(modem_ctl.asyncio, "sleep", return_value=None), \
             mock.patch.object(modem_ctl, "run_cmd", return_value=(0, "", "")) as cmd:
            await mc.maintain_sim(status)
            qmi.assert_not_awaited()
            status["slot1_state"] = "power-down"
            await mc.maintain_sim(status)
            mc._sim_reenable_grace_until = 0
            await modem_ctl.ModemController(db, mock.Mock()).maintain_sim(status)
        self.assertEqual(qmi.await_args_list, [mock.call("--dms-get-operating-mode"), mock.call("--uim-sim-power-on=1")])
        cmd.assert_awaited_once_with(["systemctl", "restart", "ModemManager"], timeout=25)
        self.assertFalse(sim_slot.claim_attempt())

    async def test_stop_if_slot_recovers_before_intervention(self):
        mc = modem_ctl.ModemController(FakeDB(), mock.Mock())
        with mock.patch.object(mc, "_qmi_control", return_value=(0, "Mode: 'online'")) as qmi, \
             mock.patch.object(modem_ctl.asyncio, "sleep", return_value=None), \
             mock.patch.object(mc, "_read_slot", return_value="ready"):
            self.assertEqual(await mc._wake_powered_down_slot(), "ready")
            qmi.assert_awaited_once_with("--dms-get-operating-mode")
            self.assertFalse(sim_slot.ATTEMPT.exists())

    async def test_disabled_modem_does_not_confirm_enabled(self):
        mc = modem_ctl.ModemController(FakeDB(), mock.Mock())
        with mock.patch.object(mc, "_read_slot", return_value="ready"), \
             mock.patch.object(mc, "get_modem_id", return_value="0"), \
             mock.patch.object(mc, "_mm_json", return_value={"modem":{"generic":{"state":"disabled","sim":"/SIM/0"}}}), \
             mock.patch.object(modem_ctl.asyncio, "sleep", return_value=None):
            ok, msg = await mc._confirm_sim()
            self.assertFalse(ok)
            self.assertIn("尚未启用", msg)

    async def test_manual_off_airplane_or_busy_blocks_mobile_commands(self):
        for settings in ({"sim_radio_disabled": True}, {"airplane_mode": True}, {}):
            mc = modem_ctl.ModemController(FakeDB(settings), mock.Mock())
            if not settings:
                await mc._recover_lock.acquire()
            with mock.patch.object(modem_ctl, "run_cmd") as commands:
                for action in (mc.scan_operators(), mc.set_preferred_mode("auto"), mc.register_operator("auto"),
                               mc.send_ussd("*100#"), mc.send_sms("0","test"), mc.set_lte_bands("all"),
                               mc.apply_mobile_data(True)):
                    self.assertFalse((await action)[0])
                commands.assert_not_awaited()

    async def test_roaming_and_unknown_registration_block_all_dial_paths(self):
        mc = modem_ctl.ModemController(FakeDB({"roam_guard_enabled": True, "mobile_data_enabled": True}), mock.Mock())
        for reg, present in [("roaming", True), ("unknown", True), ("home", False)]:
            st = {"registration_state": reg, "is_roaming": reg == "roaming", "sim": {"present": present}}
            mc.db.set_setting("mobile_data_enabled", True)
            self.assertFalse(mc.can_redial(st))
            with mock.patch.object(mc, "get_status", return_value=st), \
                 mock.patch.object(modem_ctl, "run_cmd") as commands, \
                 mock.patch.object(modem_ctl.asyncio, "sleep", return_value=None):
                await mc._redial_after_band_change()
                self.assertFalse((await mc.apply_mobile_data(True))[0])
                commands.assert_not_awaited()


    async def test_watchdog_distinguishes_missing_card_and_qmi_and_stops_after_two_failures(self):
        # Load the actual worker method without starting aiohttp or hardware-specific dependencies.
        app = Path(__file__).resolve().parents[1] / "ufi-manager/app.py"
        tree = ast.parse(app.read_text(encoding="utf-8"))
        method = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_watch_cellular")
        self.assertNotIn("trigger_reboot", ast.unparse(method))
        namespace = {"os": mock.Mock(), "time": mock.Mock()}
        exec(compile(ast.Module(body=[method], type_ignores=[]), str(app), "exec"), namespace)
        watch = namespace["_watch_cellular"]
        worker = mock.Mock()
        worker.db = FakeDB()
        worker.modem.is_sim_radio_disabled.return_value = False
        worker.modem.is_sim_busy.return_value = False
        worker.modem.can_redial.return_value = False
        worker.modem.recover_mpss = mock.AsyncMock(return_value=(False, "failure"))
        worker.modem.reset_modem = mock.AsyncMock(return_value=(False, "failure"))
        worker._last_watchdog_heal_ts = float("-inf")
        worker._missing_modem_ticks = worker._watchdog_fails = 0
        namespace["os"].path.exists.return_value = True
        for _ in range(8):
            await watch(worker, {"present": True, "state": "failed", "state_failed_reason": "sim-missing"})
        worker.modem.reset_modem.assert_not_awaited()
        worker.modem.recover_mpss.assert_not_awaited()
        namespace["time"].monotonic.return_value = 100
        for _ in range(4):
            await watch(worker, {"present": False})
        worker.modem.reset_modem.assert_awaited_once_with(hard=False)
        namespace["os"].path.exists.return_value = False
        for t in (200, 401, 800, 1200):
            namespace["time"].monotonic.return_value = t
            for _ in range(5):
                await watch(worker, {"present": False})
        worker.modem.recover_mpss.assert_awaited_once()
        self.assertEqual(worker._watchdog_fails, 2)
        self.assertEqual(len(worker.db.events), 1)


if __name__ == "__main__":
    unittest.main()
