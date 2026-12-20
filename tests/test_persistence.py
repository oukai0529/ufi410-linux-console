"""Use only synthetic messages, temporary SQLite files and a simulated modem."""
import asyncio
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ufi-manager"))
from db import Database
from forwarder import ForwardEngine
from modem_ctl import ModemController


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Database(str(Path(tmp.name) / "test.db"))
        self.forward = ForwardEngine(self.db)
        self.modem = ModemController(self.db, self.forward)
        self.modem._modem_id = "0"
        self.message = ("demo", "sample message", "7", "", "", "")
        with self.db.conn() as c:
            c.executemany(
                """INSERT INTO forward_channels (name, channel_type, config_json, created_at, updated_at)
                   VALUES (?, 'webhook', '{}', 0, 0)""", [("first",), ("second",)]
            )

    def test_wal_and_full_sync(self):
        with self.db.conn() as c:
            self.assertEqual(c.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(c.execute("PRAGMA synchronous").fetchone()[0], 2)
        self.db.set_setting("network_mode", "ap_4g")
        self.assertEqual(Database(self.db.db_path).get_setting("network_mode"), "ap_4g")

    def test_inbox_and_queue_survive_reopen_without_duplicate(self):
        self.assertTrue(self.forward.receive_sms(*self.message))
        reopened = Database(self.db.db_path)
        self.assertFalse(ForwardEngine(reopened).receive_sms(*self.message))
        with reopened.conn() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM sms_messages").fetchone()[0], 1)
            self.assertEqual(c.execute(
                """SELECT COUNT(*) FROM forward_queue q JOIN sms_messages s ON s.id=q.event_ref_id
                   WHERE q.event_type='sms_in' AND q.status='pending'"""
            ).fetchone()[0], 2)
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_queue_failure_keeps_modem_copy_for_retry(self):
        with self.db.conn() as c:
            c.execute("""CREATE TRIGGER reject_delivery BEFORE INSERT ON forward_queue
                         WHEN NEW.channel_id=2 BEGIN SELECT RAISE(ABORT, 'queue failed'); END""")

        async def poll():
            self.modem._mm_json = AsyncMock(side_effect=[
                {"modem.messaging.sms": ["/SMS/7"]},
                {"sms": {"properties": {"state": "received"},
                         "content": {"number": "demo", "text": "sample message"}}},
            ])
            return await self.modem.poll_incoming_sms()

        with patch("modem_ctl.run_cmd", new_callable=AsyncMock) as command, \
                patch("forwarder._dispatch_automation_hooks_sync") as hook:
            with self.assertRaisesRegex(sqlite3.IntegrityError, "queue failed"):
                asyncio.run(poll())
            command.assert_not_called()
            hook.assert_not_called()
            self.assertFalse(self.forward._wake.is_set())
            with self.db.conn() as c:
                self.assertEqual(c.execute("SELECT COUNT(*) FROM sms_messages").fetchone()[0], 0)
                self.assertEqual(c.execute("SELECT COUNT(*) FROM forward_queue").fetchone()[0], 0)
                c.execute("DROP TRIGGER reject_delivery")
            self.assertEqual(asyncio.run(poll()), 1)
            command.assert_awaited_once_with(["mmcli", "-m", "0", "--messaging-delete-sms=7"], timeout=8)
            hook.assert_called_once()
            self.assertTrue(self.forward._wake.is_set())

    def test_no_channels_and_non_sms_events(self):
        self.assertEqual(self.forward.enqueue_event("boot", "demo", "online"), 2)
        with self.db.conn() as c:
            c.execute("UPDATE forward_channels SET enabled=0")
        self.assertTrue(self.forward.receive_sms(*self.message))
        self.assertEqual(self.forward.enqueue_event("boot", "demo", "online"), 0)
        with self.db.conn() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM sms_messages").fetchone()[0], 1)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM forward_queue").fetchone()[0], 2)

    def test_partial_deliver_is_left_on_modem(self):
        async def poll(state):
            self.modem._mm_json = AsyncMock(side_effect=[
                {"modem.messaging.sms": ["/SMS/7"]},
                {"sms": {"properties": {"state": state, "pdu-type": "deliver"},
                         "content": {"number": "demo", "text": "sample message"}}},
            ])
            return await self.modem.poll_incoming_sms()

        with patch("modem_ctl.run_cmd", new_callable=AsyncMock) as command, \
                patch("forwarder._dispatch_automation_hooks_sync"):
            self.assertEqual(asyncio.run(poll("receiving")), 0)
            command.assert_not_called()
            self.assertEqual(asyncio.run(poll("received")), 1)
            command.assert_awaited_once()

    def test_unset_clock_does_not_match_a_future_inbox_row(self):
        self.assertTrue(self.forward.receive_sms(*self.message))
        with patch("db.time.time", return_value=15):
            self.assertTrue(self.forward.receive_sms(*self.message))
            self.assertFalse(self.forward.receive_sms(*self.message))

    def test_modem_replay_after_reboot_uses_timestamp_and_sim(self):
        def receive(sim, stamp):
            return self.forward.receive_sms("demo", "same", "2", sim, "", stamp)

        first = "2026-12-21T01:00:00+08:00"
        self.assertTrue(receive("sim-a", first))
        with patch("db.time.time", return_value=15):
            self.assertFalse(receive("sim-a", first))
            self.assertTrue(receive("sim-b", first))
            self.assertTrue(receive("sim-b", "2026-12-21T01:00:03+08:00"))
        with self.db.conn() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM sms_messages").fetchone()[0], 3)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM forward_queue").fetchone()[0], 6)


if __name__ == "__main__":
    unittest.main()
