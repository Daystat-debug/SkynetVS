"""Report all sealed endpoints and exact denominators without changing the evaluator."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_real_inquiry as ev


def summary(audited=False):
    panel=ev.read(ev.DIR/"final.json")
    grades=ev.read(ev.DIR/("audited_scores.json" if audited else "final_scores.json"))
    times=ev.read(ev.DIR/"final_ms.json")
    trace=json.loads(gzip.decompress((ev.DIR/"final_trace.json.gz").read_bytes()))
    def aggregate(arm,phase,cases):
        entries=[(c,grades[c["id"]][arm][phase]) for c in cases if phase in grades[c["id"]].get(arm,{})]
        if not entries:
            return {}
        elapsed=[times[c["id"]][arm][-1 if phase=="after" else 0] for c,_ in entries]
        return dict(n=len(entries),facts=sum(len(g["hit"]) for _,g in entries),available=sum(g["available"] for _,g in entries),
                    **{k:sum(g[k] for _,g in entries) for k in ("full","partial","false_full","limit_ok","asked","steps")},
                    foreign_claims=sum(len(g["foreign"]) for _,g in entries),ms=median(elapsed),
                    cases_with_foreign=sum(bool(g["foreign"]) for _,g in entries))
    report={}
    for subset,cases in (("all",panel),("explicit",[c for c in panel if c["explicit"]]),
                         ("natural",[c for c in panel if not c["explicit"]]),
                         ("dialogue",[c for c in panel if "reply" in c["public"]]),
                         ("restated",[c for c in panel if c["public"].get("restated")])):
        report[subset]={phase:{arm:aggregate(arm,phase,cases) for arm in (*ev.ARMS,"restart","oracle")
                              if aggregate(arm,phase,cases)} for phase in ("first","after")}
    report["groups"]={group:aggregate("joint","first",[c for c in panel if c["group"]==group])
                      for group in sorted({c["group"] for c in panel})}
    report["joint_routes"]=Counter(t["joint"]["first"]["plan"] for t in trace.values())
    report["policy_choices"]=Counter((t["pooled"]["first"].get("selection") or {}).get("chosen") or "no_fork"
                                     for t in trace.values())
    return report


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("mode",choices=("record","verify","show"))
    ap.add_argument("--audited",action="store_true")
    opts=ap.parse_args()
    mode=opts.mode
    data=summary(opts.audited)
    if mode!="show":
        ev.archive("audited_summary.json" if opts.audited else "summary.json",data,mode=="record")
    for arm,v in data["all"]["first"].items():
        print(arm,v)
