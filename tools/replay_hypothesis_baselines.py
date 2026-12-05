"""Historical first-turn controls on the sealed 0.26 panel, without an extra research call."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_hypothesis_lab as ev


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("mode",choices=("record","verify"))
    write=ap.parse_args().mode=="record"
    rows,logs={},{}
    old=ev.old
    with tempfile.TemporaryDirectory() as tmp, closing(sqlite3.connect(
            (old.prior.DIR/"experience.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
        records=old.old.AsOf(db,64).records()
        ctx=ev.prior.context("контроль 0.26",{})
        root=old.old.clone(tmp)
        for group in old.old.read(ev.DIR/"final.json"):
            src,_=ev.fixture(root,group["source"])
            pins=ev.pin_map(src)
            for case in group["cases"]:
                i=case["id"]
                rows[i],logs[i]={},{}
                for arm in ("core21","core23","core24"):
                    # Adapt the existing public view; the evidence scorer stays identical.
                    class First:
                        def __init__(self,repo,question):
                            session=old.d.Dialogue(repo,"list")
                            self.out,_=session.start(question)
                            self.first_steps=self.out["steps"]
                            if arm=="core23":
                                ix,_=old.prior.policy.decide(records,ctx,session,"ask_unknown")
                                if ix is not None:
                                    raise ValueError("unexpected_cross_project_nomination")

                        def answer(self):
                            return self.out
                    adapter=old.goals.Investigation if arm=="core24" else First
                    with patch.object(ev.prior.natural,"Conversation",adapter):
                        out=ev.previous(root,case["question"],"core25")
                    rows[i][arm]=ev.score(case,out,src,pins,group["truth"],arm)
                    logs[i][arm]=out
    for name,data in (("historical_scores.json",rows),("historical_trace.json.gz",logs)):
        old.old.artifact(ev.DIR/name,data,write)
    for arm in next(iter(rows.values())):
        print(arm,[(k,sum(len(r[arm][k]) if isinstance(r[arm][k],list) else r[arm][k] for r in rows.values()))
                   for k in ("facts","full","partial","false_full","steps")])


if __name__=="__main__":
    main()
