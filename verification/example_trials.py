"""Only synthetic local phrases, offscreen dialogs and disposable profiles on D:."""
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication,QDialog,QListWidget,QMessageBox,QPushButton

from skynet.classifier import Classifier
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,token
from skynet.voice import Endpoint

BASE = "2282dd5c90533a34197edb5ecef5f2bf46940129"
OLD = "069cee293c37faeda4fa42c37f3ef8ba0aa9b9ba"
TEXT = "доброе утро"

# Only these verified historical files and a disposable inbox enter the child.
LEGACY = """
import sys,json
from pathlib import Path
directory = Path(sys.argv[1])
sys.path.insert(0,str(directory))
from modules.learning.confirmed_voice_learning import ConfirmedVoiceLearning
from modules.learning.voice_learning_labeled_store import ConfirmedLearningOutbox
data = directory/'data'
corpus = json.loads((data/'intents.json').read_bytes())
allowed = frozenset({'GREET'})
teacher = ConfirmedVoiceLearning(data=corpus,operator_allowed_intents=allowed)
store = ConfirmedLearningOutbox(data_dir=data,allowed_intents=allowed)
out = data/'inbox_labeled.jsonl'
events = []
for answer in ('нет','да','да'):
    events.extend([teacher.arm('GREET').code,teacher.on_transcript('доброе утро').code])
    r = teacher.on_transcript(answer)
    events.append(r.code)
    if r.row:
        events.append(store(r.row))
    elif out.exists():
        raise AssertionError('cancel')
[row] = [json.loads(s) for s in out.read_text('utf8').splitlines()]
print(json.dumps(dict(events=events,label=row['label'],source=row['source'],text=row['text'])))
"""


def legacy(directory):
    pins = {"data/intents.json":"b1e5bf8e7d29ed58a3f9d27dfcc09b20e4f072b62f5a3b67595509936effe413",
            "modules/learning/intent_examples.py":"6ba2185e59f268f3aeeb490163a0313990ec826d6b101f2be9982557c37362d2",
            "modules/learning/confirmed_voice_learning.py":"0b7d9f3da4edd91fdc890a861cf3b9d13713fbb0d95b0e523779938e4fc47ea3",
            "modules/learning/voice_learning_labeled_store.py":"61cd3cf0f958f70269a5cf23ff1f923a975978256c4ba7b864d7e2bab3808342"}
    with tempfile.TemporaryDirectory(dir=directory) as work:
        for name,expected in pins.items():
            raw = subprocess.check_output(["git","show",OLD+":"+name])
            check(sha256(raw).hexdigest()==expected,"historical input")
            target = Path(work)/name
            target.parent.mkdir(exist_ok=True,parents=True)
            target.write_bytes(raw)
        return json.loads(subprocess.check_output([sys.executable,"-I","-S","-B","-X","utf8","-c",
                                                   LEGACY,work],timeout=10))


def trial(app,assets):
    model = Classifier(assets.get("nlu").read_bytes())
    port = Windows(assets,Understanding(model),DEFAULTS.copy())
    h = Host("desk-example-ui-"+token(),True,platform=port)
    c = Console(h)
    view = Desktop(c,True)
    messages,inputs,answers = [],[],[]
    view.speech.hear = lambda opts,cancel:inputs.append([opts["network"],opts["finish_phrase"]]) or TEXT
    view.show()
    view.poller.stop()
    app.processEvents()
    timer = QTimer(view)
    expected = []
    def tick():
        dialog = QApplication.activeModalWidget()
        if not dialog:
            return
        if not expected:
            messages.append("unexpected")
            dialog.reject()
            return
        kind,yes = expected.pop(0)
        if isinstance(dialog,QMessageBox):
            if kind=="accept" and "режим обучения" in dialog.text():
                messages.append(kind)
                next(b for b in dialog.buttons() if b.text()=="Принять").click()
                return
            match = kind in dialog.text() and dialog.defaultButton()==dialog.button(QMessageBox.No)
            messages.append(kind if match else "unexpected")
            dialog.button(QMessageBox.Yes if yes and match else QMessageBox.No).click()
        elif isinstance(dialog,QDialog):
            entries = dialog.findChild(QListWidget)
            action = next((b for b in dialog.findChildren(QPushButton) if b.text()==kind),None)
            if not entries or not action or action.isEnabled() or entries.count()!=1 or entries.item(0).text()!=TEXT:
                messages.append("wrong selection")
                dialog.reject()
                return
            messages.append(kind)
            entries.setCurrentRow(0)
            action.click()
        else:
            dialog.reject()
    timer.timeout.connect(tick)
    timer.start(10)
    def finish():
        end = time.monotonic()+5
        while view.worker and time.monotonic()<end:
            app.processEvents()
            time.sleep(.005)
        check(not view.worker and "unexpected" not in messages and not h.pending,"Qt prompt")
    try:
        view.phrase.setText("занято владельцем")
        key = c.voice.arm()
        proposal = c.voice.endpoint(key,Endpoint("скайнет режим обучения",time.monotonic(),1.5))
        expected.extend([("accept",True),("START_LEARNING",True),("один голосовой ввод",True),
                         ("Сохранить этот голосовой пример",False)])
        view.accept_transcript(proposal)
        finish()
        check(view.stack.currentIndex()==2 and not h.personal(TEXT).ids,"page")
        if inputs:
            check(not expected and not h.memory.examples.rows(h.context),"declined")
            expected.append(("один голосовой ввод",False))
            view.add_example.click()
            check(len(inputs)==1,"permission")
            for action,prompt in (("Удалить","Удалить пример"),("В личные фразы","Перенести пример")):
                expected.extend([("один голосовой ввод",True),("Сохранить этот голосовой пример",True)])
                view.add_example.click()
                finish()
                [item] = h.memory.examples.rows(h.context)
                check(item.text==TEXT and not expected and not h.personal(TEXT).ids,"queued")
                for yes in (False,True):
                    expected.extend([(action,True),(prompt,yes)])
                    view.examples.click()
                    check(not expected and len(h.memory.examples.rows(h.context))==int(not yes),"consent")
                answers.append(c.invoke("text",TEXT)["status"])
            check(answers==["DENIED","ANSWER"] and len(inputs)==3,"activation")
        check(view.phrase.text()=="занято владельцем" and not view.worker and not view.standby,"occupied field")
        journal = [list(r) for r in h.profile.db.execute("SELECT skill,state FROM external")]
        check(journal==[["START_LEARNING","SUCCEEDED"]],"extra action")
        return dict(page=view.stack.currentIndex(),dialogs=messages,inputs=inputs,after=answers,
                    journal=journal,occupied=True)
    finally:
        timer.stop()
        view.exit()
        app.processEvents()
        h.close()


