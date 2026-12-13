"""Opt-in live trial. Only one no-activation child, two empty native fields and synthetic text."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"src"),str(ROOT/"ops")]
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from media import compile_cpp
from PySide6.QtWidgets import QApplication
from skynet import win32 as win
from skynet.assets import Assets,sha
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,LAB,token


def exercise(app,view,child,report):
    c = view.client
    port = view.port
    pid,root,*handles = map(int,child.stdout.readline().split())
    check(pid==child.pid and pid!=os.getpid() and len(handles)==2,"fixture")
    target = win.identity(root)
    check(child.poll() is None and target[1]==pid and target[3]=="SkynetVS_Editor_Trial","identity")
    expected = [["",0,0],["",0,0]]
    def snapshot():
        check(child.poll() is None and win.same(target) and win.u.GetForegroundWindow()!=root,"child")
        data = []
        for i in range(2):
            check(win.msg(target,0x800a,i)==1,"field report")
            a,b,n,text = child.stdout.readline().split()
            check(text.endswith(b".") and len(text)==int(n)*4+1,"encoding")
            raw = bytes.fromhex(text[:-1].decode("ascii")).decode("utf-16-be")
            data.append([raw.replace("\r\n","\r") if i else raw,int(a),int(b)])
        return data
    def denied(name,r):
        check(r["status"]=="DENIED" and snapshot()==expected,name)
        report["denials"].append([name,r["code"]])
    def offer(phrase,spoken=False):
        if not spoken:
            return c.invoke("text",phrase)
        ticket = c.invoke("standby")["id"]
        draft = c.invoke("final",ticket,phrase)
        check(draft["text"]==phrase and snapshot()==expected,"transcript")
        return c.invoke("review",draft["review"])
    def action(phrase,skill,text,spoken=False):
        ask = offer(phrase,spoken)
        check(ask.get("code")=="windows" and ask["preview"]["skill"]==skill and
              snapshot()==expected,"preview "+skill)
        r = c.invoke("approve",ask["nonce"])
        actual = snapshot()
        end = len(text.encode("utf-16-le"))//2
        expected[i] = [text,end,end]
        report["rows"].append([i,phrase,"final" if spoken else "text",skill,r["status"],actual])
        check(r["status"]=="SUCCEEDED" and actual==expected,"child mismatch "+skill)
        check(c.invoke("approve",ask["nonce"])["status"]=="DENIED" and snapshot()==expected,"replay")
        report["duplicates"] += 1
    try:
        check(snapshot()==expected,"initial state")
        view.targets.addItem("Не выбрано",None)
        view.targets.addItem("Окно стенда",target)
        view.targets.setCurrentIndex(1)
        check(view.fields.count()==3 and port.target==target and port.field is None,"explicit choice")
        fields = [view.fields.itemData(ix) for ix in (1,2)]
        check(all(f[1]==pid and win.same(f) for f in fields) and
              {f[0] for f in fields}==set(handles),"own fields")
        denied("ambiguous",offer("включи диктовку"))
        for i,handle in enumerate(handles):
            field = next(f for f in fields if f[0]==handle)
            check(field[3].lower()==("edit","richedit50w")[i],"field class")
            view.fields.setCurrentIndex(1+fields.index(field))
            check(port.field==field,"selection")
            line = "Добрый день,"
            new = line+("\r" if i else "\r\n")
            action("включи диктовку","DICTATION_MODE_ON","")
            action("Добрый","APPEND_DRAFT","Добрый",True)
            action("день","APPEND_DRAFT","Добрый день",True)
            action(",","APPEND_DRAFT",line)
            action("новая строка","PRESS_ENTER",new)
            action("нажми таб","PRESS_TAB",new+"\t")
            action("🙂","APPEND_DRAFT",new+"\t🙂")
            action("сотри последний символ","PRESS_BACKSPACE",new+"\t")
            action("удали символ","PRESS_BACKSPACE",new)
            action("удали символ","PRESS_BACKSPACE",line)
            action("открой блокнот","APPEND_DRAFT",line+" открой блокнот",True)
            q = offer("лишний текст")
            c.invoke("cancel")
            denied("cancel",c.invoke("approve",q["nonce"]))
            q = offer("добавление")
            win.msg(field,0xb1,0,win.PTR(expected[i][2]))
            expected[i][1] = 0
            denied("selection",c.invoke("approve",q["nonce"]))
            action("буквально выключи диктовку","APPEND_DRAFT","выключи диктовку")
            action("выйди из режима диктовки","DICTATION_MODE_OFF","выключи диктовку",True)
            q = offer("нажми таб")
            view.fields.setCurrentIndex(2-fields.index(field))
            view.fields.setCurrentIndex(1+fields.index(field))
            denied("field ABA",c.invoke("approve",q["nonce"]))
        report["journal"] = [list(row) for row in view.host.profile.db.execute(
            "SELECT skill,state FROM external ORDER BY rowid")]
        check(report["journal"]==[row[3:5] for row in report["rows"]] and not view.host.dictating(),"journal")
        report["complete"] = True
    finally:
        if child.poll() is None and win.same(target):
            win.msg(target,16)
        report["exit"] = child.wait(timeout=48)
        report["destroyed"] = [not win.u.IsWindow(win.PTR(h)) for h in (root,*handles)]


def main():
    stand = Path(sys.argv[1]).resolve()
    check(LAB in stand.parents and sys.argv[2:]==["--own-child-fields"],"explicit scope")
    source = ROOT/"verification/editor_fixture.cpp"
    uid = token()[:12]
    report = dict(source=sha(source),driver=sha(Path(__file__)),rows=[],denials=[],duplicates=0,complete=False)
    dest = stand/("child-fields-"+uid+".json")
    app = QApplication([])
    port = Windows(Assets(stand/"assets"),Understanding(),dict(DEFAULTS,spoken=False))
    h = Host("desk-ed-"+uid,True,platform=port)
    view = Desktop(Console(h),True)
    try:
        view.show()
        view.poller.stop()
        app.processEvents()
        with tempfile.TemporaryDirectory(dir=stand) as work:
            exe = compile_cpp(source,Path(work))
            report["binary"] = sha(exe)
            with subprocess.Popen([str(exe)],cwd=work,stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW) as child:
                exercise(app,view,child,report)
        check(report["exit"]==0 and all(report["destroyed"]),"cleanup")
    finally:
        view.exit()
        app.processEvents()
        h.close()
        report["qt_closed"] = not view.isVisible()
        with dest.open("x",encoding="utf-8",newline="\n") as f:
            json.dump(report,f,indent=2,ensure_ascii=False)
        print(dest,report["complete"],report.get("destroyed"),report["qt_closed"])


if __name__=="__main__":
    main()
