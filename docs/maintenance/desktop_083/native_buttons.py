"""Calibrate button positions on a separate worker; exercise fresh workers without UI Automation."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time

from installed import wait_worker
HERE=Path(__file__).resolve().parent
API=ctypes.windll.user32


def wait(fn, seconds=30):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        result=fn()
        if result:return result
        time.sleep(.1)
    raise TimeoutError(fn.__name__)


def hwnd_for(pid,title):
    found=[]
    @ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
    def visit(hwnd,_):
        p=wintypes.DWORD()
        API.GetWindowThreadProcessId(hwnd,ctypes.byref(p))
        if p.value==pid and API.IsWindowVisible(hwnd):
            t=ctypes.create_unicode_buffer(256)
            API.GetWindowTextW(hwnd,t,len(t))
            if t.value==title:found.append(hwnd)
        return True
    API.EnumWindows(visit,0)
    return found[0] if found else None


def point(hwnd,control):
    rect=control.rectangle()
    p=wintypes.POINT((rect.left+rect.right)//2,(rect.top+rect.bottom)//2)
    if not API.ScreenToClient(hwnd,ctypes.byref(p)):raise ctypes.WinError()
    return [p.x,p.y]


def click(hwnd,xy):
    r=wintypes.RECT()
    if not API.GetClientRect(hwnd,ctypes.byref(r)) or not (0<xy[0]<r.right and 0<xy[1]<r.bottom):
        raise ValueError("Invalid owned-window point")
    where=xy[0]|(xy[1]<<16)
    for msg,button in ((0x200,0),(0x201,1),(0x202,0)):
        if not API.PostMessageW(hwnd,msg,button,where):raise ctypes.WinError()
        time.sleep(.06)


def exercise(mode,stand,measured,root,coords,report):
    API.SetProcessDPIAware()
    if root.exists():raise FileExistsError(root)
    root.mkdir()
    os.environ["LOCALAPPDATA"]=str(root)
    sys.path.insert(0,str(stand/"manager"))
    from modules.desktop_slots import Slots
    sys.path.insert(0,str(HERE.parents[2]/"server/desktop_updates"))
    from serve import CatalogServer, Handler
    host=stand/"manager-build/dist/SkynetVS/SkynetVS.exe"
    profile=root/"SkynetVS-Profiles/lab/qa"
    slots=Slots(host,profile,"lab")
    source=next((measured/"SkynetVS-Packages/lab").glob("*/active.json"))
    previous=json.loads(source.read_bytes())["active"]
    old=source.parent/previous[:20]
    assert json.loads((old/"app/_internal/desktop-build.json").read_bytes())["version"]=="Desktop Preview 0.6.3"
    shutil.copytree(old,slots.root/previous[:20])
    slots.commit(previous,"base")
    slots.resolve(previous)
    requests=[]
    class Feed(Handler):
        def do_GET(self):
            requests.append(self.path)
            super().do_GET()
    server=CatalogServer(("127.0.0.1",41863),Feed)
    server.catalog=measured/"catalog"
    thread=threading.Thread(target=server.serve_forever)
    thread.start()
    recovery=mode.startswith("recover-")
    calibration=mode.endswith("calibrate")
    env=dict(os.environ,SKYNETVS_DIAGNOSTIC_SYNC="0")
    def recover():
        process=subprocess.Popen([host,"--profile",profile,"--update-lab","--recover-base"],env=env)
        box=wait(lambda:hwnd_for(process.pid,"Восстановление SkynetVS"),15)
        assert API.PostMessageW(box,0x111,6,0)
        return process
    manager=None
    link=None
    record={}
    try:
        if recovery:
            subprocess.run([host,"--profile",profile,"--probe","reminder"],env=env,timeout=60,check=True)
            reminder=profile/"data/reminders.json"
            original=reminder.read_bytes()
            settings=profile/"desktop-voice.json"
            explicit=b'{"voice":"pavel","speed":110,"volume":64}'
            settings.write_bytes(explicit)
            manager=recover()
        else:
            manager=subprocess.Popen([host,"--profile",profile,"--update-lab"],env=env)
        child,link=wait_worker(manager,root)
        handle=wait(lambda: hwnd_for(child.pid,"SkynetVS Desktop"))
        if recovery:
            assert slots.state()["active"]=="base" and Path(child.exe())==host
        if calibration:
            sys.path.insert(0,str(HERE.parent/"desktop_04"))
            from gui_driver import desktop
            win=desktop.window(child)
            c={}
            for name in ("Проверить обновления","Скачать пакет","Установить обновление"):
                btn=win.child_window(title=name,control_type="Button")
                btn.wait("visible enabled",timeout=60)
                c[name]=point(handle,btn)
                btn.invoke()
            dialog=wait(lambda:hwnd_for(child.pid,"Установка обновления"))
            box=desktop.UI.window(handle=dialog)
            c["Установить"]=point(dialog,box.child_window(title="Установить",control_type="Button"))
            box.child_window(title="Отмена",control_type="Button").invoke()
            coords.write_text(json.dumps(c,ensure_ascii=False),"utf8")
        else:
            c=json.loads(coords.read_bytes())
            click(handle,c["Проверить обновления"])
            wait(lambda:requests)
            time.sleep(.6)
            click(handle,c["Скачать пакет"])
            wait(lambda:any(p.endswith(".zip") for p in requests))
            wait(lambda:list((slots.root.parent/"downloads").glob("*.zip")),60)
            time.sleep(.8)
            click(handle,c["Установить обновление"])
            dialog=wait(lambda:hwnd_for(child.pid,"Установка обновления"),10)
            click(dialog,c["Установить"])
            worker,new=wait_worker(manager,root,link)
            link=new
            state=slots.state()
            ver=json.loads((Path(worker.exe()).parent/"_internal/desktop-build.json").read_bytes())["version"]
            record=dict(activated=ver=="Desktop Preview 0.8.3",version_after=ver,
                        active=state["active"],previous=state["previous"],normal_window_controls=True,
                        automation_provider_loaded_by_driver=False,requests=requests)
        (link/"stop").touch()
        manager.wait(15)
        if recovery and not calibration:
            assert record["activated"] and record["previous"]=="base"
            manager=subprocess.Popen([host,"--profile",profile,"--update-lab"],env=env)
            child,link=wait_worker(manager,root)
            assert Path(child.exe()).parent.name=="app" and slots.state()["active"]==record["active"]
            assert settings.read_bytes()==explicit and reminder.read_bytes()==original
            (link/"stop").touch()
            assert manager.wait(15)==0
            manager=recover()
            child,link=wait_worker(manager,root)
            assert settings.read_bytes()==explicit and reminder.read_bytes()==original
            assert Path(child.exe())==host and slots.state()["active"]=="base"
            (link/"stop").touch()
            assert manager.wait(15)==0
            record.update(restarted=True,rollback="0.6.2",reminder_unchanged=True,voice_unchanged=True)
    finally:
        if manager and manager.poll() is None and link:
            (link/"stop").touch()
            manager.wait(20)
        server.shutdown()
        thread.join()
        server.server_close()
        if not calibration:
            log=slots.root/"manager.jsonl"
            record["events"]=[{k:v for k,v in json.loads(l).items() if k!="pid"} for l in log.read_bytes().splitlines()]
            report.write_text(json.dumps(record,indent=2)+"\n","utf8")

if __name__=="__main__":
    exercise(sys.argv[1],*(Path(x).resolve() for x in sys.argv[2:]))
