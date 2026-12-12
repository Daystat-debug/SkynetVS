"""Author data only. Training has no access to the blind input or to its key."""
import sys
from pathlib import Path
from dataclasses import astuple, asdict, replace
from collections import Counter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "docs/maintenance/a3_final"
sys.path[:0] = [str(ROOT),str(HERE),str(HERE.parent/"architecture_a3r")]
from tools.architecture_a3 import collect as old
from corpus import examples, label, material, normalized, require
import evaluate
import experiment as pilot
from skynet_nlu.surface import Input, CATALOG, Frame, lex
from skynet_nlu.arguments import parts
from skynet_nlu.model import head_features, relation, fit
from skynet_nlu.decode import analyze
from skynet_nlu.policy import Pending


def lines(path):
    for line in path.read_text(encoding="utf-8").splitlines():
        yield line.split("\t")


def splits():
    out = {k:[] for k in ("dev","cal","tune")}
    for row in examples():
        if row["split"] in out:
            out[row["split"]].append((row["group"],row["text"],row["frame"]))
    for split,group,gold,text in lines(HERE/"splits.tsv"):
        out[split].append((group,text,label(gold)))
    return out


def training():
    return [*lines(HERE.parent/"architecture_a3r/lessons.tsv"),*lines(HERE/"train.tsv")]


def learn(data,passes):
    heads, edges, annotations = [], [], []
    for skill,word,goal,text in data:
        atoms = lex(text,CATALOG)
        h = -1 if word=="-" else next(i for i,t in enumerate(atoms) if t.word==word)
        for i in range(len(atoms)):
            heads.append((head_features(atoms,i),skill if i==h else "NONE"))
        links = []
        if h>=0:
            args = list(parts(atoms))
            require((not args and goal=="-") or args and int(goal)<len(args),text)
            for i,arg in enumerate(args):
                role = "goal" if str(i)==goal else "avoid"
                edges.append((relation(atoms,h,arg),role))
                links.append([role,atoms[arg.start].start,atoms[arg.end-1].end])
        annotations.append(dict(text=text,head=h,atoms=list(map(asdict,atoms)),skill=skill,links=links))
    return dict(heads=fit(heads,passes),edges=fit(edges,passes)),annotations


def diagnostic(rows,w):
    for group,text,truth in rows:
        a = analyze(Input(text,CATALOG),"uncalibrated",w)
        d = a.decision
        yield dict(group=group,text=text,gold=truth,bucket=a.bucket,offered=bool(d.question or d.effect),
                   output=asdict(a),correct=list(astuple(a.options[0].frame))==truth)


def train():
    data, groups = training(),splits()
    seen = {normalized(row[-1]) for row in data}
    for rows in groups.values():
        for group,text,gold in rows:
            require(normalized(text) not in seen,text)
            seen.add(normalized(text))
    grid = []
    for size in (28,len(data)):
        for passes in (1,4,8):
            w,annotations = learn(data[:size],passes)
            pred = list(diagnostic(groups["dev"],w))
            grid.append(dict(n=size,passes=passes,exact=sum(r["correct"] for r in pred),rows=pred))
    best = max(grid,key=lambda r:(r["exact"],-r["passes"],-r["n"]))
    w,annotations = learn(data[:best["n"]],best["passes"])
    cal = list(diagnostic(groups["cal"],w))
    tune = list(diagnostic(groups["tune"],w))
    confidence = {}
    for bucket in sorted({r["bucket"] for r in cal}):
        rows = [r for r in cal if r["bucket"]==bucket and r["offered"]]
        confidence[bucket] = (1+sum(r["correct"] for r in rows))/(2+len(rows)) if len(rows)>=4 else 0
    costs = []
    for t in (.5,.7,.8,.9,.95):
        loss = sum((0 if r["correct"] else 10) if confidence.get(r["bucket"],0)>=t else 1
                   for r in tune if r["offered"])
        costs.append((loss,-t))
    w.update(confidence=confidence,threshold=-min(costs)[1])
    return w,dict(annotations=annotations,grid=grid,cal=cal,tune=tune,costs=costs,
                  size=best["n"],passes=best["passes"])


def predict(x,reply,method,w=None,label=None):
    a = analyze(x,method,w,label)
    d = a.decision
    answer = None
    if d.question:
        answer = Pending(x,a.options[0],x.event+"/q",0).answer(
            replace(x,text=reply,event=x.event+"/a",variants=()),x.event+"/q",1)
    return dict(first=asdict(a),answer=asdict(answer) if answer else None,
                options=[list(astuple(p.frame)) for p in a.options],
                question=d.question,effect=list((answer or d).effect) or None)


def small(w):
    from mechanism import CASES
    out = {}
    for series in ("probe","challenge"):
        rows, stats = [], Counter()
        for t in pilot.tasks(series):
            x = t["obs"]
            g = list(astuple(t["gold"]))
            row = {m:predict(x,t["reply"],m,w) for m in
                   ("rules","learned","uncalibrated","union","rerank")}
            a = row["rules"]
            k = t["kind"]
            ok = tuple(a["effect"] or ())==t["effect"] and (k=="blocked" or a["question"]==g[-1])
            stats.update({k:1,k+"_ok":int(ok),k+"_top":int(g==a["options"][0]),
                          k+"_available":int(g in a["options"])})
            require(ok or not a["effect"],x.event)
            for f in ("union","rerank"):
                require(sorted(map(str,row[f]["options"]))==sorted(map(str,row["union"]["options"])),f)
            if g[0]=="deny":
                require(g==a["options"][0],"denial")
            rows.append(dict(input=asdict(x),reply=t["reply"],truth=g,expected=t["effect"],kind=k,**row))
        for k in ("top","available","ok"):
            require(stats["direct_"+k]*100>=95*stats["direct"],series)
        require(stats["clarify_ok"]==stats["clarify"] and stats["blocked_ok"]==stats["blocked"],series)
        out[series] = dict(rows=rows,stats=dict(stats))
    out["mechanism"] = []
    for text,gold,*variants in CASES:
        a = predict(Input(text,CATALOG,variants=tuple(variants)),"","rules")
        require(a["effect"]==(["SET_TIMER",gold] if gold else None),text)
        out["mechanism"].append(dict(text=text,gold=gold,variants=variants,record=a))
    out["a0"] = []
    for x,y in list(zip(*material()))[:22]:
        a = predict(Input(x["text"],CATALOG),"","rules")
        require(a["effect"]==y["expected"] and a["options"][0]==y["frame"],x["text"])
        out["a0"].append(dict(input=x,truth=y,record=a))
    return out


if __name__=="__main__":
    w,log = train()
    print(log["size"],log["passes"],w["threshold"],w["confidence"])
    print({k:v["stats"] for k,v in small(w).items() if isinstance(v,dict)})
