"""Core 0.43. Independent fitting, paired evaluation, online acquisition and replay."""
import argparse
from collections import Counter
from functools import lru_cache
from pathlib import Path
from random import Random
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_gap_detection as old
import skynet_fragment_materiality as model

DIR=old.DIR.parent/"core_43"
ARMS=("old","simple","learned","manual")
read,save=old.read,old.save


def rows(name):
    for line in (DIR/(name+".txt")).read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            yield line.split("|")


def marked(text):
    span,=re.findall(r"\[([^\]]+)\]",text)
    return text.replace("["+span+"]",span),span


def cards():
    return {i:dict(head=head,scope=[scope],value=value,forms=forms.split("/"),explanation=definition,
                   example=old.previous.lab.annotated(example),speaker="controlled operator")
            for i,scope,head,value,forms,definition,example in rows("operator")}


def panel(name):
    result=[]
    if name=="negative":
        return [dict(id="N"+i,q=q,hint=None,context=None,group=name,kind=k,span=s) for i,k,s,q in rows(name)]
    if name=="history":
        data={i:(s.split("~"),why) for i,s,why in rows("historical_context")}
        return [dict(**{**c,"group":name},facets=data[c["id"]][0],rationale=data[c["id"]][1]) for c in old.retention()]
    for row in rows(name):
        if name=="familiar":
            i,k,text=row
            if k=="context":
                c=old.annotated(text)
                s=c["context"][1]
            else:
                q,s=marked(text)
                c=old.annotated(q)
            result.append(dict(**c,id="K"+i,group=name,kind=k,span=s))
        else:
            i,text=row
            c=old.annotated(text)
            e=cards()[i]
            result.append(dict(**c,id=name[0].upper()+i,group=name,kind=e["head"],span=old.focus(c,e)))
    return result


def dialogue_cases():
    data=panel("discovery")+panel("familiar")+panel("negative")
    Random(43).shuffle(data)
    return data


def inspector(events=()):
    ledger,params=old.start(events)
    return old.policy.Inspector(ledger,**params)


def audit():
    samples={name:list(rows(name)) for name in ("train","calibration")}
    assert not {r[0] for r in samples["train"]}&{r[0] for r in samples["calibration"]}
    texts=[]
    for group in samples.values():
        for _,k,text in group:
            assert k in model.CLASSES
            texts.append(marked(text)[0])
    data=dialogue_cases()+panel("transfer")
    texts.extend(c["q"] for c in data)
    texts.extend(e["example"]["q"] for e in cards().values())
    assert len(set(q.casefold() for q in texts))==len(texts)
    historical={c["q"].casefold() for c in old.training_queries()+old.cases("transfer")+old.retention()}
    historical.update(e["example"]["q"].casefold() for e in old.cards().values())
    assert not historical.intersection(q.casefold() for q in texts)
    assert len(panel("history"))==43
    for c in panel("history"):
        assert all(s in c["q"] for s in c["facets"]),c["id"]
    for c in data:
        assert c["span"] in c["q"]
    assert Counter(c["group"] for c in data)==dict(discovery=24,familiar=24,negative=12,transfer=24)
    ds,ts=panel("discovery"),panel("transfer")
    keys=lambda c:tuple(c["hint"][k][0] for k in ("domain","kind","source","target"))
    taught={(keys(c),tuple((c.get("context") or [])[:1])) for c in ds+[e["example"] for e in cards().values()]}
    for d,t in zip(ds,ts,strict=True):
        e=cards()[d["id"][1:]]
        assert (keys(t),tuple((t["context"] or [])[:1])) not in taught
        assert t["id"][1:]==d["id"][1:] and len({keys(c) for c in (d,t,e["example"])})==3
        assert t["span"] in e["forms"] and d["span"] in e["forms"]
        assert not any(form in inspector_forms() for form in e["forms"])
    print("Validated separate training families, transfer operations, closed operator and 43 historical rubrics.")


@lru_cache(maxsize=1)
def inspector_forms():
    ins=inspector()
    return ins.forms|ins.known


