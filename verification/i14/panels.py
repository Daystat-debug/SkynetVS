"""Exhaustive decision-tree replays. Normalize over all hidden anchors."""
from collections import Counter
from functools import lru_cache

from policy import bit, trace, verify, readout, validate
from optimal import rules, probabilities, queries, solve


@lru_cache(maxsize=None)
def exact(d, menu, anchor, law, fixed):
    weights = probabilities(rules(d, 2), anchor, law)
    return solve(weights, queries(d, 2, menu), 3, not fixed)


def replay(d, menu, law, anchor, observed):
    pool = rules(d, 2)
    truth = probabilities(pool, anchor, law)
    prior = "uniform" if observed is None else law
    plans = {}
    for fixed, name in ((True, "fixed"), (False, "adaptive")):
        result = exact(d, menu, observed if observed is not None else 0, prior, fixed)
        rows = []
        gain = cost = 0
        for h in pool:
            path, left, tests = trace(result["plan"], fixed, pool, lambda q: bit(h, q))
            validate(verify(pool, path) == left and h in left)
            acquired = readout(left, {})
            gain += truth[h] * (acquired == h)
            cost += truth[h] * len(path)
            rows.append(dict(h=h, weight=truth[h], path=path, live=left, acquired=acquired,
                             tests=tests))
        if observed == anchor:
            validate((result["value"], result["cost"]) == (gain, cost))
        plans[name] = dict(rows=rows, solution=result, gain=gain, cost=cost, mass=sum(truth.values()))
    return plans


def calibration():
    summary, runs = {}, []
    for d, menu, law in ((5, "all", "related"), (5, "drop", "related"),
                         (6, "all", "related"), (6, "all", "partial")):
        totals = Counter()
        for h0 in rules(d, 2):
            for mode, observed in (("visible", h0), ("hidden", None)):
                plans = replay(d, menu, law, h0, observed)
                runs.append(dict(d=d, menu=menu, law=law, anchor=h0, mode=mode, plans=plans))
                for kind, results in plans.items():
                    label = mode + "_" + kind
                    for k in ("gain", "mass", "cost"):
                        totals[label + "_" + k] += results[k]
        summary[f"{d}-{menu}-{law}"] = dict(totals)
    return dict(rows=runs, summary=summary)


def bridge(anchor, gold):
    validate(anchor is None or anchor in rules(5, 2))
    plans = replay(5, "drop", "related", gold, anchor)
    return {name: {k: result[k] for k in ("gain", "mass", "cost", "rows")}
            for name, result in plans.items()}
