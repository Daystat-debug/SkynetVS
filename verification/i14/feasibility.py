"""Protocol 41534f3e. Enumerate the complete predeclared grid before any lessons."""
from fractions import Fraction
from itertools import product
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from optimal import rules, probabilities, queries, solve
from stream import save

LAWS = ("uniform", "repeat", "partial", "related", "shift")


def problem(d, k, menu, budget, law, verify=True):
    support = rules(d, k)
    anchor = support[0]
    if law == "hard":
        support = tuple(h for h in support if h & 1)
    weights = probabilities(support, anchor, "uniform" if law == "hard" else law)
    worlds = queries(d, k, menu)
    solutions = {}
    for mode, guess in product(("adaptive", "fixed"), (False, True)):
        name = mode + ("_guess" if guess else "")
        solutions[name] = solve(weights, worlds, budget, mode == "adaptive", guess)
    values = {n: z["value"] for n, z in solutions.items()}
    if not (values["adaptive_guess"] >= values["adaptive"] >= values["fixed"] and
            values["adaptive_guess"] >= values["fixed_guess"] >= values["fixed"]):
        raise AssertionError(values)
    check = None
    if verify and d <= 5:
        from enumeration import crosscheck
        check = crosscheck(d, k, menu, budget, weights)
        if check != values:
            raise ValueError((d, k, menu, budget, law, values, check))
    return dict(d=d, k=k, menu=menu, budget=budget, law=law, mass=sum(weights.values()),
                weights=sorted(weights.items()), solutions=solutions, second=check)


def run():
    rows, eligible, possible = [], [], []
    for d in range(3, 7):
        for k, menu, b in product(range(1, min(3, d-1)+1), ("all", "drop", "test"), range(4)):
            for law in LAWS:
                r = problem(d, k, menu, b, law)
                rows.append(r)
                a, f = [Fraction(r["solutions"][m]["value"], r["mass"]) for m in ("adaptive", "fixed")]
                if law == "uniform":
                    neutral = a
                r["gaps"] = [str(a-f), str(a-neutral)]
                if min(a-f, a-neutral) >= Fraction(1, 20):
                    eligible.append([d, k, menu, b, law])
                if a > f:
                    possible.append(len(rows)-1)
    extra = [problem(5, 2, "all", b, law) for b in range(4) for law in ("hard", "soft")]
    summary = dict(grid=len(rows), additional=len(extra), adaptive_gain=len(possible),
                   equal=len(rows)-len(possible), joint=len(eligible),
                   checked=sum(r["second"] is not None for r in rows+extra))
    return dict(summary=summary, rows=rows, intervention=extra, eligible=eligible, positive=possible)


if __name__ == "__main__":
    save(run())
