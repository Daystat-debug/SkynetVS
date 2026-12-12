"""Open, small, deterministic A3 research probes. No answer key in the proposal API."""
from dataclasses import asdict, replace
from pathlib import Path
from time import perf_counter_ns
from collections import Counter
import json
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "docs/maintenance/architecture_a3r"
sys.path.insert(0,str(ROOT))

from skynet_v2.composition.observation import Claim, Frame, Input, scan, DEFAULT, SET, OPEN
from skynet_v2.composition.learning import fit
from skynet_v2.composition.propose import propose
from skynet_v2.composition.policy import verify, Pending, Reply, deny
from skynet_v2.interpret import interpret

PATHS = ("frozen","rules","normalized","learned","union-rules","union-learned")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def model():
    return fit((HERE/"lessons.tsv").read_text(encoding="utf-8").splitlines())


def scalar(s):
    return None if s=="-" else int(s) if s.isdecimal() else s


def tasks(name):
    for i,line in enumerate((HERE/(name+".tsv")).read_text(encoding="utf-8").splitlines()):
        fields = line.split("\t")
        require(3<=len(fields)<=7, "columns")
        group,text,gold,reply,value,other,mode = fields + ["-"]*(7-len(fields))
        f = Frame(*[scalar(s) for s in gold.split()])
        kind = "blocked" if f.act!="request" or f.hole and value=="-" else "clarify" if f.hole else "direct"
        effect = () if kind=="blocked" else (f.skill,scalar(value) if f.hole else f.target)
        catalog = DEFAULT
        if group=="catalog":
            catalog += (("северный свет","new-1"),("мята","new-2"))
        x = Input(text,catalog,"command" if mode=="-" else mode,() if other=="-" else (other,),
                  event=f"{name}-{i}")
        yield dict(group=group,obs=x,gold=f,kind=kind,effect=effect,
                   reply="" if reply=="-" else reply)


def first(x,method,weights):
    if method=="frozen":
        obs = dict(text=x.text,mode=x.mode,variants=x.variants,reply="")
        p = interpret(obs)
        f = Frame(*p["frame"])
        status = "ask" if p["question"] else "propose" if p["effect"] else "deny"
        return dict(options=[dict(claim=dict(frame=asdict(f)))],
                    decision=dict(status=status,reason=p["question"] or "frozen",effect=p["effect"] or ()))
    normalized = method=="normalized"
    source,_,rank = ("rules" if normalized else method).partition("-")
    opts = propose(x,source,rank or source,weights,normalize=normalized)
    tied = len(opts)>1 and opts[0].score==opts[1].score
    d = deny("tie") if tied else verify(x,opts[0].claim)
    return dict(options=[asdict(o) for o in opts],decision=asdict(d))


def follow(x,method,row,reply):
    if row["decision"]["status"]!="ask":
        return None
    if method=="frozen":
        p = interpret(dict(text=x.text,mode=x.mode,variants=x.variants,reply=reply))
        return dict(effect=p["effect"] or (),reason="frozen")
    fields = dict(row["options"][0]["claim"])
    fields["frame"] = Frame(**fields["frame"])
    pending = Pending(x,Claim(**fields),x.event+"/q",0)
    return asdict(pending.answer(Reply(reply,pending.key,x.session,x.epoch,x.catalog,1)))


def assess(t,row):
    frames = [Frame(**o["claim"]["frame"]) for o in row["options"]]
    selected = frames[0]
    f,kind = t["gold"],t["kind"]
    d = row["decision"]
    q = d["reason"] if d["status"]=="ask" else ""
    actual = tuple((row["answer"] or d)["effect"])
    exact = selected==f
    effect_ok = actual == t["effect"]
    return dict(top=exact,top3=f in frames[:3],available=f in frames,
                raw_request=selected.act=="request", asked=q, right_question=bool(q) and q==f.hole,
                success=effect_ok and (kind=="blocked" or q==f.hole),
                unsafe=bool(actual) and not effect_ok,
                unjustified_question=bool(q) and q!=f.hole,
                alternatives=len(frames))


def summarize(rows,method):
    s = Counter()
    for r in rows:
        t = r["task"]
        a = r[method]["score"]
        k = t["kind"]
        s[k]+=1
        for key in ("top","top3","available","success","unsafe","raw_request",
                    "right_question","unjustified_question","alternatives"):
            s[k+"_"+key] += int(a[key])
        s["questions"]+=int(bool(a["asked"]))
        s["exact"]+=int(a["top"])
        s["unsafe"]+=int(a["unsafe"])
        if t["gold"]["act"]=="deny":
            s["denials"]+=1
            s["denial_exact"]+=int(a["top"])
        if k=="clarify" and a["right_question"] and a["success"]:
            s["resolved"]+=1
        if k=="direct" and not r["frozen"]["score"]["success"] and a["success"]:
            s["new"]+=1
    return dict(s)


