"""Generate I16 closed-loop courses. Run loopcheck16.py on the resulting directory."""
from functools import cache
import gzip
from itertools import combinations
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import truth16 as truth


H = truth.H
GROUPS = "S R F return drift mixture alternate partial conflict noise noisyF".split()
ARMS = "U N P H L Nsafe Hsafe NR HR stop repair revoke".split()
N = 2048
FULL = (1 << len(H)) - 1
YES = tuple(sum(1 << i for i, h in enumerate(H) if h & q == h) for q in range(64))
CLASS = tuple((h & 3).bit_count() for h in H)
EMPTY = (0, 0, 0)


def course(index, group):
    name = f"i16.loop.v1/20261215/{index}"
    z = truth.draw(name, "law", 2)
    r = truth.draw(name, "redraw", 2)
    perm = truth.NAMES[truth.draw(name, "names", 720)]
    raw = list(truth.prefix(name, z))
    modes, noise, goals = (truth.words(name, tag) for tag in ("modes", "noise", "goals"))
    laws, flags = [z], []
    for t in range(1, 17):
        u = truth.uniform(modes, 30)
        current = {
            "S": z, "R": r, "F": 1-z,
            "return": 1-z if t <= 8 else z,
            "drift": z if u < 2*(16-t) else 1-z,
            "mixture": int(u < 15), "alternate": 1-z if t % 2 else z,
            "partial": 2, "conflict": 1-z, "noise": z, "noisyF": 1-z,
        }[group]
        flags.append(truth.signal(laws[-1], current, truth.uniform(noise, 100)))
        laws.append(current)
        slot = truth.uniform(goals, 1320) * truth.Z[current] // 1320
        raw.append(truth.KERNEL[current][raw[-1]][slot])
    return [perm[h] for h in raw], laws, flags


def pareto(plans):
    """Positive weights allow deletion of strictly dominated class counts."""
    return tuple(sorted((g, p) for g, p in plans.items() if not any(
        k != g and k[0] >= g[0] and k[1] >= g[1] and k[2] >= g[2] for k in plans)))


@cache
def trees(live, budget):
    if live.bit_count() == 1:
        j = CLASS[live.bit_length() - 1]
        return ((tuple(int(i == j) for i in range(3)), ()),)
    if not budget:
        return ((EMPTY, ()),)
    plans = {}
    for q, hit in enumerate(YES):
        yes = live & hit
        if not yes or yes == live:
            continue
        for a, no_plan in trees(live ^ yes, budget - 1):
            for b, yes_plan in trees(yes, budget - 1):
                g = (a[0] + b[0], a[1] + b[1], a[2] + b[2])
                plan = (q, no_plan, yes_plan)
                if g not in plans or plan < plans[g]:
                    plans[g] = plan
    return pareto(plans)


@cache
def lists():
    plans = {}
    for questions in combinations(range(64), 3):
        live = [FULL]
        for q in questions:
            live = [m & hit for m in live for hit in (YES[q], FULL ^ YES[q])]
        g = [0, 0, 0]
        for mask in live:
            if mask.bit_count() == 1:
                g[CLASS[mask.bit_length() - 1]] += 1
        plans.setdefault(tuple(g), questions)
    return pareto(plans)


@cache
def choose(counts, switch, fixed):
    if counts is None:
        w = (1, 1, 1)
    else:
        i, j, k = counts
        u = 3**j * 10**k * 33**(i+j+k)
        v = 4**i * 40**(i+j+k)
        if switch:
            u, v = v, u
        w = (33*u + 160*v, 99*u + 40*v, 330*u + 40*v)
    choices = lists() if fixed else trees(FULL, 3)
    return max(choices, key=lambda x: (sum(a*b for a, b in zip(x[0], w)), x[0]))[1]


def is_list(plan):
    return bool(plan) and isinstance(plan[1], int)


@cache
def rename(plan, anchor):
    if not anchor:
        return plan
    axes = sorted(range(6), key=lambda j: not (anchor & 1 << j))

    def move(q):
        return sum(1 << axes[i] for i in range(6) if q & 1 << i)

    if is_list(plan):
        return tuple(map(move, plan))
    return (move(plan[0]), rename(plan[1], anchor), rename(plan[2], anchor)) if plan else ()


def planner(method, anchor, counts, bit):
    """No course, step number, failure schedule, laws, target or future answers."""
    if method == "stop":
        return ()
    if not anchor:
        return choose(None, False, False)
    return rename(choose(counts, bit, method == "L"), anchor)


def singleton(mask):
    return H[mask.bit_length() - 1] if mask.bit_count() == 1 else 0


