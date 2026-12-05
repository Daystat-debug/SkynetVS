"""Supplemental literal-text control: replay identical actual feedback and preserve untouched spans."""
from pathlib import Path
import argparse
import gzip
import json
import sys
import tempfile
from time import monotonic

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_goal_revision as lab


def replace_span(sess,event):
    q=sess.original
    op,i,value=event
    span=lab.d.loop.task_parts.split(q)[i]
    left,right=q[:span["start"]],q[span["end"]:]
    original=span["text"]
    if op=="cancel":
        return (left+right).strip()
    if op in ("clarify_object","change_object","correct_object","memory_object"):
        if sum(c[0]==value for c in sess.cards)!=1:
            raise ValueError("not_a_current_option")
        quoted="«"+value+"»"
        matches=list(lab.d.goals.QUOTES.finditer(original))
        if len(matches)==1:
            m=matches[0]
            return left+original[:m.start()]+quoted+original[m.end():]+right
        return left+original.rstrip(" .?!;")+" "+quoted+"? "+right
    obj=sess.first["parts"][i].get("object") or {}
    labels=[c[0] for c in sess.cards if c[1:]==(obj.get("owner"),obj.get("path"),obj.get("line"))]
    topic="«"+labels[0]+"»" if len(labels)==1 else original.strip().rstrip(" .?!;")
    clause=lab.d.OPS[value]+" "+topic+"?"
    return q.rstrip()+" "+clause if op=="add" else left+clause+" "+right


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("record","verify"))
    parser.add_argument("--raw",action="store_true",help="replay the initial control before trimming boundary whitespace")
    options=parser.parse_args()
    cases=lab.old.read(lab.DIR/"final.json")
    traces=json.loads(gzip.decompress((lab.DIR/"revision.json.gz").read_bytes()))
    result=[]
    with tempfile.TemporaryDirectory() as tmp:
        workspaces={}
        for domain in ("old","new"):
            subdir=Path(tmp)/domain
            subdir.mkdir()
            fixture=lab.old.read(lab.prior.DIR/"acquisition.json")
            if domain=="new":
                fixture["functions"]=lab.old.read(lab.DIR/"source.json")
            workspaces[domain]=lab.prior.Workspace(subdir,dict(fixture,projects=["control"]))
        for case,trace in zip(cases,traces,strict=True):
            assert case["id"]==trace["id"]
            workspace=workspaces[case.get("domain","new")]
            root,targets,offset=workspace.source("control",case.get("source","original"))
            sess=lab.d.Dialogue(root,"list")
            first,_=sess.start(case["q"])
            out=first
            q=case["q"]
            events=trace["ledger"]["history"]
            src,ground=lab.d.loop.read_head(root)
            second=0
            start=monotonic()
            if case.get("shift"):
                workspace.source("control","shift")
            if events or case.get("shift"):
                try:
                    lab.d.loop.head_current(src)
                    if first["snapshot"]!=src.commit:
                        raise lab.d.loop.host.Rejected("stale_snapshot")
                    for p in first["parts"]:
                        for c in p["claims"]:
                            for ref in c["refs"]:
                                lab.d.loop.host.checked_item(src,ref)
                    q=replace_span(sess,events[0])
                    if not options.raw:
                        q=q.strip()
                    if not ground._text(q,600):
                        raise lab.d.loop.host.Rejected("question_budget")
                    raw=lab.d.loop.investigate(q,root,opener=lambda _:(src,ground),discovery="dialog_ground")
                    out=sess.view(raw)
                    second=len(raw["steps"])
                    ids=list(range(len(first["parts"])))
                    op,i,_=events[0]
                    if op=="add":
                        ids.append(len(ids))
                    if op=="cancel":
                        ids.remove(i)
                    if len(ids)==len(out["parts"]):
                        for j,p in zip(ids,out["parts"]):
                            p["id"]=j
                    lab.d.loop.head_current(src)
                except lab.d.loop.host.Rejected as exc:
                    out=dict(state="failed",reason=str(exc),parts=[],steps=second,snapshot=None)
            if monotonic()-start>=lab.d.loop.TIME_LIMIT:
                out=dict(state="failed",reason="deadline",parts=[],steps=second,snapshot=None)
            assert first["steps"]<=6 and second<=6
            grade=lab.score(lab.receipt_value(out,sess.cards),case.get("final",case["initial"]),
                            targets,src,root,offset)
            result.append(dict(id=case["id"],query=q,events=events,steps=first["steps"]+second,score=grade))
    name="literal_rerun.json" if options.raw else "literal_normalized.json"
    lab.old.artifact(lab.DIR/name,result,options.mode=="record")
    print("facts full false_full steps",sum(len(r["score"]["facts"]) for r in result),
          sum(r["score"]["full"] for r in result),sum(r["score"]["false_full"] for r in result),sum(r["steps"] for r in result))


if __name__=="__main__":
    main()
