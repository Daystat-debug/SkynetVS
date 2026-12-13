"""Event delivery while WinRT is slow. All media sessions here are synthetic."""
from pathlib import Path
import tempfile
import threading
import time

from PySide6.QtCore import QTimer
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,token
from music_trials import Manager,isolated
from versions import previous

BASE = "491dbcae437e27fe68c597ea5af434d3feb62eac"


def baseline(app,stand):
    with tempfile.TemporaryDirectory(dir=stand) as temp:
        old = previous(Path(temp),BASE,"music")
        m = Manager()
        observations = []
        def block():
            release = threading.Event()
            QTimer.singleShot(0,release.set)
            observations.append([threading.current_thread()==threading.main_thread(),release.wait(.25)])
        with isolated(m):
            m.first.on_read = block
            action = old.MediaAction("MUSIC_PAUSE")
            app.processEvents()
            check(action.fresh(),"old freshness")
            app.processEvents()
            m.first.on_read = None
            m.first.after = block
            action.apply()
            app.processEvents()
        check(observations==[[True,False]]*3,"baseline")
        return observations


def trial(app,assets,case):
    now = [1777770000]
    name = "desk-wait-"+token()
    def platform():
        return Windows(assets,Understanding(),dict(DEFAULTS,spoken=False))
    port = platform()
    host = Host(name,True,platform=port,clock=lambda:now[0])
    c = Console(host)
    w = Desktop(c,True)
    w.show()
    w.poller.stop()
    app.processEvents()
    m = Manager()
    first = m.first
    gate,release = threading.Event(),threading.Event()
    previews,receipts,observed = [],[],[]
    phase = case.split("-")[0]
    close = case.endswith("-close")
    learned = case in ("prepare-erase","ready-erase","ready-personal")
    def block():
        if gate.is_set():
            return
        gate.set()
        observed.append([threading.current_thread()==threading.main_thread(),release.wait(5)])
    def sent():
        first.state = "Paused"
        if phase=="sent":
            block()
    def consent(text):
        check("Пример" in text and not first.calls,"preview")
        previews.append(host.pending[0])
        if phase=="ready":
            first.on_read = block
        if phase=="verify":
            first.after = lambda:(setattr(first,"state","Paused"),setattr(first,"on_read",block))
        return True
    def journal():
        return [r[0] for r in host.profile.db.execute("SELECT state FROM external WHERE skill='MUSIC_PAUSE'")]
    w.confirm = consent
    first.after = sent
    original = c.invoke
    def track(verb,*args):
        r = original(verb,*args)
        if verb=="collect_background" and r:
            receipts.append([r["status"],r["code"]])
        return r
    c.invoke = track
    initial = "пауза"
    try:
        if learned:
            initial = "любимый момент"
            q = c.invoke("teach","phrase",initial,"MUSIC_PAUSE")
            fact = c.invoke("approve",q["nonce"])["id"]
        check(c.invoke("text","поставь таймер на три секунды")["status"]=="SUCCEEDED","timer")
        if phase=="prepare":
            first.on_read = block
        with isolated(m):
            if case=="ready-voice":
                ticket = c.invoke("standby")["id"]
                review = c.invoke("final",ticket,"скайнет "+initial)["review"]
                check(not port.background,"review is not lookup")
                w.handle(c.invoke("review",review),voice=True)
            else:
                w.send(initial,typed=True)
            lookup = port.background
            check(lookup and lookup.preparing and not journal() and not host.pending and not first.calls,"early")
            if phase!="prepare":
                check(lookup.done.wait(5),"lookup timeout")
                w.poll()
            check(gate.wait(5),"missed gate "+case)
            job = port.background
            check(job and not job.done.is_set() and w.stop_request.isVisible(),"waiting "+case)
            check(journal()==([] if phase=="prepare" else ["ARMED"]),"durable boundary")
            check("проигрывателя" in host.health()["summary"],"health")
            def notice():
                now[0] += 4
                w.poll()
            QTimer.singleShot(0,notice)
            app.processEvents()
            check(w.shown and not job.done.is_set() and not release.is_set(),"timer starvation")
            if case.endswith("-cancel"):
                w.stop_request.click()
                check(job.cancelled.is_set(),"cancel")
            elif case.endswith("-late"):
                check(host.stop_background() is False and not job.cancelled.is_set(),"late")
            elif case.endswith("-expire"):
                now[0] += 16
            elif case=="ready-clock":
                now[0] -= 8
            elif case=="ready-binding":
                job.plan.caption += "!"
            elif case=="ready-deadline":
                job.deadline = 0
            elif case.endswith("-disable"):
                c.invoke("disable","MUSIC_PAUSE")
            elif case.endswith("-context"):
                c.invoke("context","work")
            elif case.endswith("-erase"):
                c.invoke("erase",fact)
            elif case.endswith("-swap"):
                m.current = m.second
            elif case.endswith("-replace"):
                w.send("привет",typed=True)
            elif close:
                w.exit()
                check(w.isVisible() and not w.isEnabled(),"close order")
            elif case=="ready-overlap":
                check(c.invoke("text","пауза")["code"]=="media_busy","overlap")
            release.set()
            check(job.done.wait(6) and observed==[[False,True]],"release "+case)
            if case=="ready-clock":
                now[0] += 8
            if close:
                end = time.monotonic()+3
                while w.isVisible() and time.monotonic()<end:
                    app.processEvents()
                    time.sleep(.005)
                check(not w.isVisible() and not port.ui,"exit")
            else:
                w.poll()
            check(not host.pending and not port.background and c.invoke("collect_background") is None,"settled")
            receipt = journal()
            if previews:
                check(len(previews)==1 and c.invoke("approve",previews[0])["status"]=="DENIED","replay")
            check(not m.second.calls and len(first.calls)<=1,"wrong receiver")
            check(("Воспроизведение приостановлено." in w.log.toPlainText())==(receipt==["SUCCEEDED"]),"false success")
            check(len(w.shown)==1,"alert")
        result = [case,len(previews),len(first.calls),receipt,receipts,len(w.shown),observed]
        host.close()
        reopened = Host(name,platform=platform(),clock=lambda:now[0])
        try:
            stored = [r[0] for r in reopened.profile.db.execute("SELECT state FROM external WHERE skill='MUSIC_PAUSE'")]
            check(stored==receipt and bool(reopened.platform.uncertain())==(receipt==["UNKNOWN"]),"reopen")
            if stored==["UNKNOWN"]:
                check(Console(reopened).invoke("text",initial)["code"]=="disabled_or_unresolved","unknown hold")
        finally:
            reopened.close()
        return result
    finally:
        release.set()
        if w.isVisible():
            w.exit()
        host.close()
        app.processEvents()


