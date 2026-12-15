"""Rebuild one-step evidence without importing planner, teacher or trial scorer."""
from collections import Counter, defaultdict
from functools import cache
from hashlib import sha256
from itertools import combinations, permutations
from math import gcd, log, sqrt
from pathlib import Path
from struct import Struct
import gzip
import json
import sys

H = tuple(x for x in range(64) if x.bit_count() == 2)
P = tuple(permutations(range(6)))
ALL = set(H)
MENU = range(64)
N = 131072
GRID = [(c, e) for c in (0, 16, 50, 100) for e in (0, 10, 20, 31, 50)]
NAMES = ("M N L U law static freq missing no_meta no_prefix zero one random late shuffle "
         "alternate relabel revoke revokeC no_anchor restore sourceM sourceN sourceC "
         "historyM historyN historyC inM inN inC overM overN overC fallbackM fallbackN four").split()
NAMES += [f"g{c}_{e}{m}" for c, e in GRID for m in "MC"]
PAID = {k for k in NAMES if k.startswith(("in", "over", "fallback"))}
WIRE = Struct("<14B" + "HH" * len(NAMES))


def bits(m):
    return [i for i in range(6) if m >> i & 1]


def draw(row, stream):
    name = f"i16.truth.v1/20261215/{row}/{stream}/"
    def words():
        i = 0
        while True:
            buf = sha256(f"{name}{i}".encode()).digest()
            yield from (int.from_bytes(buf[j:j+2], "big") for j in range(0, 32, 2))
            i += 1
    it = words()

    def uniform(n):
        while True:
            q, r = divmod(next(it), n)
            if q < 65536 // n:
                return r
    return uniform


@cache
def transition(h, law, ticket):
    for k in H:
        ticket -= ((1, 3, 10), (4, 1, 1))[law][(h & k).bit_count()]
        if ticket < 0:
            return k
    raise AssertionError


def rebuild(row):
    old = draw(row, "law")(2)
    new = draw(row, "redraw")(2) if row[0] == "R" else old ^ int(row[0] == "F")
    prefix = draw(row, "prefix")
    path = [H[prefix(15)]]
    for _ in range(8):
        path.append(transition(path[-1], old, prefix((40, 33)[old])))
    noise = draw(row, "noise")(100)
    cover = draw(row, "cover")(100)
    perm = P[draw(row, "names")(720)]
    path.append(transition(path[-1], new, draw(row, "goal")((40, 33)[new])))
    renamed = [sum(1 << perm[j] for j in bits(h)) for h in path]
    return (*renamed[:-1], old, new, noise, cover, renamed[-1])


def fresh(row, last):
    law = draw(row, "alt-law")(2)
    path, source = [last], draw(row, "alt-prefix")
    for _ in range(8):
        path.append(transition(path[-1], law, source((40, 33)[law])))
    return path[::-1]


def ratio(a, b):
    d = gcd(a, b)
    return a // d, b // d


def weights(path, skip=()):
    a = b = 1
    for i, (x, y) in enumerate(zip(path, path[1:])):
        if i not in skip:
            a *= 330 if x == y else 99 if x & y else 33
            b *= 40 if x & y else 160
    return ratio(a, b)


def odds(data, shuffled, other):
    path = data[:9]
    old, new, noise, cover, _ = data[9:14]
    change = old ^ new
    bit = change ^ (noise < 20)
    n = (1, 1)
    u = (0, 0)
    w = weights(path)
    def switch(signal, prior=w, e=0, b=None):
        a, c = prior
        b = e if b is None else b
        return ratio(a*(100-e) + c*b, a*e + c*(100-b))[::1-2*signal]

    m, correct = switch(bit), switch(bit, e=20)
    rev = weights(path, {3, 4})
    available = any(x == y for x, y in zip(path, path[1:]))
    prevalence = ratio((4**8-3**8)*33**8, (33**8-32**8)*4**8)
    yield from (m, n, m, u, (1-new, new), m, u, n, n, n, w, w[::-1],
                switch(cover < 50), switch(cover < 20), switch(shuffled),
                switch(bit, weights(other)), m, switch(bit, rev), switch(bit, rev, 20),
                u, m)
    s = change ^ (old == 0 and noise < 40)
    yield from (switch(s), switch(s, n, 40, 0), switch(s, w, 40, 0))
    yield from ((m, switch(bit, prevalence, 20), correct) if available else (n, n, n))
    yield from (m, n, correct, m, n, correct, n, n, n)
    for c, e in GRID:
        flag = change ^ (noise < e)
        yield from ((switch(flag), switch(flag, e=e)) if cover < c else (n, n))


