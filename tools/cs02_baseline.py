"""Time CS01 sqlite calls on the command thread, using the published source."""
from contextlib import contextmanager, closing
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
from time import perf_counter_ns
from unittest.mock import patch
from zipfile import ZipFile

BASE = "34afc085296bc1e1056b172f5542976d6e6474d3"
ROOT = Path(__file__).resolve().parents[1]


def measure(directory, port):
    from modules.diagnostic_sync import client
    from modules.core.logger import JsonlLogger, LoggerConfig
    from modules.runtime_observation_trace import RuntimeObservationTrace
    sender = client.Sender(directory,port)
    buckets = {}
    caller = threading.get_ident()
    connect = sqlite3.connect

    @contextmanager
    def stage(name):
        begin = perf_counter_ns()
        try:
            yield
        finally:
            buckets[name] = buckets.get(name,0) + (perf_counter_ns()-begin)/1e6

    class TimedConnection(sqlite3.Connection):
        def execute(self, sql, *args):
            with stage(sql.split()[0].lower()):
                return super().execute(sql,*args)
        def __exit__(self,*args):
            with stage("finish_transaction"):
                return super().__exit__(*args)
        def close(self):
            with stage("close"):
                return super().close()

    def timed_connect(*args,**kwargs):
        if threading.get_ident()!=caller:
            return connect(*args,**kwargs)
        with stage("connect"):
            return connect(*args,factory=TimedConnection,**kwargs)

    logger=JsonlLogger(LoggerConfig(True,directory/"log",directory/"inbox"))
    trace=RuntimeObservationTrace(logger,project_root=directory,history_base="",sync_sink=sender.enqueue)
    def sample():
        buckets.clear()
        begin=perf_counter_ns()
        with trace.command():
            pass
        total=(perf_counter_ns()-begin)/1e6
        return {k:round(v,3) for k,v in dict(buckets,other=total-sum(buckets.values()),total=total).items()}
    try:
        with patch.object(sqlite3,"connect",timed_connect):
            online=[sample() for _ in range(100)]
            with closing(connect(sender.queue.path)) as blocker:
                blocker.execute("BEGIN IMMEDIATE")
                locked=sample()
                blocker.rollback()
    finally:
        sender.stop()
    return dict(source=BASE,online_two_events_ms=online,held_lock_two_events_ms=locked)


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as name:
        tmp=Path(name)
        packed=subprocess.check_output(["git","archive","--format=zip",BASE,"modules"],cwd=ROOT)
        with ZipFile(io.BytesIO(packed)) as archive:
            archive.extractall(tmp)
        sys.path.insert(0,str(tmp))
        import http.client
        from modules.diagnostic_sync.schema import PORT
        with closing(http.client.HTTPConnection("127.0.0.1",PORT,timeout=2)) as conn:
            conn.request("GET","/v1/status")
            assert conn.getresponse().status==200
        print(json.dumps(measure(tmp/"profile",PORT),indent=2))
