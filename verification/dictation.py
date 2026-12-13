"""Open two-voice pilot. Receipt comparisons use synthetic text and a synthetic field only."""
import json
import os
from pathlib import Path
import sys
import threading
from contextlib import contextmanager
from hashlib import sha256
from unittest.mock import patch

if __name__=="__main__":
    sys.path[:0] = [str(Path(__file__).resolve().parents[1]/"src"),str(Path(__file__).resolve().parent)]
    os.environ["QT_QPA_PLATFORM"]="offscreen"

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication,QComboBox,QLineEdit,QMessageBox,QPushButton
from skynet import win32
from skynet.assets import Assets
from skynet.classifier import Classifier
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import interpret_request,Understanding
from skynet.native import Windows
from skynet.profile import LAB,check,token
from skynet.voice import pcm,address,Readings

BASE = "84a19d90796722a84bea589e1b9da230b3b2c15d"
WORDS = ["громкость вверх","громкость вниз","включи звук","выключи звук","включи режим диктовки",
         "выключи режим диктовки","остановись","перестань слушать","ввод","вставь таб","начни трек заново","удали таймер"]
FIELD = [("ввод","PRESS_ENTER"),("вставь таб","PRESS_TAB"),("выключи режим диктовки","DICTATION_MODE_OFF"),
         ("новая строка","PRESS_ENTER"),("доброе утро","APPEND_DRAFT"),
         ("буквально выключи диктовку","APPEND_DRAFT"),("не выключи диктовку","APPEND_DRAFT")]


def sample(speech,word,voice,wake):
    wav = speech.render(word,voice,100)
    frames = pcm(wav)+bytes(48000)
    blocks = (frames[i:i+1600] for i in range(0,len(frames),1600))
    if wake:
        result = speech.addressed(blocks,threading.Event(),choices=True)
        heard = result.text if result else None
    else:
        heard = speech.utterance(blocks)
    return heard,sha256(wav).hexdigest()


def waves(view):
    s,c = view.speech,view.client
    s.load("small")
    commands,fields = [],[]
    for voice in ("irina","pavel"):
        for prefix in ("","не "):
            for source in WORDS:
                phrase = "скайнет "+prefix+source
                result,digest = sample(s,phrase,voice,True)
                text = (result.first if isinstance(result,Readings) else result) or ""
                status = "no_endpoint"
                if result:
                    draft = c.invoke("final",c.invoke("standby")["id"],result)
                    status = "review" if "review" in draft else draft["status"]
                    c.invoke("cancel")
                commands.append([voice,phrase,interpret_request(prefix+source).skill,text,
                                 interpret_request(address(text) or "").skill,status,digest])
        for source,skill in FIELD:
            raw,digest = sample(s,source,voice,False)
            check(type(raw) is str and raw,"field endpoint")
            fields.append([voice,source,skill,raw,digest])
    return commands,fields


def drive(view,raw,choice=None,value=None):
    """Only the human reviewer chooses an override. The caller owns effect consent."""
    c = view.client
    w = c.invoke("standby")
    proposal = c.invoke("final",w["id"],raw)
    observed = []
    def answer():
        box = QApplication.activeModalWidget()
        try:
            if isinstance(box,QMessageBox):
                observed.append(["generic",next(b.isEnabled() for b in box.buttons() if b.text()=="Исправить")])
                next(b for b in box.buttons() if b.text()=="Принять").click()
                return
            action = box.findChild(QComboBox)
            field = box.findChild(QLineEdit)
            buttons = {b.text():b for b in box.findChildren(QPushButton)}
            observed.append([action.currentData(),field.text(),buttons["Отмена"].isDefault()])
            if choice:
                action.setCurrentIndex(action.findData(choice))
            if value is not None:
                field.setText(value)
            check(buttons["Проверить действие"].isEnabled(),"unavailable")
            buttons["Проверить действие"].click()
        except Exception:
            observed.append("unexpected")
            if box:
                box.reject()
    QTimer.singleShot(0,answer)
    view.accept_transcript(proposal)
    check(len(observed)==1 and observed[0]!="unexpected" and not view.host.pending,"dialog")
    check(c.invoke("review",proposal["review"])["status"]=="DENIED","consumed")
    return observed[0]


def trial(app,assets,encoded):
    rows = json.loads(encoded)
    with session(app,assets) as view:
        view.text.setText("черновик")
        seen = []
        def decline(text):
            event,intent,_,_,_ = view.host.pending[3]
            seen.append([intent.skill,intent.value,event.expires-view.host.clock()])
            return False
        view.confirm = decline
        states = []
        for raw in rows:
            states.append(drive(view,raw))
        check(view.text.text()=="черновик" and len(seen)==len(rows),"composer")
        return dict(states=states,offers=seen)


