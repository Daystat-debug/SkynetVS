"""Exercise five Windows volume intents. The normal entry never opens a physical endpoint."""
from contextlib import contextmanager,closing
import json
from pathlib import Path
import sqlite3
import sys
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"src"),str(ROOT/"ops")]
from skynet import output,win32
from skynet.assets import Assets,sha
from skynet.classifier import Classifier
from skynet.desk import DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,token,LAB
from skynet.sound import Speech
from skynet.voice import pcm

# Before each step check the entire original routing and the previous readback.
STEPS = (("громкость девяносто девять","SET_VOLUME",99,False),
         ("выключи звук","MUTE",99,True),("включи звук","UNMUTE",99,False),
         ("тише","VOLUME_DOWN",98,False),("громче","VOLUME_UP",99,False),
         ("громкость сто","SET_VOLUME",100,False))


def waves(assets,voice):
    speech = Speech(assets)
    speech.load("small")
    rows = []
    for text,*_ in STEPS:
        wav = speech.render(text,voice)
        frames = pcm(wav)+bytes(48000)
        heard = speech.utterance((frames[i:i+1600] for i in range(0,len(frames),1600)),choices=True)
        check(heard==text,"unexpected transcript")
        from hashlib import sha256
        rows.append([voice,sha256(wav).hexdigest(),len(wav),heard])
    return rows


@contextmanager
def session(assets):
    model = Classifier(assets.get("nlu").read_bytes())
    port = Windows(assets,Understanding(model),dict(DEFAULTS,volume_step=1))
    h = Host("desk-level-"+token()[:16],True,platform=port)
    try:
        yield Console(h)
    finally:
        h.close()


def journal(db):
    return [list(row) for row in db.execute("SELECT skill,state FROM external ORDER BY rowid")]


class Output:
    """Independent read by endpoint id. No device names or ids leave the test."""
    def __init__(self):
        self.view = output.snapshot()
        self.key = self.view.defaults[1]
        self.device = self.view.device(self.key)

    def state(self):
        view = output.snapshot()
        check(view.defaults==self.view.defaults and view.device(self.key)==self.device,"roles changed")
        scalar,muted = output.level(self.key)
        check(0<=scalar<=1,"level range")
        return [scalar,muted]

    def expect(self,previous):
        check(self.state()==previous,"external change")

    def start(self,target):
        self.sent = target

    def recover(self):
        # Cleanup only on interruption and only while our last target is still observed.
        # This is not a retry of an assistant operation or a way to clear UNKNOWN.
        current = self.state()
        if current==[1.,False]:
            return
        check(hasattr(self,"sent") and abs(self.sent[0]-current[0])<.000001 and
              self.sent[1]==current[1],"external change, stop")
        if current[1]:
            self.expect(current)
            win32.set_audio([self.key,*current],[self.key,current[0],False])
            current = [current[0],False]
        self.expect(current)
        if current[0]!=1.:
            win32.set_audio([self.key,*current],[self.key,1.,False])
        self.expect([1.,False])


def exercise(c,inputs,observer):
    db = c.host.profile.db
    before = [1.,False]
    observer.expect(before)
    rows = []
    for (text,skill,n,muted),(_,_,_,heard) in zip(STEPS,inputs,strict=True):
        check(heard==text and len(journal(db))==len(rows),"command")
        uid = c.invoke("listen")["id"]
        draft = c.invoke("final",uid,heard)
        check(draft["text"]==text and not c.host.pending,"unreviewed")
        q = c.invoke("review",draft["review"])
        check(q["status"]=="ASK" and q["code"]=="windows" and q["preview"]["skill"]==skill
              and not q["preview"]["evidence"] and len(journal(db))==len(rows),"owner approval")
        target = [before[0] if skill in ("MUTE","UNMUTE") else n/100,muted]
        plan = c.host.pending[3][4]
        check(plan.skill==skill and plan.state==[[observer.key,*before],[observer.key,*target]] and
              observer.device.label() in q["preview"]["target"] and
              f"{round(before[0]*100)}% → {n}%" in q["preview"]["target"],"unexpected change")
        observer.expect(before)
        observer.start(target)
        result = c.invoke("approve",q["nonce"])
        after = observer.state()
        proof = result.get("result",{})
        check(result["status"]=="SUCCEEDED" and proof.get("verification")=="VERIFIED"
              and result["skill"]==skill and abs(after[0]-target[0])<.002 and after[1]==muted,
              "unverified change")
        repeat = c.invoke("approve",q["nonce"])
        check(repeat["status"]=="DENIED" and repeat["code"]=="stale","repeat")
        observer.expect(after)
        check(journal(db)[len(rows):]==[[skill,"SUCCEEDED"]],"receipt")
        rows.append(dict(skill=skill,before=before,target=target,after=after,proof=proof,
                         replay=repeat["code"],message=result["message"]))
        before = after
    observer.expect([1.,False])
    return rows


