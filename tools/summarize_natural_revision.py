import gzip
import json
from pathlib import Path
from statistics import median
import sys

DIR=Path(__file__).resolve().parents[1]/"docs/maintenance/core_25"


def main():
    scores=json.loads((DIR/"scores.json").read_bytes())
    times=json.loads((DIR/"latency.json").read_bytes())
    panel=json.loads((DIR/"final.json").read_bytes())
    if len(sys.argv)==2:
        print(json.dumps(json.loads(gzip.decompress((DIR/"dialogues.json.gz").read_bytes()))[sys.argv[1]],
                         ensure_ascii=False,indent=2))
        return
    for arm in scores[panel["changes"][0]["id"]]:
        totals=dict(target=0,op=0,edit=0,add_cancel=0,reference=0,wrong_edit=0,necessary_ask=0,extra_ask=0,
                    preserved=0,unchanged=0,lost=0,full=0,partial=0,false_full=0,facts=0,objects=0,kinds=0,steps=0)
        for c in panel["changes"]:
            g=c["grade"]
            r=scores[c["id"]][arm]
            for j,e in enumerate(r["events"]):
                desired=g["actions"][j] if j<len(g["actions"]) else None
                if e:
                    totals["target"]+=int(bool(desired and e[1]==desired[1]))
                    totals["op"]+=int(bool(desired and e[0]==desired[0]))
                    totals["edit"]+=int(e==desired)
                    totals["add_cancel"]+=int(e==desired and e[0] in ("cancel","add"))
                    totals["wrong_edit"]+=int(e!=desired)
            totals["reference"]+=len(r["references"] or [])
            totals["necessary_ask" if g.get("ambiguous") else "extra_ask"]+=int(r["asked"])
            totals["preserved"]+=len(r["retained"])
            totals["unchanged"]+=len(r["unchanged"])
            totals["lost"]+=len(r["lost"])
            totals["steps"]+=r["steps"]
            for k in ("full","partial","false_full","facts","objects","kinds"):
                v=r["final"][k]
                totals[k]+=len(v) if isinstance(v,list) else int(v)
        totals["median_ms"]=median(times[c["id"]][arm] for c in panel["changes"])
        print(arm,json.dumps(totals))
    for arm in ("none","structured","natural"):
        rows=scores["terms_"+arm]
        train=[r for r in rows if "acquired" in r]
        transfer=[r for r in rows if "applied" in r]
        print("terms_"+arm,json.dumps(dict(proposed=sum(r["proposal"] for r in train),
              acquired=sum(r["acquired"] for r in train),expected=sum(r["expected"] for r in train),
              scope=sum(r["scope_correct"] for r in train),admission_errors=sum(not r["correct"] for r in train),
              applied=sum(bool(r["applied"]) for r in transfer),correct_applications=sum(bool(r["applied"]) and r["applied"]==r["expected"] for r in transfer),
              wrong=sum(r["wrong_transfer"] for r in transfer),full=sum(r["full"] for r in transfer),
              partial=sum(r["partial"] for r in transfer),false_full=sum(r["false_full"] for r in transfer),
              facts=sum(len(r["facts"]) for r in transfer),needs_clarification=sum(r["needs_clarification"] for r in transfer),
              median_ms=median(times["terms_"+arm]))))


if __name__=="__main__":
    main()
