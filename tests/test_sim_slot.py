"""Synthetic qmicli fixtures only. No modem access, even on the target hardware."""
import contextlib
import io
import hashlib
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ufi-manager"))
import sim_slot as slot

READ = "--uim-get-card-status"
OFF = "--uim-sim-power-off=1"
ON = "--uim-sim-power-on=1"
DMS = "--dms-get-operating-mode"
WAKE = "--dms-set-operating-mode=online"


def card(state):
    if state in ("ready", "pin-required", "puk-required", "detected"):
        return "Card state: 'present'\n\tApplication state: '" + state + "'"
    return "Card state: '" + state + "'"


def fixture(one, two="error: no-atr-received (3)"):
    return "Slot [1]:\n\t" + card(one) + "\nSlot [2]:\n\t" + card(two) + "\n"


class SlotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        for key in ("ATTEMPT", "HISTORY", "SETTINGS", "QMI", "OFF"):
            patch = mock.patch.object(slot, key, base / key)
            patch.start()
            self.addCleanup(patch.stop)
        slot.QMI.touch()
        self.calls = []
        self.states = ["absent"]
        self.mode = "online"
        self.off_rc = 0

        def qmi(option):
            self.calls.append(option)
            if option == DMS:
                return 0, "\tMode: '" + self.mode + "'"
            if option == WAKE:
                self.mode = "online"
            if option == READ:
                state = self.states.pop(0) if len(self.states) > 1 else self.states[0]
                if state == "timeout":
                    return 124, ""
                return 0, fixture(state) + "\nPrivate data: synthetic-private-marker\n"
            return (self.off_rc if option == OFF else 0), ""

        for patch in (mock.patch.object(slot, "qmi", side_effect=qmi), mock.patch.object(slot.time, "sleep")):
            patch.start()
            self.addCleanup(patch.stop)

    def test_only_external_slot_counts(self):
        self.assertEqual(slot.slot_state(fixture("absent", "ready")), "absent")
        self.assertEqual(slot.slot_state(fixture("ready")), "ready")
        self.assertEqual(slot.slot_state(fixture("ready"), 2), "no-atr-received")
        self.assertEqual(slot.slot_state("Slot [2]:\n" + card("ready")), "unknown")
        self.assertEqual(slot.slot_state("Slot [1]:\n\tCard state: 'present'\nSlot [2]:\n" + card("ready")), "initializing")
        self.assertEqual(slot.slot_state("Slot [1]:\n" + card("ready") + "\nApplication state: 'puk-required'"), "locked")

    def test_no_intervention_for_missing_locked_starting_transient_or_unknown(self):
        for states, expected in [
            (["absent"], "absent"), (["pin-required"], "locked"), (["puk-required"], "locked"),
            (["timeout"], "unknown"), (["detected"], "initializing"), (["error: other"], "error"),
            (["absent", "detected", "ready"], "ready"), (["absent"] * 3 + ["error: power-down (1)"], "power-down"),
        ]:
            with self.subTest(states=states):
                self.states = states
                self.assertEqual(slot.initialize()[0], expected)
                self.assertFalse(slot.ATTEMPT.exists())
                self.assertFalse({OFF, ON}.intersection(self.calls))

    def test_power_down_only_gets_power_on(self):
        self.states = ["error: power-down (1)"] * 4 + ["ready"]
        self.assertEqual(slot.initialize()[0], "ready")
        self.assertNotIn(OFF, self.calls)
        self.assertEqual(self.calls.count(ON), 1)
        self.assertFalse(slot.claim_attempt())

    def test_single_pair_per_boot_even_if_off_times_out(self):
        self.off_rc = 124
        self.states = ["error: no-atr-received (3)"]
        self.assertEqual(slot.initialize()[0], "no-atr-received")
        self.states = ["error: possibly-removed (6)"]
        self.assertIn("retry-suppressed", slot.initialize()[1])
        self.assertEqual([x for x in self.calls if x in (OFF, ON)], [OFF, ON])

    def test_ack_without_power_only_allows_one_delayed_on(self):
        self.states = ["error: no-atr-received (3)"] * 4 + ["error: power-down (1)"]
        with mock.patch.object(slot.time, "monotonic", return_value=200):
            state, steps = slot.initialize()
            self.assertEqual(state, "power-down")
            self.assertIn("on=0", steps)
            self.assertFalse(slot.claim_wake())
        with mock.patch.object(slot.time, "monotonic", return_value=321):
            self.assertFalse(slot.claim_attempt())
            self.assertTrue(slot.claim_wake())
            self.assertFalse(slot.claim_wake())
            self.assertFalse(slot.claim_attempt())
            self.assertEqual(self.calls.count(OFF), 1)

    def test_off_flag_and_airplane_mode_are_respected(self):
        slot.OFF.touch()
        self.assertEqual(slot.initialize()[0], "off")
        slot.OFF.unlink()
        db = sqlite3.connect(slot.SETTINGS)
        db.execute("CREATE TABLE settings(key,value)")
        db.execute("INSERT INTO settings VALUES('airplane_mode','true')")
        db.commit()
        db.close()
        self.assertEqual(slot.initialize()[0], "off")
        self.assertEqual(self.calls, [])

    def test_no_port_and_unrecognized_dms(self):
        slot.QMI.unlink()
        self.assertEqual(slot.initialize()[0], "no-port")
        self.assertEqual(self.calls, [])
        slot.QMI.touch()
        self.mode = "offline"
        self.assertEqual(slot.initialize()[0], "unknown")
        self.assertEqual(self.calls, [DMS])

    def test_low_power_readback_then_passive_success(self):
        self.mode = "low-power"
        self.states = ["ready"]
        self.assertEqual(slot.initialize()[0], "ready")
        self.assertEqual(self.calls, [DMS, WAKE, DMS, READ])

    def test_stuck_shutting_down_on_cold_boot_is_woken_once(self):
        self.mode = "shutting-down"
        self.states = ["ready"]
        result, trace = slot.initialize()
        self.assertEqual(self.calls, [DMS, DMS, WAKE, DMS, READ])
        self.assertEqual(result, "ready")
        self.assertIn("dms=shutting-down/0", trace)
        self.assertIn("dms=online/0", trace)

    def test_summary_is_bounded_and_excludes_raw_data(self):
        slot.HISTORY.write_text("obsolete\n" * 15)
        self.states = ["ready"]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(slot.main(), 0)
        history = slot.HISTORY.read_text()
        self.assertEqual(len(history.splitlines()), 12)
        self.assertIn("result=ready", history)
        self.assertNotIn("synthetic-private-marker", history)
        if hasattr(os, "fchmod"):
            self.assertEqual(slot.HISTORY.stat().st_mode & 0o777, 0o600)