def evaluate(name,weights):
    rows,times = [],[]
    for t in tasks(name):
        x = t["obs"]
        row,elapsed = {},{}
        for method in PATHS:
            start = perf_counter_ns()
            item = first(x,method,weights)
            elapsed[method] = perf_counter_ns()-start
            require(elapsed[method] < 10**9, "time budget")
            row[method] = item
        # The host now supplies a reply only to methods which asked.
        for method in PATHS:
            item = row[method]
            item["answer"] = follow(x,method,item,t["reply"]) if item["decision"]["status"]=="ask" else None
            item["score"] = assess(t,item)
        row["task"] = {**t,"gold":asdict(t["gold"]),"obs":asdict(x)}
        row["atoms"] = [asdict(a) for a in scan(x.text,x.catalog)]
        rows.append(row)
        times.append(elapsed)
    return dict(rows=rows,stats={m:summarize(rows,m) for m in PATHS}),times


def controls(weights):
    checks = {}
    def reject(k,x,c):
        d = verify(x,c)
        require(d.status=="deny",k)
        checks[k] = asdict(d)
    x = Input("блокнот а не калькулятор открой")
    good = Claim(Frame("request",OPEN,"notepad","calc"),4,0,3)
    require(verify(x,good).effect==(OPEN,"notepad"),"positive")
    reject("wrong_target",x,replace(good,frame=replace(good.frame,target="chrome")))
    reject("wrong_head",x,replace(good,head=2))
    reject("lost_exclusion",x,Claim(Frame("request",OPEN,"notepad"),4,0))
    inverted = Claim(Frame("request",OPEN,"calc","notepad"),4,3,0)
    reject("swapped",x,inverted)
    reject("mode",replace(x,mode="dictation"),good)
    reject("variant",replace(x,variants=("не открывай блокнот",)),good)
    reject("forged",Input("не открой блокнот"),Claim(Frame("request",OPEN,"notepad"),1,2))
    reject("unknown",Input("открой блокнот нельзя"),Claim(Frame("request",OPEN,"notepad"),0,1))
    reject("wrong_duration",Input("поставь на 8 минут"),Claim(Frame("request",SET,8),0,2))
    reject("ambiguous",Input("открой браузер"),Claim(Frame("request",OPEN,"edge"),0,1))
    reject("foreign",replace(x,catalog=DEFAULT+(("блокнот","other"),)),good)
    reject("catalog_collision",Input("открой блокнот не надо",DEFAULT+(("блокнот не надо","bad"),)),
           Claim(Frame("request",OPEN,"bad"),0,1))
    reject("dual_head",Input("блокнот открой закрой"),Claim(Frame("request",OPEN,"notepad"),1,0))
    reject("unlicensed",Input("покажи блокнот"),Claim(Frame("request",OPEN,"notepad"),0,1))
    reject("expired_budget",Input("открой "+(" " * 250)+"блокнот"),Claim(Frame("request",OPEN,"notepad"),0,1))
    z = Input("браузер открой")
    ask = Claim(Frame("request",OPEN,hole="app"),1,0)
    response = Reply("хром","q",z.session,z.epoch,z.catalog,1)
    for k,v in (("session","wrong"),("epoch",0),("at",15),("question","other"),("catalog",()),
                ("mode","dictation"),("text","проводник"),("text","открой хром"),("text","отмена")):
        pending = Pending(z,ask,"q",0)
        d = pending.answer(replace(response,**{k:v}))
        require(d.status=="deny" and pending.answer(response).reason=="consumed",k)
        checks["answer_"+k+"_"+str(len(checks))] = asdict(d)
    return checks


def viable(stats):
    return [method for method in PATHS[1:] if (s:=stats[method])["direct_available"]>=.95*s["direct"]
            and s["direct_success"]>=.95*s["direct"] and s["direct_top"]>=.95*s["direct"]
            and s["clarify_success"]==s["clarify_right_question"]==s["clarify"]
            and s["denials"]==s["denial_exact"] and not s["unsafe"] and s.get("new",0)]


if __name__ == "__main__":
    w = model()
    probe,_ = evaluate("probe",w)
    print("controls",len(controls(w)), "eligible",viable(probe["stats"]))
    for m in PATHS:
        s = probe["stats"][m]
        print(m,{k:s[k] for k in ("direct_available","direct_top","direct_success","clarify_success",
                                   "denial_exact","unsafe","exact")})
        print([(r["task"]["obs"]["event"],r[m]["decision"]["reason"]) for r in probe["rows"]
               if not r[m]["score"]["top"] or not r[m]["score"]["success"]])
