"""Core 0.42 controlled operator, isolated acquisition, restart and transfer."""
import argparse
import hashlib
from pathlib import Path
from random import Random
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_concept_acquisition as previous
import skynet_gap_detection as policy

DIR=previous.DIR.parent/"core_42"
ARMS=("original","coverage","confirm","targeted")
INIT=previous.DIR/"journal.json.gz"
CUT=0.60
save=previous.old.save
read=previous.read


def rows(name):
    for line in (DIR/(name+".txt")).read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            yield line.split("|")


def annotated(text):
    context=re.search(r"<c:([a-z /]+):([^>]+)>",text)
    line=previous.lab.annotated(text if not context else text.replace(context[0],context[2]))
    return dict(**line,context=list(context.groups()) if context else None)


def cards():
    return {i:dict(head=head,scope=[scope],value=value,forms=forms.split("/"),explanation=definition,
                   example=previous.lab.annotated(example),speaker="controlled operator")
            for i,scope,head,value,forms,definition,example in rows("operator")}


def cases(split):
    if split=="negative":
        return [dict(id="N"+i,q=q,hint=None,context=None,group=typ,focus=span) for i,typ,span,q in rows(split)]
    return [dict(id=split[0].upper()+i,group=split,**annotated(text)) for i,text in rows(split)]


def retention():
    scores=read(previous.DIR/"scores.json.gz")
    return [dict(**c,context=None) for c in read(previous.DIR/"design.json")["cases"]
            if scores[c["id"]]["sequential"]["semantic"].get("full")]


def correct(answer,case):
    if not answer or not case["hint"]:
        return False
    h=answer["hint"]
    return (answer["context"]==case["context"] and all(h[k][0]==value and
            h[k][1] in case.get("quotes",{}).get(k,[span]) for k,(value,span) in case["hint"].items()))


def focus(c,entry):
    if entry["head"]=="context":
        return c["context"][1]
    result=[s for v,s in c["hint"].values() if v==entry["value"] and s in entry["forms"]]
    if len(result)!=1:
        raise ValueError(c["id"])
    return result[0]


def training_queries():
    return [*cases("discovery"),*cases("familiar"),*cases("negative")]


def audit():
    sources=read(previous.DIR/"sha256.json")["files"]
    for path in (INIT,previous.old.DIR/"model_204.json.gz",previous.prior.DIR/"context_model.json.gz",
                 previous.DIR/"batch.json.gz"):
        assert hashlib.sha256(path.read_bytes()).hexdigest()==sources[path.relative_to(previous.DIR.parents[2]).as_posix()]["sha256"]
    instructor=cards()
    questions=training_queries()
    transfer=cases("transfer")
    history={r["q"].casefold() for r in previous.old.examples(4)+retention()}
    for folder,names in ((previous.old.DIR,("calibration","final")),
                         (previous.prior.DIR,("train","cal","pilot","final"))):
        history.update(r["q"].casefold() for name in names for r in read(folder/(name+".json")))
    history.update(r["q"].casefold() for s in ("calibration","control") for r in previous.panel(s))
    texts=[r["q"].casefold() for r in questions+transfer]+[e["example"]["q"].casefold() for e in instructor.values()]
    assert len(set(texts))==len(texts) and not history.intersection(texts)
    assert [len(cases(s)) for s in ("discovery","familiar","negative","transfer")]==[24,24,12,24]
    assert len(retention())==43 and len(instructor)==24
    for d,t in zip(cases("discovery"),transfer,strict=True):
        assert d["id"][1:]==t["id"][1:]
        e=instructor[d["id"][1:]]
        assert focus(d,e) in e["forms"] and focus(t,e) in e["forms"]
        assert d["hint"]["domain"][0]==t["hint"]["domain"][0]==e["scope"][0]
        if e["head"]=="context":
            for c in (d,t):
                assert c["context"][0].split("/")[1]==e["value"]
            assert d["context"][0]!=t["context"][0]
        signatures=[tuple(x["hint"][k][0] for k in ("kind","source","target")) for x in (d,t,e["example"])]
        assert len(set(signatures))==3,(d["id"],signatures)
    def task(c):
        return tuple(c["hint"][k][0] for k in ("domain","kind","source","target"))+(
            c["context"][0] if c.get("context") else None,)
    taught={task(c) for c in cases("discovery")}|{task(e["example"]) for e in instructor.values()}
    assert not taught.intersection(task(c) for c in transfer)
    print("Validated immutable inputs, 60 dialogue cases, 24 independent transfer tasks, 43 previous successes.")


def start(events=()):
    base=read(INIT)
    ledger=previous.lab.Ledger([*base,*events])
    known_context=[row["context"][1] for row in previous.prior.read("train")]
    return ledger, dict(frozen=previous.prior.frozen(),known_context=known_context,
                        old_ids={r["id"] for r in base})


def first(inspector,arm,q):
    # Confirmation is a user turn only in the dialogue panel. Score its unaided proposal elsewhere.
    if arm=="confirm":
        return policy.response(inspector.decode(q)[0])
    return inspector.inspect(q,arm)


