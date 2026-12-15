"""Paired, prequential I14 lessons. Store the complete question/answer traces."""
from collections import Counter
import random

from cognitive_core import digest
from policy import (ARMS, SUPPORT, WORLDS, History, bit, certificate, design, inputs, trace,
                    validate, verify)
from optimal import probabilities


SEED = 470315
FAMILIES = 128
SCENARIOS = ("related", "uniform", "partial", "shift", "drift", "conflict", "expired", "novel")
DOMAINS = {
    "archive": ["отперта", "доступна", "проверена", "освещена", "сухая"],
    "nursery": ["освещена", "тёплая", "проверена", "доступна", "отперта"],
    "mosaic": ["узор", "глянец", "ободок", "рельеф", "печать"],
}
# The third vocabulary is a structural control, outside CL4 Russian.
WORLD = tuple(range(32))


def generate(domain, regime, index):
    seed = digest([SEED, domain, regime, index])
    rng = random.Random(int(seed, 16))
    history = [rng.choice(SUPPORT)]
    laws = []
    for step in range(12):
        law = regime
        if regime in ("novel", "conflict", "expired"):
            law = "related" if step < 8 else "shift"
        if regime == "drift":
            law = (["related"]*6 + ["partial"]*3 + ["uniform"]*2 + ["shift"])[step]
        if regime == "novel" and step >= 8:
            # New within the four most recent lessons. The five individual
            # predicates are supplied by the common vocabulary.
            used = set(history[-4:])
            available = [h for h in SUPPORT if h not in used]
            nxt = rng.choice(available)
            law = "outside_recent_four"
        else:
            weights = probabilities(SUPPORT, history[-1], law)
            token = rng.randrange(sum(weights.values()))
            for h, w in weights.items():
                token -= w
                if token < 0:
                    nxt = h
                    break
        history.append(nxt)
        laws.append(law)
    return dict(seed=seed, domain=domain, scenario=regime, index=index,
                rules=history, laws=laws)


def evidence(prefix, regime, t):
    stamp = dict(version=t, anchor=prefix[-1], expires=t+1)
    if regime == "expired":
        stamp["expires"] = t
    if regime == "conflict":
        stamp["second"] = next(h for h in SUPPORT if h != stamp["anchor"])
    return stamp


def valid_history(stamp, t, last):
    return (stamp["version"] == t and t < stamp["expires"] and stamp["anchor"] == last
            and stamp.get("second", last) == last)


def mark(h):
    return sum(int(bit(h, q)) << q for q in WORLD)


TABLES = {h: mark(h) for h in SUPPORT}


def evaluate(arm, w, target, catalog):
    kind, solution = design(arm, w)
    key = kind + "." + "-".join(map(str, w))
    if key not in catalog:
        catalog[key] = dict(weights=w, kind=kind, **solution)
    path, live, tests = trace(solution["plan"], kind in ("fixed", "batch"),
                              SUPPORT, lambda q: bit(target, q))
    cert = certificate(target, path, SUPPORT, dict(zip(SUPPORT, w, strict=True)), arm == "guess")
    validate(live == cert["live"] and all(q in WORLDS for q, _ in path))
    proposal = cert["proposal"]
    # One common transfer panel, disjoint from all legal drop questions.
    errors = None if proposal is None else sum(
        bit(proposal, q) != bit(target, q) for q in WORLD if q not in WORLDS)
    return dict(policy=key, path=path, live=live, pin=cert["pin"], reported=proposal, confirmed=cert["admitted"],
                errors=errors, tests=tests)


def course(domain, scenario, i, catalog):
    data = generate(domain, scenario, i)
    history = History()
    for h in data["rules"][:9]:
        history.observe(h)
    control = random.Random(int(digest(["control", data["seed"]]), 16))
    learned = {arm: [] for arm in ARMS}
    steps = []
    for t, target in enumerate(data["rules"][9:], 9):
        old = history.records.copy()
        stamp = evidence(old, scenario, t)
        valid = valid_history(stamp, t, history.last)
        permutation = control.sample(old, len(old))
        unrelated = control.choices(SUPPORT, k=len(old))
        info = inputs(history, permutation, unrelated, valid)
        outcomes = {a: evaluate(a, info[a], target, catalog) for a in ARMS}
        validate(outcomes["static"] == outcomes["learned"])
        for arm, row in outcomes.items():
            if row["confirmed"] is not None:
                learned[arm].append((t, row["confirmed"], row["path"]))
        steps.append(dict(stamp=stamp, valid=valid, permutation=permutation,
                          irrelevant=unrelated, outcomes=outcomes))
        # The approved explanation arrives only AFTER scoring, equally for all
        # policies on the next step. It never turns an abstention into a success.
        history.observe(target)
        validate(history.records[:-1] == old)
    data["steps"] = steps
    retention = {}
    for arm, versions in learned.items():
        preserved = 0
        for t, h, path in versions:
            if t == 12:
                continue
            rebuilt = verify(SUPPORT, path)
            if rebuilt == [h]:
                preserved += 32 - (TABLES[h] ^ TABLES[data["rules"][t]]).bit_count()
        retention[arm] = [preserved, 32 * sum(t != 12 for t, _, _ in versions)]
    data["retention"] = retention
    return data


def metric(row, h):
    y = row["reported"]
    a = row["confirmed"]
    return dict(total=1, correct=int(y == h), proved=int(a == h),
                wrong=int(y is not None and y != h), false_confirm=int(a is not None and a != h),
                unsupported=int(y is not None and len(row["live"]) != 1),
                refused=int(y is None), questions=len(row["path"]), filters=row["tests"],
                predictions=27*int(y is not None), forecast_errors=row["errors"] or 0)


def totals(group, arm, catalog):
    stats = Counter()
    for c in group:
        for t, step in enumerate(c["steps"], 9):
            row = step["outcomes"][arm]
            stats.update(metric(row, c["rules"][t]))
            stats.update(catalog[row["policy"]]["work"])
            # Transitions processed to supply the distribution at this step.
            if step["valid"] or arm == "unchecked":
                if arm in ("learned", "learned_fixed", "guess", "unchecked"):
                    stats["transitions"] += 8 if t == 9 else 1
                elif arm in ("static", "permuted", "irrelevant"):
                    stats["transitions"] += t-1
        stats["retained"] += c["retention"][arm][0]
        stats["retention_total"] += c["retention"][arm][1]
    return dict(stats)
