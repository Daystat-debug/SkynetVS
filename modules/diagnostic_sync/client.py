"""Persistent single-user outbox. Only its background thread opens sockets."""
import http.client
import json
import os
from pathlib import Path
import sqlite3
import io
import select
import sys
from collections import Counter, deque
from contextlib import closing, contextmanager
from threading import Condition, Event, Thread
from time import perf_counter
from uuid import uuid4

from . import schema

TIMEOUT = 1.5
MEMORY_LIMIT = 1024
WRITE_BATCH = 64


def event_row(kind, payload):
    if type(payload) is not dict or set(payload) != schema.FIELDS - {"kind","event_id"}:
        raise ValueError("fields")
    key = uuid4().hex
    return key, schema.canonical(dict(payload, kind=kind, event_id=key))


def profile():
    from modules.core.config import PATHS
    if PATHS.profile:
        return PATHS.profile / "sync"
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
            key, body = event_row(kind, payload)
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
        return self.read_status(self.path)

    @staticmethod
    def read_status(path):
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=.1)) as db:
            db.execute("BEGIN")
            confirmed, refused, error = db.execute("SELECT confirmed,refused,last_error FROM counters").fetchone()
            pending = db.execute("SELECT COUNT(*) FROM pending").fetchone()[0]
            return dict(pending=pending, durably_accepted=pending+confirmed,
                        confirmed=confirmed, refused=refused, last_error=error)


class DeliveryError(Exception):
    pass


class ResponseStream(io.RawIOBase):
    """Cancellable bytes for the standard HTTP response parser. The HTTP worker owns the socket."""
    def __init__(self, sock, stopping, deadline):
        self.sock, self.stopping, self.deadline = sock, stopping, deadline

    def makefile(self, mode):
        return io.BufferedReader(self)

    def readable(self):
        return True

    def readinto(self, dest):
        while not self.stopping.is_set():
            remaining = self.deadline - perf_counter()
            if remaining <= 0:
                raise TimeoutError()
            if select.select([self.sock], [], [], min(.025,remaining))[0]:
                try:
                    return self.sock.recv_into(dest)
                except BlockingIOError:
                    continue
        raise DeliveryError("stopping")


def post(rows, port, stopping=None):
    keys = [key for key, _ in rows]
    body = b'{"events":[' + b",".join(raw for _,raw in rows) + b"]}"
    if len(body) > schema.MAX_BODY:
        raise DeliveryError("batch_size")
    deadline = perf_counter() + TIMEOUT
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=TIMEOUT)) as conn:
        if stopping is not None:
            conn.connect()
            if stopping.is_set():
                raise DeliveryError("stopping")
            remaining = deadline - perf_counter()
            if remaining <= 0:
                raise TimeoutError()
            conn.sock.settimeout(remaining)
        conn.request("POST", "/v1/events", body, {"Content-Type":"application/json"})
        if stopping is None:
            response = conn.getresponse()
        else:
            conn.sock.setblocking(False)
            response = http.client.HTTPResponse(ResponseStream(conn.sock,stopping,deadline))
        try:
            if stopping is not None:
                response.begin()
            if response.status != 200:
                raise DeliveryError("http_" + str(response.status))
            reply = response.read(2049)
            if len(reply) > 2048 or schema.decode(reply) != {"confirmed":keys}:
                raise DeliveryError("invalid_ack")
        finally:
            response.close()