def submit(c,text=TEXT):
    key = c.voice.begin_sample(example=True)
    return c.voice.finish_sample(key,text,example=True)


def guards(assets):
    from concurrent.futures import ThreadPoolExecutor
    from skynet.voice import Disagreement,Readings
    from skynet.examples import Example
    now = [1000]
    port = Windows(assets,Understanding(),DEFAULTS.copy())
    h = Host("desk-guard-"+token(),True,platform=port,clock=lambda:now[0])
    c = Console(h)
    v = c.voice
    rows = []
    def rejected(name,operation):
        try:
            r = operation()
            code = "discard" if r is None else r["code"] if r.get("status")=="DENIED" else None
        except ValueError as exc:
            code = str(exc)
        check(code and not h.pending,name)
        rows.append([name,code])
    try:
        cases = {"built_in":"режим обучения","corpus_only":"поприветствуй меня как лучшего друга",
                 "command":"поставь таймер на пять минут","capture":"запиши экран",
                 "search":"найди доброе утро","no":"нет","yes":"да","wake":"скайнет доброе утро",
                 "negation":"не доброе утро","choice":"вчера или завтра","newline":"доброе\nутро",
                 "too_long":"я "*61,"empty":"","partial":Readings(TEXT,(TEXT,)),"conflict":Disagreement(TEXT,"другое")}
        for name,text in cases.items():
            rejected(name,lambda:submit(c,text))
        for mode in ("timeout","session","device","generation","context","ordinary","cancel","stop"):
            key = v.begin_sample(example=mode!="ordinary")
            check(v.receive(key,"громче",final=True) is None and not v.accept_local(key),"command authority")
            if mode=="timeout":
                now[0] += 12
            elif mode=="session":
                h.cancel()
            elif mode=="device":
                v.device = "other"
            elif mode=="generation":
                port.generation += 1
            elif mode=="context":
                c.invoke("context","work")
                c.invoke("context","home")
            elif mode=="cancel":
                c.invoke("cancel")
            elif mode=="stop":
                v.reset()
            rejected(mode,lambda:v.finish_sample(key,TEXT,example=True))
        key = v.begin_sample(example=True)
        rejected("wrong purpose",lambda:v.finish_sample(key,TEXT))
        for case in ("decline","expired","switch","disable","spoken yes","speech as approval"):
            q = submit(c)
            check(not h.memory.examples.rows(h.context),"early save")
            if case=="expired":
                now[0] += 15
            elif case=="switch":
                c.invoke("context","work")
                c.invoke("context","home")
            elif case=="disable":
                c.invoke("disable","START_LEARNING")
            elif case=="spoken yes":
                w = c.invoke("listen")
                check("review" not in c.invoke("final",w["id"],"да"),"voice grant")
            elif case=="speech as approval":
                check(c.invoke("text","да",q["nonce"])["status"]=="DENIED","reply grant")
            else:
                c.invoke("cancel")
            rejected(case,lambda:c.invoke("approve",q["nonce"]))
            if case=="disable":
                rejected("disabled input",lambda:submit(c))
                c.invoke("enable","START_LEARNING")
        key = v.begin_sample(example=True)
        check(not v.finish_sample("wrong",TEXT,example=True),"ticket swap")
        q = v.finish_sample(key,TEXT,example=True)
        check(not v.finish_sample(key,TEXT,example=True),"duplicate sample")
        barrier = threading.Barrier(6)
        def confirm(_):
            barrier.wait(timeout=10)
            return c.invoke("approve",q["nonce"])["status"]
        with ThreadPoolExecutor(6) as pool:
            race = sorted(pool.map(confirm,range(6)))
        [item] = h.memory.examples.rows("home")
        check(race==["DENIED"]*5+["QUEUED"] and item.uid==key,"competing writers")
        rejected("duplicate",lambda:submit(c,"  ДОБРОЕ    УТРО "))
        rejected("label",lambda:c.invoke("use_example",replace(item,label="MUTE")))
        rejected("source",lambda:c.invoke("use_example",replace(item,origin="text")))
        rejected("unknown",lambda:c.invoke("withdraw_example",Example(token(),"home",TEXT)))
        c.invoke("context","work")
        rejected("different context",lambda:c.invoke("use_example",item))
        check(not h.memory.examples.rows("work"),"scope")
        c.invoke("context","home")
        q = c.invoke("use_example",item)
        now[0] += 15
        rejected("use timeout",lambda:c.invoke("approve",q["nonce"]))
        q = c.invoke("use_example",item)
        db = h.profile.db
        db.execute("UPDATE examples SET text='другой текст'")
        rejected("changed",lambda:c.invoke("approve",q["nonce"]))
        db.execute("UPDATE examples SET text=?",(TEXT,))
        proposal = c.invoke("teach","phrase",TEXT,"TIMER_STATUS")
        check(c.invoke("approve",proposal["nonce"])["status"]=="LEARNED","new binding")
        rejected("active conflict",lambda:c.invoke("use_example",item))
        c.invoke("disable","START_LEARNING")
        c.invoke("save")
        q = c.invoke("withdraw_example",item)
        check(c.invoke("approve",q["nonce"])["status"]=="WITHDRAWN","withdrawal")
        rejected("repeat withdrawal",lambda:c.invoke("approve",q["nonce"]))
        c.invoke("restore")
        check(not h.memory.examples.rows("home") and h.personal(TEXT).value=="TIMER_STATUS","withdrawal isolation")
        check(not db.execute("SELECT 1 FROM external").fetchone() and not h.world.notices(),"unintended action")
        return dict(denied=rows,race=race,retained="TIMER_STATUS",external=0)
    finally:
        h.close()