def training(folder,record):
    ins=inspector()
    def features(name):
        for family,k,text in rows(name):
            q,span=marked(text)
            snippet=model.training_fragment(ins,q,span)
            yield dict(family=family,label=k,features=model.features(q,snippet),span=span)
    samples=list(features("train"))
    weights=model.fit([(s["features"],s["label"]) for s in samples])
    cal=list(features("calibration"))
    for s in cal:
        s["probabilities"]=model.probabilities(weights,s["features"])
    trials=[]
    for cut in (0.35,0.50,0.65,0.80):
        pairs=[(sum(s["probabilities"][k] for k in model.ESSENTIAL)>=cut,s["label"] in model.ESSENTIAL) for s in cal]
        misses=sum(real and not pred for pred,real in pairs)
        extras=sum(pred and not real for pred,real in pairs)
        trials.append(dict(cut=cut,misses=misses,extras=extras,cost=2*misses+extras))
    best=min(trials,key=lambda t:(t["cost"],t["misses"],-t["cut"]))
    save(folder,"model.json.gz",dict(weights=weights,cut=best["cut"],epochs=32,seed=43),record)
    save(folder,"training.json.gz",dict(samples=samples,calibration=cal,trials=trials),record)


def facets_present(answer,c):
    if not answer:
        return []
    evidence=[v[1].casefold() for v in answer["hint"].values()]
    if answer["context"]:
        label,quote=answer["context"]
        evidence.append(quote.casefold())
        direction=label.split("/")[0]
        evidence.extend(prep+" "+quote.casefold() for prep,val in old.policy.TEMPORAL.items() if val==direction)
    return [s for s in c.get("facets",[]) if any(old.previous.lab.contains(e,s) for e in evidence)]


def grade(answer,c):
    base=bool(answer and c["hint"] and all(answer["hint"][k][0]==v and
              answer["hint"][k][1] in c.get("quotes",{}).get(k,[s]) for k,(v,s) in c["hint"].items()))
    has=facets_present(answer,c)
    context=bool(answer and (c["group"]=="history" or answer["context"]==c["context"])
                 and len(has)==len(c.get("facets",[])))
    return dict(base=base,whole=base and context,accepted=answer is not None,facets=has,
                wrong=answer is not None and not (base and context))


def manual_flags(obs,c):
    # The diagnostic rater may judge only the supplied candidate. It cannot change the proposal.
    answer=obs["original"]["proposal"]
    if c["group"]=="history":
        needed=[s for s in c["facets"] if s not in facets_present(answer,c)]
    elif c["kind"] in ("style","detail"):
        needed=[]
    elif c["kind"]=="context" and answer and c["context"] and answer["context"]==c["context"]:
        needed=[]
    elif c["kind"]=="entity" and answer and c["hint"] and any(
        v==answer["hint"][f] for f,v in c["hint"].items() if v[1]==c["span"]):
        needed=[]
    else:
        needed=[c["span"]]
    def flag(candidate):
        span=candidate["span"]
        return any(old.previous.lab.contains(span,s) or old.previous.lab.contains(s,span) for s in needed)
    return flag


def judge(obs,arm,params,c):
    d=model.decide(obs,arm,params["weights"],params["cut"],manual_flags(obs,c) if arm=="manual" else None)
    return dict(decision=d,grade=grade(d["accepted"],c),proposal_grade=grade(d["proposal"],c))


def addressed(case,decision):
    return case["group"]=="discovery" and case["span"]==decision["span"] and case["kind"]==decision["kind"]


def encounter(ins,arm,params,c,operator):
    obs=model.observation(ins,c["q"])
    before=judge(obs,arm,params,c)
    d=before["decision"]
    turns=[dict(speaker="user",q=c["q"])]
    events=[]
    if d["question"]:
        turns.append(dict(speaker="core",q=d["question"],span=d["span"],kind=d["kind"]))
        if addressed(c,d):
            ident="stage43-"+c["id"]
            e=operator[c["id"][1:]]
            events=[dict(id=ident,step="ask",q=c["q"],term=d["span"],question=d["question"]),
                    dict(id=ident,step="explain",entry=e,status="hypothesis"),
                    dict(id=ident,step="confirm",speaker="controlled operator",replaces=None,status="confirmed")]
            turns.extend([dict(speaker="operator",explanation=e),dict(speaker="operator",confirm=ident)])
        else:
            turns.append(dict(speaker="operator",reply="Недостаточно сведений для этого уточнения."))
    return dict(observation=obs,before=before,turns=turns,events=events)


