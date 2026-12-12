"""One local journal per profile. No durable capability, utterance or speech queue."""
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


class Journal:
    def __init__(self, path: Path, scope: str, *, create=False):
        if create:
            path.touch(exist_ok=False)
        self.db = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True,
                                  isolation_level=None, timeout=1, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute("PRAGMA synchronous=FULL")
            with self.transaction() as db:
                if create:
                    db.execute("""CREATE TABLE host (
                        id INTEGER PRIMARY KEY CHECK(id=1), scope TEXT NOT NULL, boot INTEGER,
                        epoch INTEGER, enabled INTEGER, pending TEXT, watermark INTEGER)""")
                    db.execute("INSERT INTO host VALUES(1,?,0,0,1,NULL,0)", (scope,))
                    db.execute("""CREATE TABLE operations (
                        key TEXT PRIMARY KEY, binding TEXT NOT NULL, phase TEXT NOT NULL,
                        request BLOB, receipt TEXT)""")
                    db.execute("""CREATE UNIQUE INDEX one_unresolved ON operations((1))
                                  WHERE phase IN ('armed','unknown')""")
                if self.state()["scope"] != scope:
                    raise ValueError("profile_mismatch")
                db.execute("UPDATE host SET boot=boot+1, epoch=epoch+1, pending=NULL")
                self.boot = self.state()["boot"]
        except BaseException:
            self.close()
            raise

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield self.db
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def state(self):
        return self.db.execute("SELECT * FROM host WHERE id=1").fetchone()

    def lookup(self, key):
        return self.db.execute("SELECT * FROM operations WHERE key=?", (key,)).fetchone()

    def unresolved(self):
        return self.db.execute("SELECT * FROM operations WHERE phase IN ('armed','unknown')").fetchone()

    def finish(self, key, reply):
        phase = "unknown" if reply["status"] == "UNKNOWN" else "done"
        self.db.execute("UPDATE operations SET phase=?, receipt=? WHERE key=?", (phase, encode(reply), key))

    def close(self):
        self.db.close()
