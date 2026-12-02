"""Exercise partial-capacity intake and an interrupted local ACK transaction."""
from contextlib import closing
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from threading import Event, Thread
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from diagnostic_test_support import client, schema, EVENT_KIND, payload, poll
from server.diagnostic_sync import receiver


class DiagnosticTransactionTests(unittest.TestCase):
    def test_partial_capacity_commits_first_two_of_five(self):
        with tempfile.TemporaryDirectory() as name:
            data = Path(name)
            queue = client.Outbox(data)
            existing = [client.event_row(EVENT_KIND, payload()) for _ in range(schema.QUEUE_LIMIT - 2)]
            with queue.transaction() as db:
                db.executemany("INSERT INTO pending VALUES (?,?)", existing)
            new = [payload() for _ in range(5)]
            # Hold delivery still so that the two free slots cannot change.
            with patch.object(client.Sender, "_send", lambda sender: sender.stopping.wait()):
                sender = client.Sender(data)
                try:
                    with sender.cv:
                        for event in new:
                            self.assertTrue(sender.enqueue(EVENT_KIND, event))
                    state = poll(queue.status, lambda s: s["refused"] == 3)
                finally:
                    stopped = sender.stop()
            self.assertTrue(stopped["stopped"])
            self.assertEqual(stopped["durable_session"], 2)
            self.assertEqual(stopped["refused"], {"queue_full": 3})
            self.assertEqual(state["pending"], schema.QUEUE_LIMIT)
            with closing(sqlite3.connect(queue.path)) as db:
                rows = db.execute("SELECT id,body FROM pending ORDER BY rowid").fetchall()
            self.assertEqual(rows[:-2], existing)
            saved = [dict(event, kind=EVENT_KIND, event_id=key) for event, (key, _) in zip(new[:2], rows[-2:])]
            self.assertEqual([json.loads(raw) for _, raw in rows[-2:]], saved)

    def test_ack_update_rolls_back_delete_then_replays_original_batch(self):
        retry, release = Event(), Event()
        calls = []

        class PauseRetry(receiver.Receiver):
            def do_POST(self):
                calls.append(1)
                if len(calls) == 2:
                    retry.set()
                    if not release.wait(5):
                        return
                super().do_POST()

        with tempfile.TemporaryDirectory() as name:
            data = Path(name)
            queue = client.Outbox(data)
            for _ in range(2):
                self.assertTrue(queue.put(EVENT_KIND, payload()))
            original = queue.take()
            with queue.transaction() as db:
                db.execute("""CREATE TRIGGER interrupt_ack BEFORE UPDATE OF confirmed ON counters
                              BEGIN SELECT RAISE(ABORT, 'fixture ACK failure'); END""")
            with patch.object(receiver, "DATABASE", data / "receiver.sqlite3"), \
                    ThreadingHTTPServer(("127.0.0.1", 0), PauseRetry) as server:
                receiver.initialize()
                worker = Thread(target=server.serve_forever)
                worker.start()
                try:
                    sender = client.Sender(data, server.server_port)
                    try:
                        self.assertTrue(retry.wait(5))
                        self.assertEqual(queue.status()["confirmed"], 0)
                        self.assertEqual(queue.take(), original)
                        with closing(receiver.connect()) as db:
                            self.assertEqual(db.execute("SELECT id, body FROM events ORDER BY rowid").fetchall(), original)
                        with queue.transaction() as db:
                            db.execute("DROP TRIGGER interrupt_ack")
                        release.set()
                        state = poll(queue.status, lambda s: s["confirmed"] == 2)
                        self.assertEqual(state["pending"], 0)
                        with closing(receiver.connect()) as db:
                            self.assertEqual(db.execute("SELECT id, body FROM events ORDER BY rowid").fetchall(), original)
                            self.assertEqual(db.execute("SELECT replays FROM stats").fetchone()[0], 2)
                    finally:
                        release.set()
                        self.assertTrue(sender.stop()["stopped"])
                finally:
                    server.shutdown()
                    worker.join()


if __name__ == "__main__":
    unittest.main(verbosity=2)
