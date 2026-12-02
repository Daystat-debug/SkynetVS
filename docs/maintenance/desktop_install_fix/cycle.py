"""Exercise an already open managed Desktop via its real UI on a supplied profile."""
import hashlib
import json
import os
from pathlib import Path
import sys
import time

import psutil

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"desktop_04"))
from gui_driver import desktop

def check(exe,profile,shortcut,out):
    base=exe.resolve(strict=True)
    identity="\n".join((os.path.normcase(str(base)),"lab",os.path.normcase(str(profile.resolve()))))
    store=Path(os.environ["LOCALAPPDATA"])/"SkynetVS-Packages/lab"/hashlib.sha256(identity.encode()).hexdigest()[:24]
    protected=("data/reminders.json","data/inbox_labeled.jsonl")
    def saved():
        return {name:(profile/name).read_bytes() for name in protected if (profile/name).exists()}
    before=saved()
    start=len(desktop.rows(store/"manager.jsonl"))
    def active():
        ptr=store/"active.json"
        return json.loads(ptr.read_bytes())["active"] if ptr.exists() else "base"
    def ready(version):
        def match():
            for child in psutil.process_iter(["name"]):
                if child.info["name"]!="SkynetVS.exe":
                    continue
                try:
                    args=child.cmdline()
                    if ("--desktop-worker" not in args or "--preflight" in args
                            or Path(args[args.index("--profile")+1])!=profile or Path(child.parent().exe())!=base):
                        continue
                    w=desktop.window(child)
                    if (w.child_window(title=f"Desktop Preview {version} · Lab",control_type="Text").exists(timeout=.12)
                        and w.child_window(title="Готов к команде",control_type="Text").exists(timeout=.15)):
                        return child,w
                except (psutil.NoSuchProcess,psutil.AccessDenied):
                    pass
        return desktop.wait(match,75)
    def request(child,w,rollback=False):
        btn=lambda name:w.child_window(title=name,control_type="Button")
        if not rollback:
            btn("Проверить обновления").invoke()
            w.child_window(title_re=r"Доступна версия 0\.6\.3.*",control_type="Text").wait("visible",timeout=20)
            btn("Скачать пакет").invoke()
            w.child_window(title_re=r"Пакет 0\.6\.3 проверен.*",control_type="Text").wait("visible",timeout=60)
        btn("Откатить обновление" if rollback else "Установить обновление").invoke()
        def choose():
            for top in desktop.UI.windows(process=child.pid):
                for b in top.descendants(title="Откатить" if rollback else "Установить",control_type="Button"):
                    if b.is_visible():
                        return b
        desktop.wait(choose,12).invoke()
    def save(stage):
        assert saved()==before
        record=dict(stage=stage,active=active(),protected_files=len(before),
                    events=[{k:v for k,v in row.items() if k!="pid"} for row in desktop.rows(store/"manager.jsonl")[start:]])
        out.write_text(json.dumps(record,indent=2)+"\n","utf8")
        print(stage,active(),flush=True)
    old,w=ready("0.6.2")
    supervisor=old.ppid()
    save("base_ready")
    request(old,w)
    new,w=ready("0.6.3")
    assert new.ppid()==supervisor and not old.is_running() and active()!="base"
    save("automatic_update_ready")
    if shortcut:
        desktop.tray_menu(new,"Выйти")
        desktop.wait(lambda:not psutil.pid_exists(supervisor),30)
        os.startfile(str(shortcut))
        new,w=ready("0.6.3")
        save("shortcut_reopened_active")
    request(new,w,True)
    old,w=ready("0.6.2")
    assert not new.is_running() and active()=="base"
    save("rollback_ready")
    desktop.tray_menu(old,"Выйти")
    desktop.wait(lambda:not old.is_running(),30)
    save("finished")

if __name__=="__main__":
    exe,profile,shortcut,out=sys.argv[1:]
    check(Path(exe),Path(profile),Path(shortcut) if shortcut!="-" else None,Path(out))
