"""Opt-in only. One offscreen child, synthetic WAVs, no microphone or speaker."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/name) for name in ("src","ops","verification")]
os.environ["QT_QPA_PLATFORM"]="offscreen"
from media import compile_cpp
from dictation import drive,sample
from PySide6.QtWidgets import QApplication
from skynet import win32
from skynet.assets import Assets,sha
from skynet.classifier import Classifier
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,LAB,token


def exercise(view,child,report):
    pid,root,*handles = map(int,child.stdout.readline().split())
    check(pid==child.pid and pid!=os.getpid() and len(handles)==2,"fixture")
    target = win32.identity(root)
    check(child.poll() is None and target[1]==pid and target[3]=="SkynetVS_Editor_Trial","identity")
    expected = [["",0,0],["",0,0]]
    def snapshot():
        check(child.poll() is None and win32.same(target) and win32.u.GetForegroundWindow()!=root,"child")
        data = []
        for i in range(2):
            check(win32.msg(target,0x800a,i)==1,"field report")
            a,b,n,text = child.stdout.readline().split()
            check(text.endswith(b".") and len(text)==int(n)*4+1,"encoding")
            raw = bytes.fromhex(text[:-1].decode("ascii")).decode("utf-16-be")
            data.append([raw.replace("\r\n","\r") if i else raw,int(a),int(b)])
        return data
    c,h,port = view.client,view.host,view.port
    try:
        check(snapshot()==expected,"empty")
        view.targets.addItem("Не выбрано",None)
        view.targets.addItem("Только стенд",target)
        view.targets.setCurrentIndex(1)
        fields = [view.fields.itemData(i) for i in (1,2)]
        check(view.fields.count()==3 and port.target==target and {f[0] for f in fields}==set(handles)
              and all(f[1]==pid and win32.same(f) for f in fields),"own fields")
        view.text.setText("черновик")
        for i,handle in enumerate(handles):
            field = next(f for f in fields if f[0]==handle)
            check(field[3].lower()==("edit","richedit50w")[i],"field class")
            view.fields.setCurrentIndex(1+fields.index(field))
            check(port.field==field,"selection")
            q = c.invoke("text","включи диктовку")
            check(q.get("code")=="windows" and q["preview"]["skill"]=="DICTATION_MODE_ON" and
                  c.invoke("approve",q["nonce"])["status"]=="SUCCEEDED" and h.dictating(),"mode")
            check(snapshot()==expected,"early write")
            line = "Доброе утро!"
            new = line+("\r" if i else "\r\n")
            for j,skill,value,want,allow in [
                    (0,"APPEND_DRAFT",line,"",False),(0,"APPEND_DRAFT",line,line,True),
                    (1,"PRESS_ENTER",None,new,True),(2,"PRESS_TAB",None,new+"\t",True),
                    (3,"APPEND_DRAFT","выключи диктовку",new+"\tвыключи диктовку",True),
                    (3,"DICTATION_MODE_OFF",None,new+"\tвыключи диктовку",True)]:
                raw = report["samples"][i][j][2]
                permits = []
                def confirm(text):
                    event,intent,_,_,_ = h.pending[3]
                    check(port.field==field and port.target==target and win32.same(field) and
                          snapshot()==expected and h.dictating() and intent.skill==skill and skill in text
                          and intent.value==(value or ""),"consent")
                    permits.append(h.pending[0])
                    return allow
                view.confirm = confirm
                observed = drive(view,raw,skill,value)
                end = len(want.encode("utf-16-le"))//2
                expected[i] = [want,end,end]
                actual = snapshot()
                check(len(permits)==1 and actual==expected and view.text.text()=="черновик" and
                      h.dictating()==(skill!="DICTATION_MODE_OFF"),"result")
                replay = c.invoke("approve",permits[0])["status"]
                check(replay=="DENIED" and snapshot()==expected,"permit replay")
                report["rows"].append([i,j,observed,skill,allow,actual,replay])
        report["journal"] = [list(row) for row in h.profile.db.execute(
            "SELECT skill,state FROM external ORDER BY rowid")]
        check(report["journal"]==[[skill,"SUCCEEDED"] for i in range(2) for skill in
              ["DICTATION_MODE_ON","APPEND_DRAFT","PRESS_ENTER","PRESS_TAB","APPEND_DRAFT","DICTATION_MODE_OFF"]],
              "journal")
    finally:
        if child.poll() is None and win32.same(target):
            win32.msg(target,16)
        report["exit"] = child.wait(timeout=48)
        report["destroyed"] = [not win32.u.IsWindow(win32.PTR(x)) for x in (root,*handles)]


def main():
    stand = Path(sys.argv[1]).resolve()
    check(LAB in stand.parents and sys.argv[2:]==["--own-child-fields"],"scope")
    source = ROOT/"verification/editor_fixture.cpp"
    report = dict(source=sha(source),driver=sha(Path(__file__)),trial=sha(ROOT/"verification/dictation.py"),
                  samples=[],rows=[],complete=False)
    dest = stand/("dictation-live-"+token()[:12]+".json")
    app = QApplication([])
    assets = Assets(stand/"assets")
    port = Windows(assets,Understanding(Classifier(assets.get("nlu").read_bytes())),DEFAULTS.copy())
    h = Host("desk-live-"+token(),True,platform=port)
    view = Desktop(Console(h),True)
    try:
        view.poller.stop()
        view.show()
        app.processEvents()
        view.speech.load("small")
        for voice in ("irina","pavel"):
            waves = []
            for word in ("доброе утро","ввод","вставь таб","выключи режим диктовки"):
                raw,digest = sample(view.speech,word,voice,False)
                check(type(raw) is str and raw,"missing transcript")
                waves.append([voice,word,raw,digest])
            report["samples"].append(waves)
        with tempfile.TemporaryDirectory(dir=stand) as work:
            exe = compile_cpp(source,Path(work))
            report["binary"] = sha(exe)
            with subprocess.Popen([str(exe)],cwd=work,stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW) as child:
                exercise(view,child,report)
        check(report["exit"]==0 and all(report["destroyed"]),"cleanup")
        report["complete"] = True
    finally:
        view.exit()
        app.processEvents()
        h.close()
        report["qt_closed"] = not view.isVisible()
        with dest.open("x",encoding="utf-8",newline="\n") as f:
            json.dump(report,f,indent=2,ensure_ascii=False)
            f.write("\n")
        print(dest,report["complete"],report.get("destroyed"),report["qt_closed"])


if __name__=="__main__":
    main()
