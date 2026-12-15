"""Evaluation only. No answer key or structured input is sent to entry42."""
from collections import Counter
from copy import deepcopy

from cl4_dialogue import observe
from cl4_expand import train as train41
from cl4_guard import key
from cl4_reason import prove
from cl41_guard import review as review41
from entry42 import MODES, encode
from check42 import check, verify
from engine42 import interpret, project, review, train
from language42 import readings


def literal_trees(gold, texts):
    result = []
    for text in texts:
        choices = gold[text]
        if len(choices) != 1 or choices[0]["body"]:
            return None
        result.append(choices[0]["head"])
    return result


def structured(case, gold, counts, issues):
    ref = deepcopy(case)

    def test(value, query=False):
        actual = readings(value[:-1] if query and value.endswith("?") else value)
        expected = gold[value]
        counts["utterances"] += 1
        counts["ambiguous"] += len(expected) > 1
        counts["unknown"] += not expected
        if sorted(map(encode, actual)) != sorted(map(encode, expected)):
            issues.append(dict(problem="language", text=value, actual=actual, expected=expected))
            counts["language_errors"] += 1
        return expected

    for item in ref["course"]["lessons"]:
        item["text"] = test(item["text"])
        if item["clarify"] is not None:
            item["clarify"] = test(item["clarify"])
        for kind in ("positive", "negative", "probe"):
            for value in item[kind]:
                test(value)
            item[kind] = literal_trees(gold, item[kind])
    for q in ref["questions"]:
        test(q["query"], True)
        for text in q["context"]:
            test(text)
        claim = literal_trees(gold, [q["query"]])
        q["goal"] = claim[0] if claim else None
        q["context"] = literal_trees(gold, q["context"])
    return ref


def old_projection(book, rows, q):
    """What would the CL4.1 trial restriction do after a common scope filter?

    This is a comparator, not a feature of the frozen CL4.1 driver.
    """
    failures, versions = set(), {}
    removed = set(map(tuple, q["retract"]))
    for i, row in enumerate(rows[:q["at"]]):
        if any(row[k] != q[k] for k in ("source", "period")):
            continue
        s = book[i]["session"]
        search = s.get("search", {})
        intact = not any((i, kind) in removed for kind in row["samples"])
        if row["usable"] and intact and i not in q["withdraw"]:
            versions[i] = row["tree"]
        if ((search.get("challenged") or s["status"] == "counterexample")
                and (i, "positive") not in removed and (i, "negative") not in removed):
            failures.add(key(search.get("original", s["tree"])))
        for trial in search.get("trials", []):
            for kind in ("negative", "probe"):
                if (i, kind) in removed:
                    continue
                match = observe(trial["tree"], row["samples"].get(kind), False)
                if match and set(match["tests"]) == {1}:
                    failures.add(key(trial["tree"]))
    allowed = {rows[i]["pin"]: t for i, t in versions.items() if key(t) not in failures}
    if q["context"] is None or q["goal"] is None:
        return None
    return prove(allowed, q["context"], q["goal"])["answer"]


def measure(c, expected, actual):
    c["total"] += 1
    c["required"] += expected is not None
    c["correct_answers"] += expected is not None and actual is expected
    c["correct_abstentions"] += expected is None and actual is None
    c["missed"] += expected is not None and actual is None
    c["unfounded"] += expected is None and actual is not None
    c["wrong_sign"] += actual is not None and expected is not None and expected is not actual


def proof_ids(proof):
    if not proof:
        return []
    if "source" in proof:
        return sorted({proof["source"]}.union(*(proof_ids(c) for c in proof["children"])))
    return sorted(set().union(*(proof_ids(c) for c in proof.values())))


def used(book, proof):
    ix = {r["pin"]: i for i, r in enumerate(book)}
    return sorted(ix[s] for s in proof_ids(proof) if s in ix)


