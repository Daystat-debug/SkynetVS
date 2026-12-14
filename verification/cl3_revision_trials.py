"""Rotate entire prior libraries, intervene on the root, and require fresh support."""
from copy import deepcopy
import json
from pathlib import Path
from random import Random
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from cl3_course import HERE,POOL,SOURCES,TEST,check,digest,learn,scalar,worker
from cl3_revision import Journal
from cl3_trials import curriculum
from cognitive_trials import save

BASE = "../docs/desktop/evidence/cognitive-v3-2.json"
NAMES = [f"t{i}" for i in range(5)]


def rotate(exchange,courses,refs):
    rows,delta = [],[]
    totals = dict(hits=0,questions=0,wrong_offer=0,correct=0,combinations=0,splits=0,tests=0)
    for i,course in enumerate(courses):
        gain = 0
        for j in (2,3,4):
            task = course["tasks"][j]
            other = refs[(i+1)%len(courses)][:j]
            trial,_ = learn(exchange,course["id"],task,other,"memory",7)
            original,_ = learn(exchange,course["id"],task,refs[i][:j],"memory",7)
            check(original==refs[i][j])
            goal = original["card"]["value"]
            hit = trial["card"] is not None and trial["card"]["value"]==goal
            v = trial["end"]
            check(v["cost"]["functions"]==original["end"]["cost"]["functions"])
            gain += 1-hit
            totals["hits"] += hit
            totals["questions"] += len(trial["turns"])
            totals["wrong_offer"] += v.get("value",goal)!=goal
            for key in ("combinations","splits","tests"):
                totals[key] += v["cost"][key]
            if trial["card"]:
                totals["correct"] += sum(not ((trial["card"]["value"]^goal)>>k & 1) for k in TEST)
            rows.append(dict(restored=original["pin"],other=trial))
        delta.append(gain)
    rng = Random(332)
    lo = sorted(sum(rng.choices(delta,k=18)) for _ in range(5000))[124]
    return rows,dict(totals,delta=delta,lower=lo,advantage=sum(delta)>=5.4 and lo>0)


def teach(exchange,course,rng,prefix,j,tree):
    table = [scalar(tree,k,{}) for k in range(64)]
    order = list(POOL)
    rng.shuffle(order)
    seeds = [next(k for k in order if table[k]==y) for y in (True,False)]
    task = dict(name=NAMES[j],teacher="lab",seeds=seeds,labels=[table[k] for k in POOL],consent=True)
    s,_ = learn(exchange,course,task,prefix,"memory",7)
    return s


def lifecycle(exchange,course,prior,trees,rng):
    log = Journal(course)
    for s in prior:
        log.change("add","lab",s)
    snapshots = [log.snapshot(NAMES)]
    def snap():
        snapshots.append(log.snapshot(NAMES))
    a = trees[0]
    ops = "&|^"
    versions = [[ops[(ops.index(a[0])+i)%3],*a[1:]] for i in (1,2)]
    def substitute(t):
        if t==a:
            return versions[1]
        return t if type(t)==int else [t[0],substitute(t[1]),substitute(t[2])]
    new = list(map(substitute,trees))
    rival = teach(exchange,course,rng,[],0,versions[0])
    root = teach(exchange,course,rng,[],0,new[0])
    sessions = [rival,root]
    if rival["card"]:
        log.change("add","lab",rival)
    snap()
    if rival["card"]:
        log.change("revoke","lab",target=rival["card"]["id"])
    snap()
    if root["card"]:
        log.change("replace","lab",root,prior[0]["card"]["id"])
    snap()
    prefix = [root,prior[1]]
    for j in (2,3,4):
        s = teach(exchange,course,rng,prefix,j,new[j])
        sessions.append(s)
        if s["card"] and root["card"]:
            log.change("replace","lab",s,prior[j]["card"]["id"])
            prefix.append(s)
        snap()
    if root["card"]:
        log.change("revoke","lab",target=root["card"]["id"])
    snap()
    errors = []
    for i,view in enumerate(snapshots):
        for j,key in enumerate(NAMES):
            state = "unique"
            if i==1 and j!=1:
                state = "conflict" if j==0 else "blocked"
            if i==7 and j!=1:
                state = "missing" if j==0 else "blocked"
            if 3<=i<=6 and j>=2 and i<j+2:
                state = "blocked"
            tree = new[j] if i>=3 else trees[j]
            expected = [scalar(tree,k,{}) if state=="unique" else None for k in range(64)]
            if view[key]["state"]!=state or view[key]["answers"]!=expected:
                errors.append([i,key])
    # Isolate each mutation from the prior state. Re-pin the envelope after corruption.
    denied = []
    for attack in ("dependency","answer","replay"):
        if attack=="replay":
            target = log
            bad = root
        else:
            target = Journal(course)
            for s in prior[:2]:
                target.change("add","lab",s)
            bad = deepcopy(prior[2])
            if attack=="dependency":
                bad["card"]["deps"] = [prior[1]["card"]["id"]]
            else:
                bad["turns"][0]["reply"] = not bad["turns"][0]["reply"]
            bad["pin"] = digest({k:v for k,v in bad.items() if k!="pin"})
        before = digest(target.events)
        try:
            target.change("add","lab",bad)
        except ValueError:
            check(before==digest(target.events))
            denied.append(attack)
    return dict(sessions=sessions,events=log.events,snapshots=snapshots,errors=errors,denied=denied)


def main():
    courses,gold = curriculum()
    base = json.loads((HERE/BASE).read_bytes())["rows"]
    refs = [[base[i+j]["sessions"][0] for j in range(5)] for i in range(0,108,6)]
    rng = Random(334)
    with worker() as exchange:
        rows,transfer = rotate(exchange,courses,refs)
        life = [lifecycle(exchange,c["id"],refs[i],[g["tree"] for g in gold[i*6:i*6+5]],rng)
                for i,c in enumerate(courses)]
        probes = [exchange(dict(mode="memory",limit=7,seeds=seeds,records=[])) for seeds in
                  ([[1,True],[1,False]],[[0,True],[1,False]],[[0,False],[63,True]])]
        # Same compatible observations. At least three distinct axes must be essential.
        for mode in ("memory","scratch"):
            probes.append(exchange(dict(mode=mode,limit=7,seeds=[[0,False],[1,True],[2,True],[4,True]])))
    summary = dict(transfer=transfer,errors=sum(len(r["errors"]) for r in life),
                   denied=sum(len(r["denied"]) for r in life),renewed=sum(bool(s["card"])
                   for r in life for s in r["sessions"]),probes=[r.get("state","question") for r in probes])
    save("v3-3",SOURCES+["cl3_trials.py","cl3_revision.py","cl3_revision_trials.py",BASE],
         dict(rotation=rows,life=life,probes=probes,summary=summary))


if __name__=="__main__":
    main()
