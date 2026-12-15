"""Exact finite decision problems. No prior may discard a possible rule implicitly."""
from functools import cache
from itertools import combinations, permutations


def rules(d, k):
    return tuple(x for x in range(1 << d) if x.bit_count() == k)


def probabilities(support, anchor, law):
    def weight(h):
        if law == "uniform":
            return 1
        if law == "repeat":
            return 10 if h == anchor else 1
        if law == "partial":
            return 3 if h & anchor else 1
        if law == "related":
            return 10 if h == anchor else 3 if h & anchor else 1
        if law == "shift":
            return 1 if h & anchor else 4
        if law == "soft":
            return 4 if h & 1 else 1
        raise ValueError(law)
    return {h: weight(h) for h in support}


def queries(d, k, menu):
    if menu == "all":
        return tuple(range(1 << d))
    return rules(d, {"drop": d-1, "test": k}[menu])


class Exact:
    """One unit of objective is one unit of prior mass, all arithmetic is integral."""

    def __init__(self, weights, worlds, guess=False):
        self.items = tuple(sorted(weights))
        self.w = tuple(weights[h] for h in self.items)
        if not self.w or any(type(v) is not int or v <= 0 for v in self.w):
            raise ValueError("nonpositive or empty support")
        self.all = (1 << len(self.w)) - 1
        self.guess = guess
        self.columns = {}
        # Identical or reversed tests give the same partition. Retain the first.
        seen = {0, self.all}
        self.work = dict(columns=0, splits=0, plans=0, states=0)
        for q in worlds:
            bits = sum(1 << i for i, h in enumerate(self.items) if h & q == h)
            self.work["columns"] += len(self.items)
            if bits not in seen:
                self.columns[q] = bits
                seen.update((bits, self.all ^ bits))
        self.mass = cache(self._mass)
        self.value = cache(self._value)

    def _mass(self, group):
        return sum(w for i, w in enumerate(self.w) if group >> i & 1)

    def _value(self, group):
        if self.guess:
            return max(w for i, w in enumerate(self.w) if group >> i & 1)
        return self.mass(group) if group.bit_count() == 1 else 0

    def adaptive(self, budget):
        @cache
        def visit(group, left):
            self.work["states"] += 1
            if left == 0 or group.bit_count() == 1:
                return self.value(group), 0, None
            answer = None
            seen = set()
            for q, bits in self.columns.items():
                self.work["splits"] += 1
                yes = group & bits
                no = group ^ yes
                if not yes or not no or yes in seen:
                    continue
                seen.update((yes, no))
                a, b = visit(no, left-1), visit(yes, left-1)
                candidate = (a[0]+b[0], a[1]+b[1]+self.mass(group), [q, a[2], b[2]])
                if answer is None or (candidate[0], -candidate[1]) > (answer[0], -answer[1]):
                    answer = candidate
            return answer or (self.value(group), 0, None)

        result = visit(self.all, budget)
        visit.cache_clear()
        return self.result(*result)

    def fixed(self, budget):
        @cache
        def partition(plan):
            if not plan:
                return (self.all,)
            groups = []
            bits = self.columns[plan[-1]]
            for parent in partition(plan[:-1]):
                self.work["splits"] += 1
                yes = parent & bits
                if yes:
                    groups.append(yes)
                if parent != yes:
                    groups.append(parent ^ yes)
            return tuple(groups)

        @cache
        def remaining(plan):
            return sum(self.mass(g) for g in partition(plan) if g.bit_count() > 1)

        # A longer fixed plan cannot decrease either endpoint. Order breaks ties
        # on expected cost, allowing a stop once a singleton is reached.
        best = -1
        winners = []
        size = min(budget, len(self.columns))
        for plan in combinations(self.columns, size):
            self.work["plans"] += 1
            score = sum(self.value(g) for g in partition(plan))
            if score > best:
                best, winners = score, []
            if score == best:
                winners.append(plan)
        price, order = min((sum(remaining(tuple(sorted(p[:i]))) for i in range(size)), p)
                           for plan in winners for p in permutations(plan))
        partition.cache_clear()
        remaining.cache_clear()
        return self.result(best, price, list(order))

    def result(self, value, cost, plan):
        return dict(value=value, cost=cost, plan=plan, work=self.work.copy())


def solve(weights, worlds, budget, adaptive, guess=False):
    problem = Exact(weights, worlds, guess)
    result = problem.adaptive(budget) if adaptive else problem.fixed(budget)
    problem.mass.cache_clear()
    problem.value.cache_clear()
    return result
