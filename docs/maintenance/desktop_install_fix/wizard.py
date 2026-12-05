"""Run an explicitly authorized per-user Lab MSI transaction in an interactive session."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time

from pywinauto import Desktop
import psutil

def wait(fn, timeout=100):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        value=fn()
        if value:
            return value
        time.sleep(.2)
    raise RuntimeError(f"Timed out: {fn}")

def wizard(msi, target, logfile):
    if any(p.info["name"]=="SkynetVS.exe" for p in psutil.process_iter(["name"])):
        raise RuntimeError("Close Desktop before its installer runs")
    ui=Desktop(backend="uia")
    runner=subprocess.Popen(["msiexec.exe","/i",msi,"/L*v",logfile,"/norestart"])
    def window():
        for w in ui.windows(title="SkynetVS Desktop Lab"):
            if psutil.Process(w.process_id()).name().lower()=="msiexec.exe":
                return w
    def control(kind,label=None):
        w=window()
        if w:
            return next((c for c in w.descendants(control_type=kind)
                         if c.is_visible() and (label is None or c.window_text().replace("&","")==label)),None)
    edit=wait(lambda:control("Edit"))
    initial=edit.get_value()
    edit.set_focus()
    edit.type_keys("^a")
    edit.type_keys(str(target),with_spaces=True)
    edit.type_keys("{TAB}")
    assert Path(edit.get_value()) == target
    wait(lambda:control("Button","Установить")).invoke()
    launch=wait(lambda:control("Button","Запустить SkynetVS"))
    finish=" ".join(x.window_text() for x in window().descendants(control_type="Text"))
    assert str(target).lower() in finish.lower(), finish
    launch.invoke()
    assert runner.wait(30)==0
    return dict(default_was_offered=bool(initial),custom_path_shown=True,finish_launch_clicked=True,msi_exit=0)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for arg in ("msi","target","log","result"):
        p.add_argument(arg,type=Path)
    a=p.parse_args()
    a.result.write_text(json.dumps(wizard(a.msi,a.target,a.log),indent=2)+"\n","utf8")
