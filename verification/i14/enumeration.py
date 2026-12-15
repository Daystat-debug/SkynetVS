"""Second exact calculation for small I14 instances.

Generate whole partitions, independently of the weights and objective. Block
bits below index the sorted *hypotheses*, not features of an individual rule.
"""
from functools import lru_cache
from itertools import combinations, product


def _worlds(d, k, menu):
    sizes = {"drop": (d - 1,), "test": (k,), "all": range(k, d)}
    for size in sizes[menu]:  # omitted worlds yield constant answers
        for features in combinations(range(d), size):
            yield sum(1 << i for i in features)


def _fixed(hypotheses, worlds, budget):
    """Partition by the codeword returned for one simultaneous query set."""
    partitions = set()
    for length in range(min(budget, len(worlds)) + 1):
        for plan in combinations(worlds, length):
            groups = {}
            for i, h in enumerate(hypotheses):
                code = tuple((h & x) == h for x in plan)
                groups[code] = groups.get(code, 0) | (1 << i)
            partitions.add(tuple(sorted(groups.values())))
    return partitions


def _adaptive(hypotheses, worlds, budget):
    """One round independently refines every leaf by zero or one question."""
    cuts = {sum(1 << i for i, h in enumerate(hypotheses) if not h & ~x)
            for x in worlds}
    choices = {}

    def refinements(block):
        if block not in choices:
            parts = {(block,)}
            for cut in cuts:
                yes = block & cut
                if 0 < yes < block:
                    parts.add(tuple(sorted((yes, block ^ yes))))
            choices[block] = parts
        return choices[block]

    level = {((1 << len(hypotheses)) - 1,)}
    for _ in range(budget):
        # Equal partitions have the same possible next questions. The budget
        # is per path; the product allows different choices on every path.
        level = {tuple(sorted(b for group in children for b in group))
                 for leaves in level
                 for children in product(*(refinements(b) for b in leaves))}
    return level


@lru_cache(maxsize=32)
def _spaces(d, k, menu, budget, hypotheses):
    worlds = tuple(_worlds(d, k, menu))
    joint = _fixed(hypotheses, worlds, budget)
    trees = _adaptive(hypotheses, worlds, budget)
    if not joint <= trees:
        raise ArithmeticError("missing simultaneous plan in tree enumeration")
    return trees, joint


def crosscheck(d, k, menu, budget, weights):
    """Return exact total masses; no probabilities or floating comparisons."""
    if not (1 <= k < d <= 5 and 0 <= budget <= 3 and menu in ("all", "drop", "test")):
        raise ValueError("outside small enumeration")
    if not weights or any(type(h) is not int or not 0 <= h < 1 << d or h.bit_count() != k
                          or type(w) is not int or w <= 0 for h, w in weights.items()):
        raise ValueError("expected positive integer masses on k-feature hypotheses")
    hypotheses = tuple(sorted(weights))
    trees, joint = _spaces(d, k, menu, budget, hypotheses)
    single = {1 << i: weights[h] for i, h in enumerate(hypotheses)}
    best = {block: max(mass for bit, mass in single.items() if bit & block)
            for block in {b for partition in trees for b in partition}}

    def maximize(partitions, scores):
        return max(sum(scores.get(b, 0) for b in partition) for partition in partitions)

    return dict(adaptive=maximize(trees, single), fixed=maximize(joint, single),
                adaptive_guess=maximize(trees, best), fixed_guess=maximize(joint, best))
