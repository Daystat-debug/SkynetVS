"""Finite dynamic programs, certificates and orbit enumeration for d6."""
from collections import Counter
from functools import cache, lru_cache
from itertools import combinations, combinations_with_replacement, permutations
from math import comb

from planner import FULL, H, MENU, YES


def tables():
    for axes in permutations(range(6)):
        move = bytes(sum(1 << axes[i] for i in range(6) if q & 1 << i) for q in range(64))
        yield move, bytes(move.index(q) for q in range(64))


MOVES, INVERSE = zip(*tables())
ALL = tuple(range(len(MOVES)))
TRANSLATIONS = tuple(x + bytes(range(64, 256)) for x in MOVES)


def images(edges):
    def row(move):
        out = [0]
        for h in edges:
            bit = 1 << H.index(move[h])
            out += [x | bit for x in out]
        return tuple(out)
    return tuple(map(row, MOVES))


LO, HI = images(H[:8]), images(H[8:])


def rename(tree, move):
    return [move[tree[0]], rename(tree[1], move), rename(tree[2], move)] if tree else []


def narrow(s, group):
    if s in (0, FULL):
        return s, group
    hi, lo = divmod(s, 256)
    best = FULL + 1
    for i in group:
        v = HI[i][hi] | LO[i][lo]
        if v < best:
            best, keep = v, [i]
        elif v == best:
            keep.append(i)
    return best, tuple(keep)


@cache
def single(s):
    return narrow(s, ALL)


@lru_cache(maxsize=150000)
def paired(a, d):
    if not a:
        v, group = single(d)
        return 0, v, group
    u, group = single(a)
    v, group = narrow(d, group)
    return u, v, group


def children(a, d, y):
    p, q = a & y, d & y
    return (a ^ p, (d ^ q) | p), (p, q | (a ^ p))


@cache
def transitions(a, d):
    return tuple((q, paired(*no)[:2], paired(*yes)[:2])
                 for q, y in MENU for no, yes in [children(a, d, y)])


def count_upper(b):
    @cache
    def score(a, d, r):
        if a + d <= 1:
            return a * (b + r) + d
        if not r:
            return 0
        return max(score(i, j + a - i, r - 1) + score(a-i, d-j+i, r-1)
                   for i in range(a+1) for j in range(d+1))
    value = score(len(H), 0, b)
    return value, score.cache_info().currsize


def mean(b):
    # Every distinct normalized subproblem is exported, including zero scores.
    cert = {}

    def solve(a, d, r):
        key = r, a, d
        if key in cert:
            return cert[key]
        if (a | d).bit_count() <= 1:
            t = (b+r) * bool(a) + bool(d)
        elif not r or (r == 1 and a.bit_count() >= 2):
            t = 0
        else:
            t = max(solve(*n, r-1) + solve(*y, r-1) for _, n, y in transitions(a, d))
        cert[key] = t
        return t

    def value(a, d, r):
        return solve(*paired(a, d)[:2], r)

    def witness(a, d, r):
        if (a | d).bit_count() <= 1 or not value(a, d, r):
            return []
        for q, mask in MENU:
            no, yes = children(a, d, mask)
            if value(*no, r-1) + value(*yes, r-1) == value(a, d, r):
                return [q, witness(*no, r-1), witness(*yes, r-1)]
        raise AssertionError("no maximizing split")

    root = solve(FULL, 0, b)
    tree = witness(FULL, 0, b)
    upper, states = count_upper(b)
    assert root <= upper
    return tree, dict(score=root, unrestricted=upper, relaxed_states=states,
                      states=len(cert)), [[*k, t] for k, t in sorted(cert.items())]


