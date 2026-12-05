"""Exercise and capture only windows belonging to this frozen worker."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import psutil
from PIL import Image
import win32gui,win32ui
import win32process
from pywinauto import Desktop
UI=Desktop(backend="uia")

def wait(fn,timeout=25):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        v=fn()
        if v:return v
        time.sleep(.1)
    raise AssertionError("timeout at "+str(fn.__code__.co_firstlineno))

def snap(window,path):
    hwnd=window.handle
    l,t,r,b=win32gui.GetWindowRect(hwnd)
    width,height=r-l,b-t
    dc=win32gui.GetWindowDC(hwnd)
    src=win32ui.CreateDCFromHandle(dc)
    mem=src.CreateCompatibleDC()
    bmp=win32ui.CreateBitmap()
    bmp.CreateCompatibleBitmap(src,width,height)
    mem.SelectObject(bmp)
    try:
        assert ctypes.windll.user32.PrintWindow(hwnd,mem.GetSafeHdc(),2)
        im=Image.frombytes("RGB",(width,height),bmp.GetBitmapBits(True),"raw","BGRX")
        assert len(im.getcolors(width*height))>40
        im.save(path)
    finally:
        mem.DeleteDC()
        src.DeleteDC()
        win32gui.ReleaseDC(hwnd,dc)
        win32gui.DeleteObject(bmp.GetHandle())
    return width,height

def run(exe,root,out):
    root.mkdir(exist_ok=False,parents=True)
    profile=root/"SkynetVS-Profiles/lab/qa"
    profile.mkdir(parents=True)
    report=[]
    for scale in ("1","1.25"):
        env=dict(os.environ,LOCALAPPDATA=str(root),QT_SCALE_FACTOR=str(float(scale)/1.25),SKYNETVS_DIAGNOSTIC_SYNC="0")
        manager=subprocess.Popen([exe,"--profile",profile,"--probe","gui"],env=env)
        worker=None
        try:
            worker=wait(lambda:next(iter(psutil.Process(manager.pid).children()),None))
            home=UI.window(process=worker.pid,title="SkynetVS Desktop")
            home.child_window(title="Готов к команде",control_type="Text").wait("visible",timeout=40)
            assert home.child_window(title="Скажите „Скайнет“").exists()
            # Target the fixed harmless greeting through the existing post-STT probe.
            offset=(profile/"data/logs/runtime.jsonl").stat().st_size
            (profile/"desktop-qa-step").write_text("1")
            wait(lambda:(profile/"desktop-qa-ack").exists())
            def returned():
                with (profile/"data/logs/runtime.jsonl").open("rb") as f:
                    f.seek(offset)
                    return b'COMMAND_RETURNED' in f.read()
            wait(returned,35)
            time.sleep(.4)
            before=snap(home,out/("home-"+scale+".png"))
            levels=[]
            for _ in range(10):
                for item in home.descendants(control_type="Text"):
                    if item.window_text().endswith("dBFS"):levels.append(item.window_text())
                time.sleep(.06)
            assert levels
            home.child_window(title="Приостановить",control_type="Button").invoke()
            home.child_window(title="На паузе").wait("visible",timeout=5)
            l,t,r,b=win32gui.GetWindowRect(home.handle)
            assert (r-l,b-t)==before,(r-l,b-t,before)
            assert abs(before[0]-520*float(scale))<=2,before
            home.child_window(title="Возобновить",control_type="Button").invoke()
            home.child_window(title="Настройки",control_type="Button").invoke()
            def settings_hwnd():
                handles=[]
                def visit(h,_):
                    if win32process.GetWindowThreadProcessId(h)[1]==worker.pid and win32gui.GetWindowText(h)=="Настройки SkynetVS" and win32gui.IsWindowVisible(h):
                        handles.append(h)
                win32gui.EnumWindows(visit,None)
                return next(iter(handles),None)
            dlg=UI.window(handle=wait(settings_hwnd))
            dlg.wait("visible",timeout=6)
            for tab,file in (("Голос и ввод","speech"),("Обновления","updates"),("Диагностика","diagnostics")):
                dlg.child_window(title=tab,control_type="TabItem").select()
                time.sleep(.3)
                size=snap(dlg,out/(file+"-"+scale+".png"))
            dlg.child_window(title="Голос и ввод",control_type="TabItem").select()
            dialog_hwnd=dlg.handle
            dlg.child_window(title="Большая").wrapper_object().iface_toggle.Toggle()
            dlg.child_window(title="Закрыть",control_type="Button").invoke()
            def find_button(title):
                for top in UI.windows(process=worker.pid):
                    for btn in top.descendants(title=title,control_type="Button"):
                        if btn.is_visible():return btn
            wait(lambda:find_button("Отменить изменения")).invoke()
            wait(lambda:not win32gui.IsWindowVisible(dialog_hwnd))
            assert not (profile/"desktop-input.json").exists() or not json.loads((profile/"desktop-input.json").read_bytes())["large"]
            if scale=="1":
                home.child_window(title="Настройки",control_type="Button").invoke()
                dlg=UI.window(handle=wait(settings_hwnd))
                for name,val in (("Скорость",115),("Громкость",65)):
                    dlg.child_window(title=name,control_type="Slider").wrapper_object().iface_range_value.SetValue(val)
                combo=dlg.child_window(title="Микрофон",control_type="ComboBox")
                combo.click_input()
                def microphone_item():
                    for top in UI.windows(process=worker.pid):
                        for item in top.descendants(control_type="ListItem"):
                            if " · " in item.window_text() and item.is_visible():
                                return item
                wait(microphone_item,6).click_input()
                dlg.child_window(title="Применить").invoke()
                wait(lambda:(profile/"desktop-voice.json").is_file())
                assert json.loads((profile/"desktop-voice.json").read_bytes())["volume"]==65
                saved=json.loads((profile/"desktop-input.json").read_bytes())
                assert saved["microphone"] and not saved["large"]
                dlg.child_window(title="Назад",control_type="Button").invoke()
            home_hwnd=home.handle
            home.child_window(title="Закрыть",control_type="Button").invoke()
            wait(lambda:not win32gui.IsWindowVisible(home_hwnd))
            assert subprocess.run([exe,"--profile",profile],env=env,timeout=10).returncode==0
            home.wait("visible",timeout=6)
            report.append(dict(scale=scale,home_px=before,settings_px=size,
                windows_dpi=ctypes.windll.user32.GetDpiForWindow(home.handle),observed_levels=sorted(set(levels)),
                settings=json.loads((profile/"desktop-voice.json").read_bytes()),close_reveal_same_pid=worker.is_running()))
            (out/"visual-tests.json").write_text(json.dumps(report,indent=2),"utf8")
        finally:
            if worker and worker.is_running():
                args=worker.cmdline()
                link=Path(args[args.index("--desktop-worker")+1])
                assert link.resolve().is_relative_to(root.resolve())
                (link/"stop").touch()
            if manager.wait(12)!=0:raise ValueError("Manager exit")

if __name__=="__main__":
    run(*[Path(x).resolve() for x in sys.argv[1:]])
