"""Independent readout of stored Core 0.44 outputs; no prediction or fitting."""
import argparse
from collections import Counter
import copy
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_linked_obligations as lab


def assertions(g,q):
    lookup={n["id"]:n for part in lab.sm.PARTS for n in g[part]}
    def unpack(n):
        assert q[n["start"]:n["end"]]==n["quote"]
        owner=n["owner"]
        parent=unpack(lookup[owner]) if owner in lookup else (owner,)
        return parent+((n["relation"],n["value"],n["negative"],n["start"],n["end"],n["quote"]),)
    return Counter(unpack(n) for n in lookup.values())


def explain(g,target,c):
    actual=assertions(g,c["q"])
    wanted=assertions(target,c["q"])
    missing_base=[f for f,(v,s) in c["base"].items() if f not in g["base"] or
                  g["base"][f][0]!=v or g["base"][f][1] not in c.get("quotes",{}).get(f,[s])]
    return dict(missing_base=missing_base,missing=list((wanted-actual).elements()),
                extra=list((actual-wanted).elements()),status=g["status"])


def audit(folder):
    raw=lab.read(folder/"structures.json.gz")
    summary=lab.read(folder/"summary.json")
    rows=lab.panel("pairs")+lab.panel("single")+lab.panel("negative")+lab.history()
    assert len(raw)==len(rows)==103
    errors={}
    for c in rows:
        rec=raw[c["id"]]
        assert c["q"]==rec["q"]
        target=lab.gold(c)
        for arm,item in rec["arms"].items():
            g=item["graph"]
            assert all(s in c["q"] for _,s in g["base"].values())
            diff=explain(g,target,c)
            complete=not any(diff[k] for k in ("missing","extra","missing_base")) and target["status"]==g["status"]
            assert complete==item["score"]["full"]
            if arm=="linked" and not complete:
                errors[c["id"]]=dict(**diff,wrong_accepted=item["score"]["wrong_accepted"])
    # Post-run reading: showing a formula is itself a presentation obligation.
    c=next(x for x in rows if x["id"]=="P12a")
    add=lab.sm.node("answer","format","formula","формулу",c["q"].index("формулу"))
    extra_target=copy.deepcopy(c)
    extra_target["nodes"]=sorted(c["nodes"]+[add],key=lambda n:n["start"])
    sensitivity={}
    for arm,item in raw["P12a"]["arms"].items():
        diff=explain(item["graph"],lab.gold(extra_target),extra_target)
        assert diff["missing"]
        s=summary[arm]
        sensitivity[arm]=dict(positive=s["positive"]["scores"]["correct_accepted"]-int(item["score"]["correct_accepted"]),
            pairs=s["both_correct"]-int(s["pairs"]["P12"]["both"]),
            wrong_positive=s["positive"]["scores"]["wrong_accepted"]+int(item["score"]["correct_accepted"]))
    historical=lab.read(lab.prev.old.previous.DIR/"scores.json.gz")
    same=sum(raw[c["id"]]["arms"]["quad"]["graph"]["base"]==historical[c["id"]]["sequential"]["hint"] for c in lab.history())
    subsets={}
    for name in lab.ARMS:
        sub=Counter()
        for c in rows[:48]:
            gold=assertions(lab.gold(c),c["q"])
            actual=assertions(raw[c["id"]]["arms"][name]["graph"],c["q"])
            for p,n in gold.items():
                families=[]
                if len(p)>2:
                    families.append("nested")
                if p[-1][2]:
                    families.append("negated")
                for k in families:
                    sub[k+"_expected"]+=n
                    sub[k+"_restored"]+=min(n,actual[p])
        subsets[name]=sub
    return errors,dict(historical_raw_identical=same,question_count=len(raw),arm_count=len(lab.ARMS),
        attachment_diagnostics=subsets,post_run_P12a=dict(additional_obligation=add,frozen_predictions=sensitivity))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action",choices=("record","verify"))
    cli.add_argument("folder",type=Path,nargs="?",default=lab.DIR)
    args=cli.parse_args()
    errors,checks=audit(args.folder)
    lab.save(args.folder,"errors.json.gz",errors,args.action=="record")
    lab.save(args.folder,"audit.json",checks,args.action=="record")
