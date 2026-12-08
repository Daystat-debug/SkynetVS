"""Blind prose readout and independent recount of archived decisions."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_core47 as exp
import audit_linked_obligations as paths


def tokens(case_id,model):
    return hashlib.sha256(("core47-read|"+model+"|"+case_id).encode()).hexdigest()[:10]


def blind(raw):
    rows=[]
    for model in exp.MODELS:
        for ident,r in raw[model+"-prose"]["rows"].items():
            rows.append((ident,tokens(ident,model),model,r))
    return sorted(rows,key=lambda x:(x[0],x[1]))


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("panel",choices=("diagnostic","calibration","control"))
    cli.add_argument("action",choices=("blind","record","verify"))
    args=cli.parse_args()
    panel=args.panel
    data=exp.cases(panel)
    raw=exp.read(exp.DIR/(panel+"-raw.json.gz"))
    if args.action=="blind":
        for ident,token,_,r in blind(raw):
            print(ident,token,data[ident]["q"]," | "," ".join(r["output"].split()))
        return
    labels={}
    for line in (exp.DIR/(panel+"-reading.txt")).read_text(encoding="utf-8").splitlines():
        ident,token,flags,note=line.split("|",3)
        assert len(flags)==3 and set(flags)<={"0","1"} and (flags=="111" or note)
        assert (ident,token) not in labels
        labels[ident,token]=flags
    results={}
    for ident,token,model,r in blind(raw):
        f=labels.pop((ident,token))
        results.setdefault(model,{})[ident]=f
    assert not labels
    scores=exp.read(exp.DIR/(panel+"-scores.json.gz"))
    summary=exp.read(exp.DIR/(panel+"-summary.json"))
    out={}
    for model,rs in results.items():
        v={}
        for name,neg in (("positive",False),("negative",True)):
            group={k:f for k,f in rs.items() if k.startswith("N")==neg}
            v[name]=dict(n=len(group),relation=sum(f[0]=="1" for f in group.values()),
                modifiers=sum(f[1]=="1" for f in group.values()),unknown=sum(f[2]=="1" for f in group.values()),
                full=sum(f=="111" for f in group.values()),
                full_prose_missed_graph=[k for k,f in group.items() if f=="111" and not scores[k]["arms"][model+"-fragments"]["exact"]])
        v["pairs"]=[k[:-1] for k in rs if k.startswith("C") and k.endswith("a") and rs[k]==rs.get(k[:-1]+"b")=="111"]
        out[model]=v
    for arm in scores[next(iter(data))]["arms"]:
        totals=Counter()
        for k,row in scores.items():
            c=data[k]
            item=row["arms"][arm]
            g=item["graph"]
            exact=False
            if g:
                gold=exp.P.lab.gold(c)
                diff=paths.explain(g,gold,c)
                exact=not any(diff[f] for f in ("extra","missing","missing_base")) and g["status"]==gold["status"]
            assert exact==item["exact"]
            neg=k.startswith("N")
            acc=item["host_decision"]["accepted"]
            assert acc==exp.accepted(item,summary[arm]["policy"])
            totals[neg,"full"]+=exact
            totals[neg,"wrong"]+=acc and (not exact or neg)
            totals[neg,"correct"]+=acc and exact and not neg
        for neg,key in ((True,"negative"),(False,"positive")):
            assert all(summary[arm][key][f]==totals[neg,f] for f in ("full","wrong","correct"))
    exp.save(exp.DIR/(panel+"-reading.json"),out,args.action=="verify")


if __name__=="__main__":
    main()
