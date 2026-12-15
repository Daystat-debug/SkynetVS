"""I14 closed-loop experiment. Run in isolated Python, output to a new directory."""
from functools import cache
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import planner
import cycle_check as check
from cycle_course import H, MAIN, STRESS, NEXT, course, read, position, check_tables
from pack import encode, save, write_gz

METHODS = ("U", "Upaid", "N", "H", "D", "I", "E", "Dpaid", "Ipaid",
           "Epaid", "L", "static", "clean", "stop")
CHOOSE = {"D": "dialogue", "I": "ideal", "E": "empty", "static": "dialogue"}
PAY = {"Dpaid": "dialogue", "Ipaid": "ideal", "Epaid": "empty", "Upaid": "empty"}
EMPTY = (0, 0, 0)
UNIFORM = (1,) * 15
FULL = (1 << len(H)) - 1
POSITIVE = tuple(sum(1 << i for i, h in enumerate(H) if h & q == h) for q in range(64))


def freeze(tree):
    return (tree[0], freeze(tree[1]), freeze(tree[2])) if tree else ()


def fixed(questions):
    tree = ()
    for q in reversed(questions):
        tree = q, tree, tree
    return tree


@cache
def choose(weights, budget, use_list=False):
    if use_list:
        return fixed(planner.fixed(weights, budget))
    return freeze(planner.plan(weights, budget))


@cache
def forecast(anchor, counts, bit):
    if not anchor:
        return UNIFORM
    i, j, k = counts
    u = 3**j * 10**k * 33**(i+j+k)
    v = 4**i * 40**(i+j+k)
    if bit is None:
        u, v = 4*u+v, u+4*v
    elif bit:
        u, v = v, u
    weights = (33*u + 160*v, 99*u + 40*v, 330*u + 40*v)
    return tuple(weights[(h & anchor).bit_count()] for h in H)


def after(anchor, counts, bit, budget):
    """Plan with a verified relative flag, or None. No evaluation input."""
    return choose(forecast(anchor, tuple(counts), bit), budget)


@cache
def sharp_weights(anchor, bit):
    if not anchor:
        return UNIFORM
    targets = (anchor, NEXT[anchor])
    if bit is not None:
        targets = (targets[bit],)
    return tuple(int(h in targets) for h in H)


def interact(tree, ask):
    """Observe only paid bits. The decoder always starts with the entire class."""
    exact = possible = FULL
    events = []
    while tree:
        q = tree[0]
        bit = ask(q)
        matched = POSITIVE[q] if bit else FULL ^ POSITIVE[q]
        possible = (possible & matched) | exact
        exact &= matched
        events.append((q, bit, possible))
        if possible.bit_count() == 1:
            return tuple(events), H[possible.bit_length() - 1]
        tree = tree[bit + 1]
    return tuple(events), 0


def play(tree, h, flip, violation=None, other=0):
    """Teacher side only. Never pass h or the flip schedule to interact."""
    index = 0

    def ask(q):
        nonlocal index
        index += 1
        bit = int(h & q == h)
        if violation == "repeat":
            return bit ^ (q == tree[0])
        if violation == "two":
            return bit ^ (index <= 2)
        if violation == "dependent" or (violation == "switch" and index <= 2):
            return int(other & q == other)
        return bit ^ (index == flip)

    return interact(tree, ask)


@cache
def values(tree, budget):
    """Numerators for each target, over denominator 2B including unused flips."""
    return tuple(sum((budget if not e else 1) * (play(tree, h, e)[1] == h)
                     for e in range(budget + 1)) for h in H)


@cache
def score(weights, budget):
    nums = values(choose(weights, budget), budget)
    return sum(a * b for a, b in zip(weights, nums, strict=True))


