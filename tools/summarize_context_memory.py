"""Read sealed per-case scores. Do not change the measurement or the acquisition store."""
import gzip
import json
import argparse
from pathlib import Path
from statistics import median

DIR=Path(__file__).resolve().parents[1]/"docs/maintenance/core_23"


def main():
    rows=json.loads((DIR/"scores.json").read_bytes())
    logs=json.loads(gzip.decompress((DIR/"transfer.json.gz").read_bytes()))
    cases=json.loads((DIR/"final.json").read_bytes())
    times=json.loads((DIR/"latency.json").read_bytes())
    parser=argparse.ArgumentParser(description="Просмотр зафиксированных измерений Core 0.23")
    parser.add_argument("--case",choices=[c["id"] for c in cases])
    parser.add_argument("--arm",default="context",choices=sorted(set(rows[0])-{"id","group"}))
    args=parser.parse_args()
    if args.case:
        log=next(r for r in logs if r["id"]==args.case)
        print(json.dumps({k:log[k] for k in ("project","facets","question","snapshot",args.arm)},
                         ensure_ascii=False,indent=2))
        return
    for arm in (key for key in rows[0] if key not in ("id","group")):
        stats={}
        for when in ("auto","final"):
            grades=[r[arm][when] for r in rows]
            stats[when]=dict(facts=sum(len(g["facts"]) for g in grades),full=sum(g["full"] for g in grades),
                             false_full=sum(g["false_full"] for g in grades),partial=sum(g["partial"] for g in grades),
                             wrong=sum(len(g["wrong"]) for g in grades))
        selected=[]
        for c,l,r in zip(cases,logs,rows,strict=True):
            assert c["id"]==l["id"]==r["id"]
            entry=r[arm]
            if entry["mode"]=="apply":
                card=l[arm]["decision"]["selection"]["candidate"]
                part=c.get("user",{}).get("part",0)
                selected.append(card[0]==c["needs"][part][0])
        stats.update(chosen_right=sum(selected),chosen_wrong=len(selected)-sum(selected))
        stats.update({k:sum(r[arm][k] for r in rows) for k in ("asked","asked_needed","asked_extra","conditional",
                     "condition_fact","condition_matches_intent","auto_steps","steps")})
        stats["ms"]=[round(median(t[arm][i] for t in times.values())) for i in (0,1)]
        print(arm,json.dumps(stats))


if __name__=="__main__":
    main()
