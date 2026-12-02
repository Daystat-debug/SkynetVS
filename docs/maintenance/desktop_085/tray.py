"""Addresses the QA worker's registered Qt tray HWND by PID, even with other Lab profiles running."""
import ctypes as c
from ctypes import wintypes as W
import json, os, subprocess, sys
from pathlib import Path
import psutil, win32gui, win32process
from screen_test import UI,wait

class IconID(c.Structure):
    _fields_=[("cbSize",W.DWORD),("hWnd",W.HWND),("uID",W.UINT),("guid",c.c_byte*16)]

def run(exe,root,out):
    root.mkdir(exist_ok=False,parents=True)
    profile=root/"SkynetVS-Profiles/lab/tray"
    profile.mkdir(parents=True)
    proc=subprocess.Popen([exe,"--profile",profile,"--probe","gui"],env=dict(os.environ,LOCALAPPDATA=str(root)))
    worker=wait(lambda:next(iter(psutil.Process(proc.pid).children()),None))
    try:
        home=UI.window(process=worker.pid,title="SkynetVS Desktop")
        home.child_window(title="Готов к команде").wait("visible",timeout=40)
        icons=[]
        def visit(hwnd,_):
            if win32process.GetWindowThreadProcessId(hwnd)[1]==worker.pid and "TrayIconMessageWindowClass" in win32gui.GetClassName(hwnd):
                icons.append(hwnd)
        win32gui.EnumWindows(visit,None)
        assert len(icons)==1,icons
        icon=IconID(c.sizeof(IconID),icons[0],0)
        rect=W.RECT()
        hr=c.windll.shell32.Shell_NotifyIconGetRect(c.byref(icon),c.byref(rect))
        assert hr>=0,hr
        # Same notification as Explorer; target only this registered icon.
        def notify(message):
            x,y=win32gui.GetCursorPos()
            win32gui.PostMessage(icons[0],0x8000+101,(x&65535)|((y&65535)<<16),message)
        def menu(label):
            notify(0x007b)
            def items():
                tops=UI.windows(process=worker.pid)
                for top in tops:
                    entries=list(top.descendants(control_type="MenuItem"))
                    if [item.window_text() for item in entries]==["Раскрыть","Выйти"]:
                        return entries
                return None
            try:
                entries=wait(items,7)
            except AssertionError:
                print([(top.class_name(),top.window_text(),[(c.window_text(),c.element_info.control_type) for c in top.children()]) for top in UI.windows(process=worker.pid)],flush=True)
                raise
            next(i for i in entries if i.window_text()==label).click_input()
        hwnd=home.handle
        for action in ("double_click","menu_open"):
            home.child_window(title="Закрыть",control_type="Button").invoke()
            wait(lambda:not win32gui.IsWindowVisible(hwnd))
            if action=="double_click":
                notify(0x0203)
            else:
                menu("Раскрыть")
            wait(lambda:win32gui.IsWindowVisible(hwnd))
        menu("Выйти")
        assert proc.wait(12)==0 and not worker.is_running()
        out.write_text(json.dumps(dict(shell_icon_registered=True,shell_hresult=hr,qt_native_notification=True,
            double_click_revealed=True,menu_revealed=True,menu_exit=True,manager_code=proc.returncode),indent=2),"utf8")
    finally:
        if proc.poll() is None and worker.is_running():
            args=worker.cmdline()
            link=Path(args[args.index("--desktop-worker")+1])
            assert link.resolve().is_relative_to(root.resolve())
            (link/"stop").touch()
            proc.wait(12)
if __name__=="__main__":
    sys.exit(run(*[Path(s).resolve() for s in sys.argv[1:]]))