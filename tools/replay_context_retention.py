"""Historical diagnostic only: project-wide declarations from 0.22 have empty conditions."""
from contextlib import closing
import argparse
from pathlib import Path
import sqlite3
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_context_memory as lab


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("record","verify"))
    mode=parser.parse_args().mode
    old=lab.old
    cases=old.read(old.DIR/"final.json")
    plan=old.read(old.DIR/"acquisition.json")
    scores=old.read(old.DIR/"scores.json")
    ctx=lab.policy.Context()
    ctx.update([["open","historical"]])
    rows=[]
    with tempfile.TemporaryDirectory() as tmp,closing(sqlite3.connect((old.DIR/"experience.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
        root=old.clone(tmp)
        variant=None
        for c,record in zip(cases,scores,strict=True):
            assert c["id"]==record["id"]
            if c.get("source","original")!=variant:
                variant=c.get("source","original")
                targets,offset=old.fixture(root,plan,variant)
                src,_=lab.d.loop.read_head(root)
            events=[dict(e,project=ctx.project,scope={}) for e in old.AsOf(db,c.get("asof",len(plan["episodes"]))).records()]
            def respond(prompt):
                return old.explicit(prompt,c.get("visible")) if prompt["axis"]==c.get("axis","object") else "не знаю"
            trace,_=lab.run_arm(root,c["question"],ctx,events,"context",respond)
            row=dict(id=c["id"],asked=trace["reply"] is not None,reason=trace["decision"]["reason"])
            same=row["asked"]==record["terms"]["asked"]
            for k,name in (("auto","auto"),("final","answer")):
                g=old.prior.grade(trace[name],c,targets,src,root,offset)
                row[k]={metric:g[metric] for metric in ("facts","full","false_full","wrong","state")}
                same &= all(v==record["terms"][k][metric] for metric,v in row[k].items())
            rows.append(dict(row,same=same))
    old.artifact(lab.DIR/"retention.json",rows,mode=="record")
    print("same outcomes",sum(r["same"] for r in rows),"/",len(rows))


if __name__=="__main__":
    main()
