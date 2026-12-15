"""I16. Precommit all information states before looking up any teacher reply."""
from itertools import permutations
from math import gcd

from plan16 import (A, B, FULL, H, WORK, YES, conditional, counts, frequency,
                    odds, plan, reduced, relabel, static, switch)

COVER = (0, 16, 50, 100)
ERRORS = (0, 10, 20, 31, 50)
METHODS = ("M N L U law static freq missing no_meta no_prefix zero one random late shuffle "
           "alternate relabel revoke revokeC no_anchor restore sourceM sourceN sourceC "
           "historyM historyN historyC inM inN inC overM overN overC fallbackM fallbackN four"
           ).split() + [f"g{q}_{e}{m}" for q in COVER for e in ERRORS for m in "MC"]
PAID = {"inM", "inN", "inC", "overM", "overN", "overC", "fallbackM", "fallbackN"}
SELECTED = reduced((4**8 - 3**8) * 33**8, (33**8 - 32**8) * 4**8)
WORLD = tuple(range(64))
TRIPLES = tuple(x for x in WORLD if x.bit_count() == 3)


def world_bits(h):
    return sum(1 << x for x in WORLD if h & x == h)


def read_witness(bits):
    # Independent prior certificate: observations on all 64 initial worlds.
    evidence = tuple(x for x in WORLD if bits >> x & 1 and x.bit_count() == 2)
    if len(evidence) != 1 or any((evidence[0] | x == x) != bool(bits >> x & 1) for x in WORLD):
        return 0
    return evidence[0]


def simulate(kind, body, h):
    """Walk one already fixed plan. Cacheable for the full 15-way transfer table."""
    state = FULL
    questions, answers, masks = [], [], [state]
    node = body
    while state.bit_count() > 1 and node:
        q = node[0]
        bit = int(h & q == h)
        state &= YES[q] if bit else FULL ^ YES[q]
        questions.append(q)
        answers.append(bit)
        masks.append(state)
        node = node[1 + bit] if kind == "tree" else node[1:]
    result = H[state.bit_length() - 1] if state.bit_count() == 1 else 0
    return tuple(questions), tuple(answers), tuple(masks), result


def support(qs, bits, subset, space=H):
    return tuple(h for h in space if all(
        (h | q == q) == bool(bits[i]) for i, q in enumerate(qs) if subset >> i & 1))


def leaf_audit(leaf):
    """Check all subproofs and single added triples, including false uniqueness."""
    qs, bits, sets, answer = leaf
    assert len(set(qs)) == len(qs) == len(bits) == len(sets) - 1
    full = (1 << len(qs)) - 1
    for i, candidates in enumerate(sets):
        expected = support(qs, bits, (1 << i) - 1)
        assert tuple(h for j, h in enumerate(H) if candidates >> j & 1) == expected
        assert expected
    assert answer == (expected[0] if len(expected) == 1 else 0)
    if not answer:
        return None
    enough = {s for s in range(full + 1) if support(qs, bits, s) == (answer,)}
    minimal = tuple(s for s in sorted(enough) if not any(t != s and t & s == t for t in enough))
    assert minimal and 0 not in enough
    critical = tuple(i for i in range(len(qs)) if full ^ (1 << i) not in enough)
    erase = min((full ^ s).bit_count() for s in range(full) if s not in enough)
    triples = support(qs, bits, full, TRIPLES)
    for extra in TRIPLES:
        extended = support(qs, bits, full, (*H, extra))
        assert extended == ((answer, extra) if extra in triples else (answer,))
    return minimal, critical, erase, triples


