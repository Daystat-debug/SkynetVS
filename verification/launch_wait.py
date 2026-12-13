"""Paired Qt measurements and control boundaries. No system application may be activated."""
import os
from pathlib import Path
import tempfile
import threading
import time
from unittest.mock import patch

from PySide6.QtCore import QTimer
from skynet import applications as apps,win32
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,token
from versions import previous

BASE = "bc4e298f6190310fbbde50bca24f0f08fefee344"
WORDS = "открой калькулятор"
DELAYS = {"immediate":0,"delayed":.6,"missing":30}


def baseline(app,stand):
    with tempfile.TemporaryDirectory(dir=stand) as work:
        old = previous(Path(work),BASE,"applications")
        rows = []
        for case,delay in DELAYS.items():
            state = old.Launch.__new__(old.Launch)
            state.window = "fixture"
            state.observe = lambda:time.perf_counter()-start>=delay
            app.processEvents()
            ticks = []
            start = time.perf_counter()
            QTimer.singleShot(30,lambda:ticks.append(time.perf_counter()-start))
            verified = state.verified()
            elapsed = time.perf_counter()-start
            count = len(ticks)
            app.processEvents()
            check(count==0 and len(ticks)==1 and verified==(case!="missing"),"prior wait")
            rows.append([case,verified,count,round(elapsed*1000),round(ticks[0]*1000)])
        return rows


