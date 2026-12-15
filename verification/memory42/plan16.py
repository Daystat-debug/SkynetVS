"""One-lesson planning for I16. No imports of the teacher, course IDs or goals."""
from functools import cache
from itertools import combinations
from math import gcd

H = tuple(i for i in range(64) if i.bit_count() == 2)
FULL = (1 << len(H)) - 1
YES = tuple(sum(1 << i for i, h in enumerate(H) if h & q == h) for q in range(64))
MENU = tuple(q for q in range(64) if YES[q] not in (0, FULL))
CLASSES = tuple(sum(1 << i for i, h in enumerate(H) if (h & 3).bit_count() == j)
                for j in range(3))
A, B = (33, 99, 330), (160, 40, 40)
WORK = dict(tree_states=0, tree_cuts=0, list_sets=0, list_cuts=0)


def vector(proved):
    return tuple((proved & group).bit_count() for group in CLASSES)


@cache
def trees(pool, depth):
    """One lexicographically least tree per attainable vector at full depth."""
    WORK["tree_states"] += 1
    if pool.bit_count() == 1 or depth == 0:
        return {vector(pool if pool.bit_count() == 1 else 0): None}
    best = {}
    seen = set()
    for q in MENU:
        yes = YES[q] & pool
        no = pool ^ yes
        if not yes or not no or yes in seen:
            continue
        seen.update((no, yes))
        WORK["tree_cuts"] += 1
        left = trees(no, depth - 1)
        right = trees(yes, depth - 1)
        for (i, j, k), l in left.items():
            for (x, y, z), r in right.items():
                key = i + x, j + y, k + z
                candidate = q, l, r
                if key not in best or candidate < best[key]:
                    best[key] = candidate
    return best


@cache
def lists(depth):
    best = {}
    for qs in combinations(MENU, depth):
        WORK["list_sets"] += 1
        blocks = [FULL]
        for q in qs:
            parts = []
            for group in blocks:
                yes = group & YES[q]
                no = group ^ yes
                if yes and no:
                    WORK["list_cuts"] += 1
                if yes:
                    parts.append(yes)
                if no:
                    parts.append(no)
            blocks = parts
        proved = sum(x for x in blocks if x.bit_count() == 1)
        best.setdefault(vector(proved), qs)
    return best


@cache
def axes(anchor):
    first = tuple(i for i in range(6) if anchor >> i & 1)
    last = tuple(i for i in range(6) if not anchor >> i & 1)
    return first, last


@cache
def permute(anchor):
    first, last = axes(anchor)
    order = first + last
    return tuple(sum(1 << b for j, b in enumerate(order) if q >> j & 1) for q in range(64))


@cache
def relabel(anchor):
    first, last = axes(anchor)
    rename = dict(zip(first + last, first[::-1] + last[::-1]))
    return {h: sum(1 << j for i, j in rename.items() if h >> i & 1) for h in H}


def reduced(u, v):
    d = gcd(u, v)
    return (u // d, v // d) if d else (0, 0)


@cache
def canonical(u, v, budget, kind):
    w = tuple(u * a + v * b for a, b in zip(A, B)) if u or v else (1, 1, 1)
    catalogue = lists(budget) if kind == "list" else trees(FULL, budget)
    def score(g):
        return sum(x * y for x, y in zip(g, w)), g
    return catalogue[max(catalogue, key=score)]


@cache
def transform(anchor, kind, body):
    p = permute(anchor)
    def visit(node):
        if node is not None:
            q, left, right = node
            return p[q], visit(left), visit(right)
        return None
    return tuple(p[q] for q in body) if kind == "list" else visit(body)


def plan(anchor, u, v, budget=3, kind="tree"):
    """Return a tuple (mask, no, yes) with None leaves, or a fixed tuple of masks."""
    if (kind not in ("tree", "list") or type(budget) is not int or budget not in (2, 3, 4)
            or any(type(x) is not int or x < 0 for x in (anchor, u, v))
            or anchor not in (0, *H) or (anchor == 0) != (u == v == 0)):
        raise ValueError("invalid I16 plan")
    body = canonical(*reduced(u, v), budget, kind)
    return transform(anchor, kind, body)


def counts(pairs):
    c = [0, 0, 0]
    for x, y in zip(pairs, pairs[1:]):
        if x and y:
            c[(x & y).bit_count()] += 1
    return tuple(c)


@cache
def odds(c):
    i, j, k = c
    return reduced(33**i * 99**j * 330**k, 160**i * 40**(j+k))


def static(pairs):
    u = v = 1
    for i in range(1, len(pairs)):
        x, y = pairs[i - 1:i + 1]
        if x and y:
            u *= 33 * (10 if x == y else 3 if x & y else 1)
            v *= 40 * (1 if x & y else 4)
    return reduced(u, v)


def switch(weights, bit, *, history=True, metadata=True):
    if not metadata or not history or bit is None:
        return 1, 1
    return weights[::-1] if bit else weights


def conditional(weights, bit, e0=20, e1=20):
    u, v = weights
    corrected = reduced((100 - e0) * u + e1 * v, (100 - e1) * v + e0 * u)
    return switch(corrected, bit)


def frequency(pairs):
    return tuple(sorted(H, key=lambda x: (-pairs.count(x), x))[:3])