def matches(h, q):
    return h & q == h


def vector(subset):
    counts = [0]*3
    for h in subset:
        counts[(3 & h).bit_count()] += 1
    return tuple(counts)


@cache
def possible(pool, depth):
    if len(pool) == 1 or depth == 0:
        return {vector(pool if len(pool) == 1 else []): None}
    result = {}
    seen = set()
    for q in MENU:
        yes = frozenset(h for h in pool if matches(h, q))
        if not yes or yes == pool or yes in seen:
            continue
        seen.add(yes)
        left = possible(pool - yes, depth-1)
        right = possible(yes, depth-1)
        for a, subtree in left.items():
            for b, second in right.items():
                key = tuple(x+y for x, y in zip(a, b))
                proposal = (q, subtree, second)
                if key not in result or proposal < result[key]:
                    result[key] = proposal
    return result


@cache
def lists():
    out = {}
    for plan in combinations([q for q in MENU if 1 < q.bit_count() < 6], 3):
        codes = [tuple(matches(h, q) for q in plan) for h in H]
        counts = Counter(codes)
        out.setdefault(vector(h for h, code in zip(H, codes) if counts[code] == 1), plan)
    return out


@cache
def optimum(a, b, depth, kind):
    options = lists() if kind == "list" else possible(frozenset(H), depth)
    def score(g):
        x, y, z = g
        return ((x+3*y+10*z)*33*a + (4*x+y+z)*40*b if a+b else sum(g), g)
    return options[max(options, key=score)]


def canonical(plan, kind, anchor):
    p = bits(anchor) + bits(anchor ^ 63)
    def move(q):
        return sum(1 << p.index(i) for i in bits(q))
    if kind == "list":
        return tuple(map(move, plan))
    def visit(t):
        if t:
            return move(t[0]), visit(t[1]), visit(t[2])
    return visit(plan)


def examine(atlas):
    assert atlas["methods"] == NAMES and tuple(atlas["hypotheses"]) == H
    leaves = atlas["leaves"]
    triples = [h for h in MENU if h.bit_count() == 3]
    checks = Counter()
    certificates = []
    example = None
    for i, (qs, answers, sets, result) in enumerate(leaves):
        pool = ALL.copy()
        assert len(qs) == len(answers) == len(sets)-1 and sets[0] == 32767
        for q, y, remain in zip(qs, answers, sets[1:]):
            assert len(qs) == len(set(qs)) and q in MENU and y in (0, 1) and len(pool) > 1
            pool = {h for h in pool if matches(h, q) == y}
            assert sum(1 << H.index(h) for h in pool) == remain
        assert pool and result == (next(iter(pool)) if len(pool) == 1 else 0)
        if not result:
            assert atlas["proofs"][i] is None
            continue
        def fits(h, keep):
            return all(matches(h, qs[j]) == answers[j] for j in keep)
        good = []
        for n in range(len(qs)+1):
            for keep in combinations(range(len(qs)), n):
                assert fits(result, keep)
                if sum(fits(h, keep) for h in H) == 1:
                    good.append(set(keep))
                checks["deletions"] += 1
        minimal = [sorted(k) for k in good if not any(t < k for t in good)]
        required = sorted(set.intersection(*good))
        redundant = len(qs) - len(required)
        lost = min(len(qs) - len(k) for n in range(len(qs))
                   for k in combinations(range(len(qs)), n) if set(k) not in good)
        extended = [h for h in triples if fits(h, range(len(qs)))]
        if extended:
            checks["unsafe_extension"] += 1
            if example is None:
                example = dict(leaf=i, questions=qs, answers=answers, narrow=result, triples=extended)
        checks["essential"] += len(required)
        checks["redundant"] += redundant
        checks["restored"] += 1
        mask = sorted(sum(1 << j for j in ks) for ks in minimal)
        assert atlas["proofs"][i] == [mask, required, lost, extended]
        certificates.append([i, minimal, required, lost, extended])
    assert example
    reached = set()
    for kind, body, ids in atlas["plans"]:
        assert len(ids) == len(H)
        for h, index in zip(H, ids):
            reached.add(index)
            qs, ans, _, result = leaves[index]
            node = body
            for j, (q, y) in enumerate(zip(qs, ans)):
                assert matches(h, q) == y
                if kind == "tree":
                    assert node[0] == q
                    node = node[1+y]
                else:
                    assert body[j] == q
            assert node is None if kind == "tree" else (result or len(qs) == len(body))
            if result:
                assert result == h
                for x in MENU:
                    assert matches(h, x) == (set(bits(result)) <= set(bits(x)))
                checks["worlds"] += 64
                checks["unseen"] += 64 - len(set(qs))
    assert reached == set(range(len(leaves)))
    for anchor, a, b, depth, index in atlas["routes"]:
        kind, body, ids = atlas["plans"][index]
        if kind != "freq":
            assert canonical(body, kind, anchor) == optimum(a, b, depth, kind)
        assert all(len(leaves[i][0]) <= depth for i in ids)
    return dict(counts=checks, example=example, minimal_sha256=sha256(json.dumps(certificates).encode()).hexdigest())

