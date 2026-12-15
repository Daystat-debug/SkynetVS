"""Независимая внутренняя проверка I16 по первичным записям. CPython 3.12."""
import gzip
import json
import math
import struct
import sys
from collections import Counter
from functools import cache
from hashlib import sha256
from pathlib import Path

PAIRS = tuple(h for h in range(64) if h.bit_count() == 2)
ZERO = (0, 0, 0)
ALL = (1 << len(PAIRS)) - 1
GROUPS = "S R F return drift mixture alternate partial conflict noise noisyF".split()
TWINS = {"noise": "S", "noisyF": "F"}
MODES = {"HR": "repeat", "NR": "repeat", "Hsafe": "safe", "repair": "repair"}


def digest(raw):
    return sha256(raw).hexdigest()


def common(a, b):
    return (a & b).bit_count()


@cache
def trees(pool=PAIRS, left=3):
    """Все тройки достижимых итогов для нетривиальных разбиений и остановки."""
    if len(pool) == 1:
        return {tuple(int(common(pool[0], 3) == i) for i in range(3)): ()}
    if not left:
        return {ZERO: ()}
    best = {ZERO: ()}
    for q in range(64):
        no = tuple(h for h in pool if q & h != h)
        yes = tuple(h for h in pool if q & h == h)
        if no and yes:
            for a, ltree in trees(no, left - 1).items():
                for b, rtree in trees(yes, left - 1).items():
                    g = tuple(map(int.__add__, a, b))
                    candidate = (q, ltree, rtree)
                    best[g] = min(best.get(g, candidate), candidate)
    return best


