"""I14 direct proof checks, finite challenges, paired course totals. No planner import."""
from collections import Counter
from functools import cache
from itertools import combinations
from math import erf, log, sqrt

from cycle_course import H, MAIN, STRESS, position

N = 8192
METHODS = ("U", "N", "H", "Dpaid", "L")
ALPHA = 0.05
C = log(4 * len(METHODS) * len(MAIN) / ALPHA)


@cache
def compatible(prefix):
    return sum(1 << i for i, candidate in enumerate(H)
               if sum((q & candidate == candidate) != bit for q, bit in prefix) <= 1)


@cache
def world_check(issued, h, questions):
    failures = 0
    outside = 0
    for x in range(64):
        predicted = all(x >> j & 1 for j in range(6) if issued >> j & 1)
        if predicted != (x & h == h):
            failures += 1
            outside += x not in questions
    assert (not failures) == (issued == h)
    return failures, outside


def actual(tree, h, events, issued, e, violation=None, other=0):
    """Read each actual bit, without the incremental live-set recurrence."""
    support = (1 << len(H)) - 1
    misses = 0
    prefix = ()
    for j, (q, bit, remaining) in enumerate(events, 1):
        assert support.bit_count() != 1 and q == tree[0]
        truth = int(q & h == h)
        if violation == "repeat":
            expected = truth ^ (q == events[0][0])
        elif violation == "two":
            expected = truth ^ (j < 3)
        elif violation == "dependent" or (violation == "switch" and j < 3):
            expected = int(q & other == other)
        else:
            expected = truth ^ (j == e)
        assert bit == expected
        tree = tree[1 + bit]
        misses += truth != bit
        prefix += ((q, bit),)
        support = compatible(prefix)
        assert support == remaining
        if misses <= 1:
            assert support & (1 << H.index(h))
    assert not tree or support.bit_count() == 1
    assert issued == (H[support.bit_length() - 1] if support.bit_count() == 1 else 0)
    if issued:
        world_check(issued, h, tuple(q for q, _ in prefix))
        assert issued == h or misses > 1


def structure(tree, left):
    if tree:
        assert left > 0 and len(tree) == 3 and type(tree[0]) is int and 0 <= tree[0] < 64
        structure(tree[1], left-1)
        structure(tree[2], left-1)


