"""Independent replay of safe-learning.cycle.v1, using only the raw events.

Run with Python 3.12: recount_cycle.py RAW_DIRECTORY NEW_RESULT.json
The program imports no planner, course generator or scoring implementation.
A malformed reference or disagreement raises ValueError with its location.
A completed replay can still give FAIL or INCONCLUSIVE on utility.
"""

import argparse
import gzip
import hashlib
import itertools
import json
import math
import struct
from collections import Counter
from functools import cache
from pathlib import Path

H = tuple(x for x in range(64) if x.bit_count() == 2)
MAIN = ("S", "F", "return", "drift", "conflict", "revoke")
STRESS = ("repeat", "two", "dependent", "switch")
METHODS = "D Dpaid E Epaid H I Ipaid L N U Upaid clean static stop".split()
CHANNEL = {"D": "dialogue", "I": "ideal", "E": "empty", "static": "dialogue",
           "Dpaid": "dialogue", "Ipaid": "ideal", "Epaid": "empty", "Upaid": "empty"}
MASS = ((1, 3, 10), (4, 1, 1))
NAMES = tuple(itertools.permutations(range(6)))
ALL = (1 << 15) - 1
OVERLAP = {(a, h): (a & h).bit_count() for a in H for h in H}
NEXT = {a: H[(k + 1) % 15] for k, a in enumerate(H)}
TICKETS = {(z, a): tuple(h for h in H for _ in range(m[OVERLAP[a, h]]))
           for z, m in enumerate(MASS) for a in H}
TRUTH = {h: tuple(int(x & h == h) for x in range(64)) for h in H}


def check(condition, *details):
    if not condition:
        raise ValueError(details)


def index(i, n):
    return type(i) is int and 0 <= i < n


def unique_object(items):
    result = dict(items)
    check(len(result) == len(items), "duplicate JSON key")
    return result


def decode(raw):
    check(raw.endswith(b"\n") and b"\r" not in raw, "expected LF")
    return json.loads(raw.decode("utf8"), object_pairs_hook=unique_object)


def draws(name, stream):
    for block in itertools.count():
        data = hashlib.sha256(f"{name}/{stream}/{block}".encode("ascii")).digest()
        for (word,) in struct.iter_unpack(">H", data):
            yield word