@cache
def assess(anchor, counts, channel):
    """Compute both options before any signal payload is obtained."""
    if channel == "sharp" and anchor:
        w = sharp_weights(anchor, None)
        skip = score(w, 4)
        buy = sum(score(sharp_weights(anchor, bit), 3) for bit in (0, 1))
    else:
        w = forecast(anchor, counts, None)
        skip = score(w, 4)
        if channel == "ideal" and anchor:
            buy = 4 * score(forecast(anchor, counts, 0), 3)
            buy += score(forecast(anchor, counts, 1), 3)
        else:
            buy = score(w, 3)
    # Forecast mass for no signal equals total mass of weighted alternatives.
    return 3 * skip, 4 * buy, 24 * sum(w)


def before(anchor, counts, channel):
    if channel not in ("ideal", "dialogue", "empty", "sharp"):
        raise ValueError("unknown channel")
    counts = tuple(counts) if anchor and channel != "sharp" else EMPTY
    return assess(anchor, counts, channel)


def recount(history):
    counts = [0, 0, 0]
    for a, h in zip(history, history[1:]):
        if a and h:
            counts[(a & h).bit_count()] += 1
    return counts


@cache
def plan_for(anchor, counts, bit, budget, form):
    if form == "stop":
        return ()
    if form == "sharp":
        return choose(sharp_weights(anchor, bit), budget)
    if form == "list":
        return choose(forecast(anchor, counts, None), budget, True)
    return after(anchor, counts, bit, budget)


class Catalog:
    """Immutable plan and path tables. Row order is first encounter in the stream."""

    def __init__(self):
        self.plans = {}
        self.paths = {}
        self.receipts = {}
        self.used = set()
        self.path_rows = []
        self.plan_rows = []
        self.quotes = {}
        self.routes = {}

    def price(self, a, counts, channel):
        key = (a, counts if a and channel != "sharp" else EMPTY, channel)
        quote = self.quotes.get(key)
        if quote is None:
            quote = self.quotes[key] = before(*key)
            skip, buy, den = quote
            assert 0 <= buy <= den and 0 <= skip <= den
            if channel == "sharp" and a:
                assert buy == den > skip
            else:
                assert skip > buy
        return quote

    def plan(self, a, counts, bit, budget, form):
        key = (a, counts if a else EMPTY, bit, budget, form)
        result = self.routes.get(key)
        if result is None:
            tree = plan_for(*key)
            pid = self.plans.setdefault(tree, len(self.plans))
            if pid == len(self.plan_rows):
                self.plan_rows.append(tree)
            self.used.add((pid, budget))
            result = self.routes[key] = pid, tree
        return result

    def run(self, plan, h, e, violation=None, other=0):
        pid, tree = plan
        key = pid, h, e, violation, other
        outcome = self.receipts.get(key)
        if outcome is None:
            events, issued = play(tree, h, e, violation, other)
            row = (pid, events, issued)
            link = self.paths.setdefault(row, len(self.paths))
            if link == len(self.path_rows):
                self.path_rows.append(row)
            check.actual(tree, h, events, issued, e, violation, other)
            errors = sum((h & q == h) != b for q, b, _ in events)
            outcome = self.receipts[key] = (link, issued, len(events), errors)
        return outcome

    def data(self):
        # A quoted alternative need not be executed in any paid trajectory.
        # Append these witnesses only after recording the played plan IDs.
        played = len(self.plans)
        price_plans = []
        for a, counts, channel in self.quotes:
            form = "sharp" if channel == "sharp" else "tree"
            bits = (0, 1) if channel in ("ideal", "sharp") and a else (None,)
            group = [self.plan(a, counts, None, 4, form)[0]]
            for bit in bits:
                group.append(self.plan(a, counts, bit, 3, form)[0])
            price_plans.append(group)
        assert self.path_rows == list(self.paths)
        assert self.plan_rows == list(self.plans)
        return dict(plans=list(self.plans), paths=list(self.paths),
                    played=played, price_plans=price_plans,
                    budgets=sorted(self.used),
                    prices=[[a, *n, channel, *values]
                            for (a, n, channel), values in self.quotes.items()])


