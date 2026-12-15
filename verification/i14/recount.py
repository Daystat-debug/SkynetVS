"""Independent arithmetic and certificate checks on the saved public course panel."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from math import isclose, sqrt
from pathlib import Path


def check(ok):
    if not ok:
        raise ValueError("unexpected evidence")


def pin(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def atoms(x):
    return {i for i in range(5) if x >> i & 1}


PAIRS = [x for x in range(32) if len(atoms(x)) == 2]
PROBES = [x for x in range(32) if len(atoms(x)) == 4]
FLAT = [1] * 10
PRED = {h: {x for x in range(32) if atoms(h) <= atoms(x)} for h in PAIRS}


def empirical(prefix):
    counts = Counter(len(atoms(a) & atoms(b)) for a, b in zip(prefix, prefix[1:]))
    rank = [len(atoms(prefix[-1]) & atoms(h)) for h in PAIRS]
    return [6 + counts[c]*6//rank.count(c) for c in rank]


def inspect(row, spec, target):
    plan = spec["plan"]
    path = row["path"]
    check(len(path) <= 3)
    live, tests = PAIRS, 0
    for q, reply in path:
        check(len(live) > 1 and q in PROBES and q == plan[0] and reply is (q in PRED[target]))
        plan = plan[1:] if spec["kind"] in ("batch", "fixed") else plan[1+int(reply)]
        tests += len(live)
        live = [h for h in live if (q in PRED[h]) == reply]
    check(tests == row["tests"] and live == row["live"] and pin([path, live]) == row["pin"])
    check(len(live) == 1 or len(path) == 3 or not plan)
    proved = target if len(live) == 1 else None
    y = proved
    if y is None and spec["kind"] == "guess":
        y = max(live, key=lambda x: spec["weights"][PAIRS.index(x)])
    check(row["confirmed"] == proved and row["reported"] == y)
    errors = None if y is None else len((PRED[y] ^ PRED[target]) - set(PROBES))
    check(row["errors"] == errors)
    return dict(total=1, questions=len(path), filters=tests, correct=int(y == target),
                proved=int(proved is not None), refused=int(y is None),
                wrong=int(y is not None and y != target), false_confirm=0,
                unsupported=int(y is not None and proved is None),
                predictions=27*int(y is not None), forecast_errors=errors or 0)


def audit(data):
    summary = data["summary"]["results"]
    catalog = data["catalog"]
    counts = {(s, a): Counter() for s in summary for a in summary[s]}
    ids = set()
    for c in data["courses"]:
        s, domain, index = c["scenario"], c["domain"], c["index"]
        key = (domain, s, index)
        check(key not in ids and pin([470315, *key]) == c["seed"])
        ids.add(key)
        check(len(c["steps"]) == 4 and len(c["rules"]) == 13)
        retained = Counter()
        for t, step in enumerate(c["steps"], 9):
            old = c["rules"][:t]
            target = c["rules"][t]
            o, valid = step["outcomes"], step["valid"]
            check(valid == (s not in ("expired", "conflict")))
            check(o["learned"] == o["static"] and sorted(step["permutation"]) == sorted(old))
            check(len(old) == len(step["irrelevant"]) and set(o) == set(summary[s]))
            actual = empirical(old)
            alt = {"permuted": empirical(step["permutation"]), "irrelevant": empirical(step["irrelevant"])}
            prior = [[1, 3, 10][len(atoms(old[-1]) & atoms(h))] for h in PAIRS]
            for a, record in o.items():
                w = alt.get(a, actual)
                if a in ("prior", "fixed_prior"):
                    w = prior
                if a in ("fixed", "fixed_zero", "adaptive_zero") or (not valid and a != "unchecked"):
                    w = FLAT
                spec = catalog[record["policy"]]
                check(spec["weights"] == w)
                score = inspect(record, spec, target)
                counts[s, a].update(score)
                if t < 12:
                    retained[a] += score["proved"] * 32
        for a in summary[s]:
            check(c["retention"][a] == [retained[a]]*2)
            counts[s, a].update(retained=retained[a], retention_total=retained[a])
    check(len(ids) == 3072 and len(counts) == 96)
    for (s, a), result in counts.items():
        check(all(summary[s][a][k] == v for k, v in result.items()))
    for s, comparisons in data["comparisons"].items():
        by_domain = [[c["steps"] for c in data["courses"] if c["scenario"] == s and
                      c["domain"] == dom] for dom in ("archive", "nursery", "mosaic")]
        check(all(len(x) == 128 for x in by_domain))
        for pair, entry in comparisons.items():
            first, second = pair.split("-")
            def won(step, arm):
                return int(step["outcomes"][arm]["confirmed"] is not None)
            v = effect = 0
            for group in by_domain:
                deltas = [sum(won(x, first)-won(x, second) for x in c)/4 for c in group]
                avg = sum(deltas)/128
                effect += avg/3
                v += sum((x-avg)**2 for x in deltas)/(127*128*9)
            radius = 1.96 * sqrt(v)
            check(all(isclose(x, y, abs_tol=1e-12) for x, y in zip(entry["interval"],
                                                                  (effect-radius, effect+radius), strict=True)))
    return sum(c["total"] for c in counts.values())


if __name__ == "__main__":
    path = Path(__file__).resolve().parents[2]/"docs/desktop/evidence/i14/experiment.json.gz"
    print("verified lesson traces", audit(json.loads(gzip.decompress(path.read_bytes()))))