def retirement(app,assets,phase):
    # Simulate the exit grace period expiring. The original owner never collects.
    name = "desk-retired-"+token()
    def owner(create=False):
        port = Windows(assets,Understanding(),dict(DEFAULTS,spoken=False))
        return Host(name,create,platform=port)
    h = owner(True)
    w = Desktop(Console(h),True)
    w.confirm = lambda text:True
    w.show()
    w.poller.stop()
    app.processEvents()
    entered,release = threading.Event(),threading.Event()
    m = Manager()
    def hold():
        entered.set()
        check(release.wait(5),"retirement timeout")
    def sent():
        m.first.state = "Paused"
        hold()
    def state(host):
        [(receipt,)] = host.profile.db.execute("SELECT state FROM external WHERE skill='MUSIC_PAUSE'")
        return receipt
    try:
        with isolated(m):
            w.send("пауза",typed=True)
            check(h.platform.background.done.wait(5),"preparation")
            if phase=="before":
                m.first.on_read = hold
            else:
                m.first.after = sent
            w.poll()
            job = h.platform.background
            check(entered.wait(5) and job.claimed==(phase=="after"),"reservation phase")
            armed = state(h)
            job.deadline = 0
            w.exit()
            check(not w.isVisible() and h.platform.ui is None and not job.done.is_set(),"bounded exit")
            h.close()
            other = owner()
            try:
                before = state(other)
                release.set()
                check(job.done.wait(5) and h.collect_background() is None,"retired receipt")
                denied = Console(other).invoke("text","пауза")["code"]
                after = state(other)
                check(armed=="ARMED" and before==after=="UNKNOWN" and denied=="disabled_or_unresolved"
                      and len(m.first.calls)==int(phase=="after") and not m.second.calls,"new owner")
                return [phase,armed,before,after,denied,len(m.first.calls)]
            finally:
                other.close()
    finally:
        release.set()
        if w.isVisible():
            w.exit()
        h.close()
        app.processEvents()


def trials(app,assets,stand):
    old = baseline(app,stand)
    cases = ("prepare-cancel","prepare-erase","prepare-expire","prepare-replace","prepare-close",
             "ready-cancel","ready-close","ready-context","ready-erase","ready-expire","ready-disable","ready-swap",
             "ready-clock","ready-binding","ready-deadline",
             "ready-personal","ready-voice","ready-overlap","sent-close","sent-late","verify-late","verify-swap")
    return dict(base=BASE,previous=old,rows=[trial(app,assets,case) for case in cases],
                retired=[retirement(app,assets,phase) for phase in ("before","after")])
