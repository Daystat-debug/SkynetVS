"""One owner-authorized live trial. Never started by the automated suite."""
import ctypes as c
from ctypes import wintypes as w
import hashlib
import json
import os
from pathlib import Path
import sys
import time

root = Path(__file__).resolve().parents[1]
stage = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(root/"src"),str(stage/"deps")]

from skynet import win32
from skynet.assets import Assets
from skynet.classifier import Classifier
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,LAB,token


def main():
    check(LAB in stage.parents and sys.argv[2:]==["--two-own-windows"],"scope")
    uid = token()[:12]
    assets = Assets(stage/"assets")
    port = Windows(assets,Understanding(Classifier(assets.get("nlu").read_bytes())),{})
    host = Host("desk-focus-"+uid,True,platform=port)
    client = Console(host)
    u = win32.u
    handles,rows,closed = [],[],[]
    def pump():
        stop = time.monotonic()+.35
        msg = w.MSG()
        while time.monotonic()<stop:
            while u.PeekMessageW(c.byref(msg),None,0,0,1):
                u.TranslateMessage(c.byref(msg))
                u.DispatchMessageW(c.byref(msg))
            time.sleep(.01)
    def owns(hwnd):
        pid = w.DWORD()
        return bool(u.GetWindowThreadProcessId(win32.PTR(hwnd),c.byref(pid)) and pid.value==os.getpid())
    def front(hwnd):
        return owns(hwnd) and u.GetForegroundWindow()==hwnd
    try:
        # Blank standard Win32 windows, no input fields, no access to the prior foreground.
        for x in (100,450):
            h = u.CreateWindowExW(0,"STATIC","",0x80800000,x,100,310,110,None,None,None,None)
            check(h and owns(h),"fixture")
            handles.append(h)
        targets = [win32.identity(h) for h in handles]
        check(targets[0]!=targets[1],"distinct")
        for i,h in enumerate(handles):
            port.target = targets[1-i]
            generation = port.generation
            u.ShowWindow(win32.PTR(h),5)
            granted = bool(u.SetForegroundWindow(win32.PTR(h)))
            pump()
            row = dict(input=("text","transcript")[i],requested=granted,front=front(h))
            rows.append(row)
            if not row["front"]:
                break
            if i:
                ticket = client.invoke("standby")
                q = client.invoke("final",ticket["id"],"скайнет какое окно активно")
                check(set(q)=={"text","review"},"preview")
                if not front(h):
                    client.invoke("cancel")
                    break
                result = client.invoke("review",q["review"])
            else:
                result = client.invoke("text","какое окно активно")
            row.update(status=result["status"],still_front=front(h),
                       matches=f"#{h:X}." in result.get("value",""),
                       selected=f"#{handles[1-i]:X}." in result.get("value",""),
                       unchanged=port.target==targets[1-i] and port.generation==generation)
            if not row["still_front"]:
                break
        journal = host.profile.db.execute("SELECT COUNT(*) FROM external").fetchone()[0]
    finally:
        for h in reversed(handles):
            if owns(h):
                u.DestroyWindow(win32.PTR(h))
            closed.append(not bool(u.IsWindow(win32.PTR(h))))
        host.close()
    sources = {n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in
               ["verification/focus_live.py"]+["src/skynet/"+n+".py" for n in
                 ("win32","native","host","interface","voice","language","responses")]}
    path = stage/("focus-"+uid+".json")
    with path.open("x",encoding="utf-8",newline="\n") as out:
        json.dump(dict(rows=rows,closed=closed,external=journal,sources=sources),out,indent=2)
        out.write("\n")
    print(path,rows,closed)


if __name__=="__main__":
    main()
