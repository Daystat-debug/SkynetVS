"""Additional preregistered history-length contrast, conditional on the same last rule."""
from collections import Counter
from fractions import Fraction as F
from functools import lru_cache
from math import factorial, lcm, prod
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from enumeration import crosscheck
from optimal import probabilities, queries, rules, solve
from policy import bit, readout, trace, validate, verify
from propagation import joint
from stream import save

LAW = ("related", "shift")
LAST = 3


def overlap(h):
    return (h & LAST).bit_count()


def normalized(weights):
    return {h: F(w, sum(weights.values())) for h, w in weights.items()}


def integral(dist):
    den = lcm(*(p.denominator for p in dist.values()))
    return {h: int(p*den) for h, p in dist.items()}


def mixture(d, n):
    hypotheses = rules(d, 2)
    laws = [normalized(probabilities(hypotheses, LAST, l)) for l in LAW]
    groups = [[sum(p for h, p in law.items() if overlap(h) == i) for i in range(3)] for law in laws]
    result = {}
    for a in range(n+1):
        for b in range(n-a+1):
            counts = (a, b, n-a-b)
            ways = factorial(n)//prod(factorial(x) for x in counts)
            mass = [ways * prod(p**m for p, m in zip(g, counts, strict=True))/2 for g in groups]
            result[counts] = {h: sum(x*law[h] for x, law in zip(mass, laws, strict=True)) for h in hypotheses}
    validate(sum(sum(w.values()) for w in result.values()) == 1)
    validate(result == joint(d, n))
    return result


@lru_cache(maxsize=None)
def plans(d, menu, items):
    weights = dict(items)
    both = {key: solve(weights, queries(d, 2, menu), 3, key == "adaptive")
            for key in ("adaptive", "fixed")}
    if d == 5:
        alternate = crosscheck(d, 2, menu, 3, weights)
        validate(all(s["value"] == alternate[k] for k, s in both.items()))
    return both


def estimated(counts, multiplicity, h):
    i = overlap(h)
    return F(counts[i], multiplicity[i]) + 1


def evaluate(d, menu, plans_for, truth):
    results = {}
    for key, s in plans_for.items():
        gain, cost = F(0), F(0)
        for h, p in truth.items():
            path, left, _ = trace(s["plan"], key == "fixed", truth, lambda x: bit(h, x))
            validate(verify(truth, path) == left and h in left)
            validate(all(q in queries(d, 2, menu) for q, _ in path))
            gain += p * (readout(left, {}) == h)
            cost += p * len(path)
        results[key] = dict(gain=gain, cost=cost, solution=s)
    return results


def row(d, menu, counts, weights):
    truth = normalized(weights)
    m = Counter(map(overlap, weights))
    observed = normalized({h: estimated(counts, m, h) for h in weights})
    scores = {}
    for name, prior in (("oracle", truth), ("empirical", observed)):
        w = integral(prior)
        strategy = plans(d, menu, tuple(w.items()))
        outcomes = evaluate(d, menu, strategy, truth)
        scores[name] = dict(weights=list(w.items()), outcomes=outcomes)
        if name == "oracle":
            for item in outcomes.values():
                for label, field in (("gain", "value"), ("cost", "cost")):
                    validate(item[label] == F(item["solution"][field], sum(w.values())))
    return dict(counts=counts, mass=sum(weights.values()), **scores)


def panel(d, menu):
    pool = rules(d, 2)
    known = Counter()
    for law in LAW:
        w = probabilities(pool, LAST, law)
        for arm, s in plans(d, menu, tuple(w.items())).items():
            known[arm] += F(s["value"], 2*sum(w.values()))
            known[arm+"_cost"] += F(s["cost"], 2*sum(w.values()))
    blind = {k: F(s["value"], len(pool)) for k, s in plans(d, menu, tuple((h, 1) for h in pool)).items()}
    rows, totals = {}, {}
    for n in (0, 1, 4, 8):
        batch = [row(d, menu, c, w) for c, w in mixture(d, n).items()]
        rows[n] = batch
        totals[n] = {}
        for arm in ("adaptive", "fixed"):
            for name in ("oracle", "empirical"):
                for measure in ("gain", "cost"):
                    result = sum(z["mass"]*z[name]["outcomes"][arm][measure] for z in batch)
                    totals[n][f"{name}_{arm}_{measure}"] = result
            score = totals[n][f"oracle_{arm}_gain"]
            validate(totals[n][f"empirical_{arm}_gain"] <= score <= known[arm])
            if n:
                validate(totals[previous][f"oracle_{arm}_gain"] <= score)
            else:
                validate(score >= blind[arm])
        previous = n
    return dict(rows=rows, summary=dict(known=known, blind=blind, totals=totals))


def convert(obj):
    if isinstance(obj, F):
        return str(obj)
    if isinstance(obj, dict):
        return {str(k): convert(v) for k, v in obj.items()}
    if isinstance(obj, (tuple, list)):
        return [convert(v) for v in obj]
    return obj


if __name__ == "__main__":
    data = {str(d)+"-"+menu: panel(d, menu) for d, menu in ((5, "drop"), (5, "all"), (6, "all"))}
    save(convert(dict(panels=data, summary={k: v["summary"] for k, v in data.items()})))