def course(arm,params,operator):
    events=[]
    ins=inspector()
    logs={}
    for c in dialogue_cases():
        turn=encounter(ins,arm,params,c,operator)
        if turn["events"]:
            events.extend(turn["events"])
            ins=inspector(events)
            after_obs=model.observation(ins,c["q"])
            turn["after_observation"]=after_obs
            turn["after"]=judge(after_obs,arm,params,c)
        else:
            turn["after"]=turn["before"]
        logs[c["id"]]=turn
    return events,logs,ins


def comparison(folder,params,record):
    # Reference policy acquires exclusively through the ordinary 0.42 dialogue path.
    ref_events,reference,_=course("old",params,cards())
    save(folder,"reference.json.gz",dict(events=ref_events,course=reference),record)
    results={}
    for name,panel_rows,ins in (("initial",dialogue_cases(),inspector()),
                                ("transfer",panel("transfer"),inspector(ref_events))):
        results[name]={}
        for c in panel_rows:
            obs=model.observation(ins,c["q"])
            results[name][c["id"]]=dict(observation=obs,arms={arm:judge(obs,arm,params,c) for arm in ARMS})
            if name=="initial" and c["kind"] in model.CLASSES:
                probe=model.training_fragment(ins,c["q"],c["span"])
                results[name][c["id"]]["given_span_diagnostic"]=model.probabilities(params["weights"],model.features(c["q"],probe))
    save(folder,"shared.json.gz",results,record)


def online(folder,params,record):
    states,logs,witnesses={},{},{}
    for arm in ARMS:
        events,dialogs,ins=course(arm,params,cards())
        states[arm],logs[arm]=events,dialogs
        witnesses[arm]={c["id"]:judge(model.observation(ins,c["q"]),arm,params,c) for c in dialogue_cases()}
    save(folder,"dialogues.json.gz",logs,record)
    save(folder,"states.json.gz",states,record)
    save(folder,"live.json.gz",witnesses,record)


def final(folder,params,record):
    states,live=read(folder/"states.json.gz"),read(folder/"live.json.gz")
    cold=inspector()
    raw={}
    for arm in ARMS:
        ins=inspector(states[arm])
        assert live[arm]=={c["id"]:judge(model.observation(ins,c["q"]),arm,params,c) for c in dialogue_cases()}
        raw[arm]={}
        for c in panel("transfer")+panel("history"):
            obs=model.observation(ins,c["q"])
            initial=model.observation(cold,c["q"])
            raw[arm][c["id"]]=dict(observation=obs,result=judge(obs,arm,params,c),
                                    cold=judge(initial,arm,params,c))
    save(folder,"final.json.gz",raw,record)
    save(folder,"restart.json",dict(matched={a:len(v) for a,v in live.items()},
                     restored_events={a:len(v) for a,v in states.items()}),record)


def historical_diagnostic(folder,record):
    historic=old.read(old.DIR/"dialogues.json.gz")["arms"]["targeted"]
    scores={}
    for c in old.cases("discovery"):
        if c["id"] in ("D08","D09"):
            t=historic[c["id"]]
            assert t["accepted"] and not old.correct(t["accepted"],c)
            scores[c["id"]]=dict(q=c["q"],gold=c["hint"],accepted=t["accepted"],before=t["before"],
                                  learned=t["learned"])
    save(folder,"historical_errors.json",scores,record)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("step",choices=("audit","train","shared","online","final","historical"))
    cli.add_argument("action",choices=("record","verify"),default="verify",nargs="?")
    cli.add_argument("folder",type=Path,default=DIR,nargs="?")
    args=cli.parse_args()
    record=args.action=="record"
    if args.step=="audit":
        audit()
    elif args.step=="train":
        training(args.folder,record)
    elif args.step=="historical":
        historical_diagnostic(args.folder,record)
    else:
        params=read(args.folder/"model.json.gz")
        {"shared":comparison,"online":online,"final":final}[args.step](args.folder,params,record)