def trial(app,assets,case):
    name = "desk-start-"+token()
    now = [1777770000]
    def owner(create=False):
        port = Windows(assets,Understanding(),dict(DEFAULTS,spoken=False))
        return Host(name,create,platform=port,clock=lambda:now[0])
    h = owner(True)
    port = h.platform
    c = Console(h)
    w = Desktop(c,True)
    w.show()
    w.poller.stop()
    app.processEvents()
    phase = case.split("-")[0]
    arrived,release = threading.Event(),threading.Event()
    dispatched,receipts,nonces,ticks,reads = [],[],[],[],[]
    target = [123,234,345,"invented","test"]
    alive = [True]
    def pause():
        arrived.set()
        check(release.wait(5),"fixture wait")
    def windows(code):
        check(threading.current_thread()!=threading.main_thread() and code=="calc","prepare in worker")
        reads.append(code)
        if len(reads)==1 and phase=="prepare":
            pause()
        if len(reads)==2 and case=="ready-window":
            return [target]
        return []
    class Manager:
        def ActivateApplication(self,package,args,flags):
            check(package==apps.PACKAGES["calc"] and len(reads)==2 and not dispatched,"launch")
            dispatched.append(time.perf_counter())
            if phase=="sent":
                pause()
            return os.getpid()
    def manager():
        check(threading.current_thread()!=threading.main_thread(),"manager")
        if phase=="ready":
            pause()
        return Manager()
    def observe(launch):
        check(threading.current_thread()!=threading.main_thread() and len(dispatched)==1,"verification")
        if phase=="verify" and not arrived.is_set():
            pause()
        if case=="verify-swap" and launch.window:
            launch.window = [456,*target[1:]]
        else:
            launch.window = target
        return time.perf_counter()-dispatched[0]>=DELAYS.get(case,0)
    def consent(message):
        check(apps.PACKAGES["calc"] in message and not dispatched,"target in dialog")
        nonces.append(h.pending[0])
        return True
    w.confirm = consent
    invoke = c.invoke
    def track(verb,*args):
        r = invoke(verb,*args)
        if verb=="collect_background" and r:
            receipts.append([r["status"],r["code"]])
        return r
    c.invoke = track
    def journal(host):
        return [r[0] for r in host.profile.db.execute("SELECT state FROM external WHERE skill='OPEN_APP'")]
    def notice():
        ticks.append([time.perf_counter(),not job.done.is_set()])
        now[0] += 4
        w.poll()
    def pump(until,seconds):
        end = time.monotonic()+seconds
        while not until() and time.monotonic()<end:
            app.processEvents()
            time.sleep(.003)
        check(until(),"Qt timeout "+case)
    def check_reopen(expected):
        h.close()
        other = owner()
        try:
            check(journal(other)==expected and not other.platform.last_open,"owner state")
            if expected==["UNKNOWN"]:
                check(Console(other).invoke("text",WORDS)["code"]=="disabled_or_unresolved","unknown hold")
        finally:
            other.close()
    try:
        with (patch.object(apps,"activation_manager",manager),patch.object(apps,"package_windows",windows),
              patch.object(apps.Launch,"observe",observe),patch.object(win32,"same",lambda obj:obj==target and alive[0]),
              patch.object(win32.u,"IsWindowVisible",return_value=True),
              patch.object(apps.subprocess,"Popen",side_effect=AssertionError("unexpected process")) as popen):
            words = WORDS
            if case in ("ready-alias","ready-revoke"):
                learn = c.invoke("teach","alias","бумага","calc")
                fact = c.invoke("approve",learn["nonce"])["id"]
                words = "открой моё бумага"
            check(c.invoke("text","поставь таймер на три секунды")["status"]=="SUCCEEDED","timer")
            if case=="ready-voice":
                ticket = c.invoke("standby")["id"]
                review = c.invoke("final",ticket,"скайнет "+words)["review"]
                check(not port.background and not reads,"transcript")
                w.handle(c.invoke("review",review),voice=True)
            else:
                w.send(words,typed=True)
            job = port.background
            check(job and job.preparing and not h.pending and not journal(h),"lookup")
            if phase!="prepare":
                check(job.done.wait(5),"prepare")
                start = time.perf_counter()
                if case in DELAYS:
                    QTimer.singleShot(30,notice)
                w.poll()
                job = port.background
                check(job and job.launch and nonces and journal(h)==["ARMED"],"durable")
            else:
                start = time.perf_counter()
            if case not in DELAYS:
                check(arrived.wait(5),"stage "+case)
            check(w.stop_request.isVisible() and not job.done.is_set(),"wait")
            if case=="ready-overlap":
                check("запуска программы" in h.health()["summary"],"health")
            if case not in DELAYS:
                QTimer.singleShot(30,notice)
            pump(lambda:bool(ticks),2)
            check(ticks[0][1] and w.shown and len(w.shown)==1,"alert before completion")
            if case.endswith("-cancel"):
                w.stop_request.click()
                check(job.cancelled.is_set(),"cancel")
            elif case=="ready-window":
                check(not dispatched,"changed before launch")
            elif case.endswith("-selection"):
                port.target = None
            elif case.endswith("-expire"):
                now[0] += 16
            elif case.endswith("-replace"):
                w.send("привет",typed=True)
            elif case=="ready-disable":
                c.invoke("disable","OPEN_APP")
            elif case=="ready-revoke":
                c.invoke("revoke",fact)
            elif case=="ready-binding":
                job.plan.caption += "!"
            elif case=="ready-overlap":
                check(c.invoke("text",WORDS)["code"]=="launch_busy","overlap")
            elif case.endswith("-context"):
                c.invoke("context","work")
            elif case=="sent-late":
                check(not h.stop_background() and job.claimed and not job.cancelled.is_set(),"sent")
            elif case.endswith("-retire"):
                job.deadline = 0
                w.exit()
                check(not w.isVisible() and not port.ui and not job.done.is_set(),"retirement")
                h.close()
                replacement = owner()
                try:
                    check(journal(replacement)==["UNKNOWN"],"recover armed")
                    release.set()
                    check(job.done.wait(4) and h.collect_background() is None and
                          journal(replacement)==["UNKNOWN"],"no stale writes")
                    check(Console(replacement).invoke("text",WORDS)["code"]=="disabled_or_unresolved","held")
                    return [case,len(dispatched),["UNKNOWN"],[],False]
                finally:
                    replacement.close()
            elif case=="ready-close":
                w.exit()
                check(w.isVisible() and not w.isEnabled(),"exit waiting")
            release.set()
            pump(job.done.is_set,11)
            elapsed = time.perf_counter()-start
            if case=="verify-gone":
                alive[0] = False
            if case=="ready-close":
                pump(lambda:not w.isVisible(),3)
            else:
                w.poll()
            check(not h.pending and not port.background and not popen.called,"settled")
            check(len(nonces)==int(phase!="prepare") and len(dispatched)<=1,"one approval")
            if nonces:
                check(c.invoke("approve",nonces[0])["status"]=="DENIED","consumed")
            states = journal(h)
            check(("Окно приложения открыто." in w.log.toPlainText())==(states==["SUCCEEDED"]),"success")
            retained = port.last_open is not None
            if retained:
                check(port.last_open==("calc",target) and states==["SUCCEEDED"],"scope")
            w.exit()
            check_reopen(states)
            row = [case,len(dispatched),states,receipts,retained]
            if case in DELAYS:
                row.extend([round(elapsed*1000),round((ticks[0][0]-start)*1000)])
            return row
    finally:
        release.set()
        if w.isVisible():
            w.exit()
        h.close()
        app.processEvents()


def trials(app,assets,stand):
    before = baseline(app,stand)
    cases = [*DELAYS,"prepare-cancel","prepare-expire","prepare-replace","prepare-selection",
             "ready-cancel","ready-close","ready-window","ready-expire","ready-selection","ready-binding",
             "ready-context","ready-disable","ready-revoke","ready-overlap","ready-voice","ready-alias",
             "sent-late","sent-context","verify-gone","verify-swap","ready-retire","sent-retire"]
    return dict(base=BASE,before=before,after=[trial(app,assets,case) for case in cases])
