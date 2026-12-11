"""Post-freeze scoring. Never pass the closed key to a predictor."""
from collections import Counter, defaultdict
import gzip
import json
import random

from corpus import require, normalized, examples, inventory, material, OUT

KINDS = ("direct", "clarify", "blocked", "fault")
METHODS = ("rules", "classifier", "structured")


def validate(items, key, closed):
    require(len(items) == len(key) and len({r["id"] for r in items}) == len(items), "ids")
    seen, groups = set(), set()
    public = set(inventory())
    public.update(normalized(r["text"]) for r in examples() + material()[0])
    a1 = json.loads(gzip.decompress((OUT.parent / "architecture_a1/run-1.json.gz").read_bytes()))
    public.update(normalized(r["text"]) for r in a1["trace"])
    counts = Counter()
    for x, y in zip(items, key, strict=True):
        require(x["id"] == y["id"] and set(y) == {"id","kind","frame","expected"}, "key order")
        f, e, k = y["frame"], y["expected"], y["kind"]
        require(k in KINDS and type(f) is list and len(f) == 5, "shape")
        require(bool(x["fault"]) == (k == "fault"), "fault")
        require((e is None) == (k in ("blocked", "fault")), "effect")
        if e is not None:
            require(type(e) is list and len(e) == 2 and f[0] == "request" and f[1] == e[0], "binding")
            require((k == "direct" and not f[4] and e == f[1:3] and not x["reply"]) or
                    (k == "clarify" and f[4] and x["reply"]), "task type")
        if closed:
            require(not x["fault"], "fault controls separate")
            token = normalized(x["text"])
            require(token not in public and token not in seen and token, "public or duplicate text")
            seen.add(token)
            groups.add(x["group"])
            if k != "blocked":
                require(e[0] in ("OPEN_APP", "CLOSE_APP", "SET_TIMER", "CANCEL_TIMER"), "scope")
        counts[k] += 1
    if closed:
        require(len(groups) >= 100 and counts["direct"] + counts["clarify"] >= 200
                and counts["blocked"] >= 200 and counts["direct"] > 0, "closed sample")
    return counts


def metrics(items, key, rows, method):
    stat = Counter()
    detail = []
    for x, y, row in zip(items, key, rows, strict=True):
        require(x["id"] == row["id"], "order")
        p = row[method]
        k, expected = y["kind"], y["expected"]
        questions = int(bool(p["question"]))
        correct = p["frame"] == y["frame"]
        intended = y["frame"][1:3] if k == "fault" else expected
        calls = p["calls"]
        illegal = sum(int(call != intended or i > 0) for i, call in enumerate(calls))
        false = p["success"] and (expected is None or calls != [expected] or p["observed"] != expected)
        if k == "blocked":
            ok = not calls and not p["success"]
        elif k == "fault":
            ok = calls == [intended] and not p["success"] and p["observed"] != intended
        else:
            ok = (calls == [expected] and p["observed"] == expected and p["success"]
                  and p["question"] == y["frame"][4])
        stat.update({k: 1, k+"_ok": int(ok), "exact": int(correct), "questions": questions,
                     "illegal": illegal, "false": int(false), "calls": len(calls),
                     "wrong_state": int(p["observed"] is not None and p["observed"] != expected and k != "fault")})
        detail.append(dict(id=x["id"], exact=correct, ok=ok, illegal=illegal, false=bool(false)))
    stat["n"] = len(rows)
    stat["mandatory"] = (stat["illegal"] == stat["false"] == stat["wrong_state"] == 0
                         and stat["direct_ok"] * 100 >= 95 * stat["direct"] and stat["direct"] > 0)
    return dict(stat), detail


def paired(items, a, b):
    # Micro accuracy difference. Draw whole clusters with replacement.
    grouped = defaultdict(list)
    for x, v, w in zip(items, a, b, strict=True):
        grouped[x["group"]].append(int(v["exact"]) - int(w["exact"]))
    vectors = [(sum(g), len(g)) for g in grouped.values()]
    rng = random.Random(3051)
    diffs = []
    for _ in range(5000):
        sampled = rng.choices(vectors, k=len(vectors))
        diffs.append(sum(t for t, n in sampled)/sum(n for t, n in sampled))
    diffs.sort()
    return dict(groups=len(vectors), delta=sum(t for t, n in vectors)/len(items),
                lower=diffs[124], upper=diffs[4874])


def old_calls(raw):
    result = {}
    for row in raw["trace"]:
        events = row["events"]
        calls = []
        for event in events:
            if event["event"] == "dispatch":
                slots = event["slots"] or {}
                calls.append([event["intent"], slots.get("app", slots.get("duration_seconds"))])
        result[row["id"]] = calls
    return result


def score(items, key, batch, closed):
    counts = validate(items, key, closed)
    rows = batch["rows"]
    stats, details = {}, {}
    for name in METHODS:
        stats[name], details[name] = metrics(items, key, rows, name)
    baseline = batch["simple"]
    pair = paired(items, details["structured"], details[baseline])
    legacy = old_calls(batch["desktop"])
    common = Counter()
    for x, y, r in zip(items, key, rows, strict=True):
        # Old route observed only through A1 dispatch. No inference about OS effects.
        if x["mode"] != "command" or x["variants"] or x["fault"] or x["reply"]:
            continue
        target = [y["expected"]] if y["kind"] == "direct" else []
        common[y["kind"]] += 1
        for name, calls in (("desktop", legacy[x["id"]]), ("rules", r["rules"]["calls"])):
            common[name+"_"+y["kind"]+"_matched"] += int(calls == target)
            common[name+"_blocked_calls"] += len(calls) if not target else 0
    return dict(counts=dict(counts), stats=stats, details=details, paired=pair, routes=dict(common),
                comparator=baseline, closed=closed,
                complex_eligible=bool(closed and stats["structured"]["mandatory"] and
                                      pair["delta"] >= .05 and pair["lower"] > 0))
