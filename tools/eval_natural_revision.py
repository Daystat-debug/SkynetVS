"""Frozen dialogue replay. Surface utterances are separate from evaluator-only actions."""
import argparse
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import sqlite3
import sys
import tempfile
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_goal_revision as old
import skynet_natural_revision as natural
import skynet_natural_terms as terms

DIR = old.DIR.parent / "core_25"
ARMS = ("structured24","whole_text","lexical","natural","dialog21","context23")


def context(project, facets):
    ctx = old.prior.policy.Context()
    ctx.update([["open",project]] + [["set", k, v] for k,v in facets.items()])
    return ctx


def old_turn(plan, question, reply, arm, records):
    sess = plan.dialog
    steps = 0
    out = sess.first
    if arm == "whole_text":
        src, ground = old.d.loop.read_head(plan.root)
        old.d.loop.head_current(src)
        if src.commit != plan.snapshot:
            raise ValueError("stale_panel_snapshot")
        raw = old.d.loop.investigate(question,plan.root,opener=lambda _:(src,ground),discovery="dialog_ground")
        out, steps = sess.view(raw), len(raw["steps"])
        old.d.loop.head_current(src)
    elif sess.pending:
        ix,log = old.prior.policy.decide(records,context("лаборатория",{}),sess,
                                         "ask_unknown" if arm=="context23" else "dialogue")
        if ix is None:
            out,_,steps = sess.resume(reply)
        else:
            out,_,steps = old.prior.policy.apply(sess,ix,log)
    return old.receipt_value(out,sess.cards), steps


def evaluate_arm(root, targets, offset, src, case, arm, records):
    tick = perf_counter()
    public, gold = case["public"], case["grade"]
    plan = natural.Conversation(root,public["question"],contextual=arm=="natural")
    initial = plan.answer()
    events, asked = [], False
    if arm in ("natural","lexical"):
        plan.receive(public["reply"])
        events = [s["event"] for s in plan.decisions]
        out = plan.finish()
        asked = out.get("reason") == "clarify_revision"
    elif arm == "structured24":
        for event in gold["actions"]:
            if event is None:
                asked = True
                break
            if event[0] == "constraint":
                continue  # Core 0.24 has no constraint editing operation.
            plan.change(event)
            events.append(event)
        out = plan.continue_task()
        if asked and out["state"] != "failed":
            out.update(state="partial" if any(p["claims"] for p in out["parts"]) else "insufficient")
    else:
        initial = old.receipt_value(plan.dialog.first,plan.dialog.cards)
        asked = arm != "whole_text" and bool(plan.dialog.pending)
        out,plan.second_steps = old_turn(plan,public["reformulation"],public["reply"],arm,records)
        if arm=="whole_text" and len(out["parts"])==len(gold["after"]):
            # Evaluation only: a fresh text has no historical slot IDs. Grade in display order.
            for part,(i,_,_) in zip(out["parts"],gold["after"]):
                part["id"]=i
    elapsed = round(1000*(perf_counter()-tick))
    assert max(plan.first_steps,plan.second_steps)<=6
    first = old.score(initial,gold["before"],targets,src,root,offset)
    end = old.score(out,gold["after"],targets,src,root,offset)
    same = [i for i,l,k in gold["before"] if [i,l,k] in gold["after"]]
    if gold.get("ambiguous") and out["state"]=="answered":
        end.update(full=False,false_full=True)
    return (dict(first=first,final=end,events=events,asked=asked,steps=plan.first_steps+plan.second_steps,
                 references=[i for i,parent in gold.get("references",[]) if
                             i<len(plan.slots) and plan.slots[i]["parent"]==parent] if arm in ("structured24","lexical","natural") else None,
                 lost=[i for i in same if i in first["facts"] and i not in end["facts"]],
                 retained=[i for i in same if i in end["joints"]],unchanged=same),
            dict(first=initial,final=out,changes=events,slots=plan.slots,receipts=plan.receipts),elapsed)