def score(name, cases, gold, books, forecasts):
    counts, issues, changes, events = Counter(), [], [], []
    totals = {m: dict(arms={}, audit=Counter()) for m in MODES}
    old_domain = name not in ("rail", "folio", "seed")
    for case, sessions, results in zip(cases, books, forecasts, strict=True):
        course = case["course"]
        k = course["id"]
        check(k == sessions["id"] == results["id"], "course")
        ref = structured(case, gold, counts, issues) if gold else None
        for mode in MODES:
            arms, c = totals[mode]["arms"], totals[mode]["audit"]
            book = sessions["books"][mode]
            rows = project(book)
            native = train41(course, mode)
            original = [dict(pin=r["pin"], session=r["session"]) for r in book]
            c["courses"] += 1
            c["lessons"] += len(book)
            c["native_cost"] += sum(r["session"]["cost"] for r in native)
            c["cost"] += sum(r["session"]["cost"] for r in book)
            c["usable"] += sum(row["usable"] for row in rows)
            c["probe"] += sum("probe" in row["samples"] for row in rows)
            if name != "rail":
                check(encode(native) == encode(original), f"{k}: dialogue")
                c["identical_lessons"] += len(book)
            if ref:
                aligned = train(ref["course"], mode, True)
                parallels = project(aligned, True)
                for j, (a, b) in enumerate(zip(book, aligned, strict=True)):
                    fields = ("options", "tree", "usable", "saved", "status", "cost", "yes", "no", "search")
                    ok = all(a["session"].get(f) == b["session"].get(f) for f in fields)
                    ok &= rows[j]["samples"] == parallels[j]["samples"]
                    if name == "folio":
                        ok &= rows[j]["usable"] == (j not in (9, 10))
                    if name == "seed":
                        ok &= rows[j]["usable"] == (j == 1 or int(k[4:]) not in (5, 6, 8, 9, 10))
                    c["acquisition_errors"] += not ok
                    if not ok:
                        issues.append(dict(problem="acquisition", course=k, mode=mode, index=j))
            questions = case["questions"]
            for i, (q, actual, y) in enumerate(zip(questions, results["modes"][mode],
                                                   case["expected"][mode], strict=True)):
                here = dict(course=k, mode=mode, index=i)
                parsed = interpret(q)
                check(all(actual[field] == parsed[field] for field in ("goal", "context", "at", "source",
                                                                       "period", "withdraw", "retract")), "scope")
                independent = i in case["independent"]
                outputs = {a: actual[a] for a in ("memory", "static", "exact", "stripped", "scratch", "empty")}
                outputs["abstain"] = None
                truth = verify(rows, parsed, actual)
                outputs["audit"] = truth["answer"]
                c["positions"] += 1
                c["visible_cost"] += sum(r["session"]["cost"] for r in book[:q["at"]])
                c["proofs"] += actual["reason"] == "proved"
                c["conflicts"] += actual["reason"] == "conflict"
                c["independent"] += independent
                c["lost"] += independent and (y is None or actual["memory"] is not y)
                c["versions"] += len(actual["admitted"]) + len(actual["blocked"])
                c["blocked"] += len(actual["blocked"])
                c["causes"] += sum(map(len, actual["blocked"].values()))
                c["multiple"] += any(len(paths) > 1 for paths in truth["supports"].values())
                c["language_refusals"] += actual["reason"] == "language"
                if q["at"] < len(book):
                    check(review(book[:q["at"]], q) == actual, "prefix")
                    c["prefix_checks"] += 1
                if ref:
                    sq = ref["questions"][i]
                    other = review(aligned, sq, True)
                    outputs["structured"] = other["memory"]
                    if any(actual[f] != other[f] for f in ("context", "goal", "admitted", "blocked", "supports",
                                                             "reason", "memory")):
                        issues.append(dict(here, problem="structured"))
                    verify(parallels, sq, other)
                old = old_projection(book, rows, parsed)
                outputs["trial_only"] = old
                if old_domain:
                    request = dict(mode=mode, book=native[:q["at"]], questions=[q])
                    previous = review41(request)[0]
                    check(previous["memory"] is old, "native projection")
                    outputs["cl41"] = old
                    if "old" in case:
                        check(old is case["old"][mode][i], "CL4.1 key")
                    was = used(native, previous["proof"])
                    now = used(book, actual["proof"])
                    if old is not actual["memory"] or was != now or previous["reason"] != actual["reason"]:
                        changes.append(dict(here, old=old, new=actual["memory"], before=was, after=now,
                                            reason_before=previous["reason"], reason_after=actual["reason"],
                                            blocked=actual["blocked"]))
                if not old_domain:
                    # Frozen language path cannot use the new relation. Match only
                    # the prefix and scope, and do not invent a native retract.
                    if not q["retract"]:
                        subset, revoke = [], []
                        for j, r in enumerate(native[:q["at"]]):
                            x = course["lessons"][j]
                            if x["period"] == q["period"] and x["source"] == q["source"]:
                                if j in q["withdraw"]:
                                    revoke.append(len(subset))
                                subset.append(r)
                        native_q = dict(q, withdraw=revoke)
                        outputs["cl41_native_subset"] = review41(dict(
                            mode=mode, book=subset, questions=[native_q]))[0]["memory"]
                for arm, answer in outputs.items():
                    measure(arms.setdefault(arm, Counter()), y, answer)
                if y is not actual["memory"]:
                    issues.append(dict(here, expected=y, actual=actual["memory"], problem="answer"))
                events.append(dict(here, expected=y, answers=outputs, independent=independent,
                                   supports=truth["supports"], blocked=truth["blocked"],
                                   admitted=truth["admitted"], used=used(book, actual["proof"])))
    return dict(counts=counts, totals=totals, issues=issues, changes=changes), events
