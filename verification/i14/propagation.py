"""Independent direct propagation for the public two-law prefix control."""
from collections import defaultdict
from fractions import Fraction
from itertools import combinations


def joint(d, n):
    """Return P(counts, next pair | current pair = 3) after n transitions."""
    if d not in (5, 6) or type(n) is not int or n < 0:
        raise ValueError("invalid prefix parameters")
    pairs = [a + b for a, b in combinations([1 << i for i in range(d)], 2)]
    mass = {}
    anchor_mass = Fraction()
    for weights in ((1, 3, 10), (4, 1, 1)):
        # A law persists throughout the course. Keep its prior mass here.
        level = {(x, (0, 0, 0)): Fraction(1, 2 * len(pairs)) for x in pairs}
        kernel = {}
        for x in pairs:
            row = [(y, (x & y).bit_count()) for y in pairs]
            norm = sum(weights[i] for _, i in row)
            kernel[x] = [(y, i, Fraction(weights[i], norm)) for y, i in row]
        for _ in range(n):
            after = defaultdict(Fraction)
            for (x, counts), weight in level.items():
                for y, i, probability in kernel[x]:
                    updated = list(counts)
                    updated[i] += 1
                    after[y, tuple(updated)] += weight * probability
            level = after
        if sum(level.values()) != Fraction(1, 2):
            raise ArithmeticError("lost course mass")
        for (x, counts), weight in level.items():
            if x != 3:
                continue
            anchor_mass += weight
            if counts not in mass:
                mass[counts] = dict.fromkeys(pairs, Fraction())
            for y, _, probability in kernel[x]:
                mass[counts][y] += weight * probability

    if anchor_mass != Fraction(1, len(pairs)):
        raise ArithmeticError("unexpected marginal for pair 3")
    for row in mass.values():
        for y in row:
            row[y] /= anchor_mass
    if sum(sum(row.values()) for row in mass.values()) != 1:
        raise ArithmeticError("lost conditional mass")
    return mass
