"""Paired Qt measurements. Only the test window and its executable are inspected."""
import threading
import time
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QTimer
from skynet import applications,win32
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,token

BASE = "896572812d0e3e2c83e42e037c4b2bd039001507"
CLOSE = "закрой программу по имени маяк"
INFO = "какое окно активно"


def trial(app,assets,pid,exe):
    import psutil
    check(Path(psutil.Process(int(pid)).exe())==Path(exe),"fixture path")
    [target] = win32.windows(pid=int(pid))
    check(target[3]=="SkynetVS_Application_Trial","fixture class")
    port = Windows(assets,Understanding(),dict(DEFAULTS,spoken=False))
    h = Host("desk-wait-"+token(),True,platform=port)
    c = Console(h)
    view = Desktop(c,True)
    cases = []
    try:
        view.show()
        view.poller.stop()
        app.processEvents()
        port.target = target
        port.bind_program(applications.Pin.from_window("маяк",target))
        for words,module,field,expected in ((CLOSE,applications,"sha","ASK"),(INFO,win32,"identity","ANSWER")):
            ticks,reads = [],[]
            real = getattr(module,field)
            busy = threading.Event()
            def slow(item):
                check(item==(Path(exe) if words==CLOSE else target[0]),"foreign lookup")
                reads.append(threading.current_thread()==threading.main_thread())
                busy.set()
                try:
                    time.sleep(.4)
                    return real(item)
                finally:
                    busy.clear()
            def pulse():
                ticks.append([round(1000*(time.perf_counter()-start)),busy.is_set()])
            with patch.object(win32.u,"GetForegroundWindow",return_value=target[0]), \
                 patch.object(module,field,side_effect=slow):
                start = time.perf_counter()
                QTimer.singleShot(40,pulse)
                r = c.invoke("text",words)
                first = r["status"]
                elapsed = round(1000*(time.perf_counter()-start))
                if first=="WAITING":
                    view.handle(r)
                    check(not h.pending and view.stop_request.isEnabled(),"no consent yet")
                while time.perf_counter()-start<5:
                    app.processEvents()
                    if ticks and (not port.background or port.background.done.is_set()):
                        break
                    time.sleep(.002)
                if first=="WAITING":
                    r = c.invoke("collect_background")
                check(r and r["status"]==expected and len(ticks)==1 and reads,"timing "+str(r))
                if expected=="ASK":
                    check(str(exe) in r["preview"]["target"],"pin")
                    c.invoke("cancel")
                else:
                    check(f"#{target[0]:X}." in r["value"],"focus")
                cases.append(dict(step=field,initial=first,returned_ms=elapsed,tick=ticks[0],
                                  on_ui=reads,final=expected))
        check(not h.pending and not h.profile.db.execute("SELECT 1 FROM external").fetchone()
              and not win32.msg(target,0x8002),"no effect")
        return cases
    finally:
        view.exit()
        h.close()


def compare(app,assets,stand,target,other,exe):
    from addresses import pinned_ui
    args = str(target[1]),str(exe)
    prior = pinned_ui(stand,BASE,"windows",*args)
    current = trial(app,assets,*args)
    for old,new in zip(prior,current,strict=True):
        check(old["on_ui"]==[True] and old["tick"][0]>=400 and not old["tick"][1]
              and new["on_ui"]==[False] and new["initial"]=="WAITING" and new["tick"][1]
              and old["initial"]==old["final"]==new["final"],"responsiveness")
    rows = []
    port = Windows(assets,Understanding(),dict(DEFAULTS,spoken=False))
    now = [1777770000]
    h = Host("desk-check-"+token(),True,platform=port,clock=lambda:now[0])
    c = Console(h)
    view = Desktop(c,True)
    try:
        view.show()
        view.poller.stop()
        app.processEvents()
        port.target = target
        port.bind_program(applications.Pin.from_window("маяк",target))
        port.target = target
        def states():
            return [r[0] for r in h.profile.db.execute("SELECT state FROM external ORDER BY rowid")]
        def finish():
            check(port.background.done.wait(5),"inspection timeout")
            return c.invoke("collect_background")
        with patch.object(win32.u,"GetForegroundWindow",return_value=target[0]) as fg:
            for case,code in (("rename","stale_target"),("aba","window_cancelled"),("expired","stale_target"),
                              ("deadline","window_cancelled"),("cancel","window_cancelled"),
                              ("info-cancel","window_cancelled"),("info-switch","no_observation"),
                              ("info-expired","stale_target")):
                words = INFO if case.startswith("info") else CLOSE
                uid = token()
                r = c.invoke("text",words,"",uid)
                view.handle(r)
                job = port.background
                check(r["status"]=="WAITING" and not h.pending and job.done.wait(5),"lookup")
                if case=="rename":
                    check(win32.msg(target,0x8003,1),"rename")
                elif case=="aba":
                    port.target = other
                    port.target = target
                elif case=="deadline":
                    job.deadline = 0
                elif case.endswith("expired"):
                    now[0] += 16
                elif case=="info-switch":
                    fg.return_value = other[0]
                else:
                    view.stop_request.click()
                    check(job.cancelled.is_set(),"cancel")
                result = finish()
                check(result["status"]=="DENIED" and result["code"]==code and "value" not in result
                      and not h.pending and not states() and not h.collect_background(),case+str(result))
                if case=="rename":
                    check(win32.msg(target,0x8003,0),"reset")
                fg.return_value = target[0]
                check(c.invoke("text",words,"",uid)["status"] in ("REPLAY","DENIED"),"second submit")
                rows.append([case,code])
        real = applications.sha
        for case in ("prepare","confirm","substitute"):
            entered,release = threading.Event(),threading.Event()
            def held(path):
                check(path==exe and threading.current_thread()!=threading.main_thread(),"GUI disk read")
                entered.set()
                check(release.wait(5),"late release")
                return "0"*64 if case=="substitute" else real(path)
            if case!="prepare":
                c.invoke("text",CLOSE)
                consent = finish()
                check(consent["code"]=="windows","expected proposal")
            with patch.object(applications,"sha",side_effect=held), \
                 patch.object(win32,"msg",side_effect=AssertionError("unexpected dispatch")) as send:
                r = c.invoke("text",CLOSE) if case=="prepare" else c.invoke("approve",consent["nonce"])
                check(r["status"]=="WAITING" and entered.wait(3) and not h.pending,"slow hash")
                view.handle(r)
                if case!="substitute":
                    view.stop_request.click()
                release.set()
                result = finish()
                check(not send.called and not h.pending,"no send "+case+str(result))
            if case!="prepare":
                check(c.invoke("approve",consent["nonce"])["status"]=="DENIED","retry")
            rows.append([case,result["status"],result["code"]])
        check(rows[-3:]==[["prepare","DENIED","window_cancelled"],["confirm","FAILED","close_not_sent"],
                          ["substitute","UNKNOWN","executor_exception"]] and states()==["FAILED","UNKNOWN"],
              str(rows))
        counts = [win32.msg(t,0x8002) for t in (target,other)]
        check(counts==[0,0],"unexpected close")
        return dict(base=BASE,delay_ms=400,pulse_ms=40,prior=prior,current=current,
                    rows=rows,journal=states(),requests=counts)
    finally:
        view.exit()
        h.close()
