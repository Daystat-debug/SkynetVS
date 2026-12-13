"""Owner-authorized, single-use output test. Never part of standard checks or the EXE."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/path) for path in ("src","ops","verification")]
from package import exclusive,verify,checked_slot,state,sources
from skynet import output
from skynet.profile import LAB,check
from volume_trials import Assets,Speech,pcm,sha,session,journal

STAGE = LAB/"B16-afe96736"
PIN = "b614f3bc62a90ebc5279e1d1cf17d797e5bd2451848f205a3d26412eb7061b69"
STEPS = (("звук в наушники","HEADPHONES","BBC"),("звук на колонки","SPEAKERS","AAC"),
         ("переключи звук","TOGGLE","BBC"),("переключи звук","TOGGLE","AAC"))


def inputs(assets):
    s = Speech(assets)
    s.load("small")
    rows = []
    for text,_,_ in STEPS:
        wav = s.render(text,"irina")
        frames = pcm(wav)+bytes(48000)
        heard = s.utterance((frames[i:i+1600] for i in range(0,len(frames),1600)),choices=True)
        check(heard==text,"transcript")
        rows.append([sha256(wav).hexdigest(),heard])
    return rows


class Guard:
    def __init__(self):
        view = output.snapshot()
        a,m,c = view.defaults
        b, = (d.id for d in view.active if d.name.startswith("Realtek HD Audio 2nd output"))
        check(a==m and len({a,b,c})==3,"different mapping")
        self.keys = dict(A=a,B=b,C=c)
        self.devices = {k:view.device(k) for k in (a,b,c)}
        self.levels = {k:output.level(k) for k in (a,b,c)}
        check(self.levels[a]==(1.,False) and self.levels[b]==(.521074116230011,False)
              and self.levels[c]==(.47162410616874695,False),"different levels")
        self.control = output.AudioUtilities.CreateDevice(
            output.AudioUtilities.GetDeviceEnumerator().GetDevice(b)).EndpointVolume
        self.last = "AAC"
        self.expected = None
        self.observe(False)

    def decode(self,roles):
        return tuple(self.keys[x] for x in roles)

    def observe(self,muted=True):
        view = output.snapshot()
        for name,key in self.keys.items():
            value,flag = self.levels[key]
            check(view.device(key)==self.devices[key] and
                  output.level(key)==(value,muted if name=="B" else flag),"external level or device")
        enum = output.AudioUtilities.GetDeviceEnumerator()
        actual = tuple(enum.GetDefaultAudioEndpoint(0,i).GetId() for i in range(3))
        check(view.defaults==actual and actual[2]==self.keys["C"],"external routing")
        return "".join(next(k for k,v in self.keys.items() if v==x) for x in actual)

    def restore(self):
        # Only undo the last completed test step or a single interrupted switch to B.
        live = self.observe()
        check(live==self.last or live==self.expected or
              (self.expected and live==self.expected[0]+self.last[1:]),"stop on unexpected routing")
        if live!="AAC":
            for role in (0,1):
                if live[role]=="B":
                    check(self.observe()==live,"changed before cleanup")
                    output._write(role,self.keys["A"])
                    time.sleep(.15)
                    live = self.observe()
                    check(live[role]=="A","cleanup failed")
        check(live==self.observe()=="AAC","restore default first")
        self.control.SetMute(0,None)
        check(self.observe(False)=="AAC","restore secondary")


def cycle(c,guard,data):
    db = c.host.profile.db
    c.host.platform.options.update(headphones=guard.keys["B"],speakers=guard.keys["A"],include_calls=False)
    check(guard.observe(False)=="AAC" and not journal(db),"baseline")
    t = time.perf_counter()
    guard.control.SetMute(1,None)
    try:
        for i,(text,kind,target) in enumerate(STEPS):
            skill = "AUDIO_OUTPUT_"+kind
            before = guard.last
            check(guard.observe()==before,"before")
            uid = c.invoke("listen")["id"]
            draft = c.invoke("final",uid,data["inputs"][i][1])
            check(draft["text"]==text and not c.host.pending,"review")
            q = c.invoke("review",draft["review"])
            check(q["status"]=="ASK" and q["code"]=="windows" and q["preview"]["skill"]==skill
                  and not q["preview"]["evidence"] and len(journal(db))==i,"approval")
            plan = c.host.pending[3][4]
            check(plan.state["before"]==guard.decode(before) and plan.state["after"]==guard.decode(target)
                  and plan.state["volume"][1]==(target=="BBC") and
                  all(role in q["preview"]["target"] for role in output.ROLES),"plan")
            check(guard.observe()==before,"external change")
            guard.expected = target
            r = c.invoke("approve",q["nonce"])
            observed = guard.observe()
            row = dict(skill=skill,before=before,planned=target,after=observed,status=r["status"],
                       code=r["code"],verified=r.get("result",{}).get("verification"))
            data["rows"].append(row)
            check(observed==target and r["status"]=="SUCCEEDED" and row["verified"]=="VERIFIED"
                  and r["skill"]==skill,"effect")
            guard.last,guard.expected = observed,None
            again = c.invoke("approve",q["nonce"])
            row["repeat"] = again["code"]
            check(again["status"]=="DENIED" and row["repeat"]=="stale" and
                  guard.observe()==target and journal(db)[i:]==[[skill,"SUCCEEDED"]],"repeat")
    finally:
        guard.restore()
        data["restored"] = True
        data["elapsed_ms"] = round((time.perf_counter()-t)*1000)


def run():
    check(sys.argv[1:]==["--once-realtek-muted-two-returns"] and STAGE.resolve(strict=True)==STAGE,
          "authorized run only")
    with exclusive(STAGE):
        doc = verify(STAGE/"build49",PIN)
        check(doc["sources"]==sources("current"),"version")
        assets = Assets(checked_slot(STAGE,state(STAGE)[0],doc)/"assets",stand=STAGE)
        data = dict(zip=doc["zip"],driver=sha(Path(__file__)),runner=sha(ROOT/"verification/volume_trials.py"),
                    inputs=inputs(assets),rows=[],restored=False)
        with session(assets) as c:
            db = c.host.profile.path/"control.db"
            guard = Guard()
            with (STAGE/"routes-live-49.json").open("x",encoding="utf-8",newline="\n") as out:
                try:
                    cycle(c,guard,data)
                    time.sleep(.35)
                    check(guard.observe(False)=="AAC","late change")
                    with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as reopened:
                        data["journal"] = journal(reopened)
                    check(data["journal"]==[["AUDIO_OUTPUT_"+k,"SUCCEEDED"] for _,k,_ in STEPS],"receipts")
                finally:
                    json.dump(data,out,ensure_ascii=False,indent=2)
                    out.write("\n")
                    print(data["rows"],data["restored"])


if __name__=="__main__":
    run()
