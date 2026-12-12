"""Real Win32 Edit and PrintWindow on our process only. No global input or display capture."""
import ctypes as c
import json
from pathlib import Path
import sys
import os

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage
from skynet import win32
from skynet.assets import Assets
from skynet.classifier import Classifier
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,LAB


def main():
    directory = Path(sys.argv[1]).resolve()
    check(directory.is_relative_to(LAB) and sys.argv[3]=="--own-window","lab")
    app = QApplication([])
    assets = Assets(directory/"assets")
    port = Windows(assets,Understanding(Classifier(assets.get("nlu").read_bytes())),dict(network=False))
    h = Host(sys.argv[2],True,platform=port)
    client = Console(h)
    u = win32.u
    hwnd = u.CreateWindowExW(0,"EDIT","",0x80000000|0x0004|0x0040|0x1000,0,0,420,120,
                             None,None,None,None)
    check(hwnd,"own edit")
    port.target = win32.identity(hwnd)
    check(port.target[1]==os.getpid(),"own")
    trace = []
    try:
        for text,expected in [("включи диктовку",""),("Проверка","Проверка"),("нажми таб","Проверка\t"),
                              ("сотри последний символ","Проверка"),("нажми энтер","Проверка\r\n"),
                              ("выключи диктовку","Проверка\r\n"),("сделай скриншот","Проверка\r\n")]:
            p = client.invoke("text",text)
            r = client.invoke("approve",p["nonce"]) if p["status"]=="ASK" else p
            actual = win32.editor(port.target)[0]
            print(text,r["status"],r.get("code"),repr(actual))
            check(r["status"]=="SUCCEEDED" and actual==expected,"readback")
            trace.append(dict(command=text,skill=r["skill"],status=r["status"],readback=actual))
        png, = h.profile.path.glob("*.png")
        image = QImage(str(png))
        check(not image.isNull() and image.width()==420 and image.height()==120 and
              len({image.pixel(x,y) for y in range(40) for x in range(160)})>1,"blank capture")
        trace[-1].update(dimensions=[image.width(),image.height()])
        p = client.invoke("text","закрой окно")
        r = client.invoke("approve",p["nonce"])
        check(not u.IsWindow(c.c_void_p(hwnd)) and r["status"]=="SUCCEEDED","close")
        trace.append(dict(command="закрой окно",status=r["status"],exists=False))
        with (directory/(sys.argv[2]+".json")).open("x",encoding="utf-8") as f:
            json.dump(trace,f,ensure_ascii=False,indent=2)
    finally:
        if u.IsWindow(c.c_void_p(hwnd)):
            u.DestroyWindow(c.c_void_p(hwnd))
        h.close()


if __name__=="__main__":
    main()
