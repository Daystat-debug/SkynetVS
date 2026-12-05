"""Inspect stored goal revisions and aggregate the frozen per-obligation rubric."""
import argparse
import gzip
import json
from pathlib import Path
from statistics import median

DIR=Path(__file__).resolve().parents[1]/"docs/maintenance/core_24"


def main():
    rows=json.loads((DIR/"scores.json").read_bytes())
    cases=json.loads((DIR/"final.json").read_bytes())
    times=json.loads((DIR/"latency.json").read_bytes())
    cli=argparse.ArgumentParser()
    cli.add_argument("--case",choices=[r["id"] for r in rows])
    cli.add_argument("--arm",default="ledger")
    args=cli.parse_args()
    if args.case:
        logs=json.loads(gzip.decompress((DIR/"revision.json.gz").read_bytes()))
        row=next(r for r in logs if r["id"]==args.case)
        if args.arm not in row:
            cli.error("arm absent for this question")
        print(json.dumps(row[args.arm],ensure_ascii=False,indent=2))
        return
    for arm in dict.fromkeys(a for row in rows for a in row if a!="id"):
        selected=[(c,r[arm]) for c,r in zip(cases,rows,strict=True) if arm in r]
        summary={}
        for phase in ("first","final"):
            scores=[r[phase] for _,r in selected]
            summary[phase]={k:sum(len(s[k]) for s in scores) for k in ("objects","kinds","joints","facts","support","accounted","extras")}
            summary[phase].update({k:sum(s[k] for s in scores) for k in ("full","partial","false_full")})
        summary.update(asked=sum(r["asked"] for _,r in selected),steps=sum(r["steps"] for _,r in selected),
            lost=sum(len(r["lost_unchanged"]) for _,r in selected),lost_sites=sum(len(r["lost_support"]) for _,r in selected),
            revision_exact=sum(not r["final"]["extras"] and len(r["final"]["joints"])==len(c["final"])
                               for c,r in selected if c.get("edit") and not c.get("shift")),
            median_ms=round(median(times[c["id"]][arm] for c,r in selected)))
        print(arm,json.dumps(summary))


if __name__=="__main__":
    main()
