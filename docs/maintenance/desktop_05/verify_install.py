"""Interactive Windows acceptance. Only fresh test directories and this driver's children."""
import argparse
from contextlib import closing
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time

import psutil

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"desktop_04"))
from gui_driver import desktop


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def wait(fn, timeout=60):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        v=fn()
        if v:
            return v
        time.sleep(.04)
    raise AssertionError(f"timeout at {fn.__code__.co_firstlineno}")


def run(exe, server_dir, old_exe, tmp):
    local=tmp/"local"
    profile=local/"SkynetVS-InstallTestProfiles/lab/Acceptance"
    env=dict(os.environ,LOCALAPPDATA=str(local),SKYNETVS_DIAGNOSTIC_SYNC="0",
             TTS_VOICE="ru-RU-UnavailableNeural")
    args=[exe,"--profile",profile,"--update-lab","--probe","gui"]
    d=read(HERE/"fixture-distribution.json")["zip_sha256"]
    cache=local/"SkynetVS-Updates/lab"/f"SkynetVS-0.5.1-{d[:16]}.zip"
    with socket.socket() as guard:
        guard.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        guard.bind(("127.0.0.1",38741))
        for mode in ("reminder","teach"):
            q=subprocess.run([old_exe,"--profile",profile,"--probe",mode],cwd=old_exe.parent,
                             env=dict(env,SKYNETVS_DIAGNOSTIC_SYNC="1"),capture_output=True,timeout=60)
            assert q.returncode==0,mode
    def saved():
        with closing(sqlite3.connect((profile/"sync/outbox.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
            events=db.execute("select id,body from pending order by rowid").fetchall()
        return (read(profile/"data/reminders.json")["reminders"],
                (profile/"data/inbox_labeled.jsonl").read_bytes(),events)
    before=saved()
    assert len(before[0])==1 and before[2] and any(json.loads(i).get("approved") for i in before[1].splitlines())

    folder=tmp/"catalog/lab"
    folder.mkdir(parents=True)
    pack=folder/"package.zip"
    shutil.copyfile(server_dir/"catalog/lab/package.zip",pack)
    assert digest(pack)==d
    def feed(name):
        shutil.copyfile(HERE/"feeds"/(name+".json"),folder/"release.json")
    feed("lab")
    spec=importlib.util.spec_from_file_location("feed_service",server_dir/"serve.py")
    service=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(service)
    http=None
    def online():
        nonlocal http
        http=service.CatalogServer(("127.0.0.1",38742),service.Handler)
        http.catalog=folder.parent
        threading.Thread(target=http.serve_forever,daemon=True).start()
    def offline():
        nonlocal http
        if http:
            http.shutdown()
            http.server_close()
            http=None

    def start():
        return subprocess.Popen(args,cwd=exe.parent,env=env)
    manager=start()
    def children():
        return [p for p in psutil.Process(manager.pid).children() if p.name().lower()=="skynetvs.exe"]
    def get_worker(version):
        def match():
            for child in children():
                w=desktop.window(child)
                if (w.child_window(title=f"Desktop Preview {version} · Lab",control_type="Text").exists(timeout=.15) and
                    w.child_window(title="Готов к команде",control_type="Text").exists(timeout=.15)):
                    return child,w
        return wait(match,80)
    child,w=get_worker("0.5.0")
    [log]=list((local/"SkynetVS-Slots05").rglob("manager.jsonl"))
    root=log.parent
    def history():
        return desktop.rows(log)
    def active():
        return read(root/"active.json")["active"] if (root/"active.json").exists() else "base"
    def button(name):
        return w.child_window(title=name,control_type="Button")
    def message(pattern):
        label=w.child_window(title_re=pattern,control_type="Text")
        label.wait("visible",timeout=60)
        text=label.window_text()
        print(text.split("\n")[0],flush=True)
        return text
    def download():
        button("Проверить обновления").invoke()
        message(r"Доступна версия 0\.5\.1.*")
        button("Скачать пакет").invoke()
        message(r"Пакет 0\.5\.1 проверен.*")
    def consent(action="install",cancel=False):
        rollback=action=="rollback"
        button("Откатить обновление" if rollback else "Установить обновление").invoke()
        target="Отмена" if cancel else "Откатить" if rollback else "Установить"
        def choice():
            for top in desktop.UI.windows(process=child.pid):
                for b in top.descendants(title=target,control_type="Button"):
                    if b.is_visible():
                        return b
        wait(choice,10).invoke()
    def stop():
        if manager.poll() is None:
            desktop.tray_menu(child,"Выйти")
            assert manager.wait(timeout=60)==0
    results=dict(base_sha256=digest(exe),package_sha256=d,cases={})
    cases=results["cases"]
    try:
        online()
        download()
        consent(cancel=True)
        assert not any(r["event"]=="prepared" for r in history()) and active()=="base" and child.is_running()
        cases["cancel_kept_pid_and_base"]=True
        for name,pattern in (("wrong-key","Не удалось подтвердить подпись.*"),("pending","Выпуск не подтверждён.*"),("incompatible","Пакет несовместим.*"),
                             ("wrong-receipt","Пакет несовместим с форматом установки.*")):
            feed(name)
            consent()
            cases[name]=message(pattern)
            assert active()=="base" and child.is_running()
            feed("lab")
            download()
        with cache.open("r+b") as f:
            value=f.read(1); f.seek(0); f.write(bytes([value[0]^1]))
        consent()
        cases["cache_changed_after_download"]=message("SHA-256 или размер ZIP.*")
        assert child.is_running() and active()=="base"
        download()

        # Arm external observer before the click to catch the real extraction, not a test hook.
        killed=[]
        def interrupt():
            deadline=time.monotonic()+35
            while time.monotonic()<deadline:
                if any((p/"app/SkynetVS.exe").is_file() for p in root.glob(".prepare-*")):
                    manager.kill()
                    killed.append(True)
                    return
                time.sleep(.01)
        watcher=threading.Thread(target=interrupt)
        watcher.start()
        consent()
        watcher.join(40)
        assert killed and manager.wait(timeout=10)!=0
        wait(lambda:not child.is_running(),35)
        assert active()=="base" and not (root/d[:20]).exists() and saved()==before
        manager=start()
        child,w=get_worker("0.5.0")
        cases["manager_killed_during_extraction_reopened_base"]=True

        # Stop just the fresh trial before real microphone readiness.
        download()
        old_pid=child.pid
        killed_trial=[]
        def stop_trial():
            until=time.monotonic()+70
            while time.monotonic()<until:
                for p in children():
                    try:
                        if p.pid!=old_pid and Path(p.exe())==root/d[:20]/"app/SkynetVS.exe":
                            p.kill()
                            killed_trial.append(p.pid)
                            return
                    except psutil.NoSuchProcess:
                        pass
                time.sleep(.02)
        watcher=threading.Thread(target=stop_trial)
        watcher.start()
        consent()
        watcher.join(75)
        assert killed_trial
        wait(lambda:any(r["event"]=="trial_reverted" for r in history()))
        child,w=get_worker("0.5.0")
        assert active()=="base" and saved()==before
        cases["failed_trial_automatically_restarted_base"]=True

        download()
        old_pid=child.pid
        def withdraw():
            wait(lambda:any(p.pid!=old_pid for p in children()),75)
            feed("pending")
        watcher=threading.Thread(target=withdraw)
        watcher.start()
        consent()
        watcher.join(80)
        wait(lambda:any(r["event"]=="trial_approval_lost" for r in history()))
        child,w=get_worker("0.5.0")
        assert active()=="base" and saved()==before
        cases["withdrawn_during_probation_reverted"]=True
        feed("lab")

        download()
        old_pid=child.pid
        consent()
        wait(lambda:active()==d)
        child,w=get_worker("0.5.1")
        assert not psutil.pid_exists(old_pid) and Path(child.exe())==root/d[:20]/"app/SkynetVS.exe"
        assert digest(Path(child.exe()))==read(HERE/"fixture-distribution.json")["exe_sha256"]
        assert saved()==before
        events=history()
        start_index=next(i for i,r in enumerate(events) if r.get("pid")==old_pid and r["event"]=="worker_started")
        exit_index=next(i for i,r in enumerate(events[start_index+1:],start_index+1) if r["event"]=="worker_exited")
        assert events[exit_index]["code"]==0 and events[exit_index+1]["event"]=="worker_started"
        runtime=desktop.rows(profile/"data/logs/runtime.jsonl")
        sessions=[r["session_id"] for r in runtime if r.get("event")=="SESSION_STARTED"]
        assert any(r.get("event")=="LOOP_EXITED" and r["session_id"]==sessions[-2] for r in runtime)
        cases["installation_exact_exe_same_profile"]=True
        out=subprocess.run(args[:4],cwd=exe.parent,env=env,timeout=20)
        assert out.returncode==0 and [p.pid for p in children()]==[child.pid]
        stop()
        manager=start()
        child,w=get_worker("0.5.1")
        cases["restart_and_single_runtime"]=True
        for step in (1,2):
            desktop.submit(profile,step)
        wait(lambda:len(saved()[0])==2)
        wait(lambda:w.child_window(title="Готов к команде",control_type="Text").exists(timeout=.2))
        (profile/"desktop-qa-step").unlink()
        after=saved()
        assert before[0][0] in after[0] and before[1:]==after[1:]
        offline()
        consent("rollback")
        wait(lambda:active()=="base")
        child,w=get_worker("0.5.0")
        assert saved()==after
        cases["offline_rollback_preserved_post_upgrade_reminder"]=True
        online()
        download()
        consent()
        wait(lambda:active()==d)
        child,w=get_worker("0.5.1")
        stop()
        # Withhold one file only in our own disposable installed slot.
        damaged=root/d[:20]/"app/_internal/data/say_templates.json"
        assert damaged.resolve().is_relative_to(tmp.resolve())
        damaged.rename(damaged.with_suffix(".withheld"))
        offline()
        manager=start()
        child,w=get_worker("0.5.0")
        assert active()=="base" and saved()==after
        cases["damaged_active_slot_offline_recovery"]=True
        results.update(reminders_before=1,reminders_after=2,confirmed_phrase_bytes_unchanged=True,
                       diagnostic_events_unchanged=len(after[2]),base_exe_unchanged=digest(exe)==results["base_sha256"])
        results["transitions"]=[{k:v for k,v in r.items() if k!="pid"} for r in history()]
        return results
    finally:
        offline()
        if manager.poll() is None:
            try:
                current=children()
                if current:
                    desktop.tray_menu(current[0],"Выйти")
                manager.wait(timeout=12)
            except Exception:
                manager.kill()
                manager.wait(5)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    for arg in ("exe","server","old_exe","fresh_workspace","output"):
        p.add_argument(arg,type=Path)
    a=p.parse_args()
    a.fresh_workspace.mkdir(parents=True,exist_ok=False)
    res=run(a.exe.resolve(),a.server.resolve(),a.old_exe.resolve(),a.fresh_workspace.resolve())
    a.output.write_text(json.dumps(res,ensure_ascii=False,indent=2)+"\n","utf8")
