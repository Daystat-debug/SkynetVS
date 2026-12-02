"""Loopback HTTP fixtures and replay checks used by the diagnostic acceptance test."""
from contextlib import closing, contextmanager
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
import threading
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from modules.core.logger import JsonlLogger, LoggerConfig
from modules.diagnostic_sync import client, schema
from modules.runtime_observation_trace import RuntimeObservationTrace, EVENT_KIND


def poll(read, predicate, seconds=25):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = read()
        if predicate(value):
            return value
        time.sleep(0.08)
    raise AssertionError("timed out: " + predicate.__qualname__)


def request(method, path, body=None, port=schema.PORT):
    with closing(http.client.HTTPConnection("127.0.0.1",port,timeout=3)) as conn:
        conn.request(method,path,body,{"Content-Type":"application/json"})
        r = conn.getresponse()
        return r.status, schema.decode(r.read())


def api(path):
    status, data = request("GET",path)
    assert status == 200
    return data


def payload():
    return dict(schema=1,session_id=uuid4().hex,phrase_sequence=None,event="SESSION_STARTED",
                reason="NONE",control_state="UNKNOWN",history_scope="OTHER")


def ready():
    try:
        return request("GET","/v1/status")[0] == 200
    except (OSError,http.client.HTTPException):
        return False


@contextmanager
def relay(timeout=False, port=0):
    entered=threading.Event()
    class Relay(BaseHTTPRequestHandler):
        def log_message(self,*_):
            pass
        def do_POST(self):
            body=self.rfile.read(int(self.headers["Content-Length"]))
            if timeout:
                entered.set()
                time.sleep(client.TIMEOUT+0.5)
                return
            status,reply=request("POST","/v1/events",body)
            assert status==200
            if not entered.is_set():
                entered.set()
                return  # Actual upstream COMMIT; close the downstream socket without an ACK.
            raw=schema.encode(reply)
            self.send_response(200)
            self.send_header("Content-Length",str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
    with ThreadingHTTPServer(("127.0.0.1",port),Relay) as proxy:
        worker=threading.Thread(target=proxy.serve_forever,daemon=True)
        worker.start()
        try:
            yield proxy.server_port,entered
        finally:
            proxy.shutdown()
            worker.join()


def transport(tmp, compose):
    compose("stop","receiver")
    live=client.Sender(tmp/"live-recovery")
    try:
        assert live.enqueue(EVENT_KIND,payload())
        before_recovery=poll(live.queue.status,lambda s:s["pending"]==1 and bool(s["last_error"]))
        key,body=live.queue.take()[0]
        compose("start","receiver")
        after_recovery=poll(live.queue.status,lambda s:s["confirmed"]==1 and s["pending"]==0)
        assert any(e==schema.decode(body) and e["event_id"]==key for e in api("/v1/events")["events"])
    finally:
        live.stop()
    initial=api("/v1/status")
    with relay() as (port,committed):
        sender=client.Sender(tmp/"retry",port)
        try:
            assert sender.enqueue(EVENT_KIND,payload())
            assert committed.wait(5)
            status=poll(sender.queue.status,lambda s:s["confirmed"]==1)
        finally:
            sender.stop()
    end=api("/v1/status")
    assert end["stored"]==initial["stored"]+1 and end["replays"]==initial["replays"]+1
    original=api("/v1/events")["events"][0]
    changed=dict(original,history_scope="PROJECT")
    unique=dict(original,event_id=uuid4().hex)
    def send(events):
        return request("POST","/v1/events",schema.encode({"events":events}))[0]
    codes=dict(conflict=send([unique,changed]),unknown=send([dict(unique,unknown="discard")]),
               too_many=send([unique]*(schema.BATCH+1)),
               oversize=request("POST","/v1/events",b"x"*(schema.MAX_BODY+1))[0],
               oversized_field=send([dict(unique,event_id="a"*1025)]),
               wrong_kind=send([dict(unique,kind="other")]))
    assert codes==dict(conflict=409,unknown=400,too_many=400,oversize=413,oversized_field=400,wrong_kind=400)
    assert api("/v1/events")["events"][0]==original and api("/v1/status")["stored"]==end["stored"]
    q=client.Outbox(tmp/"full")
    with q.transaction() as db:
        for _ in range(schema.QUEUE_LIMIT):
            row=dict(payload(),kind=EVENT_KIND,event_id=uuid4().hex)
            db.execute("INSERT INTO pending VALUES(?,?)",(row["event_id"],schema.canonical(row)))
    assert not q.put(EVENT_KIND,payload()) and not q.put(EVENT_KIND,dict(payload(),extra=1))
    assert q.status()["refused"]==2 and q.status()["pending"]==schema.QUEUE_LIMIT
    assert len(q.take())==schema.BATCH
    return dict(live_sender_recovery=dict(before=before_recovery,after=after_recovery,exact_event=True),
                lost_ack=dict(new_rows=1,duplicate_ack=1,client=status),
                rejection_http=codes,conflict_rolled_back_entire_batch=True,queue_at_cap=q.status())
