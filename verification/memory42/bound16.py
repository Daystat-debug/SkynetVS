"""I14 / lab I16. Independent exact feasibility calculation. No simulated lessons."""
from fractions import Fraction as Q
from functools import cache
from itertools import combinations
from math import comb, prod
import json

H = tuple(i for i in range(64) if i.bit_count() == 2)
C = tuple((h & 3).bit_count() for h in H)
M = (6, 8, 1)
# Per-pair probabilities, common denominator Z.
Z = 1320
A = (33, 99, 330)
B = (160, 40, 40)
D = 2 * Z**9
RISK = Q(1, 50)
GAIN = Q(1, 20)


def dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def histories():
    for i in range(9):
        for j in range(9 - i):
            c = i, j, 8 - i - j
            count = comb(8, i) * comb(8 - i, j) * prod(m**k for m, k in zip(M, c))
            yield c, tuple(count * prod(x**k for x, k in zip(row, c)) for row in (A, B))


@cache
def tree(block, depth):
    """All reachable numbers of proved hypotheses in each overlap class."""
    if len(block) == 1:
        return {tuple(int(C[block[0]] == i) for i in range(3))}
    out = {(0, 0, 0)}
    if depth:
        cuts = {tuple(i for i in block if H[i] & q == H[i]) for q in range(64)}
        for left in cuts:
            if not left or left == block:
                continue
            right = tuple(i for i in block if i not in left)
            for x, y, z in tree(left, depth - 1):
                for a, b, c in tree(right, depth - 1):
                    out.add((x + a, y + b, z + c))
    return out


def fixed():
    # Completing a shorter list cannot lose a singleton.
    out = set()
    for qs in combinations((q for q in range(63) if q.bit_count() >= 2), 3):
        codes = [tuple(h & q == h for q in qs) for h in H]
        g = [0, 0, 0]
        for c, code in zip(C, codes):
            if codes.count(code) == 1:
                g[c] += 1
        out.add(tuple(g))
    return out


def hull(points):
    """Nondominated upper hull, decreasing S, increasing F."""
    out = []
    for x, y in sorted(set(points), reverse=True):
        if out and out[-1][1] >= y:
            continue
        while len(out) >= 2:
            a, b = out[-2]
            c, d = out[-1]
            if (d - b) * (c - x) > (a - c) * (y - d):
                break
            out.pop()
        out.append((x, y))
    return out


def total(polygons):
    """Minkowski sum of upper boundaries by merging edges of equal slope."""
    x = y = 0
    slopes = {}
    for p in polygons:
        x += p[0][0]
        y += p[0][1]
        for (a, b), (c, d) in zip(p, p[1:]):
            slope = Q(d - b, a - c)
            slopes[slope] = slopes.get(slope, 0) + a - c
    out = [(x, y)]
    for slope, dx in sorted(slopes.items(), reverse=True):
        x -= dx
        y += slope * dx
        out.append((x, y))
    return out


def frontier(scores):
    parts = []
    for _, (u, v) in histories():
        parts.append(hull((u * a + v * b, u * b + v * a) for a, b in scores))
    return [(Q(x, D), Q(y, D)) for x, y in total(parts)]


def scale(p, x, y):
    if not x:
        return [(0, y * p[-1][1])]
    if not y:
        return [(x * p[0][0], 0)]
    return [(x * a, y * b) for a, b in p]


def channel(p, coverage, error):
    good = coverage * (1 - error)
    bad = coverage * error
    return total([scale(p, good, bad), scale(p, bad, good),
                  scale(p, 1 - coverage, 1 - coverage)])


def triple(x, y):
    return x, (x + y) / 2, y


def cuts(p, n):
    """All potential optima of either piecewise linear problem."""
    yield from p
    for (x, y), (a, b) in zip(p, p[1:]):
        for left, right, value in [(x, a, n + GAIN), (y, b, n - RISK),
                                   (x + y, a + b, 2 * (n - RISK)), (x - y, a - b, 0)]:
            if left != right:
                f = (value - left) / (right - left)
                if 0 < f < 1:
                    yield x + f * (a - x), y + f * (b - y)


