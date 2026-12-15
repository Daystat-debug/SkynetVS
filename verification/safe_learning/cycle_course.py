"""Synthetic I14 teacher and pricing channels. No strategy imports."""
from collections import Counter
from hashlib import sha256
from itertools import count, permutations
from struct import unpack

H = tuple(x for x in range(64) if x.bit_count() == 2)
WEIGHTS = ((1, 3, 10), (4, 1, 1))
KERNEL = tuple({a: tuple(h for h in H for _ in range(w[(a & h).bit_count()])) for a in H}
               for w in WEIGHTS)
NAMES = tuple({h: sum(1 << p[j] for j in range(6) if h & (1 << j)) for h in H}
              for p in permutations(range(6)))
MAIN = ("S", "F", "return", "drift", "conflict", "revoke")
STRESS = ("repeat", "two", "dependent", "switch")
NEXT = dict(zip(H, H[1:] + H[:1]))
EVENTS = ("same", "change", "rename", "context", "fact", "withdraw", "dispute", None)


def words(name, stream):
    base = f"{name}/{stream}/".encode("ascii")
    for block in count():
        yield from unpack(">16H", sha256(base + str(block).encode("ascii")).digest())


def uniform(source, n):
    limit = 65536 - 65536 % n
    while (value := next(source)) >= limit:
        pass
    return value % n


def draws(name, tag, n, size=16):
    source = words(name, tag)
    return [uniform(source, n) for _ in range(size)]


def course(group, i, dev=False):
    """Only the simulator can see this row. Selection gets a separate projection."""
    kind = "stress" if group in STRESS else "sharp" if group == "sharp" else "cycle"
    name = f"safe-learning.{'dev' if dev else kind}.v1/20261215/{i}"
    coins = draws(name, "errors", 24)
    prefix = words(name, "prefix")
    pairs = [H[uniform(prefix, len(H))]]
    if group == "sharp":
        laws = draws(name, "law", 2)
        for bit in laws:
            pairs.append(NEXT[pairs[-1]] if bit else pairs[-1])
        return pairs, laws, [], coins, []

    z = uniform(words(name, "law"), 2)
    for _ in range(8):
        choices = KERNEL[z][pairs[-1]]
        pairs.append(choices[uniform(prefix, len(choices))])
    modes = draws(name, "modes", 30)
    laws = [z]
    for t, u in enumerate(modes, 1):
        changed = (group in ("F", "conflict")
                   or (group in ("return", "revoke") and t <= 8)
                   or (group == "drift" and u >= 2 * (16 - t)))
        laws.append(z ^ changed)
    events = draws(name, "events", 8)
    for v, law in zip(draws(name, "goals", 1320), laws[1:], strict=True):
        choices = KERNEL[law][pairs[-1]]
        pairs.append(choices[v * len(choices) // 1320])
    names = NAMES[uniform(words(name, "names"), 720)]
    pairs = [names[h] for h in pairs]
    other = []
    if group in STRESS:
        for h, k in zip(pairs[9:], draws(name, "other", 14), strict=True):
            other.append([g for g in H if g != h][k])
    return pairs, laws, events, coins, other


def read(channel, laws, events, t):
    """Called after payment only. Never return the evaluator's source label."""
    if channel == "sharp":
        return laws[t]
    if channel == "empty":
        return None
    bit = laws[t] ^ laws[t + 1]
    if channel == "ideal":
        return bit
    assert channel == "dialogue"
    event = events[t]
    return EVENTS[event ^ bit if event < 2 else event]


def position(coin, budget):
    return 0 if coin < 12 else 1 + (coin - 12) * budget // 12


def check_tables():
    assert len(set(tuple(row.values()) for row in NAMES)) == 720
    for row in NAMES:
        assert set(row.values()) == set(H)
        for a in H:
            for h in H:
                assert (a & h).bit_count() == (row[a] & row[h]).bit_count()
    for z, table in enumerate(KERNEL):
        for a in H:
            order = table[a]
            assert order == tuple(sorted(order))
            assert len(order) == (40, 33)[z]
            count_h = Counter(order[v * len(order) // 1320] for v in range(1320))
            assert count_h == {h: WEIGHTS[z][(a & h).bit_count()] * (33, 40)[z] for h in H}
    for n in (2, 8, 14, 15, 24, 30, 33, 40, 720, 1320):
        edge = 65536 - 65536 % n
        assert uniform(iter([edge - 1]), n) == n - 1
        if edge < 65536:
            assert uniform(iter([edge, 65535, 0]), n) == 0
    for b in (3, 4):
        assert Counter(position(e, b) for e in range(24)) == {
            k: 12 // b if k else 12 for k in range(b + 1)}
    for old in (0, 1):
        for now in (0, 1):
            honest = read("dialogue", (old, now), (0,), 0)
            false = read("dialogue", (old, 1 - now), (1,), 0)
            assert honest == false == EVENTS[old ^ now]
