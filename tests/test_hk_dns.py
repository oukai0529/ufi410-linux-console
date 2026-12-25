import asyncio
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ufi-manager"))

# Provide lightweight stubs when optional device packages aren't installed on host PC
for _mod in ("aiohttp", "yaml"):
    if _mod not in sys.modules:
        sys.modules[_mod] = types.ModuleType(_mod)

import dns_ctl
import modem_ctl


class FakeDB:
    def __init__(self, settings=None):
        self._s = dict(settings or {})
        self.events = []
        self.sms = []

    def get_setting(self, key, default=None):
        return self._s.get(key, default)

    def set_setting(self, key, val):
        self._s[key] = val

    def log_event(self, level, category, message, detail=""):
        self.events.append((level, category, message, detail))

    def add_sms(self, direction, peer, body, **kwargs):
        self.sms.append((direction, peer, body, kwargs))
        return len(self.sms), True

    def conn(self):
        class _Ctx:
            def __enter__(self):
                class _C:
                    def execute(self, *a, **kw):
                        class _R:
                            def fetchone(self):
                                return None
                        return _R()
                return _C()
            def __exit__(self, *a):
                return False
        return _Ctx()


class ModemAndDnsTests(unittest.IsolatedAsyncioTestCase):
    async def test_qmi_nas_fallback_sets_roaming_and_guard(self):
        db = FakeDB({"roam_guard_enabled": True, "mobile_data_enabled": False})
        mc = modem_ctl.ModemController(db, mock.Mock())
        mc._signal_setup_done.add("0")
        mc._mode_applied_modems.add("0")

        async def fake_mm_json(args, timeout=15):
            if args == ["-m", "0"]:
                return {
                    "modem": {
                        "generic": {"state": "enabled", "sim": "/SIM/0", "signal-quality": {"value": "88"}, "bearers": []},
                        "3gpp": {"registration-state": "--", "operator-code": "--", "operator-name": "--", "imei": "123456"},
                    }
                }
            if args == ["-i", "0"]:
                return {"sim": {"properties": {"iccid": "8900000000000000001", "imsi": "455070000000001", "active": "yes"}}}
            return None

        qmi_sample = """
        Registration state: 'registered'
        CS: 'attached'
        PS: 'attached'
        Roaming status: 'on'
        Current PLMN:
            MCC: '460'
            MNC: '11'
            Description: 'CT'
        """

        async def fake_run(cmd, timeout=10):
            if "--nas-get-serving-system" in cmd:
                return 0, qmi_sample, ""
            return 1, "", ""

        with mock.patch.object(mc, "get_modem_id", return_value="0"), \
             mock.patch.object(mc, "_mm_json", side_effect=fake_mm_json), \
             mock.patch.object(modem_ctl, "run_cmd", side_effect=fake_run), \
             mock.patch.object(modem_ctl.os.path, "exists", side_effect=lambda p: p != modem_ctl.SIM_RADIO_OFF_FLAG), \
             mock.patch.object(modem_ctl.shutil, "which", return_value="/usr/bin/qmicli"):
            st = await mc.get_status()

        self.assertEqual(st["registration_state"], "roaming")
        self.assertTrue(st["is_roaming"])
        self.assertTrue(st["roam_guard_active"])
        self.assertTrue(st["qmi_reg_fallback"])
        self.assertEqual(st["operator_code"], "46011")
        self.assertEqual(st["operator_name"], "CT")

    async def test_send_sms_logs_failure_reason(self):
        db = FakeDB()
        mc = modem_ctl.ModemController(db, mock.Mock())
        mc._last_status = {"operator_name": "China Telecom", "registration_state": "roaming", "sim": {"iccid": "89001"}}

        async def fake_run(cmd, timeout=10):
            if any("messaging-create-sms" in c for c in cmd):
                return 0, "Successfully created new SMS: /org/freedesktop/ModemManager1/SMS/0", ""
            if "--send" in cmd:
                return 1, "", "error: couldn't send the SMS: 'Timeout was reached'"
            return 0, "", ""

        with mock.patch.object(mc, "get_modem_id", return_value="0"), \
             mock.patch.object(modem_ctl, "run_cmd", side_effect=fake_run):
            ok, msg, db_id = await mc.send_sms("+8520000000", "Bill")

        self.assertFalse(ok)
        self.assertIn("Timeout was reached", msg)
        self.assertEqual(db_id, 1)
        self.assertTrue(any(ev[0] == "error" and ev[1] == "sms" and "Timeout was reached" in ev[3] for ev in db.events))

    def test_45507_apn_fallback(self):
        mc = modem_ctl.ModemController(FakeDB(), mock.Mock())
        apn = mc._get_active_apn("455070123456")
        self.assertEqual(apn["apn"], "ctnet")

    async def test_recover_mpss_busy_is_not_success(self):
        db = FakeDB()
        mc = modem_ctl.ModemController(db, mock.Mock())

        async def fake_run(cmd, timeout=55):
            return 0, "BUSY: modem recovery already in progress\n", ""

        with mock.patch.object(modem_ctl.os.path, "exists", side_effect=lambda p: p != modem_ctl.SIM_RADIO_OFF_FLAG), \
             mock.patch.object(modem_ctl, "run_cmd", side_effect=fake_run):
            ok, msg = await mc.recover_mpss("test")
        self.assertFalse(ok)
        self.assertIn("BUSY:", msg)

    def test_extract_lan_clients_filters_self_and_loopback(self):
        stats = {"top_clients": [{"127.0.0.1": 5}, {"192.168.69.1": 2}, {"192.168.10.10": 1}, {"192.168.10.2": 4}]}
        qlog = {"data": [{"client": "192.168.10.55"}, {"client": "::1"}, {"client": "192.168.10.2"}]}
        clients = dns_ctl._extract_lan_clients(stats, qlog, {"192.168.69.1", "192.168.10.10"})
        self.assertEqual(clients, ["192.168.10.2", "192.168.10.55"])

    async def test_sync_host_dns_modifies_only_when_needed(self):
        db = FakeDB()
        dc = dns_ctl.DnsController(db)
        calls = []

        async def fake_run(cmd, timeout=10):
            calls.append(cmd)
            if "show" in cmd and "--active" in cmd:
                return 0, "TestWiFi:802-11-wireless:wlan0\n", ""
            if "ipv4.dns,ipv4.ignore-auto-dns,ipv6.ignore-auto-dns" in cmd:
                return 0, "ipv4.dns:\nipv4.ignore-auto-dns:no\nipv6.ignore-auto-dns:no\n", ""
            return 0, "", ""

        with mock.patch.object(dns_ctl, "run_cmd", side_effect=fake_run):
            await dc._sync_host_dns(True)

        self.assertTrue(any("modify" in c and "127.0.0.1 223.5.5.5" in c for c in calls))
        self.assertTrue(any("reapply" in c and "wlan0" in c for c in calls))

    async def test_get_status_does_not_mark_notfiltered_as_blocked(self):
        db = FakeDB()
        dc = dns_ctl.DnsController(db)

        async def fake_api(method, path, payload=None):
            if path == "/control/status":
                return {"protection_enabled": True, "version": "v1.0.2"}
            if path == "/control/stats":
                return {"num_dns_queries": 3, "num_blocked_filtering": 1, "avg_processing_time": 0.002, "top_clients": [{"192.168.10.2": 3}]}
            if path == "/control/dns_info":
                return {}
            if path == "/control/filtering/status":
                return {"filters": [{"enabled": True, "rules_count": 1000}]}
            if path == "/control/rewrite/list":
                return []
            if path.startswith("/control/querylog"):
                return {
                    "data": [
                        {"time": "t1", "question": {"name": "ad.example", "type": "A"}, "client": "192.168.10.2", "reason": "FilteredBlackList", "elapsedMs": 1.0},
                        {"time": "t2", "question": {"name": "www.example.com", "type": "A"}, "client": "192.168.10.2", "reason": "NotFilteredNotFound", "elapsedMs": 1.2},
                        {"time": "t3", "question": {"name": "ufi.local", "type": "A"}, "client": "192.168.10.2", "reason": "Rewrite", "elapsedMs": 0.1},
                    ]
                }
            return {}

        with mock.patch.object(dns_ctl, "_read_agh_rss_mb", return_value=(123, 50.0)), \
             mock.patch.object(dns_ctl.os.path, "exists", return_value=True), \
             mock.patch.object(dns_ctl, "_get_primary_lan_ip", return_value="192.168.10.10"), \
             mock.patch.object(dns_ctl, "_get_primary_lan_ipv6", return_value=""), \
             mock.patch.object(dns_ctl, "_read_resolv_nameservers", return_value=["127.0.0.1", "223.5.5.5"]), \
             mock.patch.object(dc, "_api", side_effect=fake_api):
            st = await dc.get_status()

        by_domain = {x["domain"]: x["blocked"] for x in st["recent_logs"]}
        self.assertEqual(by_domain, {"ad.example": True, "www.example.com": False, "ufi.local": False})
        self.assertEqual(st["lan_clients"], ["192.168.10.2"])


if __name__ == "__main__":
    unittest.main()
