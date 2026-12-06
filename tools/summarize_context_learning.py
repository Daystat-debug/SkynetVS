"""Aggregate immutable Core 0.40 outcomes under the preregistered pair and safety criteria."""
import argparse
from collections import defaultdict
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_context_learning as lab


def summarize():
    g=lab.bench.read("final_gold")
    s=lab.packed(lab.DIR,"scores.json.gz")
    final=lab.packed(lab.DIR,"proposals.json.gz")
    cal=lab.packed(lab.DIR,"calibrated.json.gz")
    pairs=defaultdict(lambda:defaultdict(list))
    for i,gold in g.items():
        if gold["pair"]:
            subject=tuple(gold["proof"]["binding"]["subject"])
            pairs[gold["pair"]][subject].append(i)
    strategies={}
    for arm in s[next(iter(g))]:
        grades=[s[i][arm] for i in g]
        results={k:sum(item[k] for item in grades) for k in ("address","relation","content","full","false_full","foreign","refusal")}
        pair_results={}
        for pair,sides in pairs.items():
            assert len(sides)==2 and all(len(ids)==2 for ids in sides.values())
            pair_results[pair]=[all(s[ids[v]][arm]["address"] for ids in sides.values()) for v in (0,1)]
        results["both_versions"]=[p for p,rep in pair_results.items() if all(rep)]
        results["by_version"]=[sum(v[j] for v in pair_results.values()) for j in (0,1)]
        results["pair_outcomes"]=pair_results
        strategies[arm]=results
    strata={}
    for panel,d,props in (("cal",next(v["rows"] for v in cal["trials"] if v["threshold"]==cal["threshold"]),cal["proposals"]),
                          ("final",final["diagnostics"],final["proposals"])):
        groups={}
        for label in sorted({v["stratum"] for v in d.values()}):
            ids=[i for i in d if d[i]["stratum"]==label]
            stats=lab.summary([d[i] for i in ids])
            stats.update(n=len(ids),base_issued=sum(props[i]["base"] is not None for i in ids),
                         base_retained=sum(d[i]["base_exact"] and d[i]["emitted"] for i in ids))
            if panel=="final":
                stats.update({k:sum(s[i]["acquired"][k] for i in ids) for k in ("full","foreign","refusal")})
            groups[label]=stats
        strata[panel]=groups
    return dict(strategies=strategies,strata=strata)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action",choices=("record","verify"))
    args=cli.parse_args()
    lab.bench.base.save(lab.DIR,"summary.json",summarize(),args.action=="record")