class Sender:
    """enqueue=True means volatile admission. Only the writer advances durable counts."""
    def __init__(self, directory, port=schema.PORT):
        self.queue = Outbox(directory)
        self.port = port
        self.cv = Condition()
        self.buffer = deque()
        self.in_write = 0
        self.admitted = self.durable = self.peak = 0
        self.lag_sum = self.lag_max = 0.0
        self.refusals = Counter()
        self.unsaved = 0
        self.last_error = ""
        self.delivery = None
        self.stopping = Event()
        self.ready = Event()
        self.thread = Thread(target=self._send, name="diagnostic-sync", daemon=True)
        db = sqlite3.connect(self.queue.path, timeout=0.1, check_same_thread=False)
        self.writer = Thread(target=self._write, args=(db,), name="diagnostic-writer", daemon=True)
        try:
            if db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                raise sqlite3.OperationalError("wal unavailable")
            db.execute("PRAGMA synchronous=FULL")
            self.writer.start()
            self.thread.start()
        except Exception:
            if self.writer.ident is None:
                db.close()
            else:
                self.stopping.set()
                with self.cv:
                    self.cv.notify_all()
                self.writer.join()
            raise

    def _refuse(self, reason, count):
        # Caller holds cv. No persistence or logging on the submitting thread.
        self.refusals[reason] += count
        self.unsaved += count
        self.last_error = reason
        self.cv.notify_all()

    def enqueue(self, kind, payload):
        try:
            key, body = event_row(kind, payload)
        except ValueError:
            with self.cv:
                self._refuse("invalid_event", 1)
            return False
        with self.cv:
            if self.stopping.is_set():
                self._refuse("stopping", 1)
                return False
            if len(self.buffer) + self.in_write >= MEMORY_LIMIT:
                self._refuse("memory_full", 1)
                return False
            self.buffer.append((key, body, perf_counter()))
            self.admitted += 1
            self.peak = max(self.peak, len(self.buffer) + self.in_write)
            self.cv.notify_all()
        return True

    def session_status(self):
        with self.cv:
            prebuffer = sum(self.refusals[k] for k in ("invalid_event","stopping","memory_full"))
            return dict(attempted=self.admitted+prebuffer, admitted_memory=self.admitted, durable_session=self.durable,
                        rejected_before_commit=sum(self.refusals.values()),
                        volatile=len(self.buffer)+self.in_write, peak_volatile=self.peak,
                        refused=dict(self.refusals), unpersisted_refusals=self.unsaved,
                        last_error=self.last_error,
                        mean_to_commit_ms=1000*self.lag_sum/self.durable if self.durable else 0,
                        max_to_commit_ms=1000*self.lag_max)

    @staticmethod
    def _append(db, rows):
        with db:
            db.execute("BEGIN IMMEDIATE")
            room = schema.QUEUE_LIMIT - db.execute("SELECT COUNT(*) FROM pending").fetchone()[0]
            accepted = rows[:max(0,room)]
            db.executemany("INSERT INTO pending VALUES(?,?)", [(k,b) for k,b,_ in accepted])
        return len(accepted)

    def _write(self, db):
        with closing(db):
            while True:
                with self.cv:
                    self.cv.wait_for(lambda: self.buffer or self.delivery or self.unsaved or self.stopping.is_set())
                    rows = [self.buffer.popleft() for _ in range(min(WRITE_BATCH,len(self.buffer)))]
                    self.in_write = len(rows)
                    job = self.delivery
                    refusals, reason = self.unsaved, self.last_error
                if rows:
                    try:
                        count = self._append(db, rows)
                        failure = "queue_full"
                    except (sqlite3.Error, OSError):
                        count, failure = 0, "local_storage"
                    committed = perf_counter()
                    lags = [committed-at for _,_,at in rows[:count]]
                    with self.cv:
                        self.in_write = 0
                        self.durable += count
                        if lags:
                            self.lag_sum += sum(lags)
                            self.lag_max = max(self.lag_max,max(lags))
                        if count < len(rows):
                            self._refuse(failure, len(rows)-count)
                    if count:
                        self.ready.set()
                failed = False
                if job or refusals:
                    try:
                        with db:
                            db.execute("BEGIN IMMEDIATE")
                            if job and job["keys"]:
                                changed = db.executemany("DELETE FROM pending WHERE id=?",
                                                         [(k,) for k in job["keys"]]).rowcount
                                db.execute("UPDATE counters SET confirmed=confirmed+?",(changed,))
                            error = (job and job["error"]) or reason
                            if refusals or (job and job["error"]):
                                db.execute("UPDATE counters SET refused=refused+?,last_error=?", (refusals,error))
                        with self.cv:
                            self.unsaved -= refusals
                    except sqlite3.Error:
                        failed = True
                    with self.cv:
                        if job:
                            job["saved"] = not failed
                            self.delivery = None
                        if failed or (job and job["error"]):
                            self.last_error = "local_storage" if failed else job["error"]
                        self.cv.notify_all()
                with self.cv:
                    if self.stopping.is_set() and not self.buffer and not self.delivery and (not self.unsaved or failed):
                        return
                    if failed and not self.buffer and not self.stopping.is_set():
                        self.cv.wait(0.25)

    def _send(self):
        delay = 0.25
        while not self.stopping.is_set():
            keys, error = [], ""
            try:
                self.ready.clear()
                rows = self.queue.take()
                if not rows:
                    self.ready.wait(1)
                    continue
                post(rows, self.port, self.stopping)
                keys = [key for key,_ in rows]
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
            with self.cv:
                if self.stopping.is_set():
                    return  # Any unrecorded ACK will be safely replayed.
                job = dict(keys=keys,error=error,saved=False)
                self.delivery = job
                self.cv.notify_all()
                self.cv.wait_for(lambda: self.delivery is None or self.stopping.is_set())
            if not error and job["saved"]:
                delay = 0.25
            else:
                self.stopping.wait(delay)
                delay = min(15, delay*2)

    def stop(self, timeout=2.0):
        end = perf_counter()+max(0,timeout)
        with self.cv:
            self.stopping.set()
            self.cv.notify_all()
        self.ready.set()
        for worker in (self.thread,self.writer):
            worker.join(max(0,end-perf_counter()))
        alive = [w.name for w in (self.thread,self.writer) if w.is_alive()]
        result = dict(stopped=not alive, active=alive, **self.session_status())
        print("[sync] shutdown",json.dumps(result,sort_keys=True),file=sys.stderr)
        return result


if __name__ == "__main__":
    directory = profile()
    if not (directory / "outbox.sqlite3").is_file():
        print('{"initialized":false}')
    else:
        print(json.dumps(Outbox.read_status(directory/"outbox.sqlite3"), sort_keys=True))
