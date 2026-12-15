"""Information available to the planner. The target and future lessons are absent."""
from collections import Counter
from functools import lru_cache

from cognitive_core import digest
from optimal import probabilities, queries, rules, solve


def validate(ok):
    if not ok:
        raise ValueError("I14 invariant")


SUPPORT = rules(5, 2)
ARMS = ("fixed", "fixed_zero", "adaptive_zero", "fixed_prior", "prior",
        "learned_fixed", "learned", "static", "permuted", "irrelevant",
        "unchecked", "guess")
WORLDS = queries(5, 2, "drop")


class History:
    """A sufficient statistic learned from earlier transitions in a single course."""
    def __init__(self):
        self.last = None
        self.counts = [0, 0, 0]
        self.records = []

    def observe(self, h):
        validate(h in SUPPORT)
        if self.last is not None:
            self.counts[(self.last & h).bit_count()] += 1
        self.last = h
        self.records.append(h)

    def prior(self):
        # Relative frequencies with one pseudocount per possible successor.
        # Each anchor has 3 disjoint, 6 partly overlapping and 1 identical pair.
        return tuple((self.counts[c] + n) * (6 // n)
                     for c, n in enumerate((3, 6, 1)))


def restore(records):
    # Independent batch count, no fields copied from the incremental accumulator.
    bins = Counter((a & b).bit_count() for a, b in zip(records, records[1:]))
    return records[-1], (6+2*bins[0], 6+bins[1], 6+6*bins[2])


def learned_weights(anchor, masses):
    return tuple(masses[(anchor & h).bit_count()] for h in SUPPORT)


FLAT = (1,) * len(SUPPORT)


def inputs(memory, permutation, irrelevant, valid):
    history = memory.records
    batch = restore(history)
    online = learned_weights(memory.last, memory.prior())
    replayed = learned_weights(*batch)
    validate(online == replayed)
    assumed = tuple(probabilities(SUPPORT, memory.last, "related").values())
    learned = online if valid else FLAT
    common = assumed if valid else FLAT
    return dict(fixed=FLAT, fixed_zero=FLAT, adaptive_zero=FLAT,
                fixed_prior=common, prior=common, learned_fixed=learned,
                learned=learned, static=replayed if valid else FLAT,
                permuted=learned_weights(*restore(permutation)) if valid else FLAT,
                irrelevant=learned_weights(*restore(irrelevant)) if valid else FLAT,
                unchecked=online, guess=learned)


@lru_cache(maxsize=None)
def configure(kind, weights):
    if kind == "fixed":
        return dict(plan=list(WORLDS[:3]), work=dict(columns=0, splits=0, states=0, plans=0))
    return solve(dict(zip(SUPPORT, weights, strict=True)), WORLDS, 3,
                 kind != "batch", kind == "guess")


def design(arm, weights):
    kind = (arm if arm in ("fixed", "guess") else "batch"
            if arm in ("fixed_zero", "fixed_prior", "learned_fixed") else "tree")
    return kind, configure(kind, weights)


def bit(h, q):
    return h & q == h


def trace(plan, fixed, support, reply, limit=3):
    """Stop only at uniqueness, budget, or end of plan. Receive one Boolean per turn."""
    live, path, tests = list(support), [], 0
    while len(live) > 1 and len(path) < limit and plan:
        q = plan[0]
        validate(all(k != q for k, _ in path))
        answer = reply(q)
        validate(type(answer) is bool)
        path.append([q, answer])
        tests += len(live)
        live = [h for h in live if bit(h, q) == answer]
        plan = plan[1:] if fixed else plan[1+int(answer)]
    return path, live, tests


def readout(live, weights, guess=False):
    if len(live) == 1:
        return live[0]
    if guess and live:
        return max(live, key=weights.get)
    return None


def verify(support, path):
    """Reconstruct by set membership, independently of bit filtering in trace."""
    def result(h, q):
        return all(q & (1 << i) for i in range(h.bit_length()) if h >> i & 1)
    return [h for h in support if all(result(h, q) == y for q, y in path)]


def certificate(target, path, support, weights, guess=False):
    live = verify(support, path)
    validate(target in live)
    proposed = readout(live, weights, guess)
    confirmed = proposed if len(live) == 1 else None
    return dict(live=live, proposal=proposed, admitted=confirmed, pin=digest([path, live]))
