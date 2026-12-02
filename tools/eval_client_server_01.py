"""Windows acceptance against a new disposable Compose project and real main.py.

Run with project Python -B. Only anonymized counts, timings and booleans are printed.
"""
from contextlib import closing, contextmanager
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import math
import os
from pathlib import Path
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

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
def application(work, profile_root, label, enabled=True):
    logs = work / (label + ".jsonl")
    env = dict(os.environ, LOCALAPPDATA=str(profile_root), SKYNETVS_DIAGNOSTIC_SYNC="1" if enabled else "0",
               STT_MODEL_SMALL=str(ROOT/"models/model_small"), STT_MODEL_LARGE="", STT_DEVICE="",
               WHISPER_ENABLE="0", LOG_ENABLE="1", LOG_PATH=str(logs), PYTHONIOENCODING="utf-8")
    # No live reminders, learning history, .env or private runtime logs are copied.
    with (work / "boot.private").open("wb") as stream:
        started = time.monotonic()
        process = subprocess.Popen([sys.executable,"-B","-u","main.py"],cwd=work,env=env,
                                   stdout=stream,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            def observed():
                if process.poll() is not None:
                    # Exception class only. Never copy a path or arbitrary error text to the report.
                    import re
                    lines=(work/"boot.private").read_bytes().decode("utf8","replace").splitlines()
                    names=[m[1] for line in lines if (m:=re.match(r"^([A-Za-z]+(?:Error|Exception)):",line))]
                    raise RuntimeError("application exited: " + (names[-1] if names else str(process.returncode)))
                if not logs.is_file():
                    return []
                records=[]
                for line in logs.read_bytes().splitlines():
                    try:
                        row=json.loads(line)
                    except (ValueError,UnicodeError):
                        continue
                    if row.get("kind")==EVENT_KIND:
                        records.append(row)
                return records
            rows = poll(observed,lambda rows: any(r["event"]=="LOOP_READY" for r in rows),120)
            yield rows, round(1000*(time.monotonic()-started))
        finally:
            if process.poll() is None:
                # The Windows venv launcher owns a second process. Kill only our test process tree.
                subprocess.run(["taskkill","/PID",str(process.pid),"/T","/F"],check=True,stdout=subprocess.DEVNULL)
            process.wait(timeout=10)


def real_run(tmp, compose):
    work = tmp/"app"
    work.mkdir()
    revision = subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
    archive = subprocess.check_output(["git","archive","--format=zip",revision,"main.py","modules"],cwd=ROOT)
    with ZipFile(io.BytesIO(archive)) as files:
        files.extractall(work)
    directory = tmp/"user"
    dbdir = directory/"SkynetVS/Preview/sync"
    startup = {}
    with application(work,tmp/"disabled-user","disabled",False) as (disabled,startup["off"]):
        assert {"SESSION_STARTED","LOOP_READY"} <= {r["event"] for r in disabled}
        assert not (tmp/"disabled-user"/"SkynetVS/Preview/sync").exists()
    with relay(timeout=True, port=schema.PORT) as (_,entered):
        timeout_dir=tmp/"timeout-user"
        with application(work,timeout_dir,"slow") as (_,startup["timeout"]):
            assert entered.wait(5)
            timeout_queue=client.Outbox(timeout_dir/"SkynetVS/Preview/sync")
            slow=poll(timeout_queue.status,lambda s:s["last_error"]=="timeout" and s["pending"]>=2)
    with application(work,directory,"offline") as (first,startup["unavailable"]):
        queue = client.Outbox(dbdir)
        s1 = poll(queue.status,lambda s: s["pending"]>=2 and s["last_error"] in ("timeout","connection_error"))
        before = {key:schema.decode(raw) for key,raw in queue.take()}
        assert {r["session_id"] for r in first} == {e["session_id"] for e in before.values()}
        assert {"SESSION_STARTED","LOOP_READY"} <= {e["event"] for e in before.values()}
    assert dict(queue.take()) == {key:schema.encode(e) for key,e in before.items()}
    compose("up","-d","--build")
    poll(ready,bool)
    assert api("/v1/status")["stored"] == 0
    binding=compose("port","receiver","8080")
    assert binding == f"127.0.0.1:{schema.PORT}"
    with application(work,directory,"online") as (second,startup["online"]):
        session = second[0]["session_id"]
        assert session != first[0]["session_id"]
        s2 = poll(queue.status,lambda s:s["pending"]==0 and s["confirmed"]>=len(before)+2)
        rows = api("/v1/events")["events"]
        received = {r["event_id"]:r for r in rows}
        assert all(received.get(key)==e for key,e in before.items())
        assert {"SESSION_STARTED","LOOP_READY"} <= {r["event"] for r in rows if r["session_id"]==session}
        for r in [*first,*second]:
            expected={k:v for k,v in r.items() if k != "ts"}
            assert any({k:v for k,v in e.items() if k!="event_id"} == expected for e in rows)
    old_id = compose("ps","-q","receiver")
    compose("up","-d","--force-recreate","receiver")
    poll(ready,bool)
    assert compose("ps","-q","receiver") != old_id
    assert api("/v1/events")["events"] == rows
    return dict(source_commit=revision,ordinary_processes=4,start_to_loop_ready_ms=startup,
                timeout_queue=slow,off_created_sync_profile=False,published_binding=binding,
                events_by_delivered_session=[
        [r["event"] for r in first],[r["event"] for r in second]],
        offline=s1,after_restart_and_drain=s2,matched_local_payloads=True,
        stable_ids_after_client_crash=len(before),rows_after_container_replacement=len(rows))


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


def benchmark(tmp, mode, port, entered=None):
    directory=tmp/mode
    directory.mkdir()
    logger=JsonlLogger(LoggerConfig(True,directory/"log",directory/"inbox"))
    send=client.post
    dispatch_threads=set()
    caller=threading.get_ident()
    def probe(*args):
        dispatch_threads.add(threading.get_ident())
        return send(*args)
    with patch.object(client,"post",probe):
        sender=client.Sender(directory,port) if mode!="off" else None
        trace=RuntimeObservationTrace(logger,project_root=directory,history_base="",sync_sink=sender.enqueue if sender else None)
        try:
            trace.session_started()
            if entered:
                assert entered.wait(4)
            durations=[]
            for _ in range(32):
                begin=time.perf_counter_ns()
                with trace.command():
                    result=42
                durations.append((time.perf_counter_ns()-begin)/1e6)
                assert result==42
            if mode=="online":
                status=poll(sender.queue.status,lambda s:s["confirmed"]==65 and not s["pending"])
            elif mode=="timeout":
                status=poll(sender.queue.status,lambda s:s["last_error"]=="timeout")
                assert status["pending"]==65
            else:
                status=None
        finally:
            if sender:
                sender.stop()
        assert caller not in dispatch_threads and bool(dispatch_threads)==bool(sender)
    ordered=sorted(durations)
    return dict(samples_ms=[round(n,3) for n in durations],p50_ms=round(statistics.median(ordered),3),
                p95_ms=round(ordered[math.ceil(.95*len(ordered))-1],3),max_ms=round(max(ordered),3),
                network_threads=len(dispatch_threads),network_on_command_thread=False,queue=status)


def main():
    with socket.socket() as guard:
        guard.bind(("127.0.0.1",schema.PORT))  # Abort before touching an existing listener.
    project="skynetvs-cs01-"+uuid4().hex[:12]
    prefix=["docker","compose","-p",project,"-f",str(ROOT/"server/diagnostic_sync/compose.yaml")]
    def compose(*args):
        return subprocess.check_output([*prefix,*args],text=True,
            env=dict(os.environ,SKYNETVS_SYNC_HOST_PORT=str(schema.PORT))).strip()
    try:
        with tempfile.TemporaryDirectory(prefix="skynet-cs01-") as name:
            tmp=Path(name)
            actual=real_run(tmp,compose)
            wire=transport(tmp,compose)
            times={m:benchmark(tmp,m,schema.PORT) for m in ("off","online")}
            with relay(timeout=True) as (port,entered):
                times["timeout"]=benchmark(tmp,"timeout",port,entered)
            print(json.dumps(dict(real=actual,synthetic=wire,command_benchmark=times),
                             ensure_ascii=True,indent=2))
    finally:
        # This randomly named stack and its test volume belong to this invocation.
        compose("down","--volumes","--rmi","local")


if __name__=="__main__":
    main()
