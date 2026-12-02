"""Destructive only to a freshly installed, unoccupied Lab product in a dedicated Windows account."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from contextlib import closing

import psutil

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"desktop_04"))
from gui_driver import desktop


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def wait(fn,timeout=60):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        v=fn()
        if v:
            return v
        time.sleep(.08)
    raise AssertionError(f"timeout in line {fn.__code__.co_firstlineno}")


def run(kit, source, dist, seed, workspace):
    workspace.mkdir(parents=True,exist_ok=False)
    msi=kit/"SkynetVS-Desktop-Lab-0.6.0-x64.msi"
    expected=json.loads((HERE/"delivery.json").read_bytes())
    assert digest(msi)==expected["lab_msi_sha256"]
    local=Path(os.environ["LOCALAPPDATA"])
    app=local/"SkynetVS Desktop Lab"
    exe=app/"SkynetVS.exe"
    profile=local/"SkynetVS-Profiles/lab/Default"
    store=local/"SkynetVS-Packages/lab"
    shortcut=Path(os.environ["APPDATA"])/"Microsoft/Windows/Start Menu/Programs/SkynetVS Desktop Lab.lnk"
    product="{"+str(uuid.uuid5(uuid.UUID("10b4286a-380b-404b-919e-1aeaae454ea6"),"lab/0.6.0")).upper()+"}"
    import ctypes
    state=ctypes.windll.msi.MsiQueryProductStateW
    state.argtypes=[ctypes.c_wchar_p]
    stale=[str(x) for x in (app,profile,store,shortcut) if x.exists()]
    if stale or state(product)!=-1:
        raise RuntimeError(f"Requires fresh Lab product and profile. Occupied: {stale}")
    win=Path(os.environ["SystemRoot"])
    msiexec=win/"System32/msiexec.exe"
    test_env=dict(os.environ,PATH=os.pathsep.join(map(str,(win/"System32",win,win/"System32/WindowsPowerShell/v1.0"))),
                  SKYNETVS_DIAGNOSTIC_SYNC="0",TTS_VOICE="offline-test")
    for k in ("PYTHONHOME","PYTHONPATH","VIRTUAL_ENV"):
        test_env.pop(k,None)
    summaries={}
    def transaction(name,args,success=True):
        logfile=workspace/(name+".log")
        tx=subprocess.run([msiexec,*args,"/qn","/norestart","/L*v",logfile],timeout=150)
        assert tx.returncode==(0 if success else 1603),(name,tx.returncode)
        summaries[name]=tx.returncode
    def saved():
        with closing(sqlite3.connect((profile/"sync/outbox.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
            events=db.execute("select id,body from pending order by rowid").fetchall()
        return (json.loads((profile/"data/reminders.json").read_bytes())["reminders"],
                (profile/"data/inbox_labeled.jsonl").read_bytes(),events)
    def all_desktop():
        return [p for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower()=="skynetvs.exe"]
    if all_desktop():
        raise RuntimeError("Other desktop processes present; leave them untouched")
    def roles():
        found=[]
        for p in all_desktop():
            try:
                args=p.cmdline()
                if "--desktop-worker" in args:
                    found.append((p,"passive" if "--preflight" in args else "voice"))
            except (psutil.NoSuchProcess,psutil.AccessDenied):
                pass
        return found
    peak=0
    saw_passive=False
    challenged=set()
    finished=threading.Event()
    def observe():
        nonlocal peak,saw_passive
        while not finished.is_set():
            procs=roles()
            peak=max(peak,sum(kind=="voice" for _,kind in procs))
            saw_passive |= any(kind=="passive" for _,kind in procs)
            for process,kind in procs:
                if kind=="passive" and process.pid not in challenged:
                    assert not any(other=="voice" for _,other in procs)
                    (profile/"desktop-qa-step").write_text("1","ascii")
                    challenged.add(process.pid)
            finished.wait(.09)
    def ready(version):
        def match():
            for child,kind in roles():
                if kind=="voice" and child.is_running():
                    w=desktop.window(child)
                    if (w.child_window(title=f"Desktop Preview {version} · Lab",control_type="Text").exists(timeout=.12)
                        and w.child_window(title="Готов к команде",control_type="Text").exists(timeout=.15)):
                        return child,w
        return wait(match,80)
    def quit_tray(child):
        desktop.tray_menu(child,"Выйти")
        wait(lambda:not all_desktop(),40)
    def launch_shortcut():
        # ShellExecute resolves the installed .lnk. The invoking child inherits a system-only PATH.
        q=subprocess.run([sys.executable,"-I","-S","-c","import os,sys;os.startfile(sys.argv[1])",shortcut],env=test_env)
        assert q.returncode==0
    def launch_qa():
        return subprocess.Popen([exe,"--profile",profile,"--probe","gui"],env=test_env,cwd=workspace)
    assert not all_desktop()
    transaction("install",["/i",msi])
    assert state(product)==5 and shortcut.exists() and not all_desktop()
    baseline={p.relative_to(dist):digest(p) for p in dist.rglob("*") if p.is_file()}
    assert baseline=={p.relative_to(app):digest(p) for p in app.rglob("*") if p.is_file()}
    transaction("repair_closed",["/fa",msi])
    assert not all_desktop()
    with socket.socket() as guard:
        guard.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        guard.bind(("127.0.0.1",38741))
        for mode in ("reminder","teach"):
            q=subprocess.run([seed,"--profile",profile,"--probe",mode],env=dict(test_env,SKYNETVS_DIAGNOSTIC_SYNC="1"),timeout=50,capture_output=True)
            assert q.returncode==0
    before=saved()
    assert len(before[0])==1 and before[2] and any(json.loads(i).get("approved") for i in before[1].splitlines())
    watch=threading.Thread(target=observe,daemon=True)
    watch.start()
    launch_shortcut()
    child,w=ready("0.6.0")
    assert Path(child.exe())==exe
    initial_pid=child.pid
    hwnd=w.wrapper_object().handle
    w.close()
    wait(lambda:not ctypes.windll.user32.IsWindowVisible(hwnd))
    desktop.tray_menu(child,"Раскрыть")
    wait(lambda:bool(ctypes.windll.user32.IsWindowVisible(hwnd)))
    transaction("repair_while_live",["/fa",msi],False)
    launch_shortcut()
    time.sleep(.8)
    assert [p.pid for p,k in roles() if k=="voice"]==[initial_pid]
    quit_tray(child)
    qa=launch_qa()
    child,w=ready("0.6.0")
    [log]=list(store.glob("*/manager.jsonl"))
    def history():return desktop.rows(log)
    def active():
        ptr=log.parent/"active.json"
        return json.loads(ptr.read_bytes())["active"] if ptr.exists() else "base"
    def button(txt):return w.child_window(title=txt,control_type="Button")
    def request(rollback=False):
        if not rollback:
            button("Проверить обновления").invoke()
            w.child_window(title_re=r"Доступна версия 0\.6\.1.*",control_type="Text").wait("visible",timeout=20)
            button("Скачать пакет").invoke()
            w.child_window(title_re=r"Пакет 0\.6\.1 проверен.*",control_type="Text").wait("visible",timeout=60)
        button("Откатить обновление" if rollback else "Установить обновление").invoke()
        def choose():
            for top in desktop.UI.windows(process=child.pid):
                for b in top.descendants(title="Откатить" if rollback else "Установить",control_type="Button"):
                    if b.is_visible():return b
        wait(choose,12).invoke()
    spec=importlib.util.spec_from_file_location("catalog",source/"server/desktop_updates/serve.py")
    service=importlib.util.module_from_spec(spec);spec.loader.exec_module(service)
    decisions=[]
    policy="withdraw"
    class Handler(service.Handler):
        def do_GET(self):
            if self.path=="/v1/lab/release.json" and history()[-1]["event"]=="passive_probe_passed":
                status=active()
                runs=[p.pid for p,k in roles() if k=="voice"]
                (profile/"desktop-qa-step").write_text("1","ascii")
                time.sleep(.5)
                unchanged=saved()==before and not (profile/"desktop-qa-ack").exists()
                decisions.append(dict(decision=policy,active_before_authorization=status,
                                      voice_processes=len(runs),injected_input_without_effect=unchanged))
                if policy=="withdraw":
                    self.send_error(410)
                    return
            super().do_GET()
    server=service.CatalogServer(("127.0.0.1",38742),Handler)
    server.catalog=kit/"LabServer/catalog"
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        request()
        wait(lambda:any(r["event"]=="trial_reverted" for r in history()))
        child,w=ready("0.6.0")
        assert saved()==before and active()=="base" and not (profile/"desktop-qa-step").exists()
        policy="approve"
        request()
        child,w=ready("0.6.1")
        assert len(decisions)==2 and all(r["active_before_authorization"]=="base" and r["voice_processes"]==0 and
                                         r["injected_input_without_effect"] for r in decisions)
        assert digest(Path(child.exe()))==expected["fixture_exe_sha256"] and saved()==before
        assert not (profile/"desktop-qa-ack").exists() and not (profile/"desktop-qa-step").exists()
        button("Приостановить").invoke()
        w.child_window(title="Прослушивание приостановлено",control_type="Text").wait("visible",timeout=10)
        desktop.submit(profile,1)
        time.sleep(.4)
        button("Возобновить").invoke()
        w.child_window(title="Готов к команде",control_type="Text").wait("visible",timeout=10)
        desktop.submit(profile,2)
        wait(lambda:len(saved()[0])==2)
        w.child_window(title="Готов к команде",control_type="Text").wait("visible",timeout=150)
        after=saved()
        assert before[0][0] in after[0] and before[1:]==after[1:]
        quit_tray(child)
        assert qa.wait(3)==0
    finally:
        server.shutdown();server.server_close()
    launch_shortcut()
    child,w=ready("0.6.1")
    assert digest(Path(child.exe()))==expected["fixture_exe_sha256"]
    request(True)
    child,w=ready("0.6.0")
    assert active()=="base" and saved()==after
    quit_tray(child)
    events=history()
    active_workers=0
    for event in events:
        if event["event"]=="worker_started": active_workers+=1
        if event["event"]=="worker_exited": active_workers-=1
        assert active_workers in (0,1)
        if event["event"] in ("passive_probe_started","activation_committed"): assert active_workers==0
    assert active_workers==0 and len(challenged)>=3 and saw_passive and peak==1
    assert any(r["event"]=="activation_committed" and r["slot"]!="base" for r in events)
    for name in ("uninstall","uninstall_again"):
        transaction(name,["/x",product])
        assert state(product)==-1 and not any(p.exists() for p in (exe,app,store,shortcut)) and saved()==after
        if name=="uninstall":
            transaction("reinstall",["/i",msi])
            assert not all_desktop()
            launch_shortcut()
            child,w=ready("0.6.0");quit_tray(child)
            assert saved()==after
    finished.set();watch.join(3)
    return dict(transactions=summaries,installed_files_matched=len(baseline),shortcut_reopened_existing=True,
                shortcut_after_update="0.6.1",offline_rollback="0.6.0",max_simultaneous_voice_workers=peak,
                passive_process_observed=saw_passive,passive_processes_challenged=len(challenged),final_decisions=decisions,reminders_preserved=len(after[0]),
                pending_diagnostics_preserved=len(after[2]),confirmed_phrases_byte_identical=True,
                removal_cleared_registration_executables_store_shortcut=True,
                events=[{k:v for k,v in e.items() if k!="pid"} for e in events])


if __name__=="__main__":
    kit,src,dist,seed,work,out=(Path(p).resolve() for p in sys.argv[1:])
    out.write_text(json.dumps(run(kit,src,dist,seed,work),ensure_ascii=False,indent=2)+"\n","utf8")
