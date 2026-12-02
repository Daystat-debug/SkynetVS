"""Protocol-level regression against the signed legacy worker, without UI Automation loading Qt accessibility."""
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

import psutil

def exercise(exe, package, root):
    root=root.resolve()
    profile=root/"SkynetVS-Profiles/lab/Default"
    env=dict(os.environ,LOCALAPPDATA=str(root),SKYNETVS_DIAGNOSTIC_SYNC="0")
    subprocess.run([exe,"--profile",profile,"--probe","reminder"],env=env,timeout=45,check=True)
    reminder=profile/"data/reminders.json"
    before=reminder.read_bytes()
    manager=subprocess.Popen([exe,"--profile",profile],env=env)
    proc=psutil.Process(manager.pid)
    digest=hashlib.sha256(package.read_bytes()).hexdigest()
    api=ctypes.windll.user32
    api.FindWindowW.restype=wintypes.HWND
    confirmations=[]
    def ready(previous=None,reply=None):
        deadline=time.monotonic()+80
        while time.monotonic()<deadline:
            hwnd=api.FindWindowW("#32770","Восстановление SkynetVS")
            pid=wintypes.DWORD()
            if hwnd:
                api.GetWindowThreadProcessId(wintypes.HWND(hwnd),ctypes.byref(pid))
                if pid.value==proc.pid and reply is not None:
                    api.PostMessageW(wintypes.HWND(hwnd),0x111,reply,0)
                    confirmations.append(reply)
                    reply=None
            for child in proc.children():
                try:
                    args=child.cmdline()
                    if "--desktop-worker" not in args or "--preflight" in args:
                        continue
                    link=Path(args[args.index("--desktop-worker")+1])
                    if link!=previous and (link/"ready").exists():
                        assert link.resolve().is_relative_to(root)
                        return link
                except psutil.NoSuchProcess:
                    pass
            time.sleep(.1)
        raise TimeoutError("No replacement worker")
    def request(link,kind):
        temp=link/"request.tmp"
        temp.write_text(json.dumps(dict(operation=kind,digest=digest if kind=="install" else None)),"ascii")
        os.replace(temp,link/"request.json")
    try:
        base=ready()
        store=base.parent
        cache=store.parent/"downloads"
        cache.mkdir(exist_ok=True)
        shutil.copyfile(package,cache/f"SkynetVS-0.6.3-{digest[:16]}.zip")
        request(base,"install")
        new=ready(base)
        active=lambda: json.loads((store/"active.json").read_bytes())["active"]
        assert active()==digest
        request(new,"rollback")
        back=ready(new,7)  # decline recovery if and only if a native fault occurred
        if confirmations:
            assert confirmations==[7] and active()==digest
            request(back,"rollback")
            back=ready(back,6)
        assert active()=="base" and reminder.read_bytes()==before
        (back/"stop").touch()
        assert manager.wait(30)==0
        events=[json.loads(line) for line in (store/"manager.jsonl").read_bytes().splitlines()]
        return dict(confirmations=confirmations,reminder_bytes_preserved=True,
                    final_active="base",events=[{k:v for k,v in row.items() if k!="pid"} for row in events])
    finally:
        if manager.poll() is None:
            manager.terminate()
            manager.wait(10)

if __name__=="__main__":
    exe,package,out=map(Path,sys.argv[1:])
    with tempfile.TemporaryDirectory() as name:
        result=exercise(exe.resolve(),package,Path(name))
    out.write_text(json.dumps(result,indent=2)+"\n","utf8")
