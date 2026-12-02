"""Disposable Windows/Docker acceptance; stdout contains anonymized measurements."""
from contextlib import closing, nullcontext
import io
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import diagnostic_test_support as support

client, schema = support.client, support.schema
MODES = ("off","online","timeout")


def latency(tmp, mode, port, entered):
    tmp.mkdir()
    logger = support.JsonlLogger(support.LoggerConfig(True,tmp/"log",tmp/"inbox"))
    sender = client.Sender(tmp,port) if mode != "off" else None
    before = support.api("/v1/status")["stored"] if mode=="online" else None
    milli = lambda: time.perf_counter_ns()/1e6
    stages = {"log":0., "admit":0.}
    def measured(call, key):
        def inner(*args):
            start=milli()
            try:
                return call(*args)
            finally:
                stages[key]+=milli()-start
        return inner
    logger.event = measured(logger.event,"log")
    trace = support.RuntimeObservationTrace(logger,project_root=tmp,history_base="",
                                       sync_sink=measured(sender.enqueue,"admit") if sender else None)
    samples=[]
    try:
        for i in range(200):
            stages.update(log=0.,admit=0.)
            start=milli()
            with trace.command():
                outcome=42
            elapsed=milli()-start
            assert outcome==42
            samples.append([round(v,4) for v in (elapsed,stages["log"],stages["admit"])])
            if not i and entered:
                assert entered.wait(4)
        if sender:
            support.poll(sender.session_status,lambda s:s["durable_session"]==400)
            if mode=="online":
                state=support.poll(sender.queue.status,lambda s:s["confirmed"]==400)
                assert support.api("/v1/status")["stored"]-before==400
            else:
                state=support.poll(sender.queue.status,lambda s:s["last_error"]=="timeout")
                assert state["pending"]==400
    finally:
        stopped=sender.stop() if sender else None
    if stopped:
        assert stopped["stopped"] and stopped["attempted"]==stopped["admitted_memory"]==400
        assert not stopped["volatile"] and not stopped["rejected_before_commit"] and not state["refused"]
    values=sorted(s[0] for s in samples)
    return dict(samples_total_log_admit_ms=samples,p50=statistics.median(values),p95=values[189],
                maximum=values[-1],writer=stopped,sqlite=state if sender else None)


def timing(tmp):
    series=[]
    for i in range(3):
        row={}
        for mode in MODES[i:]+MODES[:i]:
            with support.relay(timeout=True) if mode=="timeout" else nullcontext((schema.PORT,None)) as (port,entered):
                row[mode]=latency(tmp/f"{i}-{mode}",mode,port,entered)
        for mode in ("online","timeout"):
            r=row[mode]
            r["delta_p50"]=round(r["p50"]-row["off"]["p50"],4)
            r["delta_p95"]=round(r["p95"]-row["off"]["p95"],4)
            r["gate"]=r["delta_p50"]<=1 and r["delta_p95"]<=5
        series.append(row)
    return series


def records(log):
    result=[]
    if log.exists():
        for line in log.read_bytes().splitlines():
            try:
                r=json.loads(line)
            except ValueError:
                continue
            if r.get("kind")==support.EVENT_KIND:
                result.append({k:v for k,v in r.items() if k!="ts"})
    return result


