"""Own child processes only. No path to recorder.exe or Windows capture devices."""
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QPushButton
from skynet import services,recording
from skynet.assets import sha
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import LAB,check,token
from recording_trials import PRODUCER


BASE = "e412bb0b50f2a0afeacb578f1f01c08165cfc55a"


def trial(app,assets,case="prior"):
    fixture = assets.root.parent/"generated-media"/("video.mp4" if case=="screen" else "tone.m4a")
    check(fixture.resolve(strict=True)==fixture and LAB in fixture.parents,"fixture")
    label = "desk-start-"+token()
    now = [1777770000]
    def owner(create):
        return Host(label,create,clock=lambda:now[0],platform=Windows(assets,Understanding(),DEFAULTS.copy()))
    h = owner(True)
    port = h.platform
    c = Console(h)
    w = Desktop(c,True)
    w.poller.stop()
    w.widgets["capture"].setChecked(True)
    w.widgets["loopback"].setChecked(case!="screen")
    next(b for b in w.findChildren(QPushButton) if b.text()=="Применить").click()
    w.confirm = lambda text:True
    children = []
    calls = []
    entered,go = threading.Event(),threading.Event()
    marker = object()
    def get(key):
        if key!="recorder":
            return assets.get(key)
        entered.set()
        if case in ("cancel","context","expired","disable","change","lost","occupied","binding"):
            check(go.wait(4),"held preflight")
        if case=="access":
            raise PermissionError()
        return marker
    def spawn(args,**kw):
        path = args[1]
        flags = ["1","0","0"] if case=="screen" else ["0","0","1"]
        check(args==[marker,path,*flags,"0","128000"] and not children
              and path.parent==h.profile.path and path.suffix==fixture.suffix,"source")
        calls.append(threading.current_thread()==threading.main_thread())
        code = PRODUCER
        if case=="early":
            code = "import sys; sys.exit(3)"
        elif case=="denied":
            raise PermissionError()
        elif case=="hang":
            code = "import sys; sys.stdin.buffer.read()"
        elif case=="replace":
            # Ordinary open writers forbid rename on Windows. Model a producer
            # that already closed its file while its control channel is alive.
            code = ("import sys; from pathlib import Path; Path(sys.argv[2]).touch(exist_ok=False); "
                    "print('READY',flush=True); sys.stdin.buffer.read()")
        elif case=="invalid":
            code = code.replace("READY","BAD")
        elif case in ("prior","delay","exit","button","drop","close"):
            code = code.replace('print("READY"','import time; time.sleep(.6); print("READY"')
        child = subprocess.Popen([sys.executable,"-I","-S","-B","-c",code,fixture,path],**kw)
        children.append(child)
        return child
    proxy = SimpleNamespace(Popen=spawn,PIPE=subprocess.PIPE,DEVNULL=subprocess.DEVNULL,
                            CREATE_NO_WINDOW=subprocess.CREATE_NO_WINDOW,TimeoutExpired=subprocess.TimeoutExpired)
    def pump(until,seconds=13):
        deadline = time.monotonic()+seconds
        while not until() and time.monotonic()<deadline:
            app.processEvents()
            time.sleep(.005)
        check(until(),"timeout "+case)
    def states(host):
        return [r[0] for r in host.profile.db.execute("SELECT state FROM external ORDER BY rowid")]
    ticks = []
    race = None
    timer = cleanup = claimed = False
    try:
        # Even if the substitute transport fails, no executable can be resolved.
        port.assets = port.recorder.assets = SimpleNamespace(get=get)
        if case in ("prior","delay"):
            check(c.invoke("text","поставь таймер на одну минуту")["status"]=="SUCCEEDED","timer")
        q = c.invoke("text","запиши экран без звука" if case=="screen" else "запиши системный звук")
        check(q.get("code")=="windows","preview")
        with patch.object(services,"subprocess",proxy):
            start = time.perf_counter()
            if case in ("prior","delay"):
                QTimer.singleShot(30,lambda:ticks.append(round(1000*(time.perf_counter()-start))))
            response = w.handle(q)
            elapsed = round(1000*(time.perf_counter()-start))
            replay = c.invoke("approve",q["nonce"])["status"]
            if case=="prior":
                pump(lambda:bool(ticks))
                check(response["status"]=="SUCCEEDED" and not port.background,"old route")
            else:
                job = port.background
                check(response["status"]=="WAITING" and job and job.capture and entered.wait(3)
                      and not port.recorder.proc and states(h)==["ARMED"] and w.stop_capture.isEnabled(),"wait "+case)
                check(c.invoke("text","запиши системный звук")["status"]=="DENIED","parallel start")
                if case=="cancel":
                    w.stop_recording()
                elif case=="context":
                    c.invoke("context","work")
                elif case=="disable":
                    h.admin("disable","START_AUDIO_RECORDING")
                elif case=="expired":
                    now[0] += 18
                elif case=="change":
                    port.options["quality"] = 1
                elif case=="binding":
                    job.plan.caption += "!"
                elif case=="occupied":
                    with (h.profile.path/(job.op+".m4a")).open("xb") as f:
                        f.write(b"occupied")
                elif case=="lost":
                    h.close()
                go.set()
                if case in ("delay","button","exit","drop","close"):
                    pump(lambda:job.capture.proc is not None)
                    if case=="delay":
                        pump(lambda:bool(ticks))
                        now[0] += 60
                        w.poll()
                        timer = bool(w.shown and not job.ready.is_set() and job.capture.proc.poll() is None)
                        check(timer,"no timer")
                    elif case=="button":
                        w.stop_recording()
                    elif case=="exit":
                        w.exit()
                    elif case=="drop":
                        w.widgets["loopback"].setChecked(False)
                    else:
                        h.close()
                if case in ("delay","screen","stop","race","replace","died","late","retire","revoke","ready-cancel","active-close"):
                    check(job.ready.wait(4) and states(h)==["ARMED"] and not port.recorder.proc
                          and not recording.recordings(h.profile),"uncommitted")
                    if case=="replace":
                        path = job.capture.path
                        path.rename(path.with_suffix(".old"))
                        path.write_bytes(fixture.read_bytes())
                    elif case=="died":
                        children[0].stdin.close()
                        children[0].wait(3)
                    elif case=="late":
                        job.deadline = 0
                    elif case=="retire":
                        h.close()
                    elif case=="ready-cancel":
                        w.stop_recording()
                    if not h.closed:
                        w.poll()
                if case=="exit":
                    pump(lambda:port.ui is None)
                check(job.done.wait(12),"worker cleanup "+case)
                if port.ui and not h.closed:
                    w.poll()
                    check(not port.background and c.invoke("collect_background") is None,"duplicate")
                claimed = job.claimed
                if case=="occupied":
                    check((h.profile.path/(job.op+".m4a")).read_bytes()==b"occupied","foreign file")
                if case in ("delay","screen","stop","race","revoke","active-close"):
                    check(port.recorder is job.capture and w.stop_capture.isEnabled() and
                          states(h)==["SUCCEEDED"] and port.recorder.proc.poll() is None,"not live")
                    if case=="revoke":
                        w.widgets["loopback"].setChecked(False)
                        pump(lambda:port.recorder.closing.done.is_set())
                        w.poll()
                        check(not port.recorder.proc and not w.stop_capture.isEnabled(),"revocation")
                    elif case=="active-close":
                        h.close()
                    elif case=="race":
                        from skynet.background import BackgroundAction
                        pause,moved = threading.Event(),threading.Event()
                        original = BackgroundAction.claim
                        def hold(self,*args):
                            moved.set()
                            check(pause.wait(3),"pause")
                            return original(self,*args)
                        with patch.object(BackgroundAction,"claim",hold):
                            w.stop_recording()
                            check(port.finalizing and moved.wait(2),"queued")
                            w.widgets["loopback"].setChecked(False)
                            h.admin("context","work")
                            pause.set()
                            check(port.finalizing.done.wait(4),"stop receipt")
                        w.poll()
                        for _ in range(40):
                            time.sleep(.025)
                            w.poll()
                        race = dict(permission=port.options["loopback"],
                                    running=bool(port.recorder.proc and port.recorder.proc.poll() is None))
                    elif case=="stop":
                        w.stop_recording()
                        check(port.finalizing and port.finalizing.done.wait(5),"explicit stop")
                        w.poll()
                        check(not port.recorder.proc,"still live")
    finally:
        go.set()
        if port.ui:
            w.exit()
            pump(lambda:port.ui is None)
        h.close()
        cleanup = all(p.poll() is not None for p in children)
        for p in children:
            if p.poll() is None:
                p.kill()
                p.wait(3)
        check(cleanup,"leaked child "+case)
    reopened = owner(False)
    try:
        names = recording.recordings(reopened.profile)
        if names:
            check(len(names)==1 and recording.lookup(reopened.profile,names[0],assets)[2]==sha(fixture),"library")
        return dict(case=case,race=race,elapsed=elapsed,signal=ticks,timer=timer,calls=calls,claimed=claimed,
                    initial=response["status"],replay=replay,journal=states(reopened),decoded=bool(names),closed=cleanup)
    finally:
        reopened.close()


def trials(app,assets,stand):
    from addresses import pinned_ui
    prior = pinned_ui(stand,BASE,"capture")
    cases = ("delay","screen","stop","cancel","context","disable","expired","change","binding","occupied",
             "access","lost","denied","early","invalid","hang","button","drop","exit","close","replace",
             "died","late","retire","ready-cancel","revoke","active-close","race")
    return dict(base=BASE,before=prior,after=[trial(app,assets,case) for case in cases])