def sequence(assets,voice):
    inputs = waves(assets,voice)
    with session(assets) as c:
        db = c.host.profile.path/"control.db"
        observed = Output()
        t = time.perf_counter()
        try:
            rows = exercise(c,inputs,observed)
        finally:
            observed.recover()
        duration = round((time.perf_counter()-t)*1000)
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as reopened:
        receipts = journal(reopened)
    observed.expect([1.,False])
    check(receipts==[[s,"SUCCEEDED"] for _,s,*_ in STEPS],"persisted")
    return dict(inputs=inputs,rows=rows,elapsed_ms=duration,roles_unchanged=True,restored=True,journal=receipts)


class Bench:
    def __init__(self):
        self.state = ["B",1.,False]
        self.writes = []
        self.failure = None

    def snapshot(self):
        return output.Outputs(tuple(output.OutputDevice(k,"same") for k in "ABC"),("A",self.state[0],"C"))

    def level(self,key):
        check(key==self.state[0],"wrong endpoint")
        return tuple(self.state[1:])

    def current(self):
        return self,self.state.copy()

    def SetMute(self,value,_):
        self.writes.append(["mute",value])
        self.state[2] = bool(value)

    def SetMasterVolumeLevelScalar(self,value,_):
        self.writes.append(["scalar",value])
        if self.failure!="ignored":
            from ctypes import c_float
            self.state[1] = c_float(value).value
        if self.failure=="lost":
            raise OSError("no receipt")
        if self.failure=="moved":
            self.state[0] = "A"
        if self.failure=="unmuted":
            self.state[2] = False

    @contextmanager
    def installed(self):
        with patch.object(output,"snapshot",self.snapshot),patch.object(output,"level",self.level), \
             patch.object(win32,"volume",self.current):
            yield self


def failures(assets):
    rows = []
    for case in ("round","floor","ceiling","mute","step","device","level","cancel","ignored","moved","lost","unmuted"):
        with Bench().installed() as fake,session(assets) as c:
            fake.state = ["B",{"round":.424,"floor":.003,"ceiling":.997}.get(case,.41),True]
            command = "тише" if case=="floor" else "громче"
            if case=="mute":
                command = "включи звук"
            q = c.invoke("text",command)
            check(q.get("code")=="windows","fixture")
            initial = fake.state.copy()
            if case=="step":
                c.host.platform.options["volume_step"] = 2
            elif case=="device":
                fake.state[0] = "A"
            elif case=="level":
                fake.state[1] = .42
            elif case=="cancel":
                c.invoke("cancel")
            elif case=="mute":
                fake.state[2] = False
            fake.failure = case
            result = c.invoke("approve",q["nonce"])
            check(c.invoke("approve",q["nonce"])["status"]=="DENIED","duplicate")
            status = result["status"]
            retry = None
            if status=="UNKNOWN":
                retry = c.invoke("text",command)["code"]
                check(retry=="disabled_or_unresolved","no second dispatch")
            rows.append([case,initial,fake.state,fake.writes,status,result["code"],retry,journal(c.host.profile.db)])
    check([r[4] for r in rows]==["SUCCEEDED"]*3+["DENIED"]*5+["UNKNOWN"]*4,"fault results")
    return rows


def cleanup_trials():
    rows = []
    for case in ("muted","level","returned","intervention","switched"):
        with Bench().installed() as fake:
            observer = Output()
            target = [.99,case=="muted"]
            observer.start(target)
            fake.state[1:] = target
            if case=="returned":
                fake.state[1] = 1.
            elif case=="intervention":
                fake.state[1] = .98
            elif case=="switched":
                fake.state[0] = "A"
            before = fake.state.copy()
            try:
                observer.recover()
                outcome = "restored"
            except ValueError:
                outcome = "held"
            if case in ("intervention","switched"):
                check(outcome=="held" and fake.state==before and not fake.writes,"overrode owner")
            else:
                check(outcome=="restored" and fake.state==["B",1.,False],"not restored")
            rows.append([case,before,fake.state,outcome,fake.writes])
    return rows


def run(stage):
    check(stage.resolve(strict=True)==stage and LAB in stage.parents,"stand")
    assets = Assets(stage/"assets")
    runs = []
    for voice in ("irina","pavel"):
        with Bench().installed() as fake:
            report = sequence(assets,voice)
            runs.append(dict(report,writes=fake.writes))
    report = dict(physical=False,cycles=runs,cases=failures(assets),cleanup=cleanup_trials(),runner=sha(Path(__file__)))
    out = stage/("levels-"+token()[:12]+".json")
    with out.open("x",encoding="utf-8",newline="\n") as f:
        json.dump(report,f,indent=2,ensure_ascii=False)
        f.write("\n")
    print(out)


if __name__=="__main__":
    run(Path(sys.argv[1]))
