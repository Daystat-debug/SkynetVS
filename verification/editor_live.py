"""Only hidden Unicode controls owned by this process. No screen, keyboard or clipboard."""
import ctypes as c
import json
import os
from pathlib import Path
import sys

stage = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(Path(__file__).resolve().parents[1]/"src"),str(stage/"deps")]
os.environ["QT_QPA_PLATFORM"]="offscreen"

from PySide6.QtWidgets import QApplication
from skynet import win32 as win
from skynet.assets import Assets
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.voice import pcm
from skynet.profile import check,LAB,token


def main():
    check(LAB in stage.parents and sys.argv[2:]==["--own-hidden-fields"],"scope")
    lib = c.WinDLL("Msftedit.dll")
    app = QApplication([])
    port = Windows(Assets(stage/"assets"),Understanding(),DEFAULTS.copy())
    key = token()[:12]
    name = "desk-fields-"+key
    host = Host(name,True,platform=port)
    client = Console(host)
    view = Desktop(client,True)
    fields = []
    report = dict(rows=[],denials=[])
    u = win.u
    def create(cls,style):
        hwnd = u.CreateWindowExW(0,cls,"",0x80000000|style,0,0,420,120,None,None,None,None)
        check(hwnd,"create")
        fields.append(hwnd)
        field = win.identity(hwnd)
        check(field[1]==os.getpid() and not u.IsWindowVisible(win.PTR(hwnd)),"own hidden only")
        return field
    def denied(reason,r):
        check(r["status"]=="DENIED",reason)
        report["denials"].append([reason,r["code"]])
    def voice(text):
        w = client.invoke("standby")
        r = client.invoke("final",w["id"],text)
        check(r["text"]==text,"transcript")
        return r["review"]
    def action(text,skill,expected,spoken=False):
        before = win.editor(field)
        q = (client.invoke("review",voice(text)) if spoken else client.invoke("text",text))
        check(q.get("code")=="windows" and q["preview"]["skill"]==skill and
              win.editor(field)==before,"no early write")
        result = client.invoke("approve",q["nonce"])
        actual = win.editor(field)
        row = [field[3],text,"final" if spoken else "text",skill,result["status"],*actual]
        report["rows"].append(row)
        check(result["status"]=="SUCCEEDED" and actual[0]==expected,str(row))
        check(client.invoke("approve",q["nonce"])["status"]=="DENIED" and
              win.editor(field)==actual,"duplicate")
    try:
        view.show()
        app.processEvents()
        report["wav"] = []
        view.speech.load("small")
        for voice_name,words in (("irina","доброе утро"),("pavel","сегодня хорошая погода")):
            data = pcm(view.speech.render(words,voice_name))+bytes(32000)
            raw = view.speech.utterance(data[j:j+1600] for j in range(0,len(data),1600))
            check(bool(raw),"empty synthetic transcript")
            report["wav"].append([voice_name,words,raw,len(data)])
        denied("no field",client.invoke("text","включи диктовку"))
        for reason,style in (("password",0x20),("readonly",0x800),("disabled",0x08000000)):
            port.target = create("EDIT",style)
            denied(reason,client.invoke("text","включи диктовку"))
        view.targets.addItem("none",None)
        for cls in ("EDIT","RICHEDIT50W"):
            view.targets.addItem(cls,create(cls,0x1044))
        for index in (1,2):
            view.targets.setCurrentIndex(index)
            field = port.target
            check(field and port.field==field and view.fields.count()==2,"Qt field")
            info = client.invoke("text","какое окно активно")
            report.setdefault("window_info",[]).append(info["status"])
            check(info["status"]=="ANSWER" and field[4] in info["value"]
                  and f"#{field[0]:X}" in info["value"],"window info")
            newline = "\r\n" if index==1 else "\r"
            action("включи диктовку","DICTATION_MODE_ON","")
            view.send("сделай скриншот")
            check(not host.pending and not list(host.profile.path.glob("*.png")),"toolbar guard")
            action("Добрый","APPEND_DRAFT","Добрый",True)
            action("день","APPEND_DRAFT","Добрый день",True)
            action(",","APPEND_DRAFT","Добрый день,")
            action("новая строка","PRESS_ENTER","Добрый день,"+newline)
            action("нажми таб","PRESS_TAB","Добрый день,"+newline+"\t")
            action("🙂","APPEND_DRAFT","Добрый день,"+newline+"\t🙂")
            action("сотри последний символ","PRESS_BACKSPACE","Добрый день,"+newline+"\t")
            action("удали символ","PRESS_BACKSPACE","Добрый день,"+newline)
            action("удали символ","PRESS_BACKSPACE","Добрый день,")
            action("открой блокнот","APPEND_DRAFT","Добрый день, открой блокнот",True)
            win.msg(field,0xB1,0,win.PTR(win.editor(field)[2]))
            action("буквально выключи диктовку","APPEND_DRAFT","выключи диктовку")
            transcript = report["wav"][index-1][2]
            win.msg(field,0xB1,0,win.PTR(win.editor(field)[2]))
            action(transcript,"APPEND_DRAFT",transcript,True)
            win.msg(field,0xB1,0,win.PTR(win.editor(field)[2]))
            action("буквально выключи диктовку","APPEND_DRAFT","выключи диктовку")
            q = client.invoke("text","отмена")
            client.invoke("cancel")
            denied("cancel",client.invoke("approve",q["nonce"]))
            q = client.invoke("text","добавление")
            win.msg(field,0xB1,0,win.PTR(1))
            denied("selection",client.invoke("approve",q["nonce"]))
            action("выйди из режима диктовки","DICTATION_MODE_OFF","выключи диктовку",True)
            q = client.invoke("text","нажми таб")
            port.target = view.targets.itemData(3-index)
            port.target = field
            denied("target ABA",client.invoke("approve",q["nonce"]))
            action("включи диктовку","DICTATION_MODE_ON","выключи диктовку")
            review = voice("открой блокнот")
            view.fields.setCurrentIndex(0)
            denied("field changed",client.invoke("review",review))
            denied("explicit deselection",client.invoke("text","включи диктовку"))
            check(not host.dictating() and win.editor(field)[0]=="выключи диктовку","changed target")
        view.fields.setCurrentIndex(1)
        action("включи диктовку","DICTATION_MODE_ON","выключи диктовку")
        check(not port.uncertain() and not host.world.snapshot()[2]["dictation"],"state")
        report["journal"] = [list(r) for r in host.profile.db.execute(
            "SELECT skill,state FROM external ORDER BY rowid")]
        check(report["journal"]==[[r[3],r[4]] for r in report["rows"]],"only expected actions")
        view.exit()
        app.processEvents()
        host.close()
        host = Host(name,platform=port)
        report["reset"] = not host.dictating() and port.target is None
        check(report["reset"],"session")
    finally:
        view.exit()
        app.processEvents()
        host.close()
        for hwnd in fields:
            u.DestroyWindow(win.PTR(hwnd))
        report["closed"] = not view.isVisible() and all(not u.IsWindow(win.PTR(h)) for h in fields)
        check(report["closed"],"cleanup")
    dest = stage/("editor-"+key+".json")
    with dest.open("x",encoding="utf-8",newline="\n") as f:
        json.dump(report,f,indent=2,ensure_ascii=False)
    print(dest,len(report["rows"]),len(report["denials"]),report["closed"])


if __name__=="__main__":
    main()