@unittest.skipUnless(sys.platform.startswith("linux"), "uses Linux advisory locks and /proc")
class ShellLockTests(unittest.TestCase):
    def test_optional_launcher_falls_back_when_the_package_changes(self):
        launcher = Path(__file__).resolve().parents[1] / "scripts/mm-ufi-launcher.sh"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            system = root / "stock"
            custom = root / "ModemManager-ufi-uim1"
            for exe in (system, custom):
                exe.write_text(f'#!/bin/sh\necho "{exe.name} $*"\n')
                exe.chmod(0o755)
            manifest = root / (custom.name + ".sha256")
            manifest.write_text("".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p}\n"
                                         for p in (system, custom)))
            script = launcher.read_text().replace("/usr/local/lib/ufi-manager", tmp)
            script = script.replace("/usr/sbin/ModemManager", str(system))
            def probe():
                return subprocess.check_output(["sh", "-c", script, "launcher", "--keep-option"], text=True).strip()
            self.assertEqual(probe(), custom.name + " --keep-option")
            system.write_text('#!/bin/sh\necho "updated $*"\n')
            self.assertEqual(probe(), "updated --keep-option")
            custom.unlink()
            self.assertEqual(probe(), "updated --keep-option")

    def test_contending_shell_rejected_nested_shell_inherits_lock(self):
        import fcntl
        scripts = Path(__file__).resolve().parents[1] / "ufi-manager/scripts"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lock = root / "probe.lock"
            def isolate(text):
                return text.replace("/run/ufi-modem-recover.lock", str(lock)).replace("/etc/ufi-manager", tmp)
            ready = (scripts / "ufi-modem-ready.sh").read_text().split("exec /usr/bin/python3")[0]
            recover = (scripts / "ufi-modem-recover.sh").read_text().split("fail()")[0]
            self.assertNotIn("systemctl", recover + ready)
            self.assertNotIn("qmicli", recover + ready)
            (root / "ready").write_text(isolate(ready) + '\necho ready\n')
            (root / "recover").write_text(isolate(recover) + '\nbash ./ready\n')

            def probe():
                return subprocess.run(["bash", "./recover"], cwd=root, text=True, timeout=5, capture_output=True)
            with lock.open("a+") as held:
                fcntl.flock(held, fcntl.LOCK_EX)
                self.assertEqual(probe().returncode, 75)
            p = probe()
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(p.stdout.strip(), "ready")
            (root / "sim-radio-off").touch()
            self.assertEqual(probe().returncode, 3)


if __name__ == "__main__":
    unittest.main()