def unpack(root, atlas):
    assert [(c["group"], c["start"]) for c in atlas["chunks"]] == [
        (g, start) for g in "SRF" for start in range(0, N, 8192)]
    for c in atlas["chunks"]:
        compressed = (root / c["name"]).read_bytes()
        assert sha256(compressed).hexdigest() == c["sha256"]
        raw = gzip.decompress(compressed)
        assert len(raw) == WIRE.size * c["n"] and c["n"] == 8192
        assert sha256(raw).hexdigest() == c["raw_sha256"]
        for i, record in enumerate(WIRE.iter_unpack(raw), c["start"]):
            yield c["group"], i, record


def expectations(atlas):
    """Integrate observed success vectors under each law using exact integer weights."""
    from math import comb
    from fractions import Fraction
    payoffs = {}
    for anchor, u, v, b, p in atlas["routes"]:
        kind, _, ids = atlas["plans"][p]
        if anchor != 3 or b != 3 or kind != "tree":
            continue
        x, y, z = vector(h for h, leaf in zip(H, ids) if atlas["leaves"][leaf][3])
        payoffs[u, v] = (33*(x+3*y+10*z), 40*(4*x+y+z))
    sums = {}
    for g in "SRF":
        total = 0
        for i in range(9):
            for j in range(9-i):
                k = 8-i-j
                counts = comb(8, i)*comb(8-i, j)*6**i*8**j
                a, b = 33**i*99**j*330**k, 160**i*40**(j+k)
                uv = ratio(a, b)
                for old, mass in enumerate((a, b)):
                    for new in range(2):
                        if (g == "S" and old != new) or (g == "F" and old == new):
                            continue
                        correct = uv if new == old else uv[::-1]
                        total += counts*mass*(4*payoffs[correct][new]+payoffs[correct[::-1]][new])
        sums[g] = str(Fraction(total, (20 if g == "R" else 10)*1320**9))
    return sums