CUT = """
import sys,os
from pathlib import Path
sys.path[:0]=sys.argv[1:3]
from skynet.assets import Assets
from skynet.desk import DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check
from skynet.examples import Examples
assets = Assets(Path(sys.argv[2]).parent/'assets')
name,phase = sys.argv[3:]
h = Host(name,platform=Windows(assets,Understanding(),DEFAULTS.copy()))
c = Console(h)
[item] = h.memory.examples.rows("home")
q = c.invoke("use_example",item)
take = Examples.take
def cut(self,row):
    take(self,row)
    os._exit(81)
if phase=="between":
    Examples.take = cut
check(c.invoke("approve",q['nonce'])['status']=="LEARNED","activation")
os._exit(82)
"""


def crashes(assets,directory):
    observations = []
    for phase in ("between","committed"):
        name = "desk-lesson-"+token()
        def opened(create=False):
            return Host(name,create,platform=Windows(assets,Understanding(),DEFAULTS.copy()))
        h = opened(True)
        try:
            c = Console(h)
            q = submit(c)
            uid = c.invoke("approve",q["nonce"])["id"]
        finally:
            h.close()
        proc = subprocess.run([sys.executable,"-I","-B","-X","utf8","-c",CUT,
                               Path(__file__).resolve().parents[1]/"src",directory/"deps",name,phase],
                              creationflags=subprocess.CREATE_NO_WINDOW,timeout=25)
        h = opened()
        try:
            remaining = h.memory.examples.rows("home")
            check(all(item.uid==uid for item in remaining),"changed queue")
            c = Console(h)
            answer = c.invoke("text",TEXT)
            active = answer.get("evidence")== (uid,)
            observations.append([phase,proc.returncode,len(remaining),answer["status"],active])
            check(not h.pending and not h.profile.db.execute("SELECT 1 FROM external").fetchone(),"auto action")
        finally:
            h.close()
    check(observations==[["between",81,1,"DENIED",False],["committed",82,0,"ANSWER",True]],"interrupted promotion")
    return observations


def trials(app,assets,directory):
    from addresses import pinned_ui
    return dict(base=BASE,legacy=legacy(directory),previous=pinned_ui(directory,BASE,"examples"),
                current=trial(app,assets),guards=guards(assets),crashes=crashes(assets,directory))
