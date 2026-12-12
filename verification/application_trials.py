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
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"src"),str(ROOT/"ops")]
os.environ["QT_QPA_PLATFORM"]="offscreen"

from PySide6.QtWidgets import QApplication
from media import compile_cpp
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
    def reject(case,text,expected):
        result = client.invoke("text",text)
        check(result["status"]=="DENIED" and result["code"]==expected,case+" "+str(result))
        decisions.append([case,"DENIED",expected])
    def ask(text,skill,reply=""):
        r = client.invoke("text",text,reply)
        check(r["code"]=="windows" and r["preview"]["skill"]==skill and
              str(exe) in r["preview"]["target"],"unexpected consent "+str(r))
        return r["nonce"]
    def decision(case,nonce,state):
        result = client.invoke("approve",nonce)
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
        consent = client.invoke("review",draft["review"])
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
        decision("file changed",nonce,"DENIED")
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
        decision("checksum changed",nonce,"DENIED")
        with exe.open("r+b") as f:
            f.seek(30)
            f.write(bytes([value]))
        check(sha(exe)==port.pin.version[-1],"test fixture")
        check(observed(other) and not win32.msg(other,0x8002),"decoy")
        log = [list(r) for r in host.profile.db.execute("SELECT skill,state FROM external ORDER BY rowid")]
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
    return dict(binary=sha(exe),source=sha(ROOT/"verification/window_fixture.cpp"),launch_pid_match=new[1]==launch.child.pid,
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