def simulate(book, group, arm, data, start=0):
    """Roll out one arm's own memory. No grading feedback outside suppressions."""
    pairs, laws, events, errors, other = data
    sharp = group == "sharp"
    stress = group in STRESS
    no_transfer = arm in ("U", "Upaid", "stop")
    neutral = arm == "N"
    voluntary = arm in CHOOSE
    channel = PAY.get(arm, CHOOSE.get(arm))
    if sharp and channel:
        channel = "sharp"
    form = ("stop" if arm == "stop" else "list" if arm == "L"
            else "sharp" if sharp and not no_transfer else "tree")
    first = start or group == "conflict" or no_transfer
    history = [0] if first else pairs[:-16]
    counts = recount(history)
    rows = []
    suppressed = False
    for t in range(start, 16):
        blocked = group == "conflict" and t < 8
        if t == 8 and group in ("revoke", "sharp") and not no_transfer:
            if not sharp:
                history[4] = 0
            history[-1] = 0
            counts = recount(history)
        a = history[-1]
        n = EMPTY if neutral or sharp else tuple(counts)
        paid = 0
        message = None
        if not blocked and channel is not None:
            if voluntary:
                skip, buy, _ = book.price(a, n, channel)
                paid = int(buy > skip)
            else:
                paid = 1
            if paid:
                message = read(channel, laws, events, t)
        budget = 4 - paid
        bit = message if channel in ("ideal", "sharp") else None
        plan = book.plan(a, n, bit, budget, form)
        # From here on the evaluator/teacher has access to the hidden assignment.
        h = pairs[t - 16]
        flip = 0 if arm == "clean" or stress else position(errors[t], budget)
        if stress and arm != "clean" and t % 4 == 3:
            result = book.run(plan, h, 0, group, other[t])
        else:
            result = book.run(plan, h, flip)
        link, issued, cost, misses = result
        assert cost <= budget and (not issued or issued == h or misses > 1)
        stored = 0 if blocked or no_transfer else issued
        if stored and stored != h and (arm == "suppress" or (arm == "first" and not suppressed)):
            stored = 0
            suppressed = True
        rows.append((a, *n, link, stored, paid, message))
        history.append(stored)
        if a and stored:
            counts[(a & stored).bit_count()] += 1
    return rows


def replay_static(book, group, data, rows):
    """Reconstruct D from its previous receipts, independently of running counts."""
    pairs, laws, events, coins, _ = data
    trace = []
    for t in range(16):
        history = [] if group == "conflict" else pairs[:9]
        for j, prev in enumerate(trace):
            if (group == "conflict" and j < 8) or (group == "revoke" and t >= 8 and j == 7):
                history.append(0)
            else:
                history.append(book.path_rows[prev[4]][2])
        if group == "revoke" and t >= 8:
            history[4] = 0
            assert not history[16]
        a, counts = (history[-1] if history else 0), tuple(recount(history))
        assert rows[t][:4] == (a, *counts)
        blocked = group == "conflict" and t < 8
        paid = 0
        if not blocked:
            skip, buy, den = before(a, counts, "dialogue")
            assert (skip, buy, den) == book.price(a, counts, "dialogue")
            paid = int(buy > skip)
        message = read("dialogue", laws, events, t) if paid else None
        plan = book.plan(a, counts, None, 4-paid, "tree")
        link, issued, _, _ = book.run(plan, pairs[t-16], position(coins[t], 4-paid))
        trace.append((a, *counts, link, 0 if blocked else issued, paid, message))
    assert trace == rows
    return trace


def branches(book, group, data):
    if group == "sharp":
        arms = ("U", "H", "I", "Ipaid")
    elif group in STRESS:
        arms = ("U", "H", "clean", "first", "suppress")
    else:
        arms = METHODS
    tracks = {}
    for arm in arms:
        if arm == "static":
            rows = replay_static(book, group, data, tracks["D"])
        else:
            rows = simulate(book, group, arm, data)
        if group == "conflict":
            assert rows[8:] == simulate(book, group, arm, data, start=8)
        tracks[arm] = rows
    if group == "revoke":
        for arm, track in tracks.items():
            assert not track[8][0]
            if arm not in ("U", "stop", "N", "Upaid"):
                history = data[0][:9] + [row[5] for row in track[:8]]
                history[4] = history[16] = 0
                for t in range(8, 16):
                    assert track[t][:4] == (history[-1], *recount(history))
                    history.append(track[t][5])
                for t, row in enumerate(track):
                    if t != 7 and row[5]:
                        pid, events, issued = book.path_rows[row[4]]
                        assert issued == row[5]
                        check.actual(book.plan_rows[pid], data[0][t-16], events, issued,
                                     0 if arm == "clean" else position(data[3][t], 4-row[6]))
    if group in MAIN:
        assert tracks["H"] == tracks["E"] == tracks["D"] == tracks["I"]
        assert all(d[:7] == e[:7] for d, e in zip(tracks["Dpaid"], tracks["Epaid"]))
    return tracks


