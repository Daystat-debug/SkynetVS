"""Open CL4 robustness study. No acceptance CLI, private data or updates."""
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import composition
import witness
from cl4_expand import train
from cl4_guard import review
from stream import save

ARMS = ("memory", "static", "exact", "scratch", "empty")


def grade(gold, value):
    if gold is None:
        return "abstain" if value is None else "spurious"
    if value is None:
        return "miss"
    return "correct" if value == gold else "wrong"


def sabotage(book, q, answer):
    def edits(p):
        yield p, "source", "unknown"
        yield p, "atom", witness.flip(p["atom"])
        yield p, "binding", {}
        yield p, "children", p["children"][:-1]
        yield p["children"][1], "source", "context:999"
    rejected = 0
    for target, key, change in edits(answer["proof"]):
        old = target[key]
        target[key] = change
        try:
            witness.check(book, q, answer)
        except ValueError:
            rejected += 1
        finally:
            target[key] = old
    witness.require(rejected == 5, "proof auditor")
    return rejected


def assess(case, mode, reverse, counts, base=None):
    questions = case["questions"]
    gold = case.get("overrides", {}).get(mode, case["gold"])
    book = train(dict(id=case["id"], lessons=case["lessons"]), mode)
    indices = list(range(len(questions)))
    if reverse:
        indices.reverse()
    request = dict(book=book, questions=[questions[i] for i in indices])
    answers = review(request)
    rows = []
    for pos, (idx, a) in enumerate(zip(indices, answers, strict=True)):
        q = questions[idx]
        g = gold[idx]
        predictions = {arm: a[arm] for arm in ARMS}
        if base:
            predictions.update(position=base[pos], frequency=Counter(base).most_common(1)[0][0],
                               surface=" не " not in q["query"].lower())
        for arm, value in predictions.items():
            counts[arm][grade(g, value)] += 1
        try:
            depth = witness.check(book, q, a)
            counts["proof"]["abstentions" if depth is None else f"depth_{depth}"] += 1
            verification = dict(depth=depth)
        except ValueError as err:
            counts["proof"]["invalid"] += 1
            verification = dict(error=str(err))
        rows.append(dict(index=idx, gold=g, output=a, controls=predictions, verification=verification))
    return dict(mode=mode, reversed=reverse, book=book, rows=rows)


def grid():
    courses = composition.cases()
    base = courses[0]["gold"]
    streams, signs = [], {}
    counts = {key: defaultdict(Counter) for key in ("forward", "reverse")}
    for case in courses:
        runs = []
        for reverse, key in enumerate(counts):
            run = assess(case, "adaptive", reverse, counts[key], base)
            runs.append(run)
            signs[case["id"], reverse] = {r["index"]: r["output"]["memory"] for r in run["rows"]}
        streams.append(dict(case=case, runs=runs))
    first = streams[0]["runs"][0]
    mutations = sabotage(first["book"], courses[0]["questions"][0], deepcopy(first["rows"][0]["output"]))
    changes = {}
    factors = ["domain", "names", "position", "conditions", "lessons", "irrelevant", "questions"]
    for bit, factor in enumerate(factors):
        flips = pairs = 0
        for (cid, rev), left in signs.items():
            if bit == 6:
                if rev:
                    continue
                right = signs[cid, True]
            else:
                index = len("grid")+bit
                if cid[index] != "0":
                    continue
                right = signs[cid[:index]+"1"+cid[index+1:], rev]
            flips += sum(left[i] != right[i] for i in left)
            pairs += len(left)
        changes[factor] = [flips, pairs]
    return streams, dict(counts=counts, changes=changes, rejected=mutations)


def revisions():
    import revision
    streams, counts = [], defaultdict(lambda: defaultdict(Counter))
    for case in revision.cases():
        runs = []
        for mode in ("narrow", "adaptive", "full"):
            group = ("boundary." if case["boundary"] else "contract.") + mode
            runs.append(assess(case, mode, False, counts[group]))
        streams.append(dict(case=case, runs=runs))
    return streams, counts


if __name__ == "__main__":
    import language
    lang = language.run()
    courses, composition_totals = grid()
    changes, revision_totals = revisions()
    save(dict(protocol="e9a83de2", language=lang, grid=courses, revision=changes,
              summary=dict(language=lang["summary"], grid=composition_totals, revision=revision_totals)))
