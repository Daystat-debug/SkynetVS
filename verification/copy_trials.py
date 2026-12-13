"""Run in the offscreen lab. No capture, user folder, playback or live devices."""
import os
from pathlib import Path
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QTimer
from skynet import recording
from skynet.assets import sha
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import LAB,check,token

BASE = "e2543287909239b3bb32838c970d8950cc0a519d"
MIB = 1024**2


def specimen(assets,profile,pad):
    source = profile.path/("a"*32+".mp4")
    raw = (assets.root.parent/"generated-media/both.mp4").read_bytes()
    with source.open("xb") as f:
        f.write(raw)
        if pad:
            f.write((pad*MIB).to_bytes(4,"big")+b"free")
            f.write(bytes(MIB-8))
            for _ in range(pad-1):
                f.write(bytes(MIB))
    report = recording.inspect_media(assets,source,True,True)
    stamp = recording.identity(source)
    checksum = sha(source)
    recording.remember(profile,SimpleNamespace(finalized=True,proc=None,path=source,expected=(True,True),
                       receipt=(stamp,report,checksum)))
    return source,checksum


def trial(app,assets,case="pulse"):
    now = [1000]
    port = Windows(assets,Understanding(),DEFAULTS.copy())
    h = Host("desk-export-"+token(),True,platform=port,clock=lambda:now[0])
    c = Console(h)
    w = Desktop(c,True)
    w.show()
    w.poller.stop()
    app.processEvents()
    w.confirm = lambda text:str(dest) in text and str(source) in text
    root = LAB/("exports-"+h.profile.path.name)
    dest = root/"test.mp4"
    entered,release = threading.Event(),threading.Event()
    copy = recording.shutil.copyfileobj
    calls = []
    def held(src,out,size):
        out.write(src.read(size))
        out.flush()
        entered.set()
        calls.append([threading.current_thread()==threading.main_thread(),release.wait(1 if case=="pulse" else 5)])
        copy(src,out,size)
    before = None
    try:
        source,before = specimen(assets,h.profile,64 if case in ("cancel","pulse") else 0)
        size = source.stat().st_size
        check(c.invoke("text","поставь таймер на одну минуту")["status"]=="SUCCEEDED","timer")
        port.export_item,port.export_destination = source.name,dest
        t0 = time.perf_counter_ns()
        q = c.invoke("text","сохрани копию записи","","copy-event")
        check(q["preview"]["skill"]=="EXPORT_RECORDING","preview")
        # No message loop re-entry from the copy function or simulated timer thread.
        pulse = []
        def tick():
            now[0] += 60
            w.poll()
            pulse.append([not dest.exists(),bool(w.shown),time.perf_counter_ns()-t0])
            if case=="pulse":
                release.set()
        QTimer.singleShot(0,tick)
        with patch.object(recording.shutil,"copyfileobj",held):
            answer = w.handle(q)
            dispatch = time.perf_counter_ns()-t0
            port.export_item = port.export_destination = None
            check(entered.wait(4),"copy did not start "+case+" "+answer["status"])
            app.processEvents()
            check(len(pulse)==1 and pulse[0][1],"timer starvation")
            job = getattr(port,"background",None)
            stop_ns = settled_ns = None
            if job:
                check(answer["status"]=="WAITING" and job.transfer and w.stop_request.isVisible(),"UI job")
                check(h.profile.db.execute("SELECT state FROM external").fetchone()[0]=="ARMED","premature "+case)
                check(c.invoke("approve",q["nonce"])["status"]=="DENIED","nonce")
                check(c.invoke("text","громче")["code"]=="copy_busy","overlap")
                if case!="pulse":
                    check(not dest.exists() and not job.done.is_set() and
                          len(list(root.glob("*.partial")))==1,"staging")
                    check("Сохранение копии" in h.health()["summary"],"operation")
                if case=="cancel":
                    stop = time.perf_counter_ns()
                    w.stop_request.click()
                    stop_ns = time.perf_counter_ns()-stop
                    check(job.cancelled.is_set() and not job.done.is_set(),"cancel")
                elif case=="disable":
                    c.invoke("disable","EXPORT_RECORDING")
                elif case=="close":
                    w.exit()
                    check(w.isVisible() and job.cancelled.is_set(),"early close")
                elif case=="conflict":
                    with dest.open("xb") as f:
                        f.write(b"other")
                elif case=="deadline":
                    job.transfer.deadline = 0
                release.set()
                check(job.done.wait(7),"done")
                if case=="late":
                    check(not h.stop_background() and not job.cancelled.is_set(),"too late")
                elif case=="remove":
                    check(dest.resolve()==dest and dest.stat().st_ino==job.transfer.published and
                          sha(dest)==before,"controlled deletion")
                    dest.unlink()
                if case=="close":
                    end = time.monotonic()+3
                    while w.isVisible() and time.monotonic()<end:
                        app.processEvents()
                        time.sleep(.005)
                    check(not w.isVisible() and not port.ui,"exit")
                else:
                    w.poll()
                if case=="cancel":
                    settled_ns = time.perf_counter_ns()-stop
                check(not port.background and c.invoke("collect_background") is None,"replay")
            check(c.invoke("text","сохрани копию записи","","copy-event")["code"]=="consumed","duplicate")
            [state,] = h.profile.db.execute("SELECT state FROM external").fetchone()
            expected = ("FAILED" if case in ("cancel","disable","close") else "UNKNOWN"
                        if case in ("conflict","deadline","remove") else "SUCCEEDED")
            check(state==expected and bool(port.uncertain())==(state=="UNKNOWN"),"state "+case+" "+state)
            success = "Копия сохранена." in w.log.toPlainText()
            check(success==(state=="SUCCEEDED"),"false success")
            check(not list(root.glob("*.partial")) and sha(source)==before,"cleanup")
            if case=="conflict":
                check(dest.read_bytes()==b"other","overwrite")
            elif state=="SUCCEEDED":
                check(sha(dest)==before,"copy hash")
            else:
                check(not dest.exists(),"unexpected copy")
            return dict(case=case,bytes=size,sha256=before,initial=answer["status"],calls=calls,
                        before_publish=pulse[0][0],timer=pulse[0][1],state=state,success=success,
                        destination=dest.exists(),partial=0,replay="consumed",
                        ns=dict(dispatch=dispatch,qt=pulse[0][2],stop=stop_ns,settled=settled_ns))
    finally:
        release.set()
        if not w.exiting:
            w.exit()
        app.processEvents()
        h.close()
        if before and source.stat().st_size>64*MIB:
            for path in (source,dest):
                if (path.exists() and path.resolve()==path and path.stat().st_nlink==1 and
                        path.parent in (h.profile.path,root) and sha(path)==before):
                    path.unlink()


def trials(app,assets,directory):
    from addresses import pinned_ui
    old = pinned_ui(directory,BASE,"copy")
    current = [trial(app,assets,case) for case in (
        "pulse","cancel","disable","close","late","conflict","deadline","remove")]
    check(old["calls"]==[[True,False]] and not old["before_publish"] and old["initial"]=="SUCCEEDED","baseline")
    check(all(r["calls"]==[[False,True]] and r["before_publish"] and r["initial"]=="WAITING"
              for r in current),"worker")
    check(old["sha256"]==current[0]["sha256"]==current[1]["sha256"],"same bytes")
    return dict(base=BASE,previous=old,current=current)
