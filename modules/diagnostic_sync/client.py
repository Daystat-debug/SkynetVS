"""Persistent single-user outbox. Only its background thread opens sockets."""
import http.client
import json
import os
from pathlib import Path
import sqlite3
import sys
from contextlib import closing, contextmanager
from threading import Event, Lock, Thread
from uuid import uuid4

from . import schema

TIMEOUT = 1.5


def profile():
    return Path(os.environ["LOCALAPPDATA"]) / "SkynetVS" / "Preview" / "sync"


class Outbox:
    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "outbox.sqlite3"
        with self.transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS pending(id TEXT PRIMARY KEY, body BLOB NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS counters(single INTEGER PRIMARY KEY CHECK(single=1), "
                       "confirmed INTEGER, refused INTEGER, last_error TEXT)")
            db.execute("INSERT OR IGNORE INTO counters VALUES(1,0,0,'')")

    @contextmanager
    def transaction(self, *, write=True):
        with closing(sqlite3.connect(self.path, timeout=0.1)) as db, db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    def note(self, error, rejected=0):
        with self.transaction() as db:
            db.execute("UPDATE counters SET refused=refused+?, last_error=?", (rejected,error))

    def put(self, kind, payload):
        try:
            if type(payload) is not dict or set(payload) != schema.FIELDS - {"kind","event_id"}:
                raise ValueError("fields")
            key = uuid4().hex
            body = schema.canonical(dict(payload, kind=kind, event_id=key))
        except ValueError:
            self.note("invalid_event", 1)
            return False
        with self.transaction() as db:
            if db.execute("SELECT COUNT(*) FROM pending").fetchone()[0] >= schema.QUEUE_LIMIT:
                db.execute("UPDATE counters SET refused=refused+1,last_error='queue_full'")
                return False
            db.execute("INSERT INTO pending VALUES(?,?)", (key,body))
        return True

    def take(self):
        with self.transaction(write=False) as db:
            return db.execute("SELECT id,body FROM pending ORDER BY rowid LIMIT ?", (schema.BATCH,)).fetchall()

    def confirm(self, keys):
        with self.transaction() as db:
            count = db.executemany("DELETE FROM pending WHERE id=?", [(key,) for key in keys]).rowcount
            db.execute("UPDATE counters SET confirmed=confirmed+?", (count,))

    def status(self):
        with self.transaction(write=False) as db:
            confirmed, refused, error = db.execute("SELECT confirmed,refused,last_error FROM counters").fetchone()
            return dict(pending=db.execute("SELECT COUNT(*) FROM pending").fetchone()[0],
                        confirmed=confirmed, refused=refused, last_error=error)


class DeliveryError(Exception):
    pass


def post(rows, port):
    keys = [key for key, _ in rows]
    body = b'{"events":[' + b",".join(raw for _,raw in rows) + b"]}"
    if len(body) > schema.MAX_BODY:
        raise DeliveryError("batch_size")
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=TIMEOUT)) as conn:
        conn.request("POST", "/v1/events", body, {"Content-Type":"application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise DeliveryError("http_" + str(response.status))
        reply = response.read(2049)
        if len(reply) > 2048 or schema.decode(reply) != {"confirmed":keys}:
            raise DeliveryError("invalid_ack")


class Sender:
    def __init__(self, directory, port=schema.PORT):
        self.queue = Outbox(directory)
        self.port = port
        self.stopping = Event()
        self.ready = Event()
        self._counter_lock = Lock()
        self._unsaved_refusals = 0
        self.thread = Thread(target=self._send, name="diagnostic-sync", daemon=True)
        # Keep the WAL open across short transactions to avoid a checkpoint on every
        # last-close. Network waits never hold this or any other DB transaction.
        self._wal = sqlite3.connect(self.queue.path, timeout=0.1, check_same_thread=False)
        try:
            if self._wal.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                raise sqlite3.OperationalError("wal unavailable")
            self.thread.start()
        except Exception:
            self._wal.close()
            raise

    def enqueue(self, kind, payload):
        try:
            accepted = self.queue.put(kind, payload)
        except (OSError, sqlite3.Error):
            with self._counter_lock:
                self._unsaved_refusals += 1
                count = self._unsaved_refusals
            if count & (count - 1) == 0:
                print(f"[sync] local_storage: {count} unpersisted enqueue refusals", file=sys.stderr)
            return False
        if accepted:
            self.ready.set()
        return accepted

    def _save_refusals(self):
        with self._counter_lock:
            count = self._unsaved_refusals
        if count:
            self.queue.note("local_storage", count)
            with self._counter_lock:
                self._unsaved_refusals -= count

    def _send(self):
        delay = 0.25
        while not self.stopping.is_set():
            try:
                self.ready.clear()
                self._save_refusals()
                rows = self.queue.take()
                if not rows:
                    self.ready.wait(1)
                    continue
                post(rows, self.port)
                self.queue.confirm([key for key,_ in rows])
                delay = 0.25
                continue
            except DeliveryError as exc:
                error = str(exc)
            except TimeoutError:
                error = "timeout"
            except (OSError, http.client.HTTPException):
                error = "connection_error"
            except (ValueError, RecursionError):
                error = "invalid_ack"
            except sqlite3.Error:
                error = "local_storage"
            try:
                self.queue.note(error)
            except (OSError, sqlite3.Error):
                print("[sync] sender: local_storage", file=sys.stderr)
            self.stopping.wait(delay)
            delay = min(15, delay * 2)

    def stop(self):
        self.stopping.set()
        self.ready.set()
        self.thread.join(TIMEOUT + 0.5)
        self._wal.close()


if __name__ == "__main__":
    directory = profile()
    if not (directory / "outbox.sqlite3").is_file():
        print('{"initialized":false}')
    else:
        print(json.dumps(Outbox(directory).status(), sort_keys=True))
