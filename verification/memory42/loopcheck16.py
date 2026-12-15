"""Replay I16 loop archives, recomputing answers and statistics without the generator."""
from functools import cache
import gzip
from hashlib import sha256
from itertools import permutations
import json
from math import sqrt
from pathlib import Path
import statistics
import sys

GROUPS = "S R F return drift mixture alternate partial conflict noise noisyF".split()
ARMS = "U N P H L Nsafe Hsafe NR HR stop repair revoke".split()
N = 2048
H = sorted(2**i + 2**j for i in range(6) for j in range(i))
BITS = [frozenset(j for j in range(6) if x >> j & 1) for x in range(64)]
RELABEL = tuple(permutations(range(6)))
WEIGHTS = ((1, 3, 10), (4, 1, 1), (1, 3, 3))
Z = (40, 33, 33)
MODES = {"Nsafe": "safe", "Hsafe": "safe", "HR": "repeat", "NR": "repeat", "repair": "repair"}


def stream(i, tag):
    block = n = 0
    data = b""
    def take(limit):
        nonlocal block, n, data
        while True:
            if n == len(data):
                data = sha256(f"i16.loop.v1/20261215/{i}/{tag}/{block}".encode()).digest()
                n = 0
                block += 1
            q = int.from_bytes(data[n:n+2], "big")
            n += 2
            if q < (65536 // limit) * limit:
                return q % limit
    return take


@cache
def scenario(i):
    z = stream(i, "law")(2)
    r = stream(i, "redraw")(2)
    p = RELABEL[stream(i, "names")(720)]
    modes, noise, goals, prefix = (stream(i, t) for t in ("modes", "noise", "goals", "prefix"))
    a = [z] * 16
    b = [1 - z] * 16
    u = [modes(30) for _ in range(16)]
    laws = dict(S=a, R=[r]*16, F=b, noise=a, noisyF=b, conflict=b,
                alternate=[1-z, z]*8, partial=[2]*16, **{"return": b[:8]+a[8:]},
                mixture=[int(k < 15) for k in u],
                drift=[z if k < 30-2*t else 1-z for t, k in enumerate(u)])
    start = H[prefix(15)]
    return z, p, laws, [noise(100) for _ in a], [goals(1320) for _ in a], start, [
        prefix(Z[z]) for _ in range(8)]


@cache
def rule(last, law, slot):
    for h in H:
        slot -= WEIGHTS[law][len(BITS[last] & BITS[h])]
        if slot < 0:
            return h
    raise AssertionError("exhausted weights")


def verify_teacher(i, group, pairs, laws, flags):
    z, p, modes, coins, draws, start, prior = scenario(i)
    assert laws == [z] + modes[group]
    assert flags == [int(a != b) ^ int(c < 20) for a, b, c in zip(laws[:-1], laws[1:], coins, strict=True)]
    raw = [start]
    for mode, slot in zip([z]*8 + laws[1:], prior + [
            d // (1320 // Z[m]) for d, m in zip(draws, laws[1:], strict=True)], strict=True):
        raw.append(rule(raw[-1], mode, slot))
    assert pairs == [sum(2**p[j] for j in BITS[h]) for h in raw]


def answer(h, q):
    return int(BITS[h] <= BITS[q])


def single(mask):
    return H[mask.bit_length()-1] if mask.bit_count() == 1 else 0


def transcript(plan, mode, goal, flip):
    """Teacher and full support evaluated literally for each charge."""
    permitted = int(mode in ("safe", "repeat"))
    events = []
    steps = 0

    def append(records, q, observed, tolerance):
        assert type(q) is int and 0 <= q < 64
        records.append([q, observed, None])
        records[-1][2] = sum(1 << j for j, h in enumerate(H) if
            sum(answer(h, x) != y for x, y, _ in records) <= tolerance)

    def pay(q):
        bit = answer(goal, q) ^ (len(events) + 1 == flip)
        append(events, q, bit, permitted)
        return bit

    if plan and isinstance(plan[1], int):
        assert mode == "exact" and len(plan) == 3
        for q in plan:
            steps += 1
            pay(q)
            if single(events[-1][2]):
                break
    else:
        while plan:
            steps += 1
            q = plan[0]
            votes = [pay(q)]
            if mode == "repeat":
                votes.append(pay(q))
                if votes[0] != votes[1]:
                    votes.append(pay(q))
            plan = plan[1 + int(2*sum(votes) > len(votes))]
    assert steps <= 3 and len(events) <= (7 if mode == "repeat" else 3)
    if permitted:
        assert all(mask >> H.index(goal) & 1 for _, _, mask in events)
    issued = single(events[-1][-1]) if events else 0
    corrections = []
    if mode == "repair":
        for q, _, _ in events:
            append(corrections, q, answer(goal, q), 0)
    return [events, issued, steps, corrections]


def frozen(plan):
    return tuple(map(frozen, plan)) if isinstance(plan, list) else plan


def validate_frontier(entries, fixed):
    for vector, plan in entries:
        counts = [0, 0, 0]
        if fixed:
            assert sorted(set(plan)) == plan
        for goal in H:
            _, issued, _, _ = transcript(plan, "exact", goal, 0)
            assert issued in (0, goal)
            if issued:
                counts[len(BITS[goal] & BITS[3])] += 1
        assert counts == vector
    return tuple((tuple(g), frozen(p)) for g, p in entries)


def identity(h, q):
    return int(h & q == h)


def worlds(h, goal, events):
    shown = {q for q, _, _ in events}
    different = {x for x in range(64) if identity(h, x) != answer(goal, x)}
    assert bool(different) == (h != goal)
    return 64 - len(shown), len(different), len(different - shown)


class Audit:
    def __init__(self, atlas):
        assert atlas["schema"] == "loop16.1"
        self.trees = validate_frontier(atlas["trees"], False)
        self.lists = validate_frontier(atlas["fixed"], True)
        self.plans, self.paths = atlas["plans"], atlas["paths"]
        self.pid = {frozen(p): i for i, p in enumerate(self.plans)}
        assert len(self.pid) == len(self.plans)
        self.verified, self.seen, self.protected = set(), set(), set()

    @cache
    def select(self, anchor, counts, bit, fixed):
        # Individual hypothesis weights over a common denominator.
        odds = [1, 1]
        for j, n in enumerate(counts):
            for k in range(2):
                odds[k] *= (WEIGHTS[k][j] * Z[1-k])**n
        weights = [sum(odds[k ^ bit] * WEIGHTS[k][j] * Z[1-k] for k in range(2))
                   for j in range(3)] if anchor else [1]*3
        candidates = self.lists if fixed else self.trees
        _, _, best = max((sum(x*y for x, y in zip(g, weights)), g, plan)
                         for g, plan in candidates)
        order = sorted(BITS[anchor]) + sorted(BITS[63] - BITS[anchor])
        def convert(p):
            if type(p) is int:
                return sum(2**order[k] for k in BITS[p])
            return tuple(map(convert, p))
        return self.pid[convert(best)]

    @cache
    def route(self, rid, goal, flip):
        plan_id, mode, *actual = self.paths[rid]
        plan = self.plans[plan_id]
        assert actual == transcript(plan, mode, goal, flip)
        self.verified.add(rid)
        self.seen.add(plan_id)
        if mode in ("safe", "repeat"):
            self.protected.add((plan_id, mode))
        events, issued, paid, checks = actual
        assert not issued or issued == goal or (flip and mode in ("exact", "repair"))
        stored = single(checks[-1][-1]) if checks else issued
        if checks:
            assert stored in (0, goal)
            if stored:
                assert worlds(stored, goal, checks)[1] == 0
        unseen, wrong, miss = worlds(issued, goal, events) if issued else (0, 0, 0)
        return plan_id, mode, issued, stored, paid, len(events)-paid, len(checks), unseen, wrong, miss

    def challenge(self):
        assert self.seen == set(range(len(self.plans))) and self.verified == set(range(len(self.paths)))
        totals = {}
        for pid, mode in sorted(self.protected):
            record = totals.setdefault(mode, dict(plans=0, cases=0, lies=0, issued=0, wrong=0))
            record["plans"] += 1
            plan = self.plans[pid]
            for goal in H:
                # Any first corrupted bit must be reachable on the truthful prefix.
                clean = transcript(plan, mode, goal, 0)
                for flip in range(len(clean[0]) + 1):
                    _, issued, _, _ = transcript(plan, mode, goal, flip)
                    assert issued in (0, goal)
                    if mode == "repeat":
                        assert issued == clean[1]
                    record["cases"] += 1
                    record["lies"] += bool(flip)
                    record["issued"] += bool(issued)
        return totals

FIELDS = ("ok wrong miss questions base repeats correction no_anchor bad_anchor unusable "
          "edges damaged different_overlap worlds wrong_worlds unseen wrong_unseen "
          "repair_ok repair_miss withdrawn restored suppressed contradictions").split()


def counters(history):
    amounts = [0, 0, 0]
    for j in range(1, len(history)):
        if history[j-1] and history[j]:
            amounts[len(BITS[history[j-1]] & BITS[history[j]])] += 1
    return tuple(amounts)


def walk(audit, group, arm, rows, pairs, flags, totals):
    assert len(rows) == 16
    noisy = group in ("noise", "noisyF")
    neutral = arm in ("N", "Nsafe", "NR")
    held = group == "conflict"
    memory = [0]*9 if held else pairs[:9]
    no_history = arm in ("U", "stop")
    used_oracle = False
    correct, issues = [], []
    for t, (a, c0, c1, c2, rid, kept) in enumerate(rows, 1):
        m = totals[t-1]
        if t == 9 and arm == "release":
            assert not any(memory)
            held = False
        if t == 9 and arm == "revoke" and not held:
            # Drop both versions and reconstruct every earlier proof without them.
            m[19] += 1 + bool(memory[16])
            memory[4] = memory[16] = 0
            assert not a
            for j in range(9, 16):
                trace = audit.paths[rows[j-9][4]]
                live = trace[2][-1][2]
                assert single(live) == memory[j]
                m[20] += bool(memory[j])
        prev = memory[-1]
        assert a == (0 if no_history or held else prev)
        counts = (c0, c1, c2)
        assert counts == counters(memory)
        if held:
            assert not any(memory) and counts == (0, 0, 0)
        if arm == "stop":
            selected = audit.pid[()]
        else:
            use = a and not neutral
            selected = audit.select(a, counts if use else (0, 0, 0),
                                    flags[t-1] if use and arm != "P" else 0,
                                    arm == "L" and bool(a))
        target = pairs[t+8]
        assert type(rid) is int and 0 <= rid < len(audit.paths)
        entry = audit.route(rid, target, int(noisy and not t % 4))
        pid, mode, issued, record, base, extra, verify, unseen, changed, outside = entry
        assert pid == selected and mode == MODES.get(arm, "exact")
        mistake = issued not in (0, target)
        suppress = mistake and (arm == "suppress" or (arm == "first" and not used_oracle))
        used_oracle |= suppress
        assert kept == (0 if held or suppress else record)
        if arm == "repair":
            assert record in (0, target) and verify == base
            m[17] += record == target
            m[18] += not record
        correct.append(int(issued == target))
        issues.append(issued)
        m[0] += issued == target
        m[1] += mistake
        m[2] += not issued
        m[3] += base + extra + verify
        m[4] += base
        m[5] += extra
        m[6] += verify
        m[7] += not a
        m[8] += a not in (0, pairs[7+t])
        m[9] += a != pairs[7+t]
        if prev and kept:
            m[10] += 1
            m[11] += prev != pairs[7+t] or kept != target
            m[12] += (prev & kept).bit_count() != (pairs[7+t] & target).bit_count()
        m[13] += 64 if issued else 0
        m[14] += changed
        m[15] += unseen
        m[16] += outside
        m[21] += suppress
        events = audit.paths[rid][2]
        if events:
            m[22] += not events[-1][2]
        memory.append(kept)
    return correct, issues


def summary(delta):
    assert len(delta) == N
    mu, variance = statistics.mean(delta), statistics.variance(delta)
    radius = 1.96 * sqrt(variance / N)
    return dict(mean=mu, variance=variance, interval=[mu-radius, mu+radius])


def paired(rows):
    return dict(course=summary([sum(ds)/16 for ds in rows]),
                steps=[summary(ds) for ds in zip(*rows, strict=True)])


def count_row(values, number):
    data = dict(zip(FIELDS, values, strict=True))
    assert data["ok"] + data["wrong"] + data["miss"] == number
    assert data["unusable"] == data["no_anchor"] + data["bad_anchor"] <= number
    assert data["different_overlap"] <= data["damaged"] <= data["edges"]
    assert data["questions"] == sum(data[k] for k in ("base", "repeats", "correction"))
    assert data["worlds"] == 64 * (data["ok"] + data["wrong"])
    assert data["wrong_unseen"] <= data["wrong_worlds"]
    return data


def summarize(steps, bad, first):
    total = count_row(map(sum, zip(*steps, strict=True)), 16*N)
    rows = [count_row(step, N) for step in steps]
    return dict(total=total, steps=rows, courses_with_error=bad, first_wrong=first)


def audit_group(audit, group, path, twins):
    noisy = group in ("noise", "noisyF")
    arms = ARMS + (["first", "suppress"] if noisy else ["release"] if group == "conflict" else [])
    metrics = {arm: [[0]*len(FIELDS) for _ in range(16)] for arm in arms}
    errors, examples = dict.fromkeys(arms, 0), dict.fromkeys(arms, None)
    pairs_of_arms = [("H", "N"), ("HR", "NR")]
    comparisons = {f"{left}-{right}": [] for left, right in pairs_of_arms}
    effect = {a: dict(total=0, lost=0, won=0, same=0) for a in ("clean", "first", "suppress")} if noisy else {}
    if group in ("S", "F"):
        twins[group] = []
    uncompressed = sha256()
    with gzip.open(path, "rb") as f:
        for i in range(N):
            block = next(f)
            uncompressed.update(block)
            key, pairs, laws, flags, tracks = json.loads(block)
            assert i == key and list(tracks) == arms
            verify_teacher(i, group, pairs, laws, flags)
            correct = {}
            for arm, rows in tracks.items():
                scores, issues = walk(audit, group, arm, rows, pairs, flags, metrics[arm])
                correct[arm] = scores
                wrong = [t for t, issue in enumerate(issues, 1) if issue not in (0, pairs[8+t])]
                if wrong:
                    errors[arm] += 1
                    if examples[arm] is None:
                        t = wrong[0]
                        examples[arm] = dict(course=i, step=t, goal=pairs[8+t], issued=issues[t-1],
                                             path=rows[t-1][4])
            for left, right in pairs_of_arms:
                comparisons[f"{left}-{right}"].append([x-y for x, y in zip(correct[left], correct[right])])
            if group == "conflict":
                for method in ("N", "P", "H", "L", "revoke"):
                    assert tracks[method] == tracks["U"]
                assert tracks["HR"] == tracks["NR"]
                assert tracks["Hsafe"] == tracks["Nsafe"]
                assert tracks["release"][:8] == tracks["U"][:8]
                assert tracks["release"][8][0] == 0
            if group in ("S", "F"):
                twins[group].append((pairs, flags, correct["H"]))
            if noisy:
                truth, coins, clean = twins["S" if group == "noise" else "F"][i]
                assert truth == pairs and coins == flags
                correct["clean"] = clean
                for other, counts in effect.items():
                    for t, (h, ref) in enumerate(zip(correct["H"], correct[other]), 1):
                        if t % 4:
                            counts["total"] += 1
                            counts["lost" if h < ref else "won" if h > ref else "same"] += 1
        assert not f.read(1)
    assert all(c["total"] == 12*N for c in effect.values())
    return dict(sha256=sha256(path.read_bytes()).hexdigest(), sha256_jsonl=uncompressed.hexdigest(),
                arms={k: summarize(v, errors[k], examples[k]) for k, v in metrics.items()},
                comparisons={k: paired(v) for k, v in comparisons.items()}, effects=effect)


def run(folder):
    raw = (folder / "atlas.json").read_bytes()
    audit = Audit(json.loads(raw))
    result = dict(schema="loop16.1", courses=N, steps=16, atlas_sha256=sha256(raw).hexdigest(),
                  plans=len(audit.plans), paths=len(audit.paths), groups={})
    twins = {}
    for group in GROUPS:
        path = folder / (group + ".jsonl.gz")
        result["groups"][group] = audit_group(audit, group, path, twins)
        print(group, "verified", flush=True)
    result["challenge"] = audit.challenge()
    return result


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 3:
        raise SystemExit("usage: loopcheck16.py DIRECTORY NEW_SUMMARY (assertions required)")
    result = run(Path(sys.argv[1]))
    with Path(sys.argv[2]).open("xb") as f:
        f.write((json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n").encode())
