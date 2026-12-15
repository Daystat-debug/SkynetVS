"""Evaluate already committed signals. Train only on the prefix, settle the plans before simulating replies."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from math import log, sqrt
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine42
from plan16 import plan
from journals42 import canonical, save

VOCAB = ("сухая", "закрыта", "опечатана", "освещена", "проверена", "доступна")
PAIRS = [x for x in range(64) if x.bit_count() == 2]


def acquire(course):
    book = engine42.train(course, "adaptive")
    prefix = []
    cost = 0
    for i, row in enumerate(book):
        s = row["session"]
        cost += s["cost"]
        query = dict(source="archive", period=f"p{i+1}", context=course["lessons"][i]["positive"][:2],
                     at=i+1, query="Папка Маяк — дублет?", retract=[], withdraw=[])
        prediction = engine42.review(book[:i+1], query)
        if not s["usable"] or prediction["memory"] is not True or prediction["supports"]["+"] != [[i]]:
            return None, cost
        prefix.append(sum(1 << VOCAB.index(a[1]) for a in s["tree"]["body"]))
    return prefix, cost


def commit(strategy, budget, prefix, flag):
    if not prefix:
        return None
    if strategy == "U":
        return plan(0, 0, 0, budget)
    a = b = 1
    if strategy == "H" and flag is not None:
        for x, y in zip(prefix, prefix[1:]):
            a *= 33 * (10 if x == y else 3 if x & y else 1)
            b *= 40 * (1 if x & y else 4)
        if flag:
            a, b = b, a
    return plan(prefix[-1], a, b, budget)


def respond(node, goal):
    pool = PAIRS
    steps = []
    while node:
        q, no, yes = node
        bit = int(goal & q == goal)
        pool = [p for p in pool if (p & q == p) == bit]
        steps.append([q, bit, pool])
        node = yes if bit else no
    assert goal in pool
    return steps, pool[0] if len(pool) == 1 else None


def analyze(rows, predictions, labels, channel):
    matrix = defaultdict(lambda: [0]*6)
    grouped = defaultdict(Counter)
    details = []
    previous, seen = {}, {}
    points = {}
    for i, (row, signal) in enumerate(zip(rows, predictions, strict=True)):
        flag = signal["flag"]
        assert flag in (None, 0, 1)
        assert all(e["received"] <= row["until"] for e in row["events"])
        assert all(j in {e["serial"] for e in row["events"]} for j in signal["basis"])
        raw = canonical(row)
        assert seen.setdefault(raw, signal) == signal
        transcript = canonical(row["course"])
        if transcript not in previous:
            previous[transcript] = acquire(row["course"])
        prefix, price = previous[transcript]
        plans = {(fee, st): commit(st, 3-fee, prefix, flag) for fee in (0, 1) for st in "HNU"}
        if flag is None:
            assert all(plans[f, "H"] == plans[f, "N"] for f in (0, 1))
        # No current label has been passed to acquire(), commit() or the signal reader.
        key = labels[i]
        source, family = key["source"], key["family"]
        if prefix is not None:
            assert prefix == key["pairs"]
        assert row["events"] == [e[channel] for e in key["messages"] if e[channel]["received"] <= 10]
        points[source, family, key["changed"]] = raw
        matrix[family][key["changed"]*3 + (flag if flag is not None else 2)] += 1
        if flag is not None:
            assert family in ("explicit", "false", "paraphrase")
            assert signal["basis"] == [1]
        trace = {}
        for (fee, st), node in plans.items():
            steps, proof = respond(node, key["goal"])
            assert len(steps) + fee <= 3
            arm = st + str(fee)
            for unit in (source, family, "all"):
                counts = grouped[unit]
                counts[arm] += proof is not None
                counts[arm+"cost"] += len(steps)+fee
                counts[arm+"n"] += 1
            trace[arm] = [steps, proof]
        details.append(dict(i=i, source=source, family=family, cost=price, prior=prefix,
                            flag=flag, changed=key["changed"], target=key["goal"], trace=trace))
    same = sum(points[s, f, 0] == points[s, f, 1] for s in range(24) for f in matrix)
    assert len(rows) == len(points) == 528 and same == 192 and len(previous) == 24
    intervals = {}
    for x, y in (("H0", "N0"), ("H1", "N1"), ("H1", "N0"), ("N0", "U0"), ("H0", "U0")):
        values = [(grouped[s][x] - grouped[s][y])/22 for s in range(24)]
        mean = sum(values)/24
        wide = sqrt(2*log(40)/24)
        bounds = [mean-wide, mean+wide]
        if (x, y) in (("H0", "N0"), ("H1", "N1")):
            bounds.extend([mean-3*wide/11, mean+3*wide/11])
        intervals[x+"-"+y] = [mean, *bounds]
    return (dict(sources=len(previous), histories_ok=sum(p is not None for p, _ in previous.values()),
                 acquisition_cost=sum(price for _, price in previous.values()), identical=same,
                 counts={str(k):v for k, v in grouped.items()}, matrix=matrix, contrasts=intervals), details)


def evaluate(inputs, forecasts, out):
    out.mkdir()
    results = {}
    for view, pin in PINS.items():
        assert sha256((forecasts / (view+".json")).read_bytes()).hexdigest() == pin
    for view in ("journal", "russian"):
        raw = (inputs / (view+".json")).read_bytes()
        answers = (forecasts / (view+".json")).read_bytes()
        assert sha256(answers).hexdigest() == PINS[view]
        labels = (inputs / "sealed.json").read_bytes()
        assert sha256(labels).hexdigest() == "4030d18ab94f1fb9bf1bcf001b0b1a38094fa4ab6c31be55f0cfbe99bc645236"
        rows, signals = json.loads(raw), json.loads(answers)
        results[view], details = analyze(rows, signals, json.loads(labels), int(view == 'russian'))
        save(out / (view+".json"), details)
    save(out / "bridge.json", results)


PINS = {view: "bf5caf0c82cb6969cd21658caae1b95ed42a73231cb25242759a86eaeb9d297e"
        for view in ("journal", "russian")}


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    evaluate(*map(Path, sys.argv[1:]))
