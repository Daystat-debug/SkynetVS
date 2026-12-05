"""Post-hoc localization on sealed receipts. Never called by the solver."""
import ast
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_behavior_witness as evaluation


def diagnose():
    receipts = evaluation.load("trace.json.gz")
    panel = evaluation.load("panel.json")
    with evaluation.real.workspace() as (_, source):
        rows = evaluation.solver.catalog({p:ast.parse(text) for p,text in source.snapshot.sources.items()})
        by_id = {tuple(w.identity()):w for w in rows}
        assert len(by_id) == len(rows)
        results = {}
        for case in panel:
            key = case["id"]
            atoms = [(evaluation.real.PREFIX + evaluation.real.FILES[f], line)
                     for f,line,_,_ in case["atoms"]]
            def covered(w):
                return {i for i,(path,line) in enumerate(atoms) if path == w.fn.path
                        and any(n.lineno <= line <= n.end_lineno for n in (w.trigger,*w.effects))}
            result = dict(required=len(atoms), any_single_max=max(len(covered(w)) for w in rows))
            for arm in ("witness","translated"):
                ranks = receipts[key][arm]["search"].get("top",[])
                hits = [covered(by_id[tuple(identity)]) for _,identity,_,_ in ranks]
                result[arm] = dict(first=len(hits[0]) if hits else 0,
                                   top4_union=len(set().union(*hits)))
            results[key] = result
        return dict(candidates=len(rows), kinds=dict(Counter(w.kind for w in rows)), cases=results)


if __name__ == "__main__":
    result = diagnose()
    print(json.dumps(result,ensure_ascii=False,sort_keys=True))