@cache
def feasible(x, y, u, v, r):
    """Unrestricted splits. Required clean/spent x,y. Optional clean/spent u,v."""
    if not x+y or x+y+u+v <= 1:
        return True
    spare = r+1 if u else int(bool(v))
    if (r+1)*x + y + spare > 1 << r:
        return False
    if not r:
        return False
    # Interchanging yes and no permits the first count to be at most half.
    for i in range(x//2+1):
        for j in range(y+1):
            for k in range(u+1):
                for m in range(v+1):
                    if (feasible(i, j+x-i, k, m+u-k, r-1)
                            and feasible(x-i, y-j+i, u-k, v-m+k, r-1)):
                        return True
    return False


class Limit(Exception):
    pass


def guarantee(b, incumbent, lower, score):
    top = next(k for k in range(len(H), -1, -1) if feasible(k, 0, len(H)-k, 0, b))
    start = min(top, score // (2*b))
    assert lower <= start
    counts = dict(nodes=0, masks=0)
    memo, attempts = {}, []

    def search(a, d, k, r):
        if not k or (a | d).bit_count() <= 1:
            return []
        x, y = (a & k).bit_count(), (d & k).bit_count()
        if not feasible(x, y, a.bit_count()-x, d.bit_count()-y, r):
            return None
        a, d, group = paired(a, d)
        k, group = narrow(k, group)
        key = r, a, d, k
        if key not in memo:
            if counts['nodes'] == 300000:
                raise Limit
            counts['nodes'] += 1
            plan = None
            for q, mask in MENU:
                if counts['masks'] == 10000000:
                    raise Limit
                counts['masks'] += 1
                no, yes = children(a, d, mask)
                p = search(*no, k & (no[0] | no[1]), r-1)
                if p is None:
                    continue
                t = search(*yes, k & (yes[0] | yes[1]), r-1)
                if t is not None:
                    plan = [q, p, t]
                    break
            memo[key] = plan
        ans = memo[key]
        return None if ans is None else rename(ans, INVERSE[group[0]])

    bound = start
    for size in range(start, lower, -1):
        reps = sorted({single(sum(1 << i for i in indices))[0]
                       for indices in combinations(range(len(H)), size)})
        attempts.append(dict(size=size, orbits=len(reps), rejected=[]))
        for k in reps:
            try:
                ans = search(FULL, 0, k, b)
            except Limit:
                attempts[-1]["open"] = k
                break
            if ans is not None:
                incumbent, lower = ans, size
                attempts[-1]["found"] = k
                break
            attempts[-1]["rejected"].append(k)
        else:
            bound = size-1
            continue
        break
    return incumbent, dict(lower=lower, upper=bound, gap=bound-lower,
                           unrestricted=top, initial=start, attempts=attempts, **counts)


# Unordered pairs of hypotheses occupy 105 bits. On appending a column, move
# pairs with different answers from distance j to j+1. Distances >2 are final.
PAIRS = tuple(combinations(range(len(H)), 2))
DIFF = tuple(sum(1 << k for k, (i, j) in enumerate(PAIRS) if (mask >> i ^ mask >> j) & 1)
             for mask in YES)
ALL_PAIRS = (1 << len(PAIRS))-1


def incident_tables():
    for start in range(0, len(PAIRS), 15):
        inc = [0]
        for i, j in PAIRS[start:start+15]:
            mask = 1 << i | 1 << j
            inc += [x | mask for x in inc]
        yield tuple(inc)


I, J, K, L, M, N, O = incident_tables()


def covered(n):
    return 15 - (I[n & FULL] | J[n >> 15 & FULL] | K[n >> 30 & FULL] | L[n >> 45 & FULL]
                 | M[n >> 60 & FULL] | N[n >> 75 & FULL] | O[n >> 90]).bit_count()


def fixed_value(zero, one, two, queries):
    # Duplicates block all positions. Distances 1,2 block exactly their
    # differing positions. Distance one also blocks an unchanged code.
    g = covered(zero | one | two)
    m = len(queries) * covered(zero | one)
    unsafe = one | two
    for q in queries:
        m += covered(zero | (unsafe & DIFF[q]))
    return m, g


def blocks(size, n, group):
    """One representative per sorted same-size block, and its stabilizer."""
    if not n:
        yield (), group
        return
    masks = tuple(q for q in range(64) if q.bit_count() == size)
    combos = combinations_with_replacement(masks, n)
    if len(group) == 1:
        for cols in combos:
            yield cols, group
        return
    seen = set()
    for cols in combos:
        raw = bytes(cols)
        if raw in seen:
            continue
        stabilizer = []
        for i in group:
            variant = bytes(sorted(raw.translate(TRANSLATIONS[i])))
            if variant == raw:
                stabilizer.append(i)
            else:
                seen.add(variant)
        yield cols, tuple(stabilizer)


@lru_cache(maxsize=512)
def small_blocks(size, n, group):
    return tuple(blocks(size, n, group))


def all_lists():
    counts = {b: Counter() for b in range(3, 8)}
    best_m, best_g, orbit = {}, {}, Counter()

    def key(cols):
        return tuple((q.bit_count(), q) for q in cols)

    def extend(size, prefix, group, z, one, two):
        remaining = 7 - len(prefix)
        if not remaining or size == 6:
            for b in range(max(3, len(prefix)), 8):
                cols = (0,)*(b-len(prefix)) + prefix
                m, g = fixed_value(z, one, two, cols)
                counts[b][m, g] += 720 // len(group)
                orbit[b] += 1
                if (b not in best_m or m > best_m[b][0]
                        or m == best_m[b][0] and key(cols) < key(best_m[b][1])):
                    best_m[b] = m, cols
                obj = g, m
                if (b not in best_g or obj > best_g[b][0]
                        or obj == best_g[b][0] and key(cols) < key(best_g[b][1])):
                    best_g[b] = obj, cols
            return
        for n in range(remaining+1):
            enum = small_blocks if n <= 2 else blocks
            for block, sub in enum(size, n, group):
                x, y, t = z, one, two
                for q in block:
                    ch = DIFF[q]
                    x, y, t = x & ~ch, (y & ~ch) | (x & ch), (t & ~ch) | (y & ch)
                extend(size+1, prefix + block, sub, x, y, t)

    extend(2, (), ALL, ALL_PAIRS, 0, 0)
    result = {}
    for b in counts:
        assert sum(counts[b].values()) == comb(56+b, b)
        result[b] = dict(orbits=orbit[b], total=sum(counts[b].values()),
                         mean=best_m[b][0], mean_plan=best_m[b][1],
                         guaranteed=best_g[b][0][0], safe_plan=best_g[b][1],
                         distribution=[[m, g, n] for (m, g), n in sorted(counts[b].items())])
    return result
