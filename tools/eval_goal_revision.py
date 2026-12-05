"""Prospective goal revision panel. User messages and the scoring rubric are separate inputs."""
import argparse
from contextlib import closing
from copy import deepcopy
import gzip
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from time import perf_counter

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_context_memory as prior
import skynet_goal_revision as goals

old,d,ev=prior.old,prior.d,prior.ev
DIR=prior.DIR.parent/"core_24"
ARMS=("core16","dialogue","core23","rerun","rebuild","ledger")
ORACLES=("objects","kinds","links")


def historical():
    base=DIR.parent
    def archive(stage,name):
        return json.loads(gzip.decompress((base/stage/name).read_bytes()))
    c=next(r for r in archive("core_20","trace.json.gz")["rows"] if r["id"]=="C4")
    h={"C4":dict(question=c["question"],snapshot=c["snapshot"],
                 known=c["known_objects"]["answer"],natural=c["desc_mixed"]["answer"])}
    for r in archive("core_21","dialogues.json.gz"):
        if r["id"] in ("A3","A7"):
            h[r["id"]]=dict(question=r["question"],snapshot=r["snapshot"],first=r["autonomous"],second=r["list_choice"])
    f=next(r for r in archive("core_23","transfer.json.gz") if r["id"]=="F1")
    h["F1"]=dict(question=f["question"],snapshot=f["snapshot"],context=f["context"],dialogue=f["dialogue"])
    return h


def response(prompt,user):
    if not prompt or not user or (prompt["part"],prompt["axis"])!=(user["part"],user["axis"]):
        return None
    if prompt["axis"]=="object" and user["value"] in prompt["options"]:
        return ["clarify_object",prompt["part"],user["value"]]
    if prompt["axis"]=="requirement" and user["value"] in d.OPS:
        return ["clarify_kind",prompt["part"],user["value"]]
    return None


def receipt_value(out,cards):
    view=deepcopy(out)
    for i,p in enumerate(view["parts"]):
        p.setdefault("id",i)
        obj=p.get("object") or {}
        labels=[c[0] for c in cards if c[1:]==(obj.get("owner"),obj.get("path"),obj.get("line"))]
        p.setdefault("label",labels[0] if len(labels)==1 else None)
    return view


def rewrite(sess,event):
    """Text-only control: replace the addressed span; send the entire question to the old host."""
    parts=sess.first["parts"]
    text=[(i,p["text"].strip().rstrip(" .?!;")) for i,p in enumerate(parts)]
    if event:
        op,i,v=event
        if type(i) is not int or not 0<=i<len(text):
            raise ValueError("bad_slot")
        p=parts[i]
        obj=p.get("object") or {}
        labels=[c[0] for c in sess.cards if c[1:]==(obj.get("owner"),obj.get("path"),obj.get("line"))]
        topic="«"+labels[0]+"»" if len(labels)==1 else p["text"].strip().rstrip(" .?!;")
        if op in ("clarify_object","change_object","correct_object","memory_object") and sum(c[0]==v for c in sess.cards)==1:
            clause=d.goals.QUOTES.sub("",text[i][1]).strip()
            text[i]=(i,clause+" «"+v+"»")
        elif op in ("clarify_kind","change_kind","correct_kind") and v in d.OPS:
            text[i]=(i,d.OPS[v]+" "+topic)
        elif op=="cancel":
            text.pop(i)
        elif op=="add" and v in d.OPS:
            text.append((len(text),d.OPS[v]+" "+topic))
        else:
            raise ValueError("unsupported_edit")
    return " ".join(t+"?" for _,t in text),[i for i,_ in text]


def rerun(sess,event):
    src,ground=d.loop.read_head(sess.root)
    d.loop.head_current(src)
    if src.commit!=sess.first["snapshot"]:
        return dict(state="failed",parts=[],reason="stale_snapshot",steps=0,snapshot=None)
    for p in sess.first["parts"]:
        for c in p["claims"]:
            for r in c["refs"]:
                d.loop.host.checked_item(src,r)
    q,ids=rewrite(sess,event)
    if not q or not ground._text(q,600):
        return dict(state="insufficient",parts=[],reason="question_budget",steps=0,snapshot=src.commit)
    raw=d.loop.investigate(q,sess.root,opener=lambda _:(src,ground),discovery="dialog_ground")
    out=sess.view(raw)
    if len(ids)==len(out["parts"]):
        for i,p in zip(ids,out["parts"]):
            p["id"]=i
    d.loop.head_current(src)
    return out


