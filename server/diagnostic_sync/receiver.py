"""Loopback-published single-client diagnostic receiver."""
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sqlite3

from modules.diagnostic_sync import schema

DATABASE = Path("/store/events.sqlite3")


class Conflict(Exception):
    pass


def connect():
    db = sqlite3.connect(DATABASE, timeout=2)
    db.execute("PRAGMA synchronous=FULL")
    return db


def initialize():
    with closing(connect()) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, body BLOB NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS stats(single INTEGER PRIMARY KEY CHECK(single=1), "
                   "replays INTEGER NOT NULL, conflicts INTEGER NOT NULL)")
        db.execute("INSERT OR IGNORE INTO stats VALUES(1,0,0)")


def save(rows):
    with closing(connect()) as db:
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                for key, body in rows:
                    old = db.execute("SELECT body FROM events WHERE id=?", (key,)).fetchone()
                    if old is None:
                        db.execute("INSERT INTO events VALUES(?,?)", (key,body))
                    elif old[0] == body:
                        db.execute("UPDATE stats SET replays=replays+1")
                    else:
                        raise Conflict()
        except Conflict:
            with db:
                db.execute("UPDATE stats SET conflicts=conflicts+1")
            raise


class Receiver(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(3)

    def reply(self, status, value):
        raw = schema.encode(value)
        self.send_response(status)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(raw)))
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        if self.path != "/v1/events":
            return self.reply(404, {"error":"path"})
        if self.headers.get_content_type() != "application/json":
            return self.reply(415, {"error":"content_type"})
        try:
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or self.headers.get("Transfer-Encoding") or not lengths[0].isdecimal():
                raise ValueError()
            size = int(lengths[0])
            if size > schema.MAX_BODY:
                return self.reply(413, {"error":"body_size"})
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError()
            rows = schema.batch(schema.decode(raw))
            save(rows)
        except (ValueError, RecursionError):
            return self.reply(400, {"error":"invalid_batch"})
        except Conflict:
            return self.reply(409, {"error":"id_conflict"})
        except sqlite3.Error:
            return self.reply(503, {"error":"storage"})
        self.reply(200, {"confirmed":[key for key,_ in rows]})

    def do_GET(self):
        with closing(connect()) as db:
            if self.path == "/v1/status":
                count, repeats, conflicts = db.execute(
                    "SELECT (SELECT COUNT(*) FROM events),replays,conflicts FROM stats").fetchone()
                return self.reply(200, dict(stored=count,replays=repeats,conflicts=conflicts))
            if self.path == "/v1/events":
                records = db.execute("SELECT body FROM events ORDER BY rowid DESC LIMIT 100")
                return self.reply(200, {"events":[schema.decode(raw) for raw, in records]})
        self.reply(404, {"error":"path"})


if __name__ == "__main__":
    initialize()
    ThreadingHTTPServer(("0.0.0.0",8080), Receiver).serve_forever()
