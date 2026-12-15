"""Audit canonical I16 plans against unpruned exact counts, independent of loop16."""
from collections import Counter
from functools import cache
from itertools import combinations
import json
from pathlib import Path
import sys


H = tuple(i for i in range(64) if bin(i).count("1") == 2)
SCORE = {h: 16 ** bin(h & 3).count("1") for h in H}
QUERIES = [frozenset(h for h in H if h | q == q) for q in range(64)]


@cache
def trees(pool, depth):
    if len(pool) == 1:
        return {SCORE[next(iter(pool))]: ()}
    if not depth:
        return {0: ()}
    results = {}
    for q, members in enumerate(QUERIES):
        no, yes = pool - members, pool & members
        if not no or not yes:
            continue
        for a, first in trees(no, depth-1).items():
            for b, second in trees(yes, depth-1).items():
                key = a+b
                route = (q, first, second)
                if key not in results or route < results[key]:
                    results[key] = route
    return results


def lists():
    results = {}
    for a, b, c in combinations(range(64), 3):
        patterns = {h: (h in QUERIES[a], h in QUERIES[b], h in QUERIES[c]) for h in H}
        sizes = Counter(patterns.values())
        total = sum(SCORE[h] for h in H if sizes[patterns[h]] == 1)
        results.setdefault(total, (a, b, c))
    return results


def verify(atlas):
    for name, entries in (("trees", trees(frozenset(H), 3)), ("fixed", lists())):
        plans = {tuple((k // 16**j) % 16 for j in range(3)): v for k, v in entries.items()}
        frontier = sorted((g, p) for g, p in plans.items() if not any(
            x != g and all(a >= b for a, b in zip(x, g)) for x in plans))
        assert json.loads(json.dumps(frontier)) == atlas[name]
        print(name, "attainable", len(plans), "verified", len(frontier))


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("usage: loopplans16.py ATLAS_JSON (assertions required)")
    verify(json.loads(Path(sys.argv[1]).read_bytes()))