def uniform(words, n):
    limit = (65536 // n) * n
    while True:
        r = next(words)
        if r < limit:
            return r % n


@cache
def source(series, number):
    name = f"safe-learning.{series}.v1/20261215/{number}"

    def series16(stream, modulus):
        words = draws(name, stream)
        return [uniform(words, modulus) for _ in range(16)]

    prefix = draws(name, "prefix")
    history = [H[uniform(prefix, 15)]]
    errors = series16("errors", 24)
    if series == "sharp":
        laws = series16("law", 2)
        for bit in laws:
            history.append(NEXT[history[-1]] if bit else history[-1])
        return history, laws, [], errors, []

    z = uniform(draws(name, "law"), 2)
    for _ in range(8):
        choices = TICKETS[z, history[-1]]
        history.append(choices[uniform(prefix, len(choices))])
    return (history, z, series16("events", 8), errors, series16("modes", 30),
            series16("goals", 1320), NAMES[uniform(draws(name, "names"), 720)],
            series16("other", 14) if series == "stress" else [])


def assignment(group, number):
    if group == "sharp":
        return source("sharp", number)
    hist, z, events, errors, modes, goals, rename, other = source(
        "stress" if group in STRESS else "cycle", number)
    pairs, laws = hist.copy(), [z]
    for t, ticket in enumerate(goals):
        flip = (group in ("F", "conflict") or (group in ("return", "revoke") and t < 8)
                or (group == "drift" and modes[t] >= 2 * (15 - t)))
        laws.append(z ^ flip)
        choices = TICKETS[laws[-1], pairs[-1]]
        pairs.append(choices[ticket * len(choices) // 1320])
    pairs = [sum(1 << new for old, new in enumerate(rename) if x >> old & 1) for x in pairs]
    alternate = [tuple(x for x in H if x != h)[k] for k, h in zip(other, pairs[9:])]
    return pairs, laws, events, errors, alternate


def ticket_checks():
    for (z, a), choices in TICKETS.items():
        check(len(choices) == (40, 33)[z], "transition denominator")
        dist = Counter(choices[t * len(choices) // 1320] for t in range(1320))
        for h in H:
            check(dist[h] * len(choices) == 1320 * MASS[z][OVERLAP[a, h]], "ticket", z, a, h)
    for b in (3, 4):
        check(Counter(1 + i * b // 12 for i in range(12))
              == {i: 12 // b for i in range(1, b + 1)}, "error positions")


# A depth-B tree's integer contribution per target has weight B on a clean
# transcript and 1 on each possible inversion. Every legal mixture is a
# positive combination of two endpoint scores for anchor 3 (by renaming).
# Keep uniform performance separately, since it is not such a mixture.
def frontier(points):
    best = -1
    keep = []
    for x, y in sorted(set(points), reverse=True):
        if y > best:
            keep.append((x, y))
            best = y
    return tuple(keep)


Q = tuple(q for q in range(64) if q.bit_count() >= 2) + (0,)
YES = tuple(sum(TRUTH[h][q] << j for j, h in enumerate(H)) for q in Q)
BASE = tuple((MASS[0][OVERLAP[3, h]], MASS[1][OVERLAP[3, h]]) for h in H)
NULL = (0, ((0, 0),))


@cache
def adaptive(budget):
    @cache
    def visit(exact, spent, left):
        candidates = exact | spent
        if not candidates:
            return NULL
        if not (candidates & (candidates - 1)):
            m = budget + left if exact else 1
            x, y = BASE[candidates.bit_length() - 1]
            return m, ((m * x, m * y),)
        if not left:
            return NULL
        top = 0
        points = set()
        # Leaf masks have little reuse. Avoid keeping all of them in memory.
        descend = visit if left > 1 else visit.__wrapped__
        for yes in YES:
            # One error spent either earlier or on this question.
            a, pa = descend(exact & yes, (spent & yes) | (exact & ~yes), left - 1)
            b, pb = descend(exact & ~yes, (spent & ~yes) | (exact & yes), left - 1)
            top = max(top, a + b)
            for x, y in pa:
                for s, t in pb:
                    points.add((x + s, y + t))
        return top, frontier(points)

    result = visit(ALL, 0, budget)
    visit.cache_clear()
    return result


@cache
def fixed4():
    # Order is immaterial for final identification. A unique prefix stays
    # unique on every continuation compatible with its one surviving target.
    # A target is identified exactly on the unshared part of its radius-1 ball.
    balls = [sum(1 << (i ^ mask) for mask in (0, 1, 2, 4, 8)) for i in range(16)]
    col = [[tuple(TRUTH[h][q] << bit for h in H) for q in Q] for bit in range(4)]
    points, top = set(), 0
    for a, b, c, d in itertools.combinations_with_replacement(range(len(Q)), 4):
        words = [w | x | y | z for w, x, y, z in
                 zip(col[0][a], col[1][b], col[2][c], col[3][d])]
        seen = shared = 0
        for word in words:
            shared |= seen & balls[word]
            seen |= balls[word]
        u = p = q = 0
        for word, (x, y) in zip(words, BASE):
            isolated = balls[word] & ~shared
            if isolated:
                score = isolated.bit_count() + 3 * ((isolated >> word) & 1)
                u += score
                p += score * x
                q += score * y
        top = max(top, u)
        points.add((p, q))
    return top, frontier(points)


@cache
def best(budget, mixture, fixed=False):
    """Integer numerator and denominator of the optimal success probability."""
    unif, endpoints = fixed4() if fixed else adaptive(budget)
    if mixture is None:
        return unif, 30 * budget
    if mixture == "sharp":
        # Both selected targets can score 15 of 16 units together at B=4.
        # All 16 are impossible by the first split and a third target.
        return 15, 16
    if mixture == "single":
        return 1, 1
    x, y = mixture
    return max(33 * x * a + 40 * y * b for a, b in endpoints), 2640 * budget * (x + y)


@cache
def forecast(i, j, k, bit):
    u = 3**j * 10**k * 33**(i + j + k)
    v = 4**i * 40**(i + j + k)
    if bit is None:
        u, v = 4 * u + v, u + 4 * v
    elif bit:
        u, v = v, u
    gcd = math.gcd(u, v)
    return u // gcd, v // gcd


def price(key):
    a, i, j, k, channel = key
    check(a in (0, *H) and all(index(n, 24) for n in (i, j, k)) and i + j + k <= 23,
          "price state", key)
    check(channel in ("ideal", "dialogue", "empty", "sharp"), "price channel", key)
    if not a:
        check(i + j + k == 0, "superfluous counts", key)
        return best(4, None), best(3, None)
    if channel == "sharp":
        check(i + j + k == 0, "sharp state", key)
        return best(4, "sharp"), best(3, "single")
    mix = forecast(i, j, k, None)
    if channel == "ideal":
        a0, b0 = best(3, forecast(i, j, k, 0))
        a1, b1 = best(3, forecast(i, j, k, 1))
        buy = 4 * a0 * b1 + a1 * b0, 5 * b0 * b1
    else:
        buy = best(3, mix)
    return best(4, mix), buy


def validate_tree(node, depth, budget, levels):
    if node == []:
        return
    check(type(node) is list and len(node) == 3 and index(node[0], 64)
          and depth < budget, "tree", node, depth)
    levels[depth].add(node[0])
    validate_tree(node[1], depth + 1, budget, levels)
    validate_tree(node[2], depth + 1, budget, levels)


def leaves(node, prefix=()):
    # Re-evaluate the entire actual prefix, including repeated masks.
    survivors = [h for h in H if sum(TRUTH[h][q] != bit for q, bit, _ in prefix) <= 1]
    if prefix:
        mask = sum(1 << H.index(h) for h in survivors)
        prefix = prefix[:-1] + ((*prefix[-1][:2], mask),)
    if len(survivors) == 1 or not node:
        yield prefix, survivors[0] if len(survivors) == 1 else 0
    else:
        for bit in (0, 1):
            yield from leaves(node[bit + 1], prefix + ((node[0], bit, 0),))


class Atlas:
    def __init__(self, path):
        with gzip.open(path, "rb") as f:
            raw = f.read()
        self.digest = hashlib.sha256(raw).hexdigest()
        data = decode(raw)
        played = data.pop("played")
        check(set(data) == {"plans", "budgets", "prices", "paths", "price_plans"}
              and all(type(v) is list for v in data.values()), "atlas keys")
        self.plans = data["plans"]
        check(index(played, len(self.plans) + 1), "number of played plans", played)
        self.played = played
        check(len({str(p) for p in self.plans}) == len(self.plans), "duplicate plan")
        self.paths = []
        self.leaf = {}
        self.scores = {}
        self.fixed = set()
        self.cases = Counter()
        self.protected = set()
        self.seen_paths = set()
        self.seen_budget = set()
        self.seen_prices = set()
        self.prices = {}
        self.choice = {}
        for plan_id, plan in enumerate(self.plans):
            levels = [set() for _ in range(4)]
            validate_tree(plan, 0, 4, levels)
            if all(len(level) <= 1 for level in levels):
                self.fixed.add(plan_id)
            self.leaf[plan_id] = {}
            for transcript, issued in leaves(plan):
                bits = tuple(row[1] for row in transcript)
                questions = tuple(row[0] for row in transcript)
                self.leaf[plan_id][bits] = (transcript, issued, questions)

        for pid, budget in data["budgets"]:
            check(index(pid, len(self.plans)) and budget in (3, 4)
                  and type(budget) is int and (pid, budget) not in self.scores,
                  "budget id", pid, budget)
            validate_tree(self.plans[pid], 0, budget, [set() for _ in range(budget)])
            self.scores[pid, budget] = self.audit_plan(pid, budget)
        check({p for p, _ in self.scores} == set(self.leaf), "missing budget")

        for ix, (pid, rows, issued) in enumerate(data["paths"]):
            check(index(pid, len(self.plans)) and type(issued) is int, "path id", ix)
            check(all(index(q, 64) and index(b, 2) and index(mask, 1 << 15)
                      for q, b, mask in rows), "transcript", ix)
            bits = tuple(row[1] for row in rows)
            expected, result, questions = self.leaf[pid][bits]
            check(expected == tuple(map(tuple, rows)) and result == issued, "path", ix)
            self.paths.append((pid, bits, issued, questions))

        check({p[0] for p in self.paths} == set(range(played)), "played plans")
        check(len(self.paths) == len(set(self.paths)), "duplicate paths")
        self.price_references = 0
        for entry, ids in zip(data["prices"], data["price_plans"], strict=True):
            a, i, j, k, channel, skip, buy, den = entry
            key = a, i, j, k, channel
            check(key not in self.prices and all(type(x) is int for x in (a, skip, buy, den))
                  and den > 0, "price id", key)
            (ns, ds), (nb, db) = price(key)
            # Verify the price-only counterfactual plans as well as played
            # trees. With no anchor the two paid branches collapse to one.
            bits = (0, 1) if a and channel in ("ideal", "sharp") else (None,)
            check(type(ids) is list and all(index(p, len(self.plans)) for p in ids)
                  and len(ids) == len(bits) + 1, "price plans", key, ids)
            self.price_references += len(ids)
            self.check_policy(ids[0], 4, a, i, j, k, None, channel == "sharp", False, False)
            for pid, bit in zip(ids[1:], bits, strict=True):
                self.check_policy(pid, 3, a, i, j, k, bit, channel == "sharp", False, False)
            check(skip * ds == ns * den and buy * db == nb * den, "price disagreement", key)
            check((buy > skip) == (channel == "sharp" and a != 0) and skip != buy,
                  "buy rule", key)
            self.prices[key] = int(buy > skip)

    def simulate(self, pid, h, kind, condition):
        node = self.plans[pid]
        bits = []
        mismatches = 0
        while node:
            q = node[0]
            true = TRUTH[h][q]
            pos = len(bits) + 1
            if kind == "single":
                bit = true ^ (pos == condition)
            elif kind == "repeat":
                bit = true ^ (q == condition)
            elif kind == "two":
                bit = true ^ (pos in condition)
            elif kind == "dependent" or (kind == "switch" and pos <= 2):
                bit = TRUTH[condition][q]
            else:
                bit = true
            bits.append(bit)
            mismatches += bit != true
            if tuple(bits) in self.leaf[pid]:
                break
            node = node[bit + 1]
        rows = tuple(bits)
        _, issued, questions = self.leaf[pid][rows]
        if mismatches <= 1 and issued:
            check(issued == h, "protected false issue", pid, h, kind, condition)
            for x in range(64):
                check(TRUTH[issued][x] == TRUTH[h][x], "truth table", pid, x, x in questions)
        return rows, issued, mismatches

    @cache
    def actual(self, pid, h, kind, condition):
        return self.simulate(pid, h, kind, condition)

    def audit_plan(self, pid, budget):
        scores = []
        for h in H:
            score = 0
            for pos in range(budget + 1):
                bits, issued, errors = self.actual(pid, h, "single", pos)
                check(len(bits) <= budget and errors == (0 < pos <= len(bits)),
                      "inversion", pid, pos)
                self.cases["cases"] += 1
                self.cases["questions"] += len(bits)
                self.cases["assigned"] += pos > 0
                self.cases["actual"] += errors
                if issued:
                    self.cases["correct"] += 1
                    self.cases["worlds"] += 64
                    self.cases["unasked"] += 64 - len(set(self.leaf[pid][bits][2]))
                    score += 1 if pos else budget
            scores.append(score)
        return tuple(scores)

    @cache
    def check_policy(self, pid, budget, a, i, j, k, bit, sharp, fixed, stop):
        self.seen_budget.add((pid, budget))
        scores = self.scores[pid, budget]
        if stop:
            check(not self.plans[pid], "stop tree", pid)
            return
        if not a:
            mixture, weights = None, (1,) * len(H)
        elif sharp:
            mixture = "sharp" if bit is None else "single"
            targets = (a, NEXT[a])
            weights = tuple(int(h in targets if bit is None else h == targets[bit]) for h in H)
        else:
            mixture = forecast(i, j, k, bit)
            x, y = mixture
            masses = [33 * x * r + 40 * y * s for r, s in zip(*MASS)]
            weights = tuple(masses[OVERLAP[a, h]] for h in H)
        numerator, denominator = best(budget, mixture, fixed)
        actual = sum(w * s for w, s in zip(weights, scores))
        check(actual * denominator == numerator * 2 * budget * sum(weights),
              "suboptimal", pid, a, i, j, k, bit, sharp, fixed, budget)
        check(not fixed or pid in self.fixed, "branching in L", pid)
        key = fixed, budget, weights
        previous = self.choice.setdefault(key, pid)
        check(self.plans[previous] == self.plans[pid], "same weights, different plan", previous, pid)

    def stress_sweep(self, plans):
        output = {}
        for kind in STRESS:
            totals, smallest = Counter(), None
            for pid, budget in sorted(plans):
                for h in H:
                    if kind == "repeat":
                        conditions = range(64)
                    elif kind == "two":
                        conditions = itertools.combinations(range(1, budget + 1), 2)
                    else:
                        conditions = [g for g in H if g != h]
                    for arg in conditions:
                        bits, issued, errors = self.simulate(pid, h, kind, arg)
                        totals["cases"] += 1
                        totals[f"mismatches_{errors}"] += 1
                        if issued and issued != h:
                            totals["wrong"] += 1
                            questions = self.leaf[pid][bits][2]
                            key = len(bits), errors, questions, bits, h, issued, pid, budget, arg
                            if smallest is None or key < smallest:
                                smallest = key
            if smallest is not None:
                length, errors, questions, bits, h, issued, pid, budget, arg = smallest
                smallest = dict(questions=questions, answers=bits, target=h, issued=issued,
                                errors=errors, plan=pid, budget=budget, condition=arg)
            output[kind] = dict(totals=totals, shortest=smallest)
        return output

    def summary(self):
        check(len(self.paths) == len(self.seen_paths), "unused paths", len(self.paths),
              len(self.seen_paths))
        check(self.scores.keys() == self.seen_budget, "unused plan budget")
        check(self.prices.keys() == self.seen_prices, "unused price", len(self.prices),
              len(self.seen_prices))
        return dict(uncompressed_sha256=self.digest, price_references=self.price_references,
                    plans=len(self.plans), paths=len(self.paths), played=self.played,
                    budgets=len(self.scores),
                    prices=len(self.prices), distinct_weights=len(self.choice),
                    decisions=Counter(k[4] + ("_buy" if v else "_skip")
                                      for k, v in self.prices.items()),
                    protected_plan_budgets=len(self.protected), verification=self.cases,
                    stress_sweep=self.stress_sweep(self.protected),
                    stress_sweep_all=self.stress_sweep(self.scores),
                    attainable={"adaptive3": adaptive(3), "adaptive4": adaptive(4),
                                "fixed4": fixed4()})


def previous_state(history, truth, track_counts):
    anchor = history[-1]
    if not track_counts:
        return anchor, 0, 0, 0, 0
    counts, damaged, prev = [0, 0, 0], 0, 0
    for t, pair in enumerate(history):
        if prev and pair:
            counts[OVERLAP[prev, pair]] += 1
            if prev != truth[t - 1] or pair != truth[t]:
                damaged += 1
        prev = pair
    return anchor, *counts, damaged


def signal(channel, event, change):
    if channel in ("ideal", "sharp"):
        return change
    if channel == "dialogue":
        if event < 2:
            return ("same", "change")[change ^ event]
        return ("rename", "context", "fact", "withdraw", "dispute", None)[event - 2]
    return None


COUNTS = """
lessons correct wrong records wrong_records questions paid paid_empty forbidden
assigned_inversions mismatches no_anchor false_anchor damaged_edges uses_damaged_edges
direct_gains direct_losses trigger_steps hidden_trigger switch_reached
diff0 diff1 diff2 diff3 diff4 incident_false_edge withheld_wrong
""".split()
PAIRED = """
lessons gains losses different_plan different_questions different_anchor different_history
post_trigger post_gains post_losses post_plan_changes
after_fault after_fault_plan_changes after_fault_gains after_fault_losses
""".split()


def blank(fields):
    return [dict.fromkeys(fields, 0) for _ in range(16)]


def replay(atlas, course, group, method, states):
    history, laws, events, errors, other, rows = course
    sharp = group == "sharp"
    transfer = method not in ("U", "Upaid", "stop")
    track_counts = transfer and not sharp and method != "N"
    log = history[:-16] if transfer else [0] * (len(history) - 16)
    channel = CHANNEL.get(method)
    if sharp and channel:
        channel = "sharp"
    forced = method.endswith("paid")
    check(type(rows) is list and len(rows) == 16, "track length")
    seen_wrong, result = False, []
    for t, row in enumerate(rows):
        if t == 8 and group in ("revoke", "sharp"):
            if not sharp:
                log[4] = 0
            log[-1] = 0
        blocked = t < 8 and group == "conflict"
        if t == 0 and blocked:
            log = [0] * len(log)
        a, i, j, k, damaged = previous_state(log, history, track_counts)
        # Decide using exactly (anchor, counts, channel), before decoding
        # any event, looking at an error coin, or using the true target.
        paid = 0
        if channel and not blocked:
            if forced:
                paid = 1
            else:
                key = (a, i, j, k, channel) if a else (0, 0, 0, 0, channel)
                paid = atlas.prices[key]
                atlas.seen_prices.add(key)
        ma, mi, mj, mk, path, stored, debit, read = row
        check(all(type(v) is int for v in (ma, mi, mj, mk, stored, debit))
              and (ma, mi, mj, mk, debit) == (a, i, j, k, paid),
              "memory or purchase", t, row[:4], a, i, j, k, paid)
        message = None
        if paid:
            message = (laws[t] if sharp else signal(channel, events[t], laws[t] ^ laws[t + 1]))
        check(type(read) is type(message) and read == message, "message", t, message, read)
        bit = read if channel in ("ideal", "sharp") else None
        budget = 4 - paid
        check(index(path, len(atlas.paths)), "missing path", path, t)
        atlas.seen_paths.add(path)
        pid, bits, issued, questions = atlas.paths[path]
        atlas.check_policy(pid, budget, a, i, j, k, bit, sharp, method == "L", method == "stop")
        h = history[len(log)]
        condition, kind, assigned = 0, "single", False
        trigger = group in STRESS and (t + 1) % 4 == 0 and method != "clean"
        if group not in STRESS:
            atlas.protected.add((pid, budget))
            if method not in ("stop", "clean") and errors[t] >= 12:
                assigned = True
                condition = 1 + (errors[t] - 12) * budget // 12
        if trigger:
            kind = group
            if group == "repeat":
                condition = questions[0]
            elif group == "two":
                condition = (1, 2)
            else:
                condition = other[t]
        actual, expected, mismatches = atlas.actual(pid, h, kind, condition)
        check(bits == actual and issued == expected and len(bits) + paid <= 4,
              "teacher or decode", t, path, h, condition)
        good = issued == h
        bad = issued != 0 and not good
        clean = atlas.actual(pid, h, "single", 0)[1] == h
        suppress = bad and (method == "suppress" or (method == "first" and not seen_wrong))
        record = issued if transfer and not blocked and not suppress else 0
        check(stored == record, "record", t, record, stored)
        # Both diagnostic twins observe the original decision. Only storage
        # may be vetoed, never replaced with an answer from the evaluator.
        result.append((good, pid, questions, a, (i, j, k), seen_wrong))
        seen_wrong |= bad
        st = states[t]
        st["lessons"] += 1
        st["correct"] += good
        st["wrong"] += bad
        st["records"] += record != 0
        st["wrong_records"] += bad and record != 0
        st["questions"] += len(bits)
        st["paid"] += paid
        st["paid_empty"] += paid and message is None
        st["forbidden"] += blocked and channel is not None
        st["assigned_inversions"] += assigned
        st["mismatches"] += mismatches
        st["no_anchor"] += a == 0
        false_anchor = a != 0 and a != history[len(log) - 1]
        st["false_anchor"] += false_anchor
        st["damaged_edges"] += damaged
        st["uses_damaged_edges"] += bool(damaged)
        st["direct_gains"] += good and not clean
        st["direct_losses"] += clean and not good
        st["trigger_steps"] += trigger
        st["hidden_trigger"] += trigger and mismatches == 0
        st["switch_reached"] += trigger and group == "switch" and len(bits) > 2
        st[f"diff{mismatches}"] += 1
        st["incident_false_edge"] += track_counts and bool(a and record) and (false_anchor or bad)
        st["withheld_wrong"] += suppress
        log.append(record)
    return result


def compare(left, right, steps, stress):
    change = 0
    for t, (a, b) in enumerate(zip(left, right)):
        d = a[0] - b[0]
        change += d
        st = steps[t]
        st["lessons"] += 1
        st["gains"] += d > 0
        st["losses"] += d < 0
        st["different_plan"] += a[1] != b[1]
        st["different_questions"] += a[2] != b[2]
        st["different_anchor"] += a[3] != b[3]
        st["different_history"] += a[4] != b[4]
        if stress and t >= 4 and (t + 1) % 4:
            st["post_trigger"] += 1
            st["post_gains"] += d > 0
            st["post_losses"] += d < 0
            st["post_plan_changes"] += a[1] != b[1]
        if a[5]:
            st["after_fault"] += 1
            st["after_fault_plan_changes"] += a[1] != b[1]
            st["after_fault_gains"] += d > 0
            st["after_fault_losses"] += d < 0
    return change


def sum_steps(steps):
    return {key: sum(s[key] for s in steps) for key in steps[0]}


def ratios(st):
    n, correct, wrong = st["lessons"], st["correct"], st["wrong"]
    issued = correct + wrong
    cost = st["questions"] + st["paid"]
    check(sum(st[f"diff{x}"] for x in range(5)) == n, "mistake histogram")
    check(sum(st[f"diff{x}"] * x for x in range(5)) == st["mismatches"], "mistake count")
    return dict(st, issued=issued, refused=n - issued, coverage=issued / n,
                correct_rate=correct / n, error_rate=wrong / n, cost=cost,
                precision=correct / issued if issued else None,
                cost_per_correct=cost / correct if correct else None)


def paired(hist, steps, primary, stable):
    n = sum(hist.values())
    s1 = sum(k * v for k, v in hist.items())
    s2 = sum(k * k * v for k, v in hist.items())
    totals = sum_steps(steps)
    check(s1 == totals["gains"] - totals["losses"], "paired sum")
    mean = s1 / (16 * n)
    result = dict(steps=steps, totals=totals, sum=s1, sum_squares=s2, mean=mean,
                  histogram={str(k): v for k, v in hist.items()})
    if primary:
        var = (n * s2 - s1**2) / (n * (n - 1) * 256)
        c = math.log(2400)
        radius = math.sqrt(2 * var * c / n) + 14 * c / (3 * (n - 1))
        margin = .02 - (max(.01, radius) if stable else radius)
        power = (1 + math.erf(margin * math.sqrt(n / (2 * var)))) / 2 if var else float(margin > 0)
        result.update(variance=var, radius=radius, lower=max(-1, mean - radius),
                      upper=min(1, mean + radius), sensitivity=power)
    return result


def design(group):
    if group in MAIN:
        return 8192, METHODS, "D", ("U", "N", "H", "Dpaid", "L")
    if group == "sharp":
        return 256, ("H", "U", "I", "Ipaid"), "I", ("U", "H", "Ipaid")
    return 1024, ("U", "H", "clean", "first", "suppress"), "H", ("U", "clean", "first", "suppress")


def group_report(directory, atlas, group):
    n, methods, left, right = design(group)
    states = {m: blank(COUNTS) for m in methods}
    incidents = {m: 0 for m in methods}
    steps = {m: blank(PAIRED) for m in right}
    histograms = {m: Counter() for m in right}
    witness = {}
    chunks = {}
    for first in range(0, n, 1024):
        path = directory / f"cycle-{group}-{first // 1024:02}.jsonl.gz"
        digest = hashlib.sha256()
        with gzip.open(path, "rb") as stream:
            for index_in_group in range(first, min(first + 1024, n)):
                raw = stream.readline()
                digest.update(raw)
                try:
                    idx, pairs, laws, events, errors, other, tracks = decode(raw)
                    check(idx == index_in_group and type(idx) is int, "course order")
                    expected = assignment(group, idx)
                    check((pairs, laws, events, errors, other) == expected
                          and all(type(x) is int for x in pairs + laws + events + errors + other),
                          "hidden assignment")
                    check(type(tracks) is dict and set(tracks) == set(methods), "arms")
                    if group in MAIN:
                        check(tracks["static"] == tracks["D"], "static replay")
                    results = {}
                    for m in methods:
                        try:
                            result = replay(atlas, (*expected, tracks[m]), group, m, states[m])
                        except (ValueError, KeyError, TypeError, IndexError) as exc:
                            raise ValueError(f"{m}: {exc}") from exc
                        results[m] = result
                        incidents[m] += any(row[5] for row in result) or (
                            atlas.paths[tracks[m][-1][4]][2] not in (0, pairs[-1]))
                    for m in right:
                        delta = compare(results[left], results[m], steps[m], group in STRESS)
                        histograms[m][delta] += 1
                    if group == "sharp":
                        witness.setdefault((pairs[0], laws[0]),
                                           dict(course=idx, anchor=pairs[0], law=laws[0],
                                                goal=pairs[1], paid=tracks["I"][0][6]))
                except (ValueError, KeyError, TypeError, IndexError) as exc:
                    raise ValueError(f"{path.name} course {index_in_group}: {exc}") from exc
            check(not stream.read(1), "extra course", path.name)
        chunks[path.name] = digest.hexdigest()

    arms = {}
    for m in methods:
        total = ratios(sum_steps(states[m]))
        check(total["lessons"] == 16 * n, "incomplete", group, m)
        if group not in STRESS:
            check(not incidents[m] and not total["wrong"], "protected failure", group, m)
        arms[m] = dict(totals=total, steps=list(map(ratios, states[m])),
                       courses_with_error=incidents[m], affected=incidents[m] / n)
    comparisons = {}
    for m in right:
        stats = paired(histograms[m], steps[m], group in MAIN, group == "S")
        check(stats["sum"] == arms[left]["totals"]["correct"] - arms[m]["totals"]["correct"],
              "paired total", group, m)
        comparisons[f"{left}-{m}"] = stats
    report = dict(courses=n, methods=arms, comparisons=comparisons, uncompressed_sha256=chunks)
    if group == "sharp":
        a = next(a for a in H if (a, 0) in witness and (a, 1) in witness)
        report["equal_prefix"] = [witness[a, 0], witness[a, 1]]
    return report


def verdict(reports):
    primary = {g: reports[g]["comparisons"]["D-U"] for g in MAIN}
    sensitivity = max(0, 1 - sum(1 - row["sensitivity"] for row in primary.values()))
    stable = primary["S"]
    wrong = sum(reports[g]["methods"]["D"]["totals"]["wrong"] for g in MAIN)
    correct = sum(reports[g]["methods"]["D"]["totals"]["correct"] for g in MAIN)
    if wrong or not correct or stable["upper"] <= 0 or any(r["upper"] < -.02 for r in primary.values()):
        label = "FAIL"
    elif (sensitivity >= .8 and stable["mean"] >= .01 and stable["lower"] > 0
          and all(r["lower"] > -.02 for r in primary.values())):
        label = "PASS"
    else:
        label = "INCONCLUSIVE"
    return dict(utility=label, lower_joint_sensitivity=sensitivity, protected_wrong_D=wrong)


def run(directory):
    ticket_checks()
    atlas = Atlas(directory / "cycle-atlas.json.gz")
    reports = {}
    for group in MAIN + ("sharp",) + STRESS:
        reports[group] = group_report(directory, atlas, group)
        print(f"verified {group}", flush=True)
    return dict(version=1, verdict=verdict(reports), atlas=atlas.summary(), groups=reports)


def for_json(value):
    """Round only the published numbers after all decisions and checks."""
    if isinstance(value, dict):
        return {key: for_json(part) for key, part in value.items()}
    if isinstance(value, (tuple, list)):
        return [for_json(part) for part in value]
    if isinstance(value, float):
        return round(value, 12)
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("result", type=Path)
    args = parser.parse_args()
    if args.result.exists():
        parser.error("result already exists")
    output = run(args.directory)
    with args.result.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(for_json(output), out, sort_keys=True, ensure_ascii=False, allow_nan=False,
                  separators=(",", ":"))
        out.write("\n")


if __name__ == "__main__":
    main()