def optimize(p, n):
    states = [triple(x, y) for x, y in cuts(p, n)]
    best = max((s for s in states if min(s[1:]) >= n - RISK), default=None)
    safe = max((s for s in states if s[0] >= n + GAIN),
               key=lambda s: (min(s[1:]), s), default=None)
    return dict(max_S_under_risk=best, min_loss_under_gain=safe,
                gain=None if best is None else best[0] - n,
                loss=None if safe is None else n - min(safe[1:]),
                feasible=best is not None and best[0] >= n + GAIN)


def threshold(p, n, by_error):
    # At S = N + 5 pp we need F >= N - 2 pp. R is then automatic.
    lo, hi = Q(0), Q(1, 2) if by_error else Q(1)
    for _ in range(36):
        mid = (lo + hi) / 2
        q = channel(p, Q(1), mid) if by_error else channel(p, mid, Q(0))
        possible = optimize(q, n)["feasible"]
        if possible == by_error:
            lo = mid
        else:
            hi = mid
    return lo, hi


def verify(p, scores):
    """Check all supporting lines directly on unpruned triples."""
    for (x, y), (a, b) in zip(p, p[1:]):
        dx, dy = x - a, b - y
        assert dx > 0 and dy > 0
        # Work with integer normals because the probabilities have denominator D.
        k, l = dy * D, dx * D
        assert k.denominator == l.denominator == 1
        raw = sum(max((u * s + v * f) * int(k) + (u * f + v * s) * int(l)
                      for s, f in scores) for _, (u, v) in histories())
        assert Q(raw, D) == k * x + l * y
    for i, j in ((0, 0), (-1, 1)):
        raw = sum(max((u * s + v * f, v * s + u * f)[j]
                      for s, f in scores) for _, (u, v) in histories())
        assert Q(raw, D) == p[i][j]


def evaluate(gs, n):
    scores = {(dot(g, A), dot(g, B)) for g in gs}
    p = frontier(scores)
    verify(p, scores)
    points = {}
    own_n = max((x + y) / 2 for x, y in p)
    assert channel(p, Q(0), Q(0)) == channel(p, Q(1), Q(1, 2)) == p
    assert channel(p, Q(1), Q(0)) == [(p[0][0], p[-1][1])]
    for q in (0, 16, 50, 100):
        for e in (0, 10, 20, 31, 50):
            coverage, error = Q(q, 100), Q(e, 100)
            poly = channel(p, coverage, error)
            s = (1 - error) * p[0][0] + error * p[-1][0]
            f = (1 - error) * p[-1][1] + error * p[0][1]
            switch = triple(coverage * s + (1 - coverage) * own_n,
                            coverage * f + (1 - coverage) * own_n)
            assert max((x + y) / 2 for x, y in poly) >= switch[1]
            points[f"{q}/{e}"] = dict(switch=switch, **optimize(poly, n))
    return dict(frontier=p, vectors=sorted(gs), without=optimize(p, n), points=points)


def main():
    assert len(H) == 15 and tuple(C.count(i) for i in range(3)) == M
    assert dot(M, A) == dot(M, B) == Z
    assert len(list(histories())) == 45
    assert [sum(t[i] for _, t in histories()) for i in (0, 1)] == [Z**8] * 2
    gs = tree(tuple(range(15)), 3)
    fs = fixed()
    assert fs <= gs
    n = max(Q(dot(A, g) + dot(B, g), 2 * Z) for g in gs)
    u = Q(max(map(sum, gs)), len(H))
    oracle = Q(sum(max(dot(g, w) for g in gs) for w in [A, B]), 2 * Z)
    assert (n, u, oracle) == (Q(89, 176), Q(2, 5), Q(119, 176))
    result = dict(N=n, U=u, oracle=oracle, tree=evaluate(gs, n), fixed=evaluate(fs, n))
    p = result["tree"]["frontier"]
    result["max_error"] = threshold(p, n, True)
    result["min_coverage"] = threshold(p, n, False)
    assert result["tree"]["points"]["100/20"]["switch"] == (
        Q(3327276317192846177315963, 5867328398469120000000000),
        Q(6652893964820005286359243, 11734656796938240000000000),
        Q(3779110963212680805731, 6667418634624000000000))
    return result


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    import sys
    raw = json.dumps(main(), sort_keys=True, default=str, separators=(",", ":"))
    sys.stdout.buffer.write(raw.encode("ascii") + b"\n")