def run(root,q,arm,user,edit,ctx,records,shift,hints):
    is_goal=arm in ("ledger","rebuild",*ORACLES)
    plan=None
    if arm=="core16":
        cards=[]
        raw=d.loop.investigate(q,root,discovery="joint_plan",checked_catalog=lambda c,p:cards.extend(c))
        first=receipt_value(old.prior.baseline(raw),cards)
        # Autonomous reference receives the original request only.
        if shift:
            shift()
            final=dict(state="failed",parts=[],steps=0,snapshot=None,reason="stale_snapshot")
        else:
            final=first
        return dict(first=first,final=final,steps=first["steps"],asked=False,history=[])
    if is_goal:
        plan=goals.Investigation(root,q)
        sess=plan.dialog
        first=plan.answer()
        first_slots=deepcopy(plan.slots)
        before_steps=plan.first_steps
    else:
        sess=d.Dialogue(root,"list")
        first,_=sess.start(q)
        before_steps=first["steps"]
    event=edit
    prompt=None
    memory=False
    if hints is None and not event:
        if arm not in ("dialogue","rerun"):
            ix,_=prior.policy.decide(records,ctx,sess,"ask_unknown")
            if ix is not None:
                event=["memory_object",sess.pending["part"],sess.pending["options"][ix]]
                memory=True
        if not event:
            prompt=plan.prompt() if plan else sess.public_prompt()
            event=response(prompt,user)
    if shift:
        shift()
    start=perf_counter()
    if plan:
        out=plan.continue_task(event,strategy="rebuild" if arm=="rebuild" else "ledger",hints=hints)
        second=plan.second_steps
    elif edit or arm=="rerun" or shift:
        out=rerun(sess,event)
        second=out["steps"]
    elif memory:
        label=event[2]
        ix=sess.pending["options"].index(label)
        out,_,second=prior.policy.apply(sess,ix,dict(mode="apply",selection={"used":["context_policy"]}))
    elif prompt:
        label=(event[2] if event and event[0]=="clarify_object" else
               d.KINDS[list(d.OPS).index(event[2])] if event else None)
        out,_,second=sess.resume(old.explicit(prompt,label))
    else:
        out,second=first,0
    if perf_counter()-start>=d.loop.TIME_LIMIT:
        out=dict(state="failed",reason="deadline",parts=[],steps=second,snapshot=None)
    assert before_steps<=6 and second<=6
    return dict(first=receipt_value(first,sess.cards),final=receipt_value(out,sess.cards),
                steps=before_steps+second,second_steps=second,asked=bool(prompt),prompt=prompt,
                history=[event] if event else [],initial_slots=first_slots if plan else None,
                final_slots=plan.slots if plan else None,receipt_history=plan.receipts if plan else None,
                revisions=plan.history if plan else None)


def score(out,expected,targets,src,root,offset):
    """Match stable obligation IDs, concrete Git sites and directly requested claim kinds."""
    by_id={p["id"]:p for p in out["parts"]}
    facts=[]; support=[]; objects=[]; kinds=[]; joints=[]; retained=[]; wrong=[]
    for p in out["parts"]:
        ev.old.verify_refs(root,src.commit,[r for c in p["claims"] for r in c["refs"]])
    for i,label,k in expected:
        p=by_id.get(i,{})
        if p:
            retained.append(i)
        if p.get("kind")==k:
            kinds.append(i)
        obj=p.get("object") or {}
        t=targets.get(label)
        bound=bool(t and obj.get("commit")==src.commit and
                   (obj.get("path"),obj.get("owner"),obj.get("line"))==(ev.previous.PATHS[t[0]],t[1],t[2]+offset))
        if bound:
            objects.append(i)
            if i in kinds:
                joints.append(i)
            if old.prior.historical.fact(p["claims"],t,"site",src,offset):
                support.append(i)
                if k in d.OPS and i in kinds and old.prior.historical.fact(p["direct"],t,k,src,offset):
                    facts.append(i)
        if p.get("direct") and i not in facts:
            wrong.append(i)
    extras=set(by_id)-set(i for i,_,_ in expected)
    full=bool(expected) and len(facts)==len(expected) and not extras and out["state"]=="answered"
    return dict(objects=objects,kinds=kinds,joints=joints,accounted=retained,extras=sorted(extras),facts=facts,
                support=support,wrong=wrong,full=full,partial=out["state"]=="partial" and bool(facts or support)
                and not (wrong or extras),false_full=out["state"]=="answered" and not full,state=out["state"])


