"""Durable virtual clock and timer, intentionally outside the coordinator's journal."""
from contextlib import closing
from pathlib import Path
import sqlite3

from skynet_v2.timer import Snapshot


class Device:
    def __init__(self, path: Path, step):
        self.path, self.step = path, step
        self.fault = ""
        if not path.exists():
            with closing(sqlite3.connect(path)) as db:
                db.executescript("""
                    CREATE TABLE ticks(now INTEGER);
                    INSERT INTO ticks VALUES(1000);
                    CREATE TABLE timer(gen INTEGER, id TEXT, deadline INTEGER, state TEXT, op TEXT);
                    INSERT INTO timer VALUES(0,'',0,'empty','');
                    CREATE TABLE calls(seq INTEGER PRIMARY KEY, op TEXT, action TEXT, at INTEGER);
                    CREATE TABLE effects(op TEXT PRIMARY KEY, version INTEGER, target TEXT, deadline INTEGER, state TEXT);
                """)

    def now(self):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute("SELECT now FROM ticks").fetchone()[0]

    def advance(self, seconds):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE ticks SET now=now+?", (seconds,))
            db.execute("""UPDATE timer SET state='elapsed' WHERE state='active'
                          AND deadline <= (SELECT now FROM ticks)""")

    def replace_outside(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE timer SET gen=gen+1,id='other',deadline=3000,state='active',op='foreign'")

    def apply(self, request):
        p = dict(request.parameters)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA synchronous=FULL")
            with db:
                db.execute("INSERT INTO calls(op,action,at) VALUES (?,?,?)",
                           (request.request_id, request.action, self.now()))
            self.step("entered")
            if self.fault == "port_error":
                raise OSError("no acknowledgement")
            if self.fault == "silent":
                return
            if self.fault == "race":
                self.replace_outside()
            with db:
                db.execute("BEGIN IMMEDIATE")
                now = db.execute("SELECT now FROM ticks").fetchone()[0]
                gen, old, end, state, _ = db.execute("SELECT * FROM timer").fetchone()
                if (gen != p["generation"] or old != p["prior_id"] or now >= p["permit_until"]
                        or now >= p["deadline"]):
                    raise ValueError("precondition_changed")
                cancel = request.action == "CANCEL_TIMER"
                if cancel and (old != p["target"] or state != "active" or end != p["deadline"]):
                    raise ValueError("cancel_target_changed")
                key = request.request_id
                new = [gen + 1, p["target"], p["deadline"], "cancelled" if cancel else "active", key]
                if self.fault == "wrong_id":
                    new[1] = "other"
                if self.fault == "wrong_deadline":
                    new[2] += 1
                if self.fault == "wrong_version":
                    new[0] += 1
                if self.fault == "wrong_owner":
                    new[4] = "foreign"
                if self.fault == "wrong_state":
                    new[3] = "active" if cancel else "cancelled"
                db.execute("UPDATE timer SET gen=?,id=?,deadline=?,state=?,op=?", new)
                db.execute("INSERT INTO effects VALUES(?,?,?,?,?)", (new[4], *new[:4]))
                self.step("effect_before_commit")
            self.step("applied")
            if self.fault == "lost_ack":
                raise OSError("reply lost")


class Witness:
    def __init__(self, path: Path):
        self.path = path
        self.fail = False

    def read(self):
        if self.fail:
            raise OSError("observation unavailable")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            return Snapshot(*db.execute("SELECT * FROM timer").fetchone())


def inspect(directory):
    # Independent raw SQL. No use of Witness, plan, matches, coordinator or port output.
    result = {}
    for name, queries in (("timer", {"clock": "SELECT now FROM ticks", "timer": "SELECT * FROM timer",
                                     "calls": "SELECT * FROM calls ORDER BY seq",
                                     "effects": "SELECT * FROM effects ORDER BY rowid"}),
                          ("journal", {"host": "SELECT * FROM host", "ops": "SELECT * FROM operations ORDER BY rowid"})):
        with closing(sqlite3.connect((directory / (name + ".db")).as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            for key, query in queries.items():
                result[key] = [dict(r) for r in db.execute(query)]
    import json
    for op in result["ops"]:
        for key in ("request", "receipt"):
            if op[key] is not None:
                op[key] = json.loads(op[key])
    return result
