"""Open paired acquisition experiment and matched-evidence inference."""
from pathlib import Path
from random import Random
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from cognitive_trials import save
from cl2_relation import holds
from cl2_teacher import POLICIES,TABLE,TEST,WORKER,batch,example,lessons,predict,require,static,train


def controls(s):
    o = s["saved"]["origin"]
    k,y = o["seeds"][0]
    rows = batch(WORKER,[dict(origin=dict(o,seeds=a)) for a in
                         ([],[[k,y]],[[k,y],[k,not y]])])
    approvals = [None,dict(s["approval"],consent=False),dict(s["approval"],teacher="foreign"),
                 dict(s["approval"],proposal="stale")]
    attempts = batch(WORKER,[dict(s,approval=a,pairs=[example(TEST[0])]) for a in approvals])
    require([r["saved"]["current"]["state"] for r in rows]==["missing","ambiguous","conflict"])
    require(attempts==[dict(rule=None,answers=[None])]*4)
    return dict(rows=rows,denied=attempts)


def main():
    course = list(lessons())
    pairs = [example(k,1) for k in TEST]
    sessions = train([task for r,task in course])
    outputs = predict(sessions,{task["episode"]:pairs for r,task in course})
    results,summary,paired = [],{},{}
    for policy in POLICIES:
        summary[policy] = dict(confirmed=0,questions=0,transfer=0,exhaustive=0,composition=0,
                               exact=0,oracle=0)
        paired[policy] = []
    for i,(s,out) in enumerate(zip(sessions,outputs,strict=True)):
        rule,task = course[i//len(POLICIES)]
        v = s["saved"]
        policy = v["origin"]["policy"]
        ref = static(s,pairs)
        gold = [TABLE[rule][k] for k in TEST]
        oracle = [holds(rule,pair) for pair in pairs]
        require(oracle==gold)
        require(v["current"]["live"]==ref["live"] and out["rule"]==ref["rule"])
        require(out["rule"] in (rule,None) and out["answers"]==ref["exhaustive"]==ref["composition"])
        counts = summary[policy]
        hit = out["rule"]==rule
        counts["confirmed"] += hit
        paired[policy].append(int(hit))
        counts["questions"] += len(v["history"])
        for name,answers in dict(transfer=out["answers"],oracle=oracle,**{
                k:ref[k] for k in ("exhaustive","composition","exact")}).items():
            counts[name] += sum(a is b for a,b in zip(answers,gold,strict=True))
        results.append(dict(session=s,output=out,static=ref,oracle=oracle,target=rule))
    comparisons = {}
    for p in ("fixed","batch"):
        delta = [a-b for a,b in zip(paired["adaptive"],paired[p],strict=True)]
        rng = Random(212)
        lower = sorted(sum(rng.choices(delta,k=len(delta))) for _ in range(5000))[124]
        comparisons[p] = dict(net=sum(delta),lower=lower,win=delta.count(1),loss=delta.count(-1),
                              advantage=sum(delta)>=.1*len(delta) and lower>0)
    checks = controls(next(s for s in sessions if "approval" in s))
    save("v2-2",["cl2_induction.py","cl2_teacher.py",WORKER,"cl2_session.py","cognitive_trials.py",
                 "cognitive_language.py","cognitive_core.py","frames.py"],
         dict(pairs=pairs,rows=results,controls=checks,summary=dict(paths=summary,paired=comparisons)))


if __name__=="__main__":
    main()