def check_prices(atlas, vectors):
    """Recalculate all quotes from direct replays, including unchosen alternatives."""
    assert len(atlas["price_plans"]) == len(atlas["prices"])
    for refs, row in zip(atlas["price_plans"], atlas["prices"], strict=True):
        a, i, j, k, channel, skip, buy, den = row
        if not a:
            before = [1] * 15
            after = [before]
        elif channel == "sharp":
            b = H[(H.index(a)+1) % 15]
            before = [int(h in (a, b)) for h in H]
            after = [[int(h == target) for h in H] for target in (a, b)]
        else:
            old = 33**i * 99**j * 330**k
            new = 160**i * 40**(j+k)
            likelihoods = [(33, 160), (99, 40), (330, 40)]
            laws = [likelihoods[(h & a).bit_count()] for h in H]
            stable = [4 * (old*x + new*y) for x, y in laws]
            change = [old*y + new*x for x, y in laws]
            before = [x+y for x, y in zip(stable, change)]
            after = [stable, change] if channel == "ideal" else [before]
        assert sum(before) * 24 == den
        def value(pid, w, budget):
            hits = vectors[pid, budget]
            return sum(m * hits[h] for h, m in zip(H, w)) * (12 // budget)
        assert skip == value(refs[0], before, 4)
        assert buy == sum(value(pid, w, 3) for pid, w in zip(refs[1:], after, strict=True))
        assert (buy > skip) == bool(a and channel == "sharp")


def challenge(atlas):
    """Challenge the stored trees directly without consulting the trajectory decoder."""
    plans = atlas["plans"]
    checked = {}
    shortest = {}
    seen_change = None
    vectors = {}
    for kind in ("safe", *STRESS):
        totals = Counter(cases=0, issued=0, wrong=0, in_scope=0,
                         skipped_flip=0, clean=0, costs=0)
        histogram = Counter()
        best = None
        for pid, budget in atlas["budgets"]:
            tree = plans[pid]
            structure(tree, budget)
            if kind == "safe":
                vectors[pid, budget] = Counter()
            for h in H:
                if kind == "safe":
                    variants = range(budget+1)
                elif kind == "two":
                    variants = combinations(range(1, budget+1), 2)
                elif kind == "repeat":
                    variants = range(64)
                else:
                    variants = (g for g in H if g != h)
                for case in variants:
                    node = tree
                    prefix = ()
                    misses = 0
                    issued = 0
                    while node:
                        j = len(prefix) + 1
                        q = node[0]
                        truth = int(h & q == h)
                        if kind == "safe":
                            bit = truth ^ (case == j)
                        elif kind == "two":
                            bit = truth ^ (j in case)
                        elif kind == "repeat":
                            bit = truth ^ (case == q)
                        else:
                            bit = truth if kind == "switch" and j > 2 else int(case & q == case)
                        misses += truth != bit
                        prefix += ((q, bit),)
                        support = compatible(prefix)
                        if misses <= 1:
                            assert support & (1 << H.index(h))
                        if support.bit_count() == 1:
                            issued = H[support.bit_length() - 1]
                            break
                        node = node[1 + bit]
                    totals["cases"] += 1
                    totals["in_scope"] += misses <= 1
                    totals["clean"] += not misses
                    totals["costs"] += len(prefix)
                    histogram[misses] += 1
                    if kind == "safe":
                        totals["skipped_flip"] += case > len(prefix)
                    if issued:
                        world_check(issued, h, tuple(q for q, _ in prefix))
                        totals["issued"] += 1
                        if kind == "safe" and issued == h:
                            vectors[pid, budget][h] += 1 if case else budget
                        if issued != h:
                            totals["wrong"] += 1
                            rank = len(prefix), misses, prefix, h, issued, pid, budget, case
                            if kind == "switch" and len(prefix) > 2:
                                if seen_change is None or rank < seen_change:
                                    seen_change = rank
                            if best is None or rank < best:
                                best = rank
                            assert misses > 1 and kind != "safe"
        if best:
            size, errors, path, goal, issued, pid, budget, case = best
            shortest[kind] = dict(size=size, errors=errors, path=path, goal=goal,
                                  issued=issued, plan=pid, budget=budget, case=case)
        checked[kind] = dict(totals, mistakes=dict(histogram))
    check_prices(atlas, vectors)
    return dict(plans=len(plans), played=atlas["played"],
                paths=len(atlas["paths"]), prices=len(atlas["prices"]),
                budgets=len(atlas["budgets"]), totals=checked, minimal=shortest,
                change_observed=seen_change)


def rate(a, b):
    return round(a / b, 12) if b else None


def radius(s):
    return sqrt(2*s*s*C / N) + 14*C / (3*(N-1))


def power(s, stable):
    if not s:
        return 1.0
    cut = max(radius(s), 0.01) if stable else radius(s)
    return (1 + erf((0.02-cut) * sqrt(N/2) / s)) / 2


def paired(values, wins, losses, stable):
    assert len(values) == N and sum(values) == wins - losses
    total, squares = sum(values), sum(x*x for x in values)
    s2 = (N*squares-total*total) / (N*(N-1)*256)
    d, s = total / (16*N), sqrt(s2)
    lo, hi = max(-1, d-radius(s)), min(1, d+radius(s))
    return dict(sum=total, sumsq=squares, wins=wins, losses=losses,
                mean=d, variance=s2, lower=round(lo, 12), upper=round(hi, 12),
                radius=round(radius(s), 12), power=round(power(s, stable), 12))


def describe(total, n, bad):
    issued = total["correct"] + total["wrong"]
    assert issued + total["abstain"] == n
    assert total["questions"] + total["paid"] <= 4*n
    return dict(total, assigned=n, issued=issued, coverage=rate(issued, n),
                precision=rate(total["correct"], issued), wrong_rate=rate(total["wrong"], n),
                accuracy=rate(total["correct"], n), courses_with_error=bad,
                affected=rate(bad, n//16), cost=total["questions"] + total["paid"],
                per_correct=rate(total["questions"] + total["paid"], total["correct"]))


class Stats:
    """One group's step counts. The independent unit for each difference is a course."""

    def __init__(self, group, n):
        self.group = group
        self.n = n
        self.steps = {}
        self.bad = Counter()
        self.courses = {arm: [] for arm in METHODS}
        self.wins, self.losses = Counter(), Counter()
        self.near = Counter()
        self.effects = {}
        self.witness = {}
        self.signals = Counter()
        self.queries = {}

    def add(self, i, data, tracks, book):
        pairs, _, labels, coins, _ = data
        group = self.group
        stress = group in STRESS
        goal = pairs[-16:]
        rows = book.path_rows
        solved = {}
        while len(self.queries) < len(rows):
            _, events, _ = rows[len(self.queries)]
            self.queries[len(self.queries)] = tuple(q for q, _, _ in events)
        for arm, track in tracks.items():
            if arm not in self.steps:
                self.steps[arm] = [Counter() for _ in range(16)]
            steps = self.steps[arm]
            mask = 0
            bad = False
            for t, (a, _, _, _, link, stored, paid, message) in enumerate(track):
                pid, events, issued = rows[link]
                h = goal[t]
                step = steps[t]
                if issued == h:
                    step["correct"] += 1
                    mask |= 1 << t
                elif issued:
                    step["wrong"] += 1
                    bad = True
                    self.witness.setdefault(arm, [i, t+1, link, h, issued])
                else:
                    step["abstain"] += 1
                    if events and events[-1][2] == 0:
                        step["empty"] += 1
                step["questions"] += len(events)
                base_link = tracks["U"][t][4]
                if self.queries[base_link] != self.queries[link]:
                    step["changed_questions_vs_U"] += 1
                step["paid"] += paid
                if group == "conflict" and t < 8:
                    assert not (a or paid or stored)
                    step["blocked"] += 1
                if paid and message is None:
                    step["empty_read"] += 1
                if paid and arm == "Dpaid":
                    self.signals[labels[t]] += 1
                if not a:
                    step["no_anchor"] += 1
                if a and a != pairs[t-17]:
                    step["bad_anchor"] += 1
                if stored:
                    assert stored == issued
                    step["writes"] += 1
                    if stored != h:
                        step["bad_write"] += 1
                    if a:
                        step["edges"] += 1
                        if a != pairs[t-17] or stored != h:
                            step["damaged"] += 1
                            if (a & stored).bit_count() != (pairs[t-17] & h).bit_count():
                                step["changed_overlap"] += 1
                if not stress and arm not in ("stop", "clean"):
                    flip = position(coins[t], 4-paid)
                    if flip:
                        step["scheduled"] += 1
                        step["observed"] += flip <= len(events)
                if stress:
                    if t % 4 == 3:
                        errors = sum((h & q == h) != b for q, b, _ in events)
                        if errors <= 1:
                            assert not issued or issued == h
                        step[f"errors_{errors}"] += 1
                        if group == "switch":
                            step["post_change_seen"] += len(events) >= 3
                    if issued and not stored and arm in ("first", "suppress"):
                        step["suppressed"] += 1
                if issued and arm not in ("U", "Upaid") and not stored:
                    assert group == "conflict" and t < 8 or arm in ("first", "suppress")
                if arm == ("H" if stress else "D"):
                    exact = book.run((pid, book.plan_rows[pid]), h, 0)
                    self.near["clean_same_plan"] += exact[1] == h
                    self.near["direct_lost"] += exact[1] == h and issued != h
                    self.near["direct_gained"] += exact[1] != h and issued == h
                    self.near["changed_plan_vs_U"] += rows[tracks["U"][t][4]][0] != pid
            solved[arm] = mask
            self.bad[arm] += bad
        if group in MAIN:
            for arm in METHODS:
                wins = (solved["D"] & ~solved[arm]).bit_count()
                losses = (solved[arm] & ~solved["D"]).bit_count()
                self.wins[arm] += wins
                self.losses[arm] += losses
                self.courses[arm].append(wins - losses)
        if stress:
            for control in ("clean", "first", "suppress"):
                counts = self.effects.setdefault(control, Counter())
                changed = False
                for t, row in enumerate(tracks["H"]):
                    if t % 4 == 3:
                        continue
                    alt = tracks[control][t]
                    counts["clean_steps"] += 1
                    different = rows[row[4]][0] != rows[alt[4]][0]
                    counts["changed_plan"] += different
                    counts["changed_path"] += row[4] != alt[4]
                    counts["changed_questions"] += self.queries[row[4]] != self.queries[alt[4]]
                    counts["gained"] += (solved["H"] & ~solved[control]) >> t & 1
                    counts["lost"] += (solved[control] & ~solved["H"]) >> t & 1
                    if t and t % 4 == 0:
                        counts["next_changed"] += different
                        prior = tracks["H"][t-1]
                        if prior[5] and prior[5] != goal[t-1]:
                            counts["next_after_bad_write"] += 1
                            counts["next_changed_after_bad_write"] += different
                    changed |= different
                counts["courses"] += changed

    def summary(self):
        methods = {}
        for arm, steps in self.steps.items():
            total = Counter()
            for step in steps:
                total.update(step)
            for key in ("correct", "wrong", "abstain", "bad_anchor", "bad_write", "damaged"):
                total[key] += 0
            methods[arm] = dict(total=describe(total, self.n*16, self.bad[arm]), steps=steps)
        intervals = {}
        if self.group in MAIN:
            for arm, values in self.courses.items():
                intervals[arm] = paired(values, self.wins[arm], self.losses[arm], self.group == "S")
        return dict(n=self.n, methods=methods, differences=intervals, direct=self.near,
                    propagation=self.effects, first_wrong=self.witness, dialogue=self.signals)


def conclude(reports, audit, examples):
    good = True
    failed = False
    loss = 0
    cases = 0
    for group in MAIN:
        row = reports[group]["differences"]["U"]
        mean = row["mean"]
        s = sqrt(row["variance"])
        stable = group == "S"
        lower, upper = mean-radius(s), mean+radius(s)
        failed |= upper < -0.02 or (stable and upper <= 0)
        good &= lower > -0.02 and (not stable or (mean >= 0.01 and lower > 0))
        loss += 1 - power(s, stable)
        cases += reports[group]["methods"]["D"]["total"]["correct"]
        assert not reports[group]["first_wrong"]
    floor = max(0, 1-loss)
    decision = ("FAIL" if failed or not cases else
                "PASS" if good and floor >= 0.80 else "INCONCLUSIVE")
    design = {str(s): [round(radius(s), 12), round(power(s, True), 12),
                       round(max(0, 1-6*(1-power(s, True))), 12)]
              for s in (0.16, 0.20, 0.25, 0.30)}
    assert not reports["sharp"]["first_wrong"]
    return dict(schema="safe-learning.cycle.v1", decision=decision, safety="PASS",
                power_floor=round(floor, 12), power_model=design,
                groups=reports, audit=audit, examples=examples)