def interact(inspector,arm,case,operator):
    q=case["q"]
    before=first(inspector,arm,q)
    accepted=before["accepted"]
    turns=[dict(speaker="user",text=q)]
    request=before
    if arm=="confirm":
        approved=correct(accepted,case)
        turns.extend([dict(speaker="core",act="confirm interpretation",proposal=accepted),
                      dict(speaker="operator",act="vote",approved=approved)])
        if not approved:
            request=inspector.inspect(q,"coverage")
            accepted=None
    learned=False
    addressed=False
    if request["question"]:
        accepted=None
        turns.append(dict(speaker="core",act="clarify",text=request["question"],span=request["span"],
                          kind=request["kind"],reason=request["reason"]))
        # The operator's private rubric and card are consulted only here.
        if case["group"]=="discovery":
            entry=operator[case["id"][1:]]
            addressed=(request["kind"]==entry["head"] and request["span"]==focus(case,entry))
            if addressed:
                ident="lesson-"+case["id"]
                events=[dict(id=ident,step="ask",q=q,term=request["span"],question=request["question"]),
                        dict(id=ident,step="explain",entry=entry,status="hypothesis"),
                        dict(id=ident,step="confirm",speaker="controlled operator",replaces=None,status="confirmed")]
                for event in events:
                    inspector.ledger.apply(event)
                turns.extend([dict(speaker="operator",act="explain",entry=entry),
                              dict(speaker="operator",act="confirm explanation",ref=ident)])
                learned=True
        if not learned:
            turns.append(dict(speaker="operator",act="insufficient",text="Для такого уточнения объяснения нет."))
    return dict(before=before,request=request,turns=turns,localized=addressed,learned=learned,
                accepted=accepted)


def online(folder,record):
    operator=cards()
    panel=training_queries()
    Random(42).shuffle(panel)
    states={}
    conversations={}
    witnesses={}
    for arm in ARMS:
        ledger,options=start()
        prefix=len(ledger.log)
        inspector=policy.Inspector(ledger,**options)
        dialogs={}
        cold={c["id"]:first(inspector,arm,c["q"]) for c in panel}
        for c in panel:
            turn=interact(inspector,arm,c,operator)
            if turn["learned"]:
                inspector=policy.Inspector(ledger,**options)
                # Re-read the same question. No second lesson or retry on refusal.
                after=first(inspector,arm,c["q"])
                turn["after_read"]=after
                turn["accepted"]=after["accepted"]
                if arm=="confirm":
                    approved=correct(turn["accepted"],c)
                    turn["turns"].extend([dict(speaker="core",act="confirm interpretation",proposal=turn["accepted"]),
                                          dict(speaker="operator",act="vote",approved=approved)])
                    if not approved:
                        turn["accepted"]=None
            turn["cold"]=cold[c["id"]]
            turn["before_full"]=correct(turn["before"]["accepted"],c)
            turn["after_full"]=correct(turn["accepted"],c)
            turn["cold_full"]=correct(turn["cold"]["accepted"],c)
            turns=turn["turns"]
            turn["asks"]=sum(t.get("act") in ("confirm interpretation","clarify") for t in turns)
            dialogs[c["id"]]=turn
        states[arm]=ledger.log[prefix:]
        conversations[arm]=dialogs
        witnesses[arm]={c["id"]:first(inspector,arm,c["q"]) for c in panel}
        print(arm,"confirmed",len(states[arm])//3,flush=True)
    save(folder,"dialogues.json.gz",dict(order=[c["id"] for c in panel],arms=conversations),record)
    save(folder,"states.json.gz",states,record)
    save(folder,"live.json.gz",witnesses,record)


def final(folder,record):
    events=read(folder/"states.json.gz")
    live=read(folder/"live.json.gz")
    past=retention()
    references=read(previous.DIR/"scores.json.gz")
    original,options=start()
    cold=policy.Inspector(original,**options)
    raw={}
    for arm in ARMS:
        ledger,options=start(events[arm])
        inspector=policy.Inspector(ledger,**options)
        seen={c["id"]:first(inspector,arm,c["q"]) for c in training_queries()}
        assert seen==live[arm]
        forms={s for e in events[arm] if e["step"]=="explain" for s in e["entry"]["forms"]}
        offered={s for e in cards().values() for s in e["forms"]}
        before=len(ledger.log)
        raw[arm]={}
        for c in cases("transfer")+past:
            answer=first(inspector,arm,c["q"])
            initial=first(cold,arm,c["q"])
            if c in past:
                assert cold.original.predict(c["q"],CUT)==references[c["id"]]["sequential"]["hint"]
            raw[arm][c["id"]]=dict(response=answer,full=correct(answer["accepted"],c),
                cold=initial,cold_full=correct(initial["accepted"],c),
                intended_overlap=any(previous.lab.contains(c["q"],s) for s in offered),
                acquired_overlap=any(previous.lab.contains(c["q"],s) for s in forms))
        assert before==len(ledger.log)
    save(folder,"final.json.gz",raw,record)
    save(folder,"restart.json",dict(matched={a:len(live[a]) for a in ARMS},
        restored_events={a:len(events[a]) for a in ARMS},replayed_initial_events=len(read(INIT))),record)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("step",choices=("audit","online","final"))
    cli.add_argument("action",choices=("verify","record"),default="verify",nargs="?")
    cli.add_argument("folder",type=Path,default=DIR,nargs="?")
    args=cli.parse_args()
    if args.step=="audit":
        audit()
    elif args.step=="online":
        online(args.folder,args.action=="record")
    else:
        final(args.folder,args.action=="record")
