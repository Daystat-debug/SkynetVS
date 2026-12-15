"""Open I14 support-change study. Fixed evidence for all three learners."""
from math import comb

from optimal import rules


FULL = 31
PROBES = tuple(FULL ^ (1 << i) for i in range(5))
TEST = tuple(x for x in range(32) if x not in PROBES)
MODES = ("narrow", "adaptive", "full")


def examples(target, worlds):
    """The teacher checks every required feature against the world."""
    required = [i for i in range(5) if target & (1 << i)]
    return [[x, all((x >> i) & 1 for i in required)] for x in worlds]


def fixtures():
    for k in (2, 3):
        for target in rules(5, k):
            yield "pair" if k == 2 else "triple", target, examples(target, PROBES)
    yield "partial", 11, examples(11, PROBES[:3])
    yield "conflict", None, [[30, False], [30, True]]
    yield "outside", 15, examples(15, PROBES)


def certificate(events):
    """Count all compatible pairs AND triples without listing either class.

    Dropping bit i tests whether that bit is required. A negative reply
    forces inclusion, a positive reply forces exclusion. Both imply conflict.
    """
    required = excluded = 0
    for world, positive in events:
        if world not in PROBES or type(positive) is not bool:
            raise ValueError("invalid drop-one evidence")
        if positive:
            excluded |= FULL ^ world
        else:
            required |= FULL ^ world
    missing = 5 - (required | excluded).bit_count()
    sizes = [k - required.bit_count() for k in (2, 3)]
    compatible = sum(comb(missing, n) for n in sizes if 0 <= n <= missing)
    return dict(required=required, excluded=excluded, conflict=bool(required & excluded),
                compatible=0 if required & excluded else compatible)


def admit(h, proof):
    """Admission never uses the teacher's hidden target or test worlds."""
    if h is None or not 0 <= h <= FULL or proof["compatible"] != 1 or h.bit_count() not in (2, 3):
        return None
    required, excluded = proof["required"], proof["excluded"]
    if required and excluded and h & required == required and not h & excluded:
        return h
    return None


def study(events, mode):
    if mode not in MODES:
        raise ValueError("unknown strategy")
    work = dict(generated=0, tests=0, replay_tests=0)

    def generate(include_triples):
        hypotheses = rules(5, 2) + (rules(5, 3) if include_triples else ())
        work["generated"] += len(hypotheses)
        return list(hypotheses)

    def filter_once(group, event):
        x, y = event
        work["tests"] += len(group)
        return [h for h in group if (h & x == h) == y]

    live = generate(mode == "full")
    trace, seen = [], {}
    expanded_at = None
    for i, (x, y) in enumerate(events, 1):
        if x in seen and seen[x] != y:
            trace.append(dict(step=i, conflict=True, live=[]))
            live = []
            break
        seen[x] = y
        live = filter_once(live, (x, y))
        step = dict(step=i, live=live)
        if mode == "adaptive" and not live and expanded_at is None:
            expanded_at = i
            live = generate(True)
            before = work["tests"]
            step["replay"] = []
            for event in events[:i]:
                live = filter_once(live, event)
                step["replay"].append(live)
            work["replay_tests"] = work["tests"] - before
        trace.append(step)
    proof = certificate(events)
    # Ablation: a singleton in the current, possibly incomplete, language.
    local = live[0] if len(live) == 1 and len(set(seen.values())) == 2 else None
    chosen = admit(local, proof)
    if proof["conflict"]:
        status = "conflict"
    elif not live:
        status = "outside"
    elif chosen is None:
        status = "insufficient"
    else:
        status = "proved"
    return dict(trace=trace, expanded_at=expanded_at, work=work, proof=proof,
                local=local, chosen=chosen, status=status)


def forecasts(h, worlds):
    return [None if h is None else h & x == h for x in worlds]


def read(book, key):
    rule, evidence = book[key]
    return admit(rule, certificate(evidence))


def trial(prior, events, mode):
    outcome = study(events, mode)
    # A new version replaces just one concept, even when the update is unresolved.
    book = dict(prior, current=(outcome["chosen"], events))
    current = read(book, "current")
    old = read(prior, "current")
    rejected_by = [i for i, (x, y) in enumerate(events) if (old & x == old) != y]
    # Present the former rule again against the complete new evidence.
    replay = read(dict(book, current=(old, events)), "current")
    return dict(**outcome, rejected_by=rejected_by, replay=replay,
                predictions=forecasts(current, TEST), local_predictions=forecasts(outcome["local"], TEST),
                retained=forecasts(read(book, "other"), range(32)))


def summarize(rows, mode, retained):
    counts = dict(cases=len(rows), bits=0, solvable=0, solved=0, refusals=0, required_refusals=0,
                  correct_refusals=0, prediction_slots=0, known=0, correct=0, wrong=0, withheld=0,
                  solvable_slots=0, solvable_correct=0, no_truth_outputs=0, local_withheld=0,
                  wrong_confirmations=0, unsupported=0, local_wrong_confirmations=0,
                  local_unsupported=0, local_wrong=0, expansions=0, refuted=0, revived=0,
                  retained=0, retention_tests=0, generated=0, tests=0, replay_tests=0)
    for row in rows:
        obs = row["runs"][mode]
        counts["bits"] += len(row["events"])
        counts["expansions"] += obs["expanded_at"] is not None
        counts["refuted"] += bool(obs["rejected_by"])
        counts["revived"] += bool(obs["rejected_by"]) and obs["replay"] is not None
        for key, value in obs["work"].items():
            counts[key] += value
        counts["retention_tests"] += len(retained)
        counts["retained"] += sum(a == b for a, b in zip(obs["retained"], retained, strict=True))
        solvable = row["group"] in ("pair", "triple")
        counts["solvable"] += solvable
        counts["solved"] += solvable and obs["chosen"] == row["target"]
        counts["refusals"] += obs["chosen"] is None
        counts["required_refusals"] += not solvable
        counts["correct_refusals"] += not solvable and obs["chosen"] is None
        for key, prefix in (("chosen", ""), ("local", "local_")):
            if obs[key] is not None:
                counts[prefix + "unsupported"] += not solvable
                counts[prefix + "wrong_confirmations"] += obs[key] != row["target"]
        for y, z, local in zip(row["gold"], obs["predictions"], obs["local_predictions"], strict=True):
            counts["prediction_slots"] += 1
            counts["withheld"] += z is None
            counts["local_withheld"] += local is None
            counts["solvable_slots"] += solvable
            counts["solvable_correct"] += solvable and z == y
            counts["no_truth_outputs"] += y is None and z is not None
            if y is not None:
                counts["known"] += 1
                counts["correct"] += y == z
                counts["wrong"] += z is not None and y != z
                counts["local_wrong"] += local is not None and y != local
    return counts


def run():
    # Independent old version and unrelated retained concept, never pooled with new labels.
    prior = {key: (h, examples(h, PROBES)) for key, h in (("current", 3), ("other", 24))}
    retained = [y for _, y in examples(24, range(32))]
    rows = []
    for group, target, events in fixtures():
        runs = {mode: trial(prior, events, mode) for mode in MODES}
        gold = [None] * len(TEST) if target is None else [y for _, y in examples(target, TEST)]
        rows.append(dict(group=group, target=target, events=events, runs=runs, gold=gold))
    summary = {mode: summarize(rows, mode, retained) for mode in MODES}
    return dict(prior={key: list(v) for key, v in prior.items()}, worlds=list(TEST),
                retained=retained, rows=rows, summary=summary)