class Atlas:
    """IDs and paths determined entirely by the menu, not by sampled outcomes."""

    def __init__(self):
        self.leaves, self.plans, self.routes = [], [], []
        self.proofs = []
        self.paths, self.cards, self.freq = [], {}, {}
        self.leaf_index, self.plan_index, self.route_index = {}, {}, {}
        self.certificate = {h: world_bits(h) for h in H}
        self.recovered = {h: read_witness(bits) for h, bits in self.certificate.items()}
        assert all(self.recovered[h] == h for h in H)
        self.blind = self.register(0, (0, 0))
        for qs in permutations(H, 3):
            self.freq[qs] = self.register(0, (0, 0), kind="freq", fixed=qs)
        self.oracle = {(a, law): self.register(a, (1 - law, law)) for a in H for law in (0, 1)}
        for a in H:
            for n in (6, 8):
                for i in range(n + 1):
                    for j in range(n - i + 1):
                        c = i, j, n - i - j
                        self.cards[a, c] = self.card(a, c)
        assert len(self.leaves) < 65536 and len(self.routes) < 65536
        assert any(p and p[3] for p in self.proofs)
        self.tables = tuple(zip(*self.paths))
        self.won = [int(bool(x[3])) for x in self.leaves]
        self.price = [len(x[0]) for x in self.leaves]
        self.margin = {}
        for a in H:
            for c in (key for b, key in self.cards if a == b and sum(key) == 8):
                card = self.cards[a, c]
                for r in card["m"]:
                    for law in (0, 1):
                        self.margin[r, law] = self.mass(r, law) - self.mass(card["n"], law)

    def register(self, a, weights, budget=3, kind="tree", fixed=None):
        u, v = weights
        key = a, u, v, budget, kind, fixed
        if key in self.route_index:
            return self.route_index[key]
        assert a == 0 or gcd(u, v) == 1
        body = fixed if fixed else plan(a, u, v, budget, kind)
        if (kind, body) not in self.plan_index:
            ids = []
            for h in H:
                leaf = simulate(kind, body, h)
                if leaf not in self.leaf_index:
                    self.leaf_index[leaf] = len(self.leaves)
                    self.leaves.append(leaf)
                    self.proofs.append(leaf_audit(leaf))
                qs, bits, sets, answer = leaf
                assert len(qs) <= budget and sets[-1] >> H.index(h) & 1
                assert not answer or answer == h and all(
                    (answer & x == answer) == bool(self.certificate[h] >> x & 1) for x in WORLD)
                ids.append(self.leaf_index[leaf])
            self.plan_index[kind, body] = len(self.plans)
            self.plans.append((kind, body, ids))
        idx = self.plan_index[kind, body]
        route = len(self.routes)
        self.routes.append((a, u, v, budget, idx))
        # One uint32 in little endian encodes the registered route/leaf pair.
        self.paths.append(tuple(route | (leaf << 16) for leaf in self.plans[idx][2]))
        self.route_index[key] = route
        return route

    def mass(self, route, law):
        a = self.routes[route][0]
        w = (A, B)[law]
        return sum(w[(a & h).bit_count()] for h, p in zip(H, self.paths[route])
                   if self.won[p >> 16])

    def card(self, a, c):
        raw = odds(c)
        n = self.register(a, (1, 1))
        m = tuple(self.register(a, switch(raw, b)) for b in (0, 1))
        cond = tuple(self.register(a, conditional(raw, b)) for b in (0, 1))
        card = {"n": n, "m": m, "cond": cond}
        if sum(c) == 6:
            return card
        li = tuple(self.register(a, switch(raw, b), kind="list") for b in (0, 1))
        directed = tuple((m[b], self.register(a, conditional((1, 1), b, 40, 0)),
                          self.register(a, conditional(raw, b, 40, 0))) for b in (0, 1))
        selected = tuple((m[b], self.register(a, conditional(SELECTED, b)), cond[b])
                         if c[2] else (n, n, n) for b in (0, 1))
        n2 = self.register(a, (1, 1), 2)
        n4 = self.register(a, (1, 1), 4)
        prices = tuple((self.register(a, switch(raw, b), 2), n2,
                        self.register(a, conditional(raw, b), 2),
                        m[b], n, cond[b], n2, n2, n4) for b in (0, 1))
        # Each cell sees only its own flag and the common prior.
        points = tuple(tuple((m[b], self.register(a, conditional(raw, b, e, e)))
                             for b in (0, 1)) + ((n, n),) for e in ERRORS)
        card.update(li=li, directed=directed, selected=selected, prices=prices, points=points)
        return card

    def via(self, pairs, bit, *, history=True, metadata=True):
        if not pairs[-1]:
            return self.blind
        prior = odds(counts(pairs)) if history and metadata and bit is not None else (1, 1)
        u, v = switch(prior, bit, history=history, metadata=metadata)
        return self.route_index[pairs[-1], u, v, 3, "tree", None]

    def forecast(self, pairs, bit, *, independent, delayed, shuffled, other_prefix,
                 directed, grid, replacement):
        """One matched batch. No course key, law, noise coins or goal in this API."""
        a = pairs[-1]
        c = counts(pairs)
        info = self.cards[a, c]
        m, n = info["m"], info["n"]
        regular = m[bit]
        u, v = switch(static(pairs), bit)
        fresh = self.route_index[a, u, v, 3, "tree", None]
        freq = self.freq[frequency(pairs)]
        disabled = (self.via(pairs, None), self.via(pairs, bit, metadata=False),
                    self.via(pairs, bit, history=False))
        assert disabled == (n, n, n)
        assert other_prefix[-1] == a
        alternate = self.via(other_prefix, bit)
        renamed = tuple(map(relabel(a).__getitem__, pairs))
        transformed = self.via(renamed, bit)
        partial = pairs[:4] + (0,) + pairs[5:]
        subset = counts(partial)
        assert sum(subset) == 6 and odds(subset) == static(partial)
        revoked = self.cards[a, subset]
        no_anchor = self.via(pairs[:-1] + (0,), bit)
        restored = self.via(partial[:4] + (replacement,) + partial[5:], bit)
        assert restored == fresh == transformed == regular and no_anchor == self.blind
        assert counts(renamed) == c
        # The privileged slot at index 4 is filled by the evaluator alone.
        result = [regular, n, info["li"][bit], self.blind, None, fresh, freq,
                  *disabled, *m, m[independent], m[delayed], m[shuffled], alternate, transformed,
                  revoked["m"][bit], revoked["cond"][bit], no_anchor, restored,
                  *info["directed"][directed], *info["selected"][bit], *info["prices"][bit]]
        for row in grid:
            for cell, flag in zip(info["points"], row):
                result.extend(cell[flag])
        assert len(result) == len(METHODS)
        return result, int(renamed == pairs), int(other_prefix == pairs)

    def contents(self, chunks):
        return dict(hypotheses=H, leaves=self.leaves, plans=self.plans, routes=self.routes,
                    methods=METHODS, chunks=chunks, proofs=self.proofs, work=WORK)
