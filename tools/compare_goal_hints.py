"""Matched no-hint/no-user control for the three diagnostic interventions."""
from contextlib import closing
import argparse
from pathlib import Path
import sqlite3
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_goal_revision as lab


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("record","verify"))
    mode=parser.parse_args().mode
    cases=[c for c in lab.old.read(lab.DIR/"final.json") if c.get("diagnostic")]
    plan=dict(lab.old.read(lab.prior.DIR/"acquisition.json"),projects=["резерв"],functions=lab.old.read(lab.DIR/"source.json"))
    ctx=lab.prior.policy.Context()
    ctx.update([["open","резерв"],["set","стенд","основной"],["set","режим","авто"]])
    rows=[]
    with tempfile.TemporaryDirectory() as tmp,closing(sqlite3.connect((lab.prior.DIR/"experience.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
        w=lab.prior.Workspace(tmp,plan)
        records=lab.old.AsOf(db,64).records()
        for c in cases:
            assert c.get("domain","new")=="new" and "edit" not in c and not c.get("shift")
            root,targets,offset=w.source(ctx.project,c.get("source","original"))
            src,_=lab.d.loop.read_head(root)
            trace=lab.run(root,c["q"],"ledger",None,None,ctx,records,None,None)
            rows.append(dict(id=c["id"],steps=trace["steps"],score=lab.score(trace["final"],c["initial"],targets,src,root,offset)))
    lab.old.artifact(lab.DIR/"unaided.json",rows,mode=="record")
    print("tasks, facts, full",len(rows),sum(len(r["score"]["facts"]) for r in rows),sum(r["score"]["full"] for r in rows))


if __name__=="__main__":
    main()
