"""Launch only our local off-screen GUI executable. Never select a user's window."""
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"src"),str(ROOT/"ops"),str(ROOT/"verification")]
os.environ["QT_QPA_PLATFORM"]="offscreen"

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from media import compile_cpp
from versions import previous
from skynet import win32
from skynet.applications import activation_manager
from skynet.assets import Assets,sha
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding,parse
from skynet.native import Windows
from skynet.profile import check,LAB
from skynet.responses import preview

OPEN = "открой программу по имени маяк"
CLOSE = "закрой программу по имени маяк"


def owned(process,exe):
    import psutil
    check(process.poll() is None and Path(psutil.Process(process.pid).exe())==exe,"fixture process")
    [target] = win32.windows(pid=process.pid)
    check(target[3]=="SkynetVS_Application_Trial","foreign window")
    return target


def observed(target):
    pid = w.DWORD()
    handle = c.c_void_p(target[0])
    u = win32.u
    if not u.GetWindowThreadProcessId(handle,c.byref(pid)):
        return False
    check(pid.value==target[1] and u.GetForegroundWindow()!=target[0],"unexpected focus or owner")
    return bool(u.IsWindowVisible(handle))


def focus_trials(client,view,first,second,work):
    """Both real HWNDs stay off-screen. Only the foreground choice is injected."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMessageBox
    from skynet.responses import spoken_reply
    base = "4e93c77a4be4b9f9609a85bd5f03147ed9e21db9"
    prior = previous(work,base,"native")
    port = client.host.platform
    request = "какое окно активно"
    check(observed(first) and observed(second) and port.target==first,"foreground setup")
    # Replay the exact earlier method with identical selection, without reading any other window.
    old = prior.Windows.read(port,"ACTIVE_WINDOW_INFO")
    check(f"#{first[0]:X}" in old and win32.u.GetForegroundWindow()!=first[0],"baseline focus")
    before = port.generation
    answers,denials = [],[]
    def query():
        return client.invoke("text",request)
    def answer(case,result,window):
        check(result["status"]=="ANSWER" and result["skill"]=="ACTIVE_WINDOW_INFO"
              and window[4] in result["value"] and f"#{window[0]:X}" in result["value"]
              and spoken_reply(result,result["message"])=="Сведения об окне показаны в помощнике.",case)
        answers.append(case)
    def deny(case,result,code="no_observation"):
        check(result["status"]=="DENIED" and result["code"]==code and "value" not in result,case)
        denials.append([case,code])
    def voice():
        uid = client.invoke("standby")["id"]
        proposal = client.invoke("final",uid,"скайнет "+request)
        check(set(proposal)=={"text","review"} and proposal["text"]==request,"no name before review")
        return proposal
    def accept(q):
        return client.invoke("review",q["review"])
    with patch.object(win32,"title",side_effect=AssertionError("unnecessary window text")) as title, \
         patch.object(win32.u,"GetForegroundWindow",return_value=second[0]) as fg:
        answer("other than selection",query(),second)
        fg.return_value = first[0]
        answer("same as selection",query(),first)
        fg.return_value = None
        deny("none",query())
        missing = voice()
        fg.return_value = second[0]
        deny("no fallback after review",accept(missing))
        with patch.object(win32.u,"GetForegroundWindow",side_effect=[first[0],second[0]]):
            deny("mid sample",query())
        with patch.object(win32.u,"GetForegroundWindow",side_effect=[first[0],first[0],second[0],second[0]]):
            deny("mid read",query())
        for label,field in (("handle",0),("pid",1),("birth",2),("class",3)):
            wrong = second.copy()
            wrong[field] = first[0] if not field else "different"
            with patch.object(win32,"identity",return_value=wrong):
                deny(label,query())
        with patch.object(win32.u,"IsWindowVisible",return_value=0):
            deny("hidden",query())
        with patch.object(win32.u,"IsIconic",return_value=1):
            deny("minimized",query())
        with patch.object(win32,"identity",side_effect=PermissionError()):
            deny("inaccessible",query())
        stable = voice()
        answer("speech",accept(stable),second)
        deny("duplicate",accept(stable),"late_voice")
        switched = voice()
        fg.return_value = first[0]
        deny("another app",accept(switched))
        abandoned = voice()
        client.invoke("cancel")
        deny("cancel",accept(abandoned),"late_voice")
        fg.return_value = second[0]
        q = voice()
        pressed = []
        def click():
            dialog = QApplication.activeModalWidget()
            if isinstance(dialog,QMessageBox):
                for b in dialog.buttons():
                    if b.text()=="Принять" and request in dialog.text():
                        pressed.append(True)
                        b.click()
                        return
                dialog.reject()
        QTimer.singleShot(0,click)
        # Simulate the assistant gaining focus while the real offscreen Qt review is open.
        with patch.object(win32,"foreground",return_value=(-1,0,os.getpid(),0,"Qt")):
            view.accept_transcript(q)
        text = view.log.toPlainText()
        check(pressed==[True] and "До проверки речи" in text and f"#{second[0]:X}" in text,"modal")
        answers.append("Qt review")
        check(not title.called and port.generation==before and port.target==first and not port.last_open
              and not client.host.pending and not client.host.profile.db.execute(
                  "SELECT 1 FROM external").fetchone(),"focus mutated permissions")
        port.target = None
        answer("no selection",query(),second)
        stale = voice()
        port.target = first
        deny("generation",accept(stale),"late_voice")
    check(observed(first) and observed(second),"real focus changed")
    return dict(base=base,previous_selected=True,foreground_real=[False,False],
                injected=answers,denials=denials,titles=title.call_count,grants=0)


def close_trials(stand,uid,first,second,child):
    """Previous proposal versus the new route. Only fixture HWNDs may receive WM_CLOSE."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMessageBox
    from skynet.responses import argument_hint
    base = "2082c41e2d8945cf3c1f78df355e23f1aa02cf69"
    active = "закрой активное окно"
    selected = "закрой выбранное окно"
    # The executable lives in a temporary child of the lab stand.
    port = Windows(Assets(stand.parent/"assets"),Understanding(),DEFAULTS.copy())
    host = Host("desk-close-"+uid,True,platform=port)
    client = Console(host)
    view = Desktop(client,True)
    view.show()
    view.poller.stop()
    QApplication.processEvents()
    rows,dialogs = [],[]
    def deny(case,r,code):
        check((r["status"],r["code"])==("DENIED",code),case+str(r))
        rows.append([case,code])
    def voice():
        uid = client.invoke("standby")["id"]
        proposal = client.invoke("final",uid,"скайнет "+active)
        check(set(proposal)=={"text","review"} and proposal["text"]==active,"no voice action")
        return proposal
    def review(proposal):
        return client.invoke("review",proposal["review"])
    def permit(text=active):
        r = client.invoke("text",text)
        check(r["status"]=="ASK" and r["code"]=="windows" and
              ("На переднем плане" in preview(r))==(text==active),"proposal")
        return r["nonce"]
    def approve(nonce):
        return client.invoke("approve",nonce)
    def log():
        return [list(r) for r in host.profile.db.execute("SELECT skill,state FROM external ORDER BY rowid")]
    try:
        check(observed(first) and observed(second),"real background")
        port.target = first
        legacy = previous(stand,base,"language").parse(active)
        check(legacy.value=="" and legacy.skill=="CLOSE_ACTIVE_WINDOW","baseline")
        old = previous(stand,base,"native").Windows.plan(port,legacy.skill,legacy.value,"reference")
        check(old.fresh() and f"#{first[0]:X}" in old.caption and observed(first),"old selected")
        deny("real background",client.invoke("text",active),"focus_mismatch")
        check(parse("скайнет, пожалуйста, "+active).value=="foreground"
              and parse(selected)==parse("закрой окно") and parse(active)!=parse(selected),"selection modes")
        for text in ("не "+active,active+" и открой блокнот","он сказал "+active):
            check(parse(text).skill=="DENY","intent scope")
        with patch.object(win32.u,"GetForegroundWindow",return_value=second[0]) as fg:
            deny("other",client.invoke("text",active),"focus_mismatch")
            no = voice()
            fg.return_value = first[0]
            deny("other at transcript",review(no),"focus_mismatch")
            yes = voice()
            fg.return_value = second[0]
            deny("other at review",review(yes),"focus_mismatch")
            fg.return_value = None
            deny("gone",client.invoke("text",active),"focus_mismatch")
            fg.return_value = first[0]
            q = voice()
            port.target = second
            port.target = first
            deny("selection ABA",review(q),"late_voice")
            nonce = permit()
            fg.return_value = second[0]
            deny("other at approval",approve(nonce),"stale_target")
            deny("spent",approve(nonce),"stale")
            fg.return_value = first[0]
            nonce = permit()
            client.invoke("cancel")
            deny("cancel",approve(nonce),"stale")
            nonce = permit()
            win32.msg(first,0x8003,1)
            deny("new title",approve(nonce),"stale_target")
            win32.msg(first,0x8003,0)
            nonce = permit()
            with patch.object(win32,"_focus_key",return_value=()):
                deny("identity",approve(nonce),"stale_target")
            nonce = permit()
            with patch.object(host,"clock",return_value=host.pending[1]):
                deny("expired",approve(nonce),"changed")
            nonce = permit(selected)
            selected_binding = host.pending[3][4].state
            client.invoke("cancel")
            nonce = permit()
            check(selected_binding!=host.pending[3][4].state,"mode absent in action binding")
            check(not log(),"before grant")
            real_msg = win32.msg
            def race(target,number,*args,**kwargs):
                check(target==first and number==16,"wrong receiver")
                fg.return_value = second[0]
                return real_msg(target,number,*args,**kwargs)
            with patch.object(win32,"msg",side_effect=race):
                late = approve(nonce)
            check(late["status"]=="UNKNOWN" and late["code"]=="executor_exception","late change")
            deny("blocked after race",client.invoke("text",selected),"disabled_or_unresolved")
            counts = [win32.msg(t,0x8002) for t in (first,second)]
            check(counts==[0,0],"unexpected close")
            [pending] = port.uncertain()
            client.invoke("reviewed",pending[0])
            deny("no retry",approve(nonce),"stale")
            fg.return_value = first[0]
            proposal = voice()
            main = int(view.winId())
            real_owner = win32._visible_owner
            def owner(hwnd):
                return (1,os.getpid()) if hwnd==main else real_owner(hwnd)
            def click():
                box = QApplication.activeModalWidget()
                if not isinstance(box,QMessageBox):
                    return
                if not dialogs and box.informativeText()==argument_hint(parse(active)):
                    dialogs.append("transcript")
                    fg.return_value = main
                    QTimer.singleShot(0,click)
                    next(b for b in box.buttons() if b.text()=="Принять").click()
                elif (dialogs==["transcript"] and f"#{first[0]:X}" in box.text()
                      and "На переднем плане" in box.text() and "несохранённые" in box.text()
                      and box.defaultButton()==box.button(QMessageBox.No)):
                    dialogs.append("owner")
                    box.button(QMessageBox.Yes).click()
                else:
                    box.reject()
            QTimer.singleShot(0,click)
            with patch.object(win32,"_visible_owner",side_effect=owner):
                view.accept_transcript(proposal)
            check(dialogs==["transcript","owner"] and not host.pending,"modal path")
            deny("consumed review",review(proposal),"late_voice")
        check(child.wait(timeout=3)==0 and not observed(first) and observed(second)
              and not win32.msg(second,0x8002),"verified target")
        check(log()==[["CLOSE_ACTIVE_WINDOW","REVIEWED"],["CLOSE_ACTIVE_WINDOW","SUCCEEDED"]],"journal")
        return dict(base=base,previous="selected despite background",denials=rows,dialogs=dialogs,
                    focus="injected except real background",race=[late["status"],late["code"],counts],
                    journal=log(),closed=True,other=True)
    finally:
        view.exit()
        host.close()


