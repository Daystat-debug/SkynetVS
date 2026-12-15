"""I14 d6. Exact one-inversion planning for integer priors, B in {3, 4}."""
from functools import cache, lru_cache
from math import gcd


H = tuple(h for h in range(64) if h.bit_count() == 2)
FULL = (1 << len(H)) - 1
YES = tuple(sum(1 << i for i, h in enumerate(H) if q & h == h) for q in range(64))
# Constant questions are equivalent up to swapping children. Keep the first.
MENU = tuple((q, y) for q, y in enumerate(YES) if y != FULL and (y or not q))
CLASSES = tuple((h & 3).bit_count() for h in H)
# No carry. Each coordinate has mass at most 2*4*15 < 256.
UNITS = tuple(1 << (16 - 8*j) for j in CLASSES)
STOP = ((0, ()),)


def _unpack(k):
    return k >> 16, (k >> 8) & 255, k & 255


def _frontier(plans, grouped):
    if not grouped:
        k = max(plans)
        return ((k, plans[k]),)
    # First coordinate descending. Among earlier vectors, look at the other two.
    out = []
    for k in sorted(plans, reverse=True):
        _, y, z = _unpack(k)
        if not any((old >> 8 & 255) >= y and (old & 255) >= z for old, _ in out):
            out.append((k, plans[k]))
    return tuple(out)


def _trees(units, budget, grouped):
    def leaf(a, d, left):
        live = a | d
        if not live or live & (live - 1):
            return STOP
        value = units[live.bit_length() - 1] * (budget + left if a else 1)
        return ((value, ()),)

    @cache
    def solve(a, d, left):
        if (a | d).bit_count() <= 1:
            return leaf(a, d, left)
        if left == 1 and a.bit_count() > 1:
            return STOP  # both children still contain all of a
        child = leaf if left == 1 else solve
        plans = {0: ()}
        for q, yes in MENU:
            ya, yd = a & yes, d & yes
            no = child(a ^ ya, (d ^ yd) | ya, left - 1)
            ok = child(ya, yd | (a ^ ya), left - 1)
            for x, p in no:
                for y, t in ok:
                    value = x + y
                    tree = (q, p, t)
                    if value not in plans or tree < plans[value]:
                        plans[value] = tree
        return _frontier(plans, grouped)

    answer = solve(FULL, 0, budget)
    solve.cache_clear()
    return answer


def _lists(units, budget, grouped):
    # For B<=4 the occupancy of every code fits in sixteen bits.
    def ball(c):
        return (1 << c) | sum(1 << (c ^ (1 << i)) for i in range(budget))

    balls = tuple(ball(c) for c in range(1 << budget))
    masks = tuple((b ^ (1 << c), tuple(balls[c ^ (1 << i)] ^ (1 << c)
                                           for i in range(budget))) for c, b in enumerate(balls))

    @cache
    def mass(c, occupied):
        clean, flips = masks[c]
        return budget * int(not occupied & clean) + sum(not occupied & m for m in flips)

    columns = tuple(tuple(int(q & h == h) for h in H) for q, _ in MENU)
    plans = {}
    def extend(prefix, codes, start):
        if len(prefix) == budget:
            taken = duplicates = 0
            for c in codes:
                bit = 1 << c
                duplicates |= taken & bit
                taken |= bit
            value = sum(u * mass(c, taken) for u, c in zip(units, codes)
                        if u and not duplicates & (1 << c))
            plans.setdefault(value, prefix)
            return
        shifted = tuple(c << 1 for c in codes)
        for i in range(start, len(MENU)):
            new = tuple(a + b for a, b in zip(shifted, columns[i]))
            extend(prefix + (MENU[i][0],), new, i)

    extend((), (0,) * len(H), 0)
    mass.cache_clear()
    return _frontier(plans, grouped)


@cache
def library(budget, as_list):
    """Undominated class utilities and one canonical witness each."""
    solve = _lists if as_list else _trees
    return tuple((_unpack(k), p) for k, p in solve(UNITS, budget, True))


@cache
def _coordinates(anchor):
    axes = sorted(range(6), key=lambda i: not anchor & (1 << i))
    move = tuple(sum(1 << axes[i] for i in range(6) if q & (1 << i)) for q in range(64))
    return move, tuple(H.index(move[h]) for h in H)


@cache
def _rename(p, anchor, as_list):
    move, _ = _coordinates(anchor)
    if as_list:
        return [move[q] for q in p]
    return [move[p[0]], _rename(p[1], anchor, False), _rename(p[2], anchor, False)] if p else []


@lru_cache(maxsize=4096)
def _policy(weights, budget, as_list):
    for anchor in H:
        _, order = _coordinates(anchor)
        w = tuple(weights[order[CLASSES.index(j)]] for j in range(3))
        if all(weights[i] == w[j] for i, j in zip(order, CLASSES)):
            _, p = max(library(budget, as_list),
                       key=lambda item: (sum(a*b for a, b in zip(item[0], w)), item[0]))
            return _rename(p, anchor, as_list)
    # No class symmetry in this prior. Solve directly in the original coordinates.
    solve = _lists if as_list else _trees
    return _rename(solve(weights, budget, False)[0][1], 3, as_list)


def _choose(weights, budget, as_list):
    if type(budget) is not int or budget not in (3, 4):
        raise ValueError("budget must be 3 or 4")
    if (not isinstance(weights, (tuple, list)) or len(weights) != len(H)
            or any(type(w) is not int or w < 0 for w in weights)):
        raise ValueError("expected 15 nonnegative integer weights")
    common = gcd(*weights)
    prior = tuple(w // common for w in weights) if common else (1,) * len(H)
    return _policy(prior, budget, as_list)


def plan(weights, budget):
    """Return a shared read-only tree [question, no, yes], with [] at leaves."""
    return _choose(weights, budget, False)


def fixed(weights, budget):
    """Return a shared read-only list of exactly budget questions."""
    return _choose(weights, budget, True)