def knowledge(workspace, panel, arm):
    logs, grades, times = [], [], []
    with closing(sqlite3.connect(":memory:")) as db:
        store = terms.mem.Store(db)
        for case in panel:
            p,g = case["public"],case["grade"]
            ctx = context(p["project"],p.get("facets",{}))
            root,targets,offset = workspace.source(ctx.project,"original")
            before = deepcopy(store.records())
            t = perf_counter()
            if "statement" in p:
                sess = old.d.Dialogue(root,"list")
                first,_ = sess.start(p["question"])
                offer,reason = terms.propose(sess,ctx,p["statement"]) if arm=="natural" else (None,"disabled")
                if arm=="structured" and p.get("form") and sess.pending:
                    alias,meaning,label,scope,correction = p["form"]
                    offer = terms.Offer(ctx.project,tuple(sorted(scope.items())),alias,meaning,label,
                                        sess.original,first["snapshot"],correction)
                confirmation = None
                if offer and p.get("accept"):
                    # Synthetic user sees the entire suggestion. A mismatching read-back never confirms.
                    a,m,l,s,c = p["accept"]
                    if (offer.alias,offer.meaning,offer.label,dict(offer.scope),offer.correction)==(a,m,l,s,c):
                        confirmation = offer
                status,receipt = terms.admit(store,ctx,sess,case["id"],offer,confirmation)
                records = store.records()
                accepted = status == "scoped_convention"
                grade = dict(acquired=accepted,expected=g["acquire"],proposal=bool(offer),
                             steps=first["steps"]+(receipt["steps"] if receipt else 0),
                             scope_correct=bool(offer and dict(offer.scope)==g.get("scope")),
                             correct=accepted==g["acquire"])
                log = dict(offer=offer.view() if offer else None,reason=reason,status=status,
                           confirmed=bool(confirmation),new_records=records[len(before):])
            else:
                plan = natural.Conversation(root,p["question"])
                ix,lookup = old.prior.policy.decide(before,ctx,plan.dialog,"ask_unknown")
                event = None
                if ix is not None:
                    pending = plan.dialog.pending
                    event = ["memory_object",pending["part"],pending["options"][ix]]
                    plan.change(event)
                if p.get("reply"):
                    plan.receive(p["reply"])
                out = plan.finish()
                src,_ = old.d.loop.read_head(root)
                grade = old.score(out,g["after"],targets,src,root,offset)
                grade.update(applied=event[2] if event else None,expected=g["apply"],
                             steps=plan.first_steps+plan.second_steps,
                             wrong_transfer=bool(event and event[2]!=g["apply"]),
                             needs_clarification=any(p["gap"] in ("object_gap","requirement_gap") for p in out["parts"]))
                assert store.records()==before
                log=dict(selection=lookup,event=event,history=plan.history,out=out,origin="memory" if event else None,
                         steps=plan.first_steps+plan.second_steps)
            times.append(round((perf_counter()-t)*1000))
            logs.append(dict(id=case["id"],**log))
            grades.append(dict(id=case["id"],**grade))
    return grades,logs,times


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode",choices=("record","verify"))
    args = ap.parse_args()
    data = old.old.read(DIR/"final.json")
    fixture = old.old.read(old.prior.DIR/"acquisition.json")
    scores,logs,times = {},{},{}
    with tempfile.TemporaryDirectory() as tmp, closing(sqlite3.connect((old.prior.DIR/"experience.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
        project="лаборатория"
        workspace=old.prior.Workspace(tmp,dict(fixture,projects=[project,"другой"],functions=data["functions"]))
        root,targets,offset=workspace.source(project,"original")
        src,_=old.d.loop.read_head(root)
        records=old.old.AsOf(db,64).records()
        for n,case in enumerate(data["changes"]):
            key=case["id"]
            scores[key],logs[key],times[key]={},{},{}
            for arm in ARMS[n%len(ARMS):]+ARMS[:n%len(ARMS)]:
                scores[key][arm],logs[key][arm],times[key][arm]=evaluate_arm(root,targets,offset,src,case,arm,records)
        for arm in ("none","structured","natural"):
            key="terms_"+arm
            scores[key],logs[key],times[key]=knowledge(workspace,data["knowledge"],arm)
    write=args.mode=="record"
    for name,body in (("scores.json",scores),("dialogues.json.gz",logs)):
        old.old.artifact(DIR/name,body,write)
    if write:
        old.old.artifact(DIR/"latency.json",times,True)
    print("verified",len(data["changes"]),"revision dialogues,",len(data["knowledge"]),"knowledge episodes")


if __name__=="__main__":
    main()