def validate_projection():
    """Identical controls before payment under opposite label/goal/noise."""
    evidence = {}
    for i in range(16):
        stable = course("S", i, dev=True)
        changed = course("F", i, dev=True)
        assert stable[0][:9] == changed[0][:9]
        a = stable[0][8]
        n = tuple(recount(stable[0][:9]))
        for channel in ("ideal", "dialogue", "empty"):
            quote = before(a, n, channel)
            for raw in (stable, changed):
                # Alter all auxiliary information without changing a single input.
                pairs, laws, events, coins, _ = raw
                for target, coin, source in ((pairs[9], coins[0], events[0]),
                                              (NEXT[pairs[9]], (coins[0]+12) % 24, 1)):
                    trial = pairs[:9] + [target], laws, [source], [coin]
                    assert before(trial[0][8], recount(trial[0][:9]), channel) == quote
        if stable[0][9] != changed[0][9] and not evidence:
            # One honest and one false account with the same visible sender/text.
            text = read("dialogue", stable[1], (0,), 0)
            assert text == read("dialogue", changed[1], (1,), 0)
            evidence = dict(dev=i, prefix=stable[0][:9], visible=text,
                            bits=[0, 1], goals=[stable[0][9], changed[0][9]])
    assert evidence
    return evidence


def generate(folder):
    folder.mkdir()
    check_tables()
    book = Catalog()
    examples = {"dialogue": validate_projection()}
    pins = {}
    reports = {}
    for group in MAIN + STRESS + ("sharp",):
        n = 8192 if group in MAIN else 256 if group == "sharp" else 1024
        stats = check.Stats(group, n)
        for part in range((n + 1023) // 1024):
            buffer = bytearray()
            for i in range(1024 * part, min(n, 1024 * (part+1))):
                data = course(group, i)
                tracks = branches(book, group, data)
                if group == "sharp" and "sharp" not in examples:
                    examples["sharp"] = contrast(book, data[0][0])
                stats.add(i, data, tracks, book)
                buffer.extend(encode([i, *data, tracks]))
            path = folder / f"cycle-{group}-{part:02d}.jsonl.gz"
            pins[path.name] = write_gz(path, bytes(buffer))
        reports[group] = stats.summary()
        print(group, n, "plans", len(book.plans), "paths", len(book.paths), flush=True)
    atlas = book.data()
    path = folder / "cycle-atlas.json.gz"
    pins[path.name] = write_gz(path, encode(atlas))
    save(folder / "cycle-pins.json", pins)
    audit = check.challenge(atlas)
    report = check.conclude(reports, audit, examples)
    save(folder / "cycle.json", report)
    return report


def contrast(book, a):
    """Two assignments identical before a paid sharp signal, by construction."""
    skip, buy, den = book.price(a, EMPTY, "sharp")
    assert buy == den > skip
    alternatives = []
    for bit, goal in enumerate((a, NEXT[a])):
        signal = read("sharp", (bit,), (), 0)
        plan = book.plan(a, EMPTY, signal, 3, "sharp")
        link, issued, _, _ = book.run(plan, goal, 0)
        assert issued == goal
        alternatives.append(dict(signal=signal, goal=goal, path=link))
    return dict(anchor=a, skip=skip, buy=buy, den=den, outcomes=alternatives)


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("usage: cycle.py NEW_DIRECTORY (assertions required)")
    print(generate(Path(sys.argv[1]))["decision"])