def guards(view):
    c,h,port = view.client,view.host,view.port
    rows = []
    for case in ("cancel","device","mode","epoch","generation","expired","after_review","field_aba",
                 "other_skill","empty","mixed","newline","oversize","control","non_field","disabled"):
        port.dictation = port.binding()
        if case=="non_field":
            port.dictation = None
        text = "привет" if case=="non_field" else "замолчи" if case=="control" else "вот"
        w = c.invoke("standby")
        draft = c.invoke("final",w["id"],"скайнет "+text)
        if case=="cancel":
            c.invoke("cancel")
        if case=="device":
            c.voice.reset("other")
        if case=="mode":
            port.dictation = None
        if case=="epoch":
            h.cancel()
        if case=="generation":
            port.generation += 1
        if case=="expired":
            view.test_time[0] = w["expires"]
        if case=="disabled":
            h.profile.db.execute("INSERT INTO disabled(skill) VALUES('APPEND_DRAFT')")
        value = {"empty":"   ","newline":"a\nb","oversize":"а"*257}.get(case,"открой блокнот")
        skill = {"mixed":"PRESS_ENTER","other_skill":"OPEN_APP"}.get(case,"APPEND_DRAFT")
        result = c.invoke("review_field",draft["review"],skill,value)
        if case in ("after_review","field_aba"):
            check(result["until"]==w["expires"] and h.pending[3][0].id==w["id"],"identity")
            if case=="after_review":
                view.test_time[0] = w["expires"]
            else:
                port.choose_field(None)
                port.dictation = port.binding()
            result = c.invoke("approve",result["nonce"])
        check(result["status"]=="DENIED" and not h.pending and
              c.invoke("review",draft["review"])["status"]=="DENIED","guard "+case)
        rows.append([case,result["code"]])
    return rows


@contextmanager
def session(app,assets):
    port = Windows(assets,Understanding(Classifier(assets.get("nlu").read_bytes())),DEFAULTS.copy())
    now = [1767250800]
    h = Host("desk-dict-"+token(),True,platform=port,clock=lambda:now[0])
    view = Desktop(Console(h),True)
    view.test_time = now
    view.poller.stop()
    target = [0,1,1,"Edit"]
    try:
        view.show()
        with (patch.object(port,"binding",side_effect=lambda:[port.generation,[0],target,"fixture"]),
              patch.object(win32,"field_name",return_value="fixture"),
              patch.object(win32,"editor",return_value=("Я",1,1)),
              patch.object(win32,"insert") as writes,
              patch.object(win32.u,"GetWindowLongW",return_value=4)):
            port.dictation = port.binding()
            yield view
            check(not writes.called and not h.profile.db.execute("SELECT 1 FROM external").fetchone(),"dispatch")
    finally:
        view.exit()
        app.processEvents()
        h.close()


def run(stand,uid):
    from addresses import pinned_ui
    check(stand.resolve(strict=True)==stand and LAB in stand.parents,"stand")
    app = QApplication([])
    assets = Assets(stand/"assets")
    with session(app,assets) as view:
        view.port.dictation = None
        commands,fields = waves(view)
    raw = json.dumps([r[3] for r in fields])
    previous = pinned_ui(stand,BASE,"dictation",raw)
    current = trial(app,assets,raw)
    with session(app,assets) as view:
        view.text.setText("черновик")
        offers = []
        def decline(text):
            event,intent,_,_,_ = view.host.pending[3]
            offers.append([intent.skill,intent.value,event.expires-view.host.clock()])
            return False
        view.confirm = decline
        for voice,source,goal,heard,digest in fields:
            value = source.removeprefix("буквально ") if goal=="APPEND_DRAFT" else None
            drive(view,heard,goal,value)
        drive(view,"новая строка","APPEND_DRAFT","выключи диктовку")
        check(view.text.text()=="черновик" and view.host.dictating(),"preserve mode")
        denied = guards(view)
    data = dict(base=BASE,commands=commands,fields=fields,previous=previous,current=current,
                chosen=offers,guards=denied)
    dest = stand/("dictation-"+uid+".json")
    with dest.open("x",encoding="utf-8",newline="\n") as f:
        json.dump(data,f,ensure_ascii=False,indent=2)
        f.write("\n")
    print(dest)


if __name__=="__main__":
    run(Path(sys.argv[1]),sys.argv[2])
