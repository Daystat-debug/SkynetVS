"""Finite paid-reading experiment on the two original open projections."""
import json
import sys
from collections import Counter, defaultdict
from functools import cache
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "memory42")]
from pack import encode, save, write_gz
from planner import plan
import journals42
import reader42
from score42 import acquire

H = tuple(i for i in range(64) if i.bit_count() == 2)
VISIBLE = {"journal": "c880997862f88778b2737060d1e768b6311695cbce3a8a11932359b2aa0da09e",
           "russian": "8f7410239de50982cc71fd1f8f3c940fb941363ebb087df3d8d2093eef21a917"}
DECISIONS = "bf5caf0c82cb6969cd21658caae1b95ed42a73231cb25242759a86eaeb9d297e"


def digest(data):
    return sha256(data).hexdigest()


def kernels(anchor, goal):
    overlap = (anchor & goal).bit_count()
    return 33 * (1, 3, 10)[overlap], 40 * (4, 1, 1)[overlap]


def execute(tree, b, goal, flip):
    path = []
    left = list(H)
    while tree and len(left) > 1:
        q, no, yes = tree
        assert type(q) is int and 0 <= q < 64 and len(path) < b
        answer = int((q & goal == goal) != (len(path) + 1 == flip))
        path.append([q, answer])
        left = [h for h in H if sum((m & h == h) != bit for m, bit, *_ in path) <= 1]
        assert goal in left
        path[-1].append(left)
        tree = yes if answer else no
    issued = left[0] if len(left) == 1 else None
    if issued is not None:
        assert all((m & issued == issued) == (m & goal == goal) for m in range(64))
    return [path, issued]


@cache
def census(b, raw):
    tree = json.loads(raw)
    values = {}
    for h in H:
        cases = [execute(tree, b, h, flip) for flip in range(b + 1)]
        hit = fee = 0
        for e, (steps, answer) in enumerate(cases):
            mass = 12 // b if e else 12
            hit += mass * (answer == h)
            fee += mass * (4 - b + len(steps))
        values[str(h)] = dict(cases=cases, correct=hit, price=fee, guaranteed=int(hit == 24))
    return dict(budget=b, tree=tree, results=values)


def strategy(weights, b, atlas):
    tree = plan(tuple(weights), b)
    raw = encode(tree)
    pin = digest(bytes([b]) + raw)
    record = census(b, raw)
    atlas[pin] = record
    assert sum(weights) > 0
    merit = sum(w * record["results"][str(h)]["correct"] for h, w in zip(H, weights))
    return pin, merit


@cache
def past(raw):
    pairs, price = acquire(json.loads(raw))
    assert pairs and price == 27 and len(pairs) == 9
    return tuple(pairs)


def prior(prefix, atlas):
    a = b = 1
    for old, new in zip(prefix, prefix[1:]):
        x, y = kernels(old, new)
        a *= x
        b *= y

    def choice(x, y, budget):
        weights = tuple(x * p + y * q for p, q in
                        (kernels(prefix[-1], h) for h in H))
        assert sum(weights) == (x+y)*1320
        return strategy(weights, budget, atlas)

    neutral, skip = choice(1, 1, 4)
    guarded, unknown = choice(1, 1, 3)
    free, paid = [], []
    expect = 0
    for i, j in ((a, b), (b, a)):
        free.append(choice(i, j, 4)[0])
        key, value = choice(i, j, 3)
        paid.append(key)
        expect += value
    assert unknown <= skip
    return dict(U=strategy([176]*15, 4, atlas)[0], N=neutral, past=free[0],
                free=free, read=paid, guarded=guarded, ideal=paid,
                choose=paid if expect > skip * (a+b) else neutral,
                voluntary=guarded if unknown > skip else neutral,
                absent=neutral), [skip * (a+b), expect, unknown * (a+b), 2640 * 24 * (a+b)]


def commit(rows, decode, atlas):
    predictions, decisions, selected = [], [], {}
    for row in rows:
        prefix = past(encode(row["course"]))
        if prefix not in selected:
            selected[prefix] = prior(prefix, atlas)
        branches, merit = selected[prefix]
        # All options including reading and both ideal continuations already exist.
        assert all(e["received"] <= row["until"] for e in row["events"])
        signal = reader42.predict(row, decode)
        predictions.append(signal)
        flag = signal["flag"]
        choice = dict(branches)
        for mode, backup in (("free", "N"), ("read", "guarded")):
            choice[mode] = branches[backup] if flag is None else branches[mode][flag]
        decisions.append(dict(visible=digest(encode(row)), signal=signal, prefix=prefix,
                              merit=merit, selected=choice))
    assert len(selected) == 24
    assert digest((json.dumps(predictions, ensure_ascii=False, indent=2)+"\n").encode()) == DECISIONS
    return decisions


def evaluate(records, labels, atlas):
    groups = defaultdict(lambda: defaultdict(Counter))
    seen, pairs, claims = {}, defaultdict(dict), Counter()
    for i, (decision, label) in enumerate(zip(records, labels, strict=True)):
        source, family = label["source"], label["family"]
        change, h = label["changed"], label["goal"]
        assert decision["prefix"] == label["pairs"]
        pin = decision["visible"]
        assert seen.setdefault(pin, encode(decision)) == encode(decision)
        pairs[source, family][change] = i
        flag = decision["signal"]["flag"]
        claims["silent" if flag is None else "correct" if flag == change else "false"] += 1
        if family in ("late", "revoked", "conflict", "rumour"):
            assert flag is None
        row = {}
        for mode, ref in decision["selected"].items():
            if isinstance(ref, list):
                assert mode in ("ideal", "choose")
                ref = ref[change]
            run = atlas[ref]
            result = run["results"][str(h)]
            row[mode] = Counter(n=1, correct=result["correct"], refused=24-result["correct"],
                                guaranteed=result["guaranteed"], paid=4-run["budget"],
                                price=result["price"], wrong=0)
        for mode, scores in row.items():
            for control in ("N", "U"):
                scores["delta_"+control] = scores["correct"] - row[control]["correct"]
            for name in ("total", "family/"+family, "source/"+str(source)):
                groups[name][mode].update(scores)
        decision.update(truth=[source, family, change, h], results=row)
    identical = [[a[0], a[1]] for a in pairs.values()
                 if records[a[0]]["visible"] == records[a[1]]["visible"]]
    assert len(pairs) == 264 and len(identical) == 192
    assert claims == dict(correct=96, false=48, silent=384)
    return dict(groups=groups, identical=identical, signals=claims)


def main(dest):
    if not __debug__:
        raise SystemExit("Run without -O")
    dest.mkdir()
    views, labels = zip(*journals42.produce())
    assert len(views) == 528
    atlas, decisions = {}, []
    for rows, (name, pin) in zip(zip(*views), VISIBLE.items(), strict=True):
        assert digest(encode(rows)) == pin
        decisions.append(commit(rows, getattr(reader42, name), atlas))
    # No evaluation data goes to a planner or reader.
    summary = [evaluate(records, labels, atlas) for records in decisions]
    assert summary[0] == summary[1]
    assert [dict(x, visible=None) for x in decisions[0]] == [dict(x, visible=None) for x in decisions[1]]
    pins = [write_gz(dest / "history-atlas.json.gz", encode(atlas))]
    for name, records in zip(VISIBLE, decisions):
        pins.append(write_gz(dest / ("history-"+name+".json.gz"), encode(records)))
    save(dest / "history.json", summary[0])
    save(dest / "history-pins.json", pins)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