def interact(plan, mode, ask):
    """A transcript stores actual bits, not majority votes."""
    exact = possible = FULL
    events = []
    steps = 0

    def query(q):
        nonlocal exact, possible
        bit = ask(q)
        consistent = YES[q] if bit else FULL ^ YES[q]
        possible = (possible & consistent) | exact
        exact &= consistent
        events.append((q, bit, possible if mode in ("safe", "repeat") else exact))
        return bit

    if is_list(plan):
        for q in plan:
            query(q)
            steps += 1
            if singleton(exact):
                break
    else:
        while plan:
            q, no, yes = plan
            bit = query(q)
            steps += 1
            if mode == "repeat" and query(q) != bit:
                bit = query(q)
            plan = yes if bit else no
    issued = singleton(events[-1][2]) if events else 0
    return tuple(events), issued, steps


@cache
def lesson(plan, mode, goal, flip):
    pos = 0

    def teacher(mask):
        nonlocal pos
        pos += 1
        return int((mask & goal == goal) != (pos == flip))

    events, issued, steps = interact(plan, mode, teacher)
    checks = ()
    if mode == "repair":
        # Separate exact source, same masks after original answer is frozen.
        checks = replay_exact(events, goal)
    return events, issued, steps, checks


def replay_exact(events, goal):
    live = FULL
    reply = []
    for q, _, _ in events:
        answer = int(goal & q == goal)
        live &= YES[q] if answer else FULL ^ YES[q]
        reply.append((q, answer, live))
    return tuple(reply)


class Catalog:
    """Immutable plans are indexed before asking, paths are shared only after answers."""

    def __init__(self):
        self.plans = {}
        self.paths = {}

    def record(self, plan, mode, goal, flip):
        pid = self.plans.setdefault(plan, len(self.plans))
        events, issued, steps, checks = lesson(plan, mode, goal, flip)
        row = (pid, mode, events, issued, steps, checks)
        path_id = self.paths.setdefault(row, len(self.paths))
        stored = singleton(checks[-1][2]) if checks else issued
        return path_id, issued, stored


def count_edges(history):
    counts = [0, 0, 0]
    for a, b in zip(history, history[1:]):
        if a and b:
            counts[(a & b).bit_count()] += 1
    return counts


def simulate(catalog, group, arm, pairs, flags, start=1):
    blocked = group == "conflict"
    memory = [0] * (8 + start) if blocked else pairs[:9]
    counts = count_edges(memory)
    mode = {"Nsafe": "safe", "Hsafe": "safe", "NR": "repeat", "HR": "repeat",
            "repair": "repair"}.get(arm, "exact")
    use_history = arm not in ("N", "U", "Nsafe", "NR", "stop")
    noisy = group in ("noise", "noisyF")
    suppressed = False
    rows = []
    for t in range(start, 17):
        if arm == "release" and t == 9:
            blocked = False
        if arm == "revoke" and t == 9:
            memory[4] = memory[16] = 0
            counts = count_edges(memory)
        last = memory[-1]
        anchor = 0 if blocked or arm in ("U", "stop") else last
        prior = tuple(counts) if use_history and anchor else EMPTY
        bit = flags[t-1] if use_history and arm != "P" and anchor else 0
        plan = planner(arm, anchor, prior, bit)
        goal = pairs[8+t]
        flip = int(noisy and t % 4 == 0)
        pid, issued, stored = catalog.record(plan, mode, goal, flip)
        # Oracle interventions solely on the write path after the decision.
        if issued and issued != goal and (arm == "suppress" or (arm == "first" and not suppressed)):
            stored = 0
            suppressed = True
        if blocked:
            stored = 0
        rows.append((anchor, *counts, pid, stored))
        memory.append(stored)
        if last and stored:
            counts[(last & stored).bit_count()] += 1
    return rows


def encode(obj):
    return json.dumps(obj, separators=(",", ":"), allow_nan=False).encode("ascii") + b"\n"


def generate(folder):
    folder.mkdir()
    catalog = Catalog()
    for group in GROUPS:
        arms = ARMS + (["release"] if group == "conflict" else
                       ["first", "suppress"] if group in ("noise", "noisyF") else [])
        path = folder / (group + ".jsonl.gz")
        with path.open("xb") as raw, gzip.GzipFile(
                filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=5) as out:
            for i in range(N):
                pairs, laws, flags = course(i, group)
                tracks = {arm: simulate(catalog, group, arm, pairs, flags) for arm in arms}
                if group == "conflict":
                    fresh = simulate(catalog, group, "release", pairs, flags, start=9)
                    assert tracks["release"][8:] == fresh
                out.write(encode([i, pairs, laws, flags, tracks]))
        print(group, "courses", N, "plans", len(catalog.plans), "paths", len(catalog.paths), flush=True)
    atlas = dict(schema="loop16.1", trees=trees(FULL, 3), fixed=lists(),
                 plans=list(catalog.plans), paths=list(catalog.paths))
    with (folder / "atlas.json").open("xb") as out:
        out.write(encode(atlas))


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("usage: loop16.py NEW_DIRECTORY (assertions required)")
    generate(Path(sys.argv[1]))
