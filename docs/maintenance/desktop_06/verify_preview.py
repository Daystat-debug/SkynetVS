"""Exercise the actual Preview wizard and the standalone Lab catalog using separate paths."""
from pathlib import Path
import os
import json
import subprocess
import sys
import time
import urllib.request
import uuid
import ctypes

import psutil
from verify_installer import digest,wait,desktop,HERE


def check(kit,dist,workspace):
    workspace.mkdir(parents=True,exist_ok=False)
    local=Path(os.environ["LOCALAPPDATA"])
    app=local/"SkynetVS Desktop Preview"
    store=local/"SkynetVS-Packages/preview"
    shortcut=Path(os.environ["APPDATA"])/"Microsoft/Windows/Start Menu/Programs/SkynetVS Desktop Preview.lnk"
    profile=local/"SkynetVS-Profiles/preview"/("Acceptance-"+uuid.uuid4().hex)
    code="{"+str(uuid.uuid5(uuid.UUID("10b4286a-380b-404b-919e-1aeaae454ea6"),"preview/0.6.0")).upper()+"}"
    state=ctypes.windll.msi.MsiQueryProductStateW
    state.argtypes=[ctypes.c_wchar_p]
    if state(code)!=-1 or any(p.exists() for p in (app,store,shortcut,profile)):
        raise RuntimeError("Occupied Preview destination")
    if any((p.info["name"] or "").lower()=="skynetvs.exe" for p in psutil.process_iter(["name"])):
        raise RuntimeError("Close other Desktop instances before running UI acceptance")
    signed=json.loads((HERE/"delivery.json").read_bytes())
    msi=kit/"SkynetVS-Desktop-Preview-0.6.0-x64.msi"
    assert digest(msi)==signed["preview_msi_sha256"]
    win=Path(os.environ["SystemRoot"])
    env=dict(os.environ,PATH=str(win/"System32")+";"+str(win))
    for k in ("PYTHONHOME","PYTHONPATH","VIRTUAL_ENV"):
        env.pop(k,None)
    proc=subprocess.Popen([win/"System32/msiexec.exe","/i",msi,"/norestart","/L*v",workspace/"wizard.log"],env=env)
    def click(label):
        def match():
            for top in desktop.UI.windows(title="SkynetVS Desktop Preview"):
                if psutil.Process(top.process_id()).name().lower()=="msiexec.exe":
                    for b in top.descendants(control_type="Button"):
                        if b.window_text().replace("&","")==label and b.is_visible():
                            return b
        wait(match,90).invoke()
    click("Установить")
    click("Готово")
    assert proc.wait(40)==0 and state(code)==5 and shortcut.exists()
    assert {p.relative_to(dist):digest(p) for p in dist.rglob("*") if p.is_file()}=={
        p.relative_to(app):digest(p) for p in app.rglob("*") if p.is_file()}
    exe=app/"SkynetVS.exe"
    denied=subprocess.run([exe,"--update-lab","--probe","inspect","--profile",profile],env=env,timeout=20)
    assert denied.returncode!=0 and not profile.exists()
    manager=subprocess.Popen([exe,"--profile",profile],env=env)
    def ready():
        for child in psutil.Process(manager.pid).children():
            if desktop.window(child).child_window(title="Готов к команде",control_type="Text").exists(timeout=.2):
                return child
    child=wait(ready,60)
    assert Path(child.exe())==exe and profile.is_dir()
    desktop.tray_menu(child,"Выйти")
    assert manager.wait(30)==0
    data=profile/"data/logs/runtime.jsonl"
    before=digest(data)
    subprocess.run([win/"System32/msiexec.exe","/x",code,"/qn","/norestart","/L*v",workspace/"remove.log"],check=True,timeout=90)
    assert state(code)==-1 and not any(p.exists() for p in (app,shortcut,store)) and digest(data)==before
    server=kit/"LabServer/LocalCatalog.exe"
    assert digest(server)==signed["catalog_exe_sha256"]
    import socket
    with socket.socket() as guard:
        guard.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        guard.bind(("127.0.0.1",38742))
    # Start the delivered server with its fixed catalog, independent of Python on PATH.
    p=subprocess.Popen([server,"--catalog",kit/"LabServer/catalog"],env=env,creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        def reply():
            if p.poll() is not None:raise AssertionError("Catalog exited")
            try:
                with urllib.request.urlopen("http://127.0.0.1:38742/v1/lab/release.json",timeout=.4) as r:
                    return r.read()
            except OSError:return None
        assert wait(reply,15)==(HERE/"feeds/lab.json").read_bytes()
    finally:
        family=psutil.Process(p.pid).children(recursive=True) if p.poll() is None else []
        p.terminate();p.wait(10)
        for sub in family:
            if sub.is_running():sub.terminate()
        psutil.wait_procs(family,timeout=5)
    return dict(preview_wizard_install_and_finish=True,registered_for_current_user=True,
                preview_installed_files=len(list(p for p in dist.rglob("*") if p.is_file())),
                preview_ready_with_separate_profile=True,attempt_to_switch_channel_refused=True,
                removal_preserved_runtime_log=True,portable_lab_catalog_returned_exact_envelope=True)


if __name__=="__main__":
    kit,dist,work,out=(Path(p).resolve() for p in sys.argv[1:])
    out.write_text(json.dumps(check(kit,dist,work),indent=2)+"\n","utf8")