def audit(root):
    atlas = json.loads((root / "atlas16.json").read_bytes())
    proof = examine(atlas)
    summary = json.loads((root / "summary16.json").read_bytes())
    assert summary["atlas_sha256"] == sha256((root / "atlas16.json").read_bytes()).hexdigest()
    assert expectations(atlas) == {g: summary["exact"][g]["M"] for g in "SRF"}
    assert atlas["chunks"] == json.loads((root / "chunks16.json").read_bytes())
    blocks = defaultdict(list)
    for g, i, data in unpack(root, atlas):
        key = f"{g}/{i}"
        assert rebuild(key) == data[:14]
        order = sha256(f"i16.shuffle.v1/{key}".encode()).digest()
        blocks[data[8]].append((order, key, data[9] ^ data[10] ^ (data[11] < 20)))
    shift = {}
    for chunk in blocks.values():
        chunk.sort()
        for (_, k, _), (_, _, x) in zip(chunk, chunk[1:]+chunk[:1]):
            shift[k] = x
    assert len(shift) == 3*N
    del blocks
    leaves = atlas["leaves"]
    plans = atlas["plans"]
    routes = atlas["routes"]
    result = {}
    durations = [len(q) for q, *_ in leaves]
    wins = [int(bool(x[-1])) for x in leaves]
    cost = [2 if m.startswith(("in", "fallback")) else 4 if m == "four" else 3 for m in NAMES]
    kinds = ["freq" if m == "freq" else "list" if m == "L" else "tree" for m in NAMES]
    base = {m: "N" for m in NAMES}
    for prefix in ("source", "history", "in", "over", "fallback"):
        for m in ("M", "C"):
            base[prefix+m] = prefix+"N"
    refs = [NAMES.index(base[m]) for m in NAMES]
    index = {x:i for i, x in enumerate(H)}
    for g, i, data in unpack(root, atlas):
        if i == 0:
            table = [[0]*6 for _ in NAMES]
            fixed = [0, 0]
        anchor = data[8]
        key = f"{g}/{i}"
        path = data[:9]
        h = index[data[13]]
        decisions = data[15::2]
        proved = [wins[j] for j in decisions]
        fixed[0] += proved[0] > proved[2]
        fixed[1] += proved[0] < proved[2]
        expected = odds(data, shift[key], fresh(key, anchor))
        for j, (route, leaf, uv) in enumerate(zip(data[14::2], decisions, expected, strict=True)):
            a, x, y, b, p = routes[route]
            kind, body, selected = plans[p]
            assert a == (anchor if x+y else 0) and (x, y) == uv, (key, NAMES[j], uv, routes[route])
            assert b == cost[j] and kind == kinds[j] and selected[h] == leaf
            if j == 6:
                assert body == sorted(H, key=lambda val: (-path.count(val), val))[:3]
            t = table[j]
            n = durations[leaf]
            t[0] += proved[j]
            t[1] += n
            t[2] += proved[j] > proved[refs[j]]
            t[3] += proved[j] < proved[refs[j]]
            t[4] += proved[j]*(64-n)
            t[5] += 64-n
        assert all(data[14+2*j:16+2*j] == data[16:18] for j in (7, 8, 9))
        if i == N-1:
            block = summary["groups"][g]
            for m, (k, q, plus, minus, unseen, assigned) in zip(NAMES, table, strict=True):
                pay = N * (m in PAID)
                obs = dict(n=N, proved=k, refused=N-k, questions=q, register=pay, cost=q+pay,
                           wrong=0, wins=plus, losses=minus, unseen=assigned, unseen_proved=unseen)
                saved = block["rows"][m]
                assert saved["base"] == base[m]
                assert all(saved[field] == value for field, value in obs.items()), (g, m, saved, obs)
            assert fixed == [block["fixed"][k] for k in ("wins", "losses")]
            k, _, plus, minus, *_ = table[0]
            assert [plus, minus] == [block["primary"][f] for f in ("wins", "losses")]
            d = (plus-minus)/N
            w = sqrt(2*log(120)/N)
            result[g] = dict(M=k, N=table[1][0], L=table[2][0], wins=plus, losses=minus,
                             fixed=fixed, delta=d, lower=d-w, upper=d+w, worlds=k*64,
                             unseen=table[0][4], verified_assignments=N*len(table),
                             gate=(d >= .05 and d > w) if g=="S" else d-w >= -.02)
    return dict(results=result, audit=proof, plans=len(plans), routes=len(routes), leaves=len(leaves))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    print(json.dumps(audit(Path(sys.argv[1])), indent=2, sort_keys=True))
