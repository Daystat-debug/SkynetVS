"""Recount archived decisions, separate acceptance from basic and whole correctness."""
import argparse
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_fragment_materiality as run


def count(records):
    out=Counter(n=0,base=0,whole=0,wrong=0,accepted=0,asked=0,localized=0,
                unnecessary=0,proposal_base=0,proposal_whole=0)
    for c,obs,result in records:
        dec=result["decision"]
        g=result["grade"]
        assert dec["proposal"]==obs["original"]["proposal"]
        assert g==run.grade(dec["accepted"],c) and result["proposal_grade"]==run.grade(dec["proposal"],c)
        out["n"]+=1
        for key in ("base","whole","wrong","accepted"):
            out[key]+=g[key]
        for key in ("base","whole"):
            out["proposal_"+key]+=result["proposal_grade"][key]
        out["localized"]+=run.addressed(c,dec)
        if dec["question"]:
            out["asked"]+=1
            if c["group"]=="familiar":
                out["unnecessary"]+=not run.manual_flags(obs,c)(dict(span=dec["span"]))
    return dict(out)


def summary(folder):
    read=lambda n:run.read(folder/(n+".json.gz"))
    shared=read("shared")
    dialogs=read("dialogues")
    final=read("final")
    states=read("states")
    reference=read("reference")
    assert states["old"]==reference["events"] and dialogs["old"]==reference["course"]
    panels={p:run.panel(p) for p in ("discovery","familiar","negative","transfer","history")}
    out={}
    for arm in run.ARMS:
        r={}
        for name,cases in panels.items():
            shared_rows=shared["transfer" if name=="transfer" else "initial"]
            if name!="history":
                r["shared_"+name]=count((c,shared_rows[c["id"]]["observation"],shared_rows[c["id"]]["arms"][arm])
                                        for c in cases)
            if name in ("history","transfer"):
                r[name]=count((c,final[arm][c["id"]]["observation"],final[arm][c["id"]]["result"]) for c in cases)
                if name=="history":
                    r["base_before_new_lessons"]=sum(final[arm][c["id"]]["cold"]["grade"]["base"] for c in cases)
                continue
            for phase in ("before","after"):
                def record(c):
                    t=dialogs[arm][c["id"]]
                    return c,t.get("after_observation",t["observation"]) if phase=="after" else t["observation"],t[phase]
                r[phase+"_"+name]=count(record(c) for c in cases)
        for group in ("detail","style","context"):
            cs=[c for c in panels["familiar"] if c["kind"]==group]
            r["familiar_"+group]=count((c,dialogs[arm][c["id"]]["observation"],dialogs[arm][c["id"]]["before"]) for c in cs)
        for group in run.model.ESSENTIAL:
            cs=[c for c in panels["transfer"] if c["kind"]==group]
            r["transfer_"+group]=count((c,final[arm][c["id"]]["observation"],final[arm][c["id"]]["result"]) for c in cs)
        stream=[]
        for c in run.dialogue_cases():
            t=dialogs[arm][c["id"]]
            assert t["turns"][0]==dict(speaker="user",q=c["q"])
            if t["events"]:
                assert run.addressed(c,t["before"]["decision"])
                assert [e["step"] for e in t["events"]]==["ask","explain","confirm"]
                assert t["events"][1]["entry"]==run.cards()[c["id"][1:]]
                stream.extend(t["events"])
        assert stream==states[arm]
        out[arm]=r
    confusion={k:Counter() for k in run.model.CLASSES}
    binary=Counter()
    cut=read("model")["cut"]
    for c in run.dialogue_cases():
        p=shared["initial"][c["id"]].get("given_span_diagnostic")
        if p:
            k=c["kind"]
            confusion[k][max(run.model.CLASSES,key=p.get)]+=1
            label=sum(p[t] for t in run.model.ESSENTIAL)>=cut
            binary["right" if label==(k in run.model.ESSENTIAL) else "wrong"]+=1
    return dict(arms=out,given_span_confusion=confusion,given_span_binary=binary)


def historical_probe(folder):
    """Supplementary replay at the exact 0.42 pre/post turn states. No new events."""
    data=run.read(run.old.DIR/"dialogues.json.gz")
    events=run.read(run.old.DIR/"states.json.gz")["targeted"]
    cases={c["id"]:c for c in run.old.cases("discovery")}
    params=run.read(folder/"model.json.gz")
    prefix=[]
    result={}
    for i in data["order"]:
        turn=data["arms"]["targeted"][i]
        added=events[len(prefix):len(prefix)+3] if turn["learned"] else []
        if added:
            assert added[0]["id"]=="lesson-"+i
        if i in ("D08","D09"):
            c=cases[i]
            row={}
            for phase,state in (("before",prefix),("after",prefix+added)):
                obs=run.model.observation(run.inspector(state),c["q"])
                baseline=turn.get("after_read",turn["before"]) if phase=="after" else turn["before"]
                assert obs["original"]==baseline
                row[phase]=dict(observation=obs,learned=run.judge(obs,"learned",params,c))
            result[i]=row
        prefix.extend(added)
    assert prefix==events
    return result


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action",choices=("record","verify"))
    cli.add_argument("folder",type=Path,default=run.DIR,nargs="?")
    args=cli.parse_args()
    run.save(args.folder,"summary.json",summary(args.folder),args.action=="record")
    run.save(args.folder,"historical_probe.json.gz",historical_probe(args.folder),args.action=="record")
