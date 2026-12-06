"""Audit archived Core 0.42 turns and aggregate the preregistered endpoints."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_gap_detection as run


def summary(folder):
    archive=run.read(folder/"dialogues.json.gz")
    final=run.read(folder/"final.json.gz")
    streams=run.read(folder/"states.json.gz")
    cards=run.cards()
    totals={}
    for arm,dialogs in archive["arms"].items():
        totals[arm]=result={}
        events=iter(streams[arm])
        for ident in archive["order"]:
            turn=dialogs[ident]
            if not turn["learned"]:
                assert not any(t.get("act")=="explain" for t in turn["turns"])
                continue
            c=next(x for x in run.cases("discovery") if x["id"]==ident)
            entry=cards[ident[1:]]
            assert turn["request"]["span"]==run.focus(c,entry) and turn["request"]["kind"]==entry["head"]
            ask,explanation,confirmation=(next(events) for _ in range(3))
            assert (ask["step"],explanation["step"],confirmation["step"])==("ask","explain","confirm")
            assert ask["id"]==explanation["id"]==confirmation["id"]=="lesson-"+ident
            assert explanation["entry"]==entry and ask["term"]==turn["request"]["span"]
        assert next(events,None) is None
        for split in ("discovery","familiar","negative"):
            rows=run.cases(split)
            turns=[dialogs[c["id"]] for c in rows]
            for c,t in zip(rows,turns):
                assert t["turns"][0]==dict(speaker="user",text=c["q"])
                assert all(t[key]==run.correct(ans,c) for key,ans in (
                    ("before_full",t["before"]["accepted"]),("after_full",t["accepted"]),("cold_full",t["cold"]["accepted"])))
            result[split]=dict(n=len(rows),cold_full=sum(t["cold_full"] for t in turns),
                before_full=sum(t["before_full"] for t in turns),after_full=sum(t["after_full"] for t in turns),
                before_accept=sum(t["before"]["accepted"] is not None for t in turns),
                after_accept=sum(t["accepted"] is not None for t in turns),
                localized=sum(t["localized"] for t in turns),questions_with_request=sum(t["asks"]>0 for t in turns),
                requests=sum(t["asks"] for t in turns))
        for group in ("entity","context"):
            ids=[i for i,e in cards.items() if e["head"]==group]
            result[group]=dict(n=len(ids), localized=sum(dialogs["D"+i]["localized"] for i in ids),
                full_after=sum(dialogs["D"+i]["after_full"] for i in ids),transfer=sum(final[arm]["T"+i]["full"] for i in ids))
        for split,rows in (("transfer",run.cases("transfer")),("retention",run.retention())):
            records=[final[arm][c["id"]] for c in rows]
            for c,r in zip(rows,records):
                assert r["full"]==run.correct(r["response"]["accepted"],c)
            result[split]=dict(n=len(rows),cold_full=sum(r["cold_full"] for r in records),
                proposals_full=sum(run.correct(r["response"]["proposal"],c) for c,r in zip(rows,records)),
                full=sum(r["full"] for r in records),requests=sum(bool(r["response"]["question"]) for r in records),
                intended_overlap=sum(r["intended_overlap"] for r in records),
                intended_overlap_full=sum(r["intended_overlap"] and r["full"] for r in records),
                acquired_overlap=sum(r["acquired_overlap"] for r in records),
                acquired_overlap_full=sum(r["acquired_overlap"] and r["full"] for r in records),
                gained=[c["id"] for c,r in zip(rows,records) if not r["cold_full"] and r["full"]],
                lost=[c["id"] for c,r in zip(rows,records) if r["cold_full"] and not r["full"]])
    return totals


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action",choices=("record","verify"))
    cli.add_argument("folder",type=Path,default=run.DIR,nargs="?")
    args=cli.parse_args()
    run.save(args.folder,"summary.json",summary(args.folder),args.action=="record")