def commands(tmp, compose, revision):
    packed=subprocess.check_output(["git","archive","--format=zip",revision,"main.py","modules","data/intents.json","data/say_templates.json"],
                                   cwd=support.ROOT)
    allowed = {"SYSTEMROOT", "WINDIR", "COMSPEC", "PATH", "PATHEXT", "TEMP", "TMP", "SYSTEMDRIVE",
               "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS"}
    system_env = {k:v for k,v in os.environ.items() if k.upper() in allowed}
    model = Path(os.environ.get("CS03_VOSK_MODEL", support.ROOT/"models/model_small")).resolve(strict=True)
    local=tmp/"user"
    dbdir=local/"SkynetVS/Preview/sync"
    recovery={}
    report={}
    for mode in ("ordinary_boot", "off", "offline", "online"):
        if mode=="offline":
            compose("stop","receiver")
        elif mode=="online":
            compose("start","receiver")
            support.poll(support.ready,bool)
        work=tmp/("app-"+mode)
        with ZipFile(io.BytesIO(packed)) as archive:
            archive.extractall(work)
        shutil.copyfile(support.ROOT/"tools/cs02_command_probe.py",work/"probe.py")
        log=work/"trace.private.jsonl"
        env=dict(system_env,LOCALAPPDATA=str(local), APPDATA=str(local), USERPROFILE=str(local),
                 LOG_ENABLE="1",LOG_PATH=str(log),HOTWORDS="скайнет",STT_DEVICE="",WHISPER_ENABLE="0",
                 STT_MODEL_SMALL=str(model),STT_MODEL_LARGE="",PYTHON_DOTENV_DISABLED="1")
        if mode in ("online", "offline"):
            env["SKYNETVS_DIAGNOSTIC_SYNC"] = "1"
        launch = ["probe.py"]
        if mode == "ordinary_boot":
            env["HOTWORDS"] = uuid4().hex
            launch = ["-c", "import runpy,sys; from pathlib import Path; "
                      "sys.path.insert(0,str(Path.cwd())); runpy.run_path('main.py',run_name='__main__')"]
        with (work/"stderr.private").open("wb") as stream:
            proc=subprocess.Popen([sys.executable,"-I","-B","-X","utf8","-u",*launch],cwd=work,env=env,stdout=stream,
                                  stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                support.poll(lambda:records(log),lambda rr:any(r["event"]=="LOOP_READY" for r in rr),90)
                if mode == "ordinary_boot":
                    assert not dbdir.exists() and support.api("/v1/status")["stored"] == 0
                    report[mode] = dict(loop_ready=True, sync_profile_exists=False, server_rows=0)
                    continue
                start=time.time()
                (work/"present").touch()
                rr=support.poll(lambda:records(log),lambda rr:any(r["event"]=="PHRASE_RETURNED" for r in rr))
                rows=json.loads((work/"data/reminders.json").read_bytes())["reminders"]
                assert len(rows)==1 and rows[0]["text"]=="проверить доставку"
                assert abs(rows[0]["due_at_epoch"]-start-1200)<10
                kinds=[r["event"] for r in rr]
                for kind in ("PHRASE_ENTERED","COMMAND_ENTERED","COMMAND_RETURNED","OBSERVATION_APPEND_RETURNED"):
                    assert kinds.count(kind)==1
                origins=json.loads((work/"module-origins.json").read_bytes())
                assert origins["verified"] and origins["count"] > 0
                info=dict(module_origins=origins, reminders=1,text_and_due_time_verified=True,trace=kinds)
                if mode=="off":
                    assert not dbdir.exists()
                else:
                    q=client.Outbox(dbdir)
                    if mode=="offline":
                        support.poll(q.status,lambda s:s["pending"]==len(rr))
                        recovery=dict(q.take())
                    else:
                        info["client"]=support.poll(q.status,lambda s:s["pending"]==0 and s["confirmed"]==len(rr)+len(recovery))
                        received=support.api("/v1/events")["events"]
                        assert all(json.loads(raw) in received for raw in recovery.values())
                        assert all(any({k:v for k,v in e.items() if k!="event_id"}==r for e in received) for r in rr)
                        info["replayed_identical_after_crash"]=len(recovery)
                report[mode]=info
            finally:
                if proc.poll() is None:
                    subprocess.run(["taskkill","/PID",str(proc.pid),"/T","/F"],check=True,stdout=subprocess.DEVNULL)
                proc.wait(timeout=10)
        if mode=="offline":
            assert recovery and dict(q.take())==recovery
    return report


def blockage(tmp):
    sender=client.Sender(tmp)
    try:
        with closing(sqlite3.connect(sender.queue.path)) as db:
            db.execute("BEGIN IMMEDIATE")
            begin=time.perf_counter()
            logger=support.JsonlLogger(support.LoggerConfig(True,tmp/"log",tmp/"inbox"))
            trace=support.RuntimeObservationTrace(logger,project_root=tmp,history_base="",sync_sink=sender.enqueue)
            with trace.command():
                result=42
            ms=1000*(time.perf_counter()-begin)
            assert result==42 and db.in_transaction
            support.poll(sender.session_status,lambda s:s["refused"].get("local_storage")==2)
            db.rollback()
        support.poll(sender.queue.status,lambda s:s["refused"]==2)
    finally:
        stopped=sender.stop()
    assert stopped["stopped"] and stopped["durable_session"]==0
    return dict(command_ms=ms,result=result,stop=stopped)


def overflow(tmp):
    started,release=threading.Event(),threading.Event()
    append=client.Sender._append
    def gate(db,rows):
        started.set()
        assert release.wait(5)
        return append(db,rows)
    with patch.object(client.Sender,"_append",staticmethod(gate)):
        sender=client.Sender(tmp)
        try:
            for i in range(client.MEMORY_LIMIT):
                assert sender.enqueue(support.EVENT_KIND,support.payload())
                if not i:
                    assert started.wait(2)
            assert not sender.enqueue(support.EVENT_KIND,support.payload())
            interim=sender.stop(timeout=.02)
            assert not interim["stopped"] and "diagnostic-writer" in interim["active"]
            assert not sender.enqueue(support.EVENT_KIND,support.payload())
        finally:
            release.set()
            final=sender.stop(timeout=5)
    assert final["stopped"] and final["durable_session"]==client.MEMORY_LIMIT
    assert final["refused"]=={"memory_full":1,"stopping":1} and not final["unpersisted_refusals"]
    return dict(interim=interim,final=final)


def slow_stop(tmp, phase):
    entered,release=threading.Event(),threading.Event()
    class Slow(support.BaseHTTPRequestHandler):
        def log_message(self,*_):
            pass
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            if phase=="body":
                self.send_response(200)
                self.send_header("Content-Length","128")
                self.end_headers()
                self.wfile.write(b"{")
                self.wfile.flush()
            entered.set()
            release.wait(5)
    with support.ThreadingHTTPServer(("127.0.0.1",0),Slow) as server:
        serve=threading.Thread(target=server.serve_forever)
        serve.start()
        sender=client.Sender(tmp,server.server_port)
        try:
            assert sender.enqueue(support.EVENT_KIND,support.payload())
            assert entered.wait(4)
            time.sleep(.05)
            start=time.perf_counter()
            result=sender.stop(.8)
            elapsed=1000*(time.perf_counter()-start)
            assert result["stopped"] and sender.queue.status()["pending"]==1
        finally:
            release.set()
            sender.stop()
            server.shutdown()
            serve.join()
    return dict(ms=round(elapsed,3),result=result)


def main():
    revision=subprocess.check_output(["git","rev-parse","HEAD"],cwd=support.ROOT,text=True).strip()
    with socket.socket() as guard:
        guard.bind(("127.0.0.1",schema.PORT))
    project="skynetvs-cs02-"+uuid4().hex[:12]
    def compose(*args):
        return subprocess.check_output(["docker","compose","-p",project,"-f",
                 str(support.ROOT/"server/diagnostic_sync/compose.yaml"),*args],text=True,
                 env=dict(os.environ,SKYNETVS_SYNC_HOST_PORT=str(schema.PORT))).strip()
    try:
        compose("up","-d","--build")
        support.poll(support.ready,bool)
        assert compose("port","receiver","8080") == f"127.0.0.1:{schema.PORT}"
        assert support.api("/v1/status")["stored"] == 0
        with tempfile.TemporaryDirectory(prefix="skynet-cs02-") as directory:
            tmp=Path(directory)
            root = support.ROOT
            tree = subprocess.check_output(["git","rev-parse","HEAD^{tree}"],cwd=root,text=True).strip()
            for name, module in sys.modules.copy().items():
                if name.startswith("modules.") and getattr(module, "__file__", None):
                    Path(module.__file__).resolve().relative_to(root)
            report=dict(revision=revision, tree=tree, commands=commands(tmp,compose,revision),
                        held_lock=blockage(tmp/"lock"),overflow=overflow(tmp/"overflow"))
            report["shutdown"]={p:slow_stop(tmp/p,p) for p in ("headers","body")}
            report["transport"]=support.transport(tmp,compose)
            report["series"]=timing(tmp)
            print(json.dumps(report,indent=2))
            assert all(row[mode]["gate"] for row in report["series"] for mode in ("online","timeout"))
    finally:
        compose("down","--volumes","--rmi","local")


if __name__=="__main__":
    main()