def run(stand,uid,exe):
    handles = []
    def fixture(path):
        process = subprocess.Popen([str(path)],cwd=path.parent)
        handles.append((process,path))
        check(win32.wait_until(lambda:win32.windows(pid=process.pid),5),"fixture window")
        return owned(process,path)
    def cleanup():
        for process,path in handles:
            if process.poll() is None:
                target = owned(process,path)
                win32.msg(target,0x8001,0)
                win32.msg(target,16)
            check(process.wait(timeout=32)==0,"test process exit")
    counts = []
    def count():
        counts.append(sum(process.poll() is None and observed(owned(process,path)) for process,path in handles))
    decisions = []
    prepared = []
    ticks = []
    def receive(r):
        if r["status"]!="WAITING":
            return r
        job = port.background
        check(job and job.launch and (r["code"]=="launch_lookup" or r["code"]=="launch_busy"),"async launch")
        if r["code"]=="launch_lookup":
            check(not host.pending,"early approval")
            check(job.done.wait(7),"prepare")
            prepared.append(job.initialized)
        else:
            check(not host.pending and host.profile.db.execute(
                  "SELECT state FROM external WHERE id=?",(job.op,)).fetchone()[0]=="ARMED","launch receipt")
            if not ticks and not job.done.is_set():
                QTimer.singleShot(0,lambda:ticks.append(not job.done.is_set()))
            until = time.monotonic()+12
            while not job.done.is_set() and time.monotonic()<until:
                app.processEvents()
                time.sleep(.005)
            check(job.done.is_set(),"launch timeout")
        return client.invoke("collect_background")
    def reject(case,text,expected):
        result = receive(client.invoke("text",text))
        check(result["status"]=="DENIED" and result["code"]==expected,case+" "+str(result))
        decisions.append([case,"DENIED",expected])
    def ask(text,skill,reply=""):
        r = receive(client.invoke("text",text,reply))
        check(r["code"]=="windows" and r["preview"]["skill"]==skill and
              str(exe) in r["preview"]["target"],"unexpected consent "+str(r))
        return r["nonce"]
    def decision(case,nonce,state):
        result = receive(client.invoke("approve",nonce))
        check(result["status"]==state,case+" "+str(result))
        decisions.append([case,state,result["code"]])
        check(client.invoke("approve",nonce)["status"]=="DENIED","duplicate")
        return result
    key = "desk-apps-"+uid
    port = Windows(Assets(stand/"assets"),Understanding(),DEFAULTS.copy())
    host = Host(key,True,platform=port)
    client = Console(host)
    view = Desktop(client,True)
    app = QApplication.instance()
    view.show()
    view.select(1)
    view.poller.stop()
    app.processEvents()
    prompts = []
    def bind(accept):
        def confirm(message):
            check(str(exe) in message and sha(exe) in message,"pin")
            prompts.append(accept)
            return accept
        with patch("skynet.desk.QInputDialog.getText",return_value=("Маяк",True)),patch.object(view,"confirm",confirm):
            view.pin_program()
    try:
        sample = preview(dict(message="request",code="windows",preview=dict(skill="CLOSE_APP",
            target="fixture.exe",context="home",evidence=["lesson-1"])))
        check(all(value in sample for value in ("несохранённые","fixture.exe","home","lesson-1")),"approval detail")
        # Construct the Windows COM client, never activate a Store application.
        check(bool(activation_manager()),"packaged application service")
        same = exe.parent/"copy"/exe.name
        same.parent.mkdir()
        shutil.copyfile(exe,same)
        prior = fixture(exe)
        other = fixture(same)
        count()
        view.targets.addItem("Не выбрано",None)
        view.targets.addItem("Окно стенда",prior)
        view.targets.setCurrentIndex(1)
        focus = focus_trials(client,view,prior,other,exe.parent)
        reject("unbound",OPEN,"unbound_program")
        bind(False)
        reject("declined",OPEN,"unbound_program")
        bind(True)
        check(port.pin and port.target is None and port.pin.name=="маяк","owner binding")
        q = ask(OPEN,"OPEN_APP")
        view.forget_program()
        decision("revoked",q,"DENIED")
        view.targets.setCurrentIndex(1)
        bind(True)
        check(port.pin and port.pin.path==exe and port.target is None,"rebind")
        # A different installation with identical bytes and basename must not qualify.
        port.target = other
        reject("other directory",CLOSE,"wrong_app")
        port.target = None
        for bad in ("не "+OPEN,OPEN+" и закрой окно","запусти по имени calc.exe",
                    "запусти по имени маяк -параметр","закрой по имени калькулятор","пример "+OPEN):
            check(parse(bad).skill=="DENY","unexpected parsing")
        token = client.invoke("listen")["id"]
        draft = client.invoke("final",token,OPEN)
        consent = receive(client.invoke("review",draft["review"]))
        check(consent["code"]=="windows" and not host.profile.db.execute(
            "SELECT 1 FROM external").fetchone(),"voice dispatch")
        client.invoke("cancel")
        decision("transcript cancelled",consent["nonce"],"DENIED")
        q = client.invoke("text","открой программу")
        check(q["code"]=="ask_target","question")
        nonce = ask("по имени маяк","OPEN_APP",q["nonce"])
        launch = host.pending[3][4].launch
        check(launch.path==exe and launch.version[-1]==sha(exe),"wrong file")
        try:
            decision("launch",nonce,"SUCCEEDED")
        finally:
            if launch.child:
                handles.append((launch.child,exe))
        new = owned(launch.child,exe)
        count()
        check(port.last_open==("pin:маяк",new) and new!=prior and observed(new) and
              observed(prior) and observed(other),"new window")
        reject("no implicit typing","нажми энтер","select_target")
        nonce = ask(CLOSE,"CLOSE_APP")
        win32.msg(new,0x8003,1)
        decision("title changed",nonce,"DENIED")
        win32.msg(new,0x8003,0)
        check(not win32.msg(new,0x8002),"late close")
        win32.msg(new,0x8001,1)
        decision("veto",ask(CLOSE,"CLOSE_APP"),"UNKNOWN")
        check(observed(new) and win32.msg(new,0x8002)==1,"veto ignored")
        reject("unresolved",CLOSE,"disabled_or_unresolved")
        [pending] = port.uncertain()
        client.invoke("reviewed",pending[0])
        check(win32.msg(new,0x8002)==1,"automatic retry")
        win32.msg(new,0x8001,0)
        decision("close one",ask(CLOSE,"CLOSE_APP"),"SUCCEEDED")
        check(launch.child.wait(timeout=3)==0 and not observed(new) and observed(other) and
              observed(prior) and not win32.msg(prior,0x8002) and not win32.msg(other,0x8002),"wrong close")
        count()
        reject("consumed window",CLOSE,"select_target")
        port.target = prior
        nonce = ask(CLOSE,"CLOSE_APP")
        port.target = other
        decision("selection changed",nonce,"DENIED")
        check(observed(prior) and observed(other),"wrong target")
        port.target = prior
        decision("explicit window",ask("закрой окно","CLOSE_ACTIVE_WINDOW"),"SUCCEEDED")
        check(handles[0][0].wait(timeout=3)==0 and not observed(prior) and observed(other),"explicit close")
        count()
        port.target = None
        nonce = ask(OPEN,"OPEN_APP")
        stamp = exe.stat()
        # Metadata-only change to this disposable, now stopped fixture.
        os.utime(exe,ns=(stamp.st_atime_ns,stamp.st_mtime_ns-10**9))
        with patch("skynet.applications.subprocess.Popen",side_effect=AssertionError("changed file")) as called:
            decision("file changed",nonce,"FAILED")
            check(not called.called,"changed file called")
        reject("changed before planning",OPEN,"program_changed")
        os.utime(exe,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
        nonce = ask(OPEN,"OPEN_APP")
        # Change only a reserved DOS header byte, preserving the original file stamp.
        with exe.open("r+b") as f:
            f.seek(30)
            value = f.read(1)[0]
            f.seek(30)
            f.write(bytes([value^1]))
        os.utime(exe,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
        check(exe.stat().st_size==stamp.st_size and exe.stat().st_mtime_ns==stamp.st_mtime_ns and
              sha(exe)!=port.pin.version[-1],"content substitution")
        with patch("skynet.applications.subprocess.Popen",side_effect=AssertionError("changed bytes")) as called:
            decision("checksum changed",nonce,"FAILED")
            check(not called.called,"changed bytes called")
        with exe.open("r+b") as f:
            f.seek(30)
            f.write(bytes([value]))
        check(sha(exe)==port.pin.version[-1],"test fixture")
        check(observed(other) and not win32.msg(other,0x8002),"decoy")
        log = [list(r) for r in host.profile.db.execute("SELECT skill,state FROM external ORDER BY rowid")]
        chosen = fixture(exe)
        active = close_trials(exe.parent,uid,chosen,other,handles[-1][0])
    finally:
        try:
            cleanup()
        finally:
            view.exit()
            host.close()
    host = Host(key,platform=port)
    try:
        client = Console(host)
        reject("cold profile",OPEN,"unbound_program")
        check(port.target is None and port.last_open is None and not port.uncertain(),"stale authority")
    finally:
        host.close()
    check(ticks==[True] and prepared and all(prepared),"launch responsiveness")
    return dict(launch_wait=[len(prepared),ticks],active=active,focus=focus,binary=sha(exe),source=sha(ROOT/"verification/window_fixture.cpp"),launch_pid_match=new[1]==launch.child.pid,
                counts=counts+[sum(p.poll() is None for p,_ in handles)],
                decisions=decisions,consents=prompts,journal=log,negative=6,activation_client=True,preview=sample)


if __name__=="__main__":
    stand = Path(sys.argv[1]).resolve()
    check(LAB in stand.parents and stand.is_dir(),"stand")
    app = QApplication([])
    with tempfile.TemporaryDirectory(dir=stand) as work:
        exe = compile_cpp(ROOT/"verification/window_fixture.cpp",Path(work))
        result = run(stand,sys.argv[2],exe)
    output = stand/("apps-"+sys.argv[2]+".json")
    with output.open("x",encoding="utf-8",newline="\n") as f:
        json.dump(result,f,indent=2,ensure_ascii=False)
    print(output)