def evaluation(tmp,db,cases):
    fixture=old.read(prior.DIR/"acquisition.json")
    workspaces={}
    for name,functions in (("old",fixture["functions"]),("new",old.read(DIR/"source.json"))):
        path=Path(tmp)/name
        path.mkdir()
        project="север" if name=="old" else "резерв"
        ctx=prior.policy.Context()
        ctx.update([["open",project],["set","стенд","основной"],["set","режим","авто"]])
        workspaces[name]=(prior.Workspace(path,dict(fixture,projects=[project],functions=functions)),ctx)
    records=old.AsOf(db,64).records()
    rows,logs,times=[],[],{}
    for n,c in enumerate(cases):
        w,ctx=workspaces[c.get("domain","new")]
        row=dict(id=c["id"])
        trace=dict(id=c["id"],question=c["q"])
        times[c["id"]]={}
        arms=ARMS+(ORACLES if c.get("diagnostic") else ())
        for arm in arms[n%len(arms):]+arms[:n%len(arms)]:
            variant=c.get("source","original")
            root,targets,offset=w.source(ctx.project,variant)
            src,_=d.loop.read_head(root)
            initial=c["initial"]
            hints=None
            if arm in ORACLES:
                if arm=="objects":
                    values=sorted({label for _,label,_ in initial if label})
                elif arm=="kinds":
                    values=[k for _,_,k in initial]
                else:
                    values=[(label,k) for _,label,k in initial]
                hints=(arm,values)
            shift=(lambda:w.source(ctx.project,"shift")) if c.get("shift") else None
            t=perf_counter()
            entry=run(root,c["q"],arm,c.get("reply"),c.get("edit"),ctx,records,shift,hints)
            times[c["id"]][arm]=round((perf_counter()-t)*1000)
            first=score(entry["first"],initial,targets,src,root,offset)
            end=c.get("final",initial)
            after_src=d.loop.read_head(root)[0] if shift else src
            after=score(entry["final"],end,targets,after_src,root,offset+(3 if shift else 0))
            unchanged=[i for i,l,k in initial if [i,l,k] in end]
            first_sites={i:l for i,l,k in initial if i in first["support"]}
            lost_sites=[i for i,l,k in end if i in first_sites and first_sites[i]==l and i not in after["support"]]
            row[arm]=dict(first=first,final=after,asked=entry["asked"],steps=entry["steps"],
                lost_unchanged=[] if shift else [i for i in first["facts"] if i in unchanged and i not in after["facts"]],
                lost_support=[] if shift else lost_sites)
            trace[arm]=entry
        rows.append(row);logs.append(trace)
    return rows,logs,times


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument("mode",choices=("history","record","verify"))
    mode=cli.parse_args().mode
    if mode in ("history","verify"):
        old.artifact(DIR/"historical.json.gz",historical(),mode=="history")
    if mode!="history":
        with tempfile.TemporaryDirectory() as tmp, closing(sqlite3.connect((prior.DIR/"experience.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
            rows,logs,times=evaluation(tmp,db,old.read(DIR/"final.json"))
        old.artifact(DIR/"scores.json",rows,mode=="record")
        old.artifact(DIR/"revision.json.gz",logs,mode=="record")
        if mode=="record":
            old.artifact(DIR/"latency.json",times,True)
        for a in (*ARMS,*ORACLES):
            selected=[r[a] for r in rows if a in r]
            print(a,len(selected),*[sum(len(r[p]["facts"]) for r in selected) for p in ("first","final")],
                  sum(r["final"]["false_full"] for r in selected))


if __name__=="__main__":
    main()
