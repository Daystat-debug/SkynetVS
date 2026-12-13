"""Characterize the STOP_RECORDING path without capture or audio devices."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path[:0] = [str(Path(__file__).resolve().parents[1]/"src"),str(Path(__file__).resolve().parent)]
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from skynet import recording
from skynet.assets import Assets,sha
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import LAB,check,token
import threading
from unittest.mock import patch
from recording_trials import PRODUCER,ready
from skynet.background import BackgroundAction


def measure(app,stand,mode):
    name = "desk-finish-"+token()
    fixture = stand/"generated-media/tone.m4a"
    check(fixture.resolve(strict=True)==fixture and LAB in fixture.parents,"lab file")
    assets = Assets(stand/"assets")
    now = [1777770000]
    def owner(create):
        return Host(name,create,clock=lambda:now[0],platform=Windows(assets,Understanding(),DEFAULTS.copy()))
    host = owner(True)
    client = Console(host)
    w = Desktop(client,True)
    w.poller.stop()
    rec = host.platform.recorder
    rec.path = host.profile.path/(token()+".m4a")
    rec.expected = (False,True)
    ticks = []
    entered,resume = threading.Event(),threading.Event()
    def slow(city):
        entered.set()
        check(resume.wait(10),"lookup timeout")
        return "Ответ стенда"
    def pump():
        until = time.monotonic()+10
        while host.platform.ui and time.monotonic()<until:
            app.processEvents()
            time.sleep(.005)
        check(host.platform.ui is None,"window cleanup")
    try:
        # Either wait for EOF and delay finalization, or finish independently while
        # the confirmation is pending. In both cases the bytes are the same fixture.
        code = PRODUCER.replace("sys.stdin.buffer.read()","import time; time.sleep(.6)" if mode=="prior"
                                else "import time; sys.stdin.buffer.read(); time.sleep(.6)")
        if mode=="replace":
            code += "\np=Path(sys.argv[2])\nq=p.with_suffix('.tmp')\nq.write_bytes(p.read_bytes())\nq.replace(p)"
        if mode=="error":
            code += "\nsys.exit(3)"
        child = rec.proc = subprocess.Popen([sys.executable,"-I","-S","-B","-c",code,fixture,rec.path],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
        ready(rec)
        timer = False
        if mode=="delay":
            w.options["spoken"] = False
            check(client.invoke("text","поставь таймер на одну минуту")["status"]=="SUCCEEDED","timer")
        port = host.platform
        if mode=="overlap":
            port.options["network"] = True
            with patch("skynet.native.weather",slow):
                w.confirm = lambda text:"wttr.in" in text
                check(w.handle(client.invoke("text","покажи погоду в минске"))["status"]=="WAITING"
                      and entered.wait(2),"injected lookup")
            other = port.background
        q = client.invoke("text","останови запись")
        check(q["preview"]["skill"]=="STOP_RECORDING" and child.poll() is None,"stop preview")
        if mode=="prior":
            check(child.wait(4)==0,"independent finish")
        alive = child.poll() is None
        w.confirm = lambda text:rec.path.name in text
        start = time.perf_counter()
        def tick():
            ticks.append([round(1000*(time.perf_counter()-start)),child.poll() is None])
        QTimer.singleShot(30,tick)
        original = BackgroundAction.claim
        def delayed(job,*args):
            if mode=="expired":
                job.deadline = 0
            elif mode=="cancel":
                job.stop()
            return original(job,*args)
        with patch.object(BackgroundAction,"claim",delayed):
            r = w.handle(q)
            elapsed = round(1000*(time.perf_counter()-start))
            job = port.finalizing
            replay = client.invoke("approve",q["nonce"])["status"]
            if mode=="prior":
                check(not job and r["status"]=="DENIED","pre-existing output")
                w.poll()
            else:
                check(job and r["status"]=="WAITING" and not w.stop_capture.isEnabled(),"wait")
                check(client.invoke("text","останови запись")["status"]=="DENIED","overlap")
                if mode=="exit":
                    w.exit()
                while not ticks and time.perf_counter()-start<5:
                    app.processEvents()
                    time.sleep(.005)
                if mode=="delay":
                    check(job.claimed and not job.done.is_set() and not w.shown,"premature")
                    now[0] += 60
                    w.poll()
                    timer = bool(w.shown and child.poll() is None and not job.done.is_set())
                    check(timer,"timer starvation")
                check(job.done.wait(7),"timeout")
        locked = False
        if job:
            check(host.profile.db.execute("SELECT state FROM external WHERE id=?",(job.op,)).fetchone()[0]=="ARMED"
                  and not recording.recordings(host.profile),"worker write")
            if mode in ("delay","owner","exit","overlap","late"):
                try:
                    with rec.path.open("r+b"):
                        raise AssertionError("writable before commit")
                except PermissionError:
                    locked = True
            if mode=="late":
                job.deadline = 0
            if mode=="owner":
                host.close()
            elif mode=="exit":
                pump()
            else:
                w.poll()
                check(not port.finalizing and not w.receive_recording(),"second receipt")
            if mode in ("expired","cancel"):
                check(child.poll() is None and not job.claimed,"early stop")
                rec.stop()  # dispose our fixture only
            if mode=="overlap":
                check(other is port.background and not other.cancelled.is_set(),"lost lookup")
                resume.set()
                check(other.done.wait(4),"lookup")
                w.poll()
                check(w.log.toPlainText().count("Ответ стенда")==1,"lost answer")
        while not ticks and time.perf_counter()-start<5:
            app.processEvents()
            time.sleep(.005)
        check(ticks and child.poll() is not None,"child cleanup")
        with rec.path.open("r+b"):
            pass
    finally:
        resume.set()
        if host.platform.ui:
            w.exit()
            pump()
        host.close()
    h = owner(False)
    try:
        journal = [list(row) for row in h.profile.db.execute("SELECT skill,state FROM external ORDER BY rowid")]
        names = recording.recordings(h.profile)
        found = names==[rec.path.name] and recording.lookup(h.profile,names[0],assets)[2]==sha(fixture)
        check(not names or found,"library")
        return dict(mode=mode,alive=alive,elapsed=elapsed,signal=ticks[0],locked=locked,timer=timer,
                    result=r["status"],replay=replay,journal=journal,decoded=found,claimed=bool(job and job.claimed))
    finally:
        h.close()


if __name__=="__main__":
    stand = Path(sys.argv[1]).resolve()
    app = QApplication([])
    rows = [measure(app,stand,case) for case in ("delay","prior","error","replace","expired","cancel","late","owner","exit","overlap")]
    path = stand/("finalization-"+sys.argv[2]+".json")
    with path.open("x",encoding="utf-8",newline="\n") as out:
        json.dump(rows,out,ensure_ascii=False,indent=2)
        out.write("\n")
    print(path)
    from capture_trials import trials
    result = trials(app,Assets(stand/"assets"),stand)
    start = stand/("capture-start-"+sys.argv[2]+".json")
    with start.open("x",encoding="utf-8",newline="\n") as out:
        json.dump(result,out,ensure_ascii=False,indent=2)
        out.write("\n")
    print(start)