@cache
def weights(counts, switch):
    i, j, k = counts
    u, v = 33**sum(counts) * 3**j * 10**k, 40**sum(counts) * 4**i
    d = math.gcd(u, v)
    return (v // d, u // d) if switch else (u // d, v // d)


@cache
def best_tree(u, v):
    mass = (33*u + 160*v, 99*u + 40*v, 330*u + 40*v) if u or v else (1, 1, 1)
    return trees()[max(trees(), key=lambda g: (math.sumprod(g, mass), g))]


@cache
def plan(anchor, u, v):
    order = sorted(range(6), key=lambda i: -((anchor >> i) & 1))

    def convert(node):
        if not node:
            return ()
        q, ltree, rtree = node
        x = sum(1 << dst for i, dst in enumerate(order) if q & 1 << i)
        return x, convert(ltree), convert(rtree)

    return convert(best_tree(u, v))


def immutable(node):
    return (node[0], immutable(node[1]), immutable(node[2])) if node else ()


def evidence(trace, errors):
    """Полная проверка каждого префикса, включая повторные ответы."""
    possible = list(PAIRS)
    for k, (x, bit, saved) in enumerate(trace, 1):
        assert x in range(64) and bit in (0, 1)
        possible = [h for h in PAIRS
                    if sum((q & h == h) != b for q, b, _ in trace[:k]) <= errors]
        assert saved == sum(1 << PAIRS.index(h) for h in possible)
    return possible[0] if len(possible) == 1 else 0


@cache
def answers(goal, tree, mode, flip):
    path = []
    original = 0

    def ask(q):
        bit = int(q & goal == goal) ^ (len(path) == flip)
        path.append((q, bit))
        return bit

    while tree:
        original += 1
        q = tree[0]
        bit = ask(q)
        if mode == "repeat" and ask(q) != bit:
            bit = ask(q)
        tree = tree[1 + bit]
    assert original <= 3 and len(path) <= (7 if mode == "repeat" else 3)
    return path, original


@cache
def differences(h, goal, qs):
    bad = [x for x in range(64) if (x & h == h) != (x & goal == goal)]
    return len(bad), sum(x not in qs for x in bad)


def counts(history):
    adjacent = Counter(common(a, b) for a, b in zip(history, history[1:]) if a and b)
    return tuple(adjacent[i] for i in range(3))


def paired(sums, length=1):
    n = len(sums)
    avg = sum(sums) / n / length
    var = sum((x / length - avg)**2 for x in sums) / (n - 1)
    r = 1.96 * math.sqrt(var / n)
    return dict(mean=avg, variance=var, interval=[avg-r, avg+r])


def single(directory):
    raw = (directory / "atlas16.json").read_bytes()
    atlas = json.loads(raw)
    assert tuple(atlas["hypotheses"]) == PAIRS
    fields, leaves = atlas["methods"], atlas["leaves"]
    row = struct.Struct("<14B" + "HH"*len(fields))
    assert len(fields) == len(set(fields)) == 76 and len(atlas["chunks"]) == 48
    for qs, bits, support, result in leaves:
        assert support[0] == ALL
        assert evidence(list(zip(qs, bits, support[1:], strict=True)), 0) == result
    for kind, body, ids in atlas["plans"]:
        for h, idx in zip(PAIRS, ids, strict=True):
            assert 0 <= idx < len(leaves)
            qs, bits, support, result = leaves[idx]
            if kind == "tree":
                node = body
                for q, b in zip(qs, bits):
                    assert node[0] == q
                    node = node[b+1]
                assert node is None
            else:
                assert qs == body[:len(qs)] and (result or len(qs) == len(body))
            assert all((q & h == h) == bit for q, bit in zip(qs, bits))
            assert result in (0, h)
            if result:
                assert differences(result, h, tuple(qs)) == (0, 0)
    lookup = []
    for a, u, v, budget, index in atlas["routes"]:
        assert 0 <= index < len(atlas["plans"])
        kind, body, ids = atlas["plans"][index]
        if kind == "tree" and budget == 3:
            assert immutable(body) == plan(a, u, v)
        lookup.append(ids)
    cols = {key: 14+2*fields.index(key) for key in
            "M N U static missing no_meta no_prefix relabel revoke no_anchor restore".split()}
    n = 131072
    bound = math.sqrt(2 * math.log(120) / n)
    result = dict(atlas=digest(raw), simultaneous_radius=bound, tree_counts=len(trees()))
    for position, group in enumerate("SRF"):
        diff, m, base, qm, qn = [], 0, 0, 0, 0
        for part in range(16):
            chunk = atlas["chunks"][16*position+part]
            file = f"{group}{part:02}.gz"
            assert (chunk["name"], chunk["start"], chunk["n"]) == (file, part*8192, 8192)
            payload = (directory / file).read_bytes()
            assert digest(payload) == chunk["sha256"]
            data = gzip.decompress(payload)
            assert digest(data) == chunk["raw_sha256"] and len(data) == 8192*row.size
            for record in row.iter_unpack(data):
                assert set(record[:9]) <= set(PAIRS)
                old, new, noise, cover, goal = record[9:14]
                assert old in (0, 1) and new in (0, 1) and max(noise, cover) < 100
                assert group == "R" or (old == new) == (group == "S")
                switch = (old != new) ^ (noise < 20)
                k = PAIRS.index(goal)
                for rid, leaf in zip(record[14::2], record[15::2]):
                    assert lookup[rid][k] == leaf
                ids = {key: record[i] for key, i in cols.items()}
                assert ids["M"] == ids["static"] == ids["relabel"] == ids["restore"]
                assert ids["N"] == ids["missing"] == ids["no_meta"] == ids["no_prefix"]
                assert ids["U"] == ids["no_anchor"]
                prefix = record[:9]
                cut = prefix[:4] + (0,) + prefix[5:]
                for name, anchor, uv in (("M", prefix[8], weights(counts(prefix), switch)),
                                         ("revoke", prefix[8], weights(counts(cut), switch)),
                                         ("N", prefix[8], (1, 1)), ("U", 0, (0, 0))):
                    route = atlas["routes"][ids[name]]
                    assert route[:4] == [anchor, *uv, 3] and atlas["plans"][route[4]][0] == "tree"
                lm, ln = (leaves[record[cols[key]+1]] for key in ("M", "N"))
                x, y = lm[-1] == goal, ln[-1] == goal
                diff.append(x-y)
                m += x
                base += y
                qm += len(lm[0])
                qn += len(ln[0])
        assert len(diff) == n
        stats = paired(diff)
        low = stats["mean"] - bound
        passed = (stats["mean"] >= 0.05 and low > 0) if group == "S" else low >= -0.02
        result[group] = dict(M=m, N=base, qM=qm, qN=qn, n=n, wins=diff.count(1),
                             losses=diff.count(-1), lower=low, passed=passed, **stats)
    return result


def exhaustive(protected):
    """Единственная ложь возможна в любой позиции безошибочной траектории."""
    report = Counter()
    for tree, mode in protected:
        for goal in PAIRS:
            exact, _ = answers(goal, tree, mode, -1)
            for flip in range(-1, len(exact)):
                path, _ = answers(goal, tree, mode, flip)
                possible = [h for h in PAIRS if sum((q & h == h) != b for q, b in path) <= 1]
                assert goal in possible
                report[mode] += 1
                report[mode + "_unique"] += len(possible) == 1
    return report


def cycle(directory):
    raw = (directory / "atlas.json").read_bytes()
    atlas = json.loads(raw)
    paths = atlas["paths"]
    plans = [immutable(node) if len(node) == 3 and isinstance(node[1], list) else ()
             for node in atlas["plans"]]
    result = dict(atlas=digest(raw))
    witnesses, twins = {}, {}
    for pid, mode, trace, verdict, _, extra in paths:
        assert 0 <= pid < len(plans)
        assert evidence(trace, int(mode in ("safe", "repeat"))) == verdict
        if mode == "repair":
            assert len(extra) == len(trace)
            evidence(extra, 0)
    result["protection"] = exhaustive({(plans[p], mode) for p, mode, *_ in paths
                                       if mode in ("safe", "repeat")})
    for group in GROUPS:
        methods = "H N HR NR Hsafe repair revoke".split()
        if group in TWINS:
            methods.extend(("first", "suppress"))
        if group == "conflict":
            methods.append("release")
        totals = {m: Counter() for m in methods}
        pairs = {"H-N": [], "HR-NR": []}
        harm = {m: Counter() for m in ("clean", "first", "suppress")} if group in TWINS else {}
        data = (directory / (group + ".jsonl.gz")).read_bytes()
        rows = gzip.decompress(data).splitlines()
        assert len(rows) == 2048
        for seq, row in enumerate(rows):
            i, truth, laws, bits, runs = json.loads(row)
            assert i == seq and len(truth) == 25 and len(laws) == 17 and len(bits) == 16
            assert set(truth) <= set(PAIRS) and set(bits) <= {0, 1}
            if group == "conflict":
                assert runs["H"] == runs["N"] == runs["U"] and runs["HR"] == runs["NR"]
            hits = {}
            for m, total in totals.items():
                mode = MODES.get(m, "exact")
                memory = [0]*9 if group == "conflict" else truth[:9]
                c = list(counts(memory))
                had_error = False
                hits[m] = []
                for t, (rec, bit, goal) in enumerate(zip(runs[m], bits, truth[9:], strict=True), 1):
                    anchor, c0, c1, c2, ref, saved = rec
                    blocked = group == "conflict" and (m != "release" or t <= 8)
                    if m == "revoke" and t == 9:
                        memory[4] = memory[-1] = 0
                        c = list(counts(memory))
                    assert anchor == memory[-1] and [c0, c1, c2] == c
                    uv = (1, 1) if m in ("N", "NR") else weights(tuple(c), bit)
                    planned = plan(anchor, *uv) if anchor else plan(0, 0, 0)
                    assert 0 <= ref < len(paths)
                    idx, kind, trace, verdict, original, extra = paths[ref]
                    assert plans[idx] == planned and mode == kind
                    assert mode == "repair" or not extra
                    flip = 0 if group in TWINS and t % 4 == 0 else -1
                    expected, price = answers(goal, planned, mode, flip)
                    assert [(q, b) for q, b, _ in trace] == expected and original == price
                    wrong = verdict not in (0, goal)
                    if verdict:
                        all_bad, unseen_bad = differences(verdict, goal, tuple(q for q, _ in expected))
                        assert bool(all_bad) == wrong
                        total["wrong_worlds"] += all_bad
                        total["wrong_unseen"] += unseen_bad
                    if wrong:
                        assert flip == 0 and mode in ("exact", "repair")
                        witnesses.setdefault(group + "/" + m, [i, t, ref, goal, verdict])
                    hits[m].append(int(verdict == goal))
                    suppress = wrong and (m == "suppress" or (m == "first" and not had_error))
                    write = 0 if blocked or suppress else verdict
                    if m == "repair":
                        assert [(q, b) for q, b, _ in extra] == [(q, int(q & goal == goal)) for q, _ in expected]
                        fixed = evidence(extra, 0)
                        assert fixed in (0, goal)
                        write = 0 if blocked else fixed
                    assert saved == write
                    prev = truth[t+7]
                    total["wrong"] += wrong
                    total["right"] += hits[m][-1]
                    total["refused"] += not verdict
                    total["original"] += price
                    total["repeats"] += len(trace)-price
                    total["recheck"] += len(extra)
                    total["missing_anchor"] += not anchor
                    total["wrong_anchor"] += anchor not in (0, prev)
                    total["correct_writes"] += write == goal
                    if anchor and write:
                        j = common(anchor, write)
                        c[j] += 1
                        total["bad_edge"] += anchor != prev or write != goal
                        total["wrong_overlap"] += j != common(prev, goal)
                    memory.append(write)
                    had_error |= wrong
                total["affected"] += had_error
            for key, values in pairs.items():
                a, b = key.split("-")
                values.append([x-y for x, y in zip(hits[a], hits[b])])
            if group in TWINS.values():
                twins[group, i] = truth, laws, bits, hits["H"]
            if group in TWINS:
                clean = twins[TWINS[group], i]
                assert clean[:3] == (truth, laws, bits)
                hits["clean"] = clean[3]
                for key in harm:
                    for t, (x, y) in enumerate(zip(hits["H"], hits[key]), 1):
                        if t % 4:
                            harm[key][{0: "same", 1: "win", -1: "loss"}[x-y]] += 1
        stats = {k: dict(course=paired(list(map(sum, v)), 16), step=[paired(col) for col in zip(*v)])
                 for k, v in pairs.items()}
        result[group] = dict(sha256=digest(data), totals=totals, pairs=stats, harm=harm)
    result["first_false"] = witnesses
    return result


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 3:
        sys.exit("python -I -S -B -X utf8 inspect16.py DIRECTORY_FIRST_STEP DIRECTORY_CYCLE")
    report = dict(single=single(Path(sys.argv[1])), cycle=cycle(Path(sys.argv[2])))
    sys.stdout.buffer.write((json.dumps(report, sort_keys=True, indent=2) + "\n").encode())
