"""Check resource lifetime and an absolute HTTP deadline, independently of timing gates."""
from contextlib import redirect_stderr
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from modules.diagnostic_sync import client
from modules.runtime_observation_trace import EVENT_KIND


def event():
    return dict(schema=1,session_id="a"*32,phrase_sequence=None,event="SESSION_STARTED",
                reason="NONE",control_state="UNKNOWN",history_scope="OTHER")


class LifecycleTests(unittest.TestCase):
    def test_writer_keeps_its_connection_until_drain_finishes(self):
        begin,release=threading.Event(),threading.Event()
        connect=sqlite3.connect
        violations=[]
        writer_connections=[]
        class Checked(sqlite3.Connection):
            closed=False
            def execute(self,*args,**kwargs):
                if self.closed:
                    violations.append("execute after close")
                return super().execute(*args,**kwargs)
            def executemany(self,*args,**kwargs):
                if self.closed:
                    violations.append("executemany after close")
                return super().executemany(*args,**kwargs)
            def close(self):
                self.closed=True
                super().close()

        def tracked(*args,**kwargs):
            db=connect(*args,factory=Checked,**kwargs)
            if kwargs.get("check_same_thread") is False:
                writer_connections.append(db)
            return db

        append=client.Sender._append
        def suspended(db,rows):
            begin.set()
            release.wait(5)
            return append(db,rows)

        with tempfile.TemporaryDirectory() as name, patch.object(sqlite3,"connect",tracked), \
                patch.object(client.Sender,"_append",staticmethod(suspended)), redirect_stderr(io.StringIO()):
            sender=client.Sender(Path(name))
            try:
                self.assertTrue(sender.enqueue(EVENT_KIND,event()))
                self.assertTrue(begin.wait(3))
                initial=sender.stop(.01)
                self.assertFalse(initial["stopped"])
                self.assertEqual(len(writer_connections),1)
                self.assertFalse(writer_connections[0].closed)
            finally:
                release.set()
                final=sender.stop()
            self.assertTrue(final["stopped"] and writer_connections[0].closed)
            self.assertEqual(final["durable_session"],1)
            self.assertFalse(violations)

    def test_continuously_arriving_body_does_not_extend_deadline(self):
        finished=threading.Event()
        class Drip(BaseHTTPRequestHandler):
            def log_message(self,*_):
                pass
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.send_header("Content-Length","1000")
                self.end_headers()
                while not finished.wait(.03):
                    try:
                        self.wfile.write(b" ")
                        self.wfile.flush()
                    except OSError:
                        break
        with ThreadingHTTPServer(("127.0.0.1",0),Drip) as server:
            worker=threading.Thread(target=server.serve_forever)
            worker.start()
            try:
                with patch.object(client,"TIMEOUT",.3), self.assertRaises(TimeoutError):
                    start=time.perf_counter()
                    client.post([("b"*32,b"{}")],server.server_port,threading.Event())
                self.assertLess(time.perf_counter()-start,1)
            finally:
                finished.set()
                server.shutdown()
                worker.join()


if __name__=="__main__":
    unittest.main()
