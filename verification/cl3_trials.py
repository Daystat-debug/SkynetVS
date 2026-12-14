"""Public curriculum, paired comparisons and isolated timing of computation replays."""
from pathlib import Path
from random import Random
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from cl3_course import POOL,SOURCES,TEST,check,predict,scalar,train,worker
from cognitive_trials import local,save


def curriculum():
    design,examples = Random(331),Random(333)
    courses,gold = [],[]
    def join(x,y):
        return [design.choice("&|^"),x,y]
    for i in range(18):
        axes = list(range(6))
        design.shuffle(axes)
        a,b,c,d,e,f = axes
        p,q = join(a,b),join(c,d)
        r = join(p,e)
        tasks = []
        for j,t in enumerate((p,q,r,join(r,f),join(p,q),join(join(a,c),join(b,d)))):
            table = [scalar(t,k,{}) for k in range(64)]
            order = list(POOL)
            examples.shuffle(order)
            seeds = [next(k for k in order if table[k]==y) for y in (True,False)]
            tasks.append(dict(name=f"t{j}",teacher="lab",group="base" if j<2 else "linked" if j<5 else "other",
                              seeds=seeds,labels=[table[k] for k in POOL],consent=True))
            gold.append(dict(tree=t,value=sum(1<<k for k,y in enumerate(table) if y),
                             oracle=[table[k] for k in TEST]))
        courses.append(dict(id=f"c{i}",tasks=tasks))
    return courses,gold


def scores(rows,gold):
    totals,paired,comparisons = {},{},{}
    lookup = {}
    for row,target in zip(rows,gold,strict=True):
        row["target"] = target
        for s in row["sessions"]:
            key = s["mode"]+"-"+str(s["limit"])
            counts = totals.setdefault(row["group"],{}).setdefault(key,dict(
                total=0,hits=0,proposals_wrong=0,wrong=0,correct=0,errors=0,abstain=0,questions=0,
                useless=0,local=0,expanded=0,functions=0,tests=0,combinations=0,splits=0))
            c,v = s["card"],s["end"]
            hit = bool(c) and c["value"]==target["value"]
            counts["total"] += 1
            counts["hits"] += hit
            counts["proposals_wrong"] += v["state"]=="offer" and v["value"]!=target["value"]
            counts["wrong"] += bool(c) and not hit
            counts["questions"] += len(s["turns"])
            counts["useless"] += sum(min(t["yes"],t["no"])==0 for t in s["turns"])
            for name in ("local","expanded"):
                counts[name] += v[name] if c else 0
            for name,n in v["cost"].items():
                counts[name] += n
            s_out = predict(s,TEST,lookup)
            row.setdefault("answers",{})[key] = s_out
            for a,b in zip(s_out,target["oracle"],strict=True):
                counts["correct" if a is b else "abstain" if a is None else "errors"] += 1
            if row["group"]=="linked":
                series = paired.setdefault(key,{})
                series[s["course"]] = series.get(s["course"],0)+int(hit)
        c = row["sessions"][0]["card"]
        if c:
            lookup[c["id"]] = c["tree"]
    for key in ("scratch-7","scratch2-7","off-7","static-7","look-7","batch-7","fixed-7"):
        diff = [a-paired[key][k] for k,a in paired["memory-7"].items()]
        rng = Random(332)
        lo = sorted(sum(rng.choices(diff,k=18)) for _ in range(5000))[124]
        comparisons[key] = dict(net=sum(diff),lower=lo,delta=diff,
                                advantage=sum(diff)>=5.4 and lo>0 and totals["linked"]["memory-7"]["wrong"]==0)
    return dict(totals=totals,comparisons=comparisons)


def main():
    course,gold = curriculum()
    bench = {}
    rows = train(course,bench)
    summary = scores(rows,gold)
    elapsed = {}
    for mode,cases in bench.items():
        with worker() as exchange:
            elapsed[mode] = exchange(dict(timing=cases))
    root = local(Path(sys.argv[1]))
    with (root/f"cl3-time-{sys.argv[2]}.json").open("x",encoding="utf8") as f:
        json.dump(elapsed,f)
    print("replay ns",elapsed)
    save("v3-2",SOURCES+["cl3_trials.py"],dict(rows=rows,summary=summary))


if __name__=="__main__":
    main()
