"""I16 open teacher. See docs/desktop/memory42/truth-protocol.md.

Only the teacher receives sample(). No imports of strategy or evaluation code.
Run this module directly to audit the generator and hash all assigned rows.
"""
from collections import Counter
from hashlib import sha256
from itertools import count, permutations
import json
from struct import unpack
import sys


N = 131072
H = tuple(x for x in range(64) if x.bit_count() == 2)
WEIGHTS = ((1, 3, 10), (4, 1, 1), (1, 3, 3))
Z = (40, 33, 33)
KERNEL = tuple({
    a: tuple(h for h in H for _ in range(w[(a & h).bit_count()])) for a in H
} for w in WEIGHTS)
NAMES = tuple({
    h: sum(1 << p[j] for j in range(6) if h & (1 << j)) for h in H
} for p in permutations(range(6)))


def words(course, stream):
    """Separate, lazily read sequences of unsigned big-endian words."""
    base = f"{course}/{stream}/".encode("ascii")
    for block in count():
        digest = sha256(base + str(block).encode("ascii")).digest()
        yield from unpack(">16H", digest)


def uniform(source, n):
    if not 1 <= n <= 65536:
        raise ValueError("invalid range")
    limit = 65536 - 65536 % n
    while (value := next(source)) >= limit:
        pass
    return value % n


def draw(course, stream, n):
    return uniform(words(course, stream), n)


def _walk(source, old, anchor):
    path = [anchor]
    for _ in range(8):
        path.append(KERNEL[old][path[-1]][uniform(source, Z[old])])
    return tuple(path)


def prefix(course, old):
    source = words(course, "prefix")
    return _walk(source, old, H[uniform(source, 15)])


def _course(group, index):
    if group not in ("S", "R", "F") or type(index) is not int or not 0 <= index < N:
        raise ValueError("unassigned course")
    return f"i16.truth.v1/20261215/{group}/{index}"


def alternate(group, index, anchor):
    """Conditional independent history in the supplied, already renamed axes."""
    if type(anchor) is not int or anchor not in H:
        raise ValueError("invalid anchor")
    course = _course(group, index)
    return _walk(words(course, "alt-prefix"), draw(course, "alt-law", 2), anchor)[::-1]


def signal(old, new, noise):
    return int((old != new) != (noise < 20))


def _lesson(raw, names, old, new, noise, cover, goal_words):
    pairs = tuple(map(names.__getitem__, raw))
    visible = pairs, signal(old, new, noise)
    # First request to the goal stream is strictly after constructing visible.
    ticket = uniform(goal_words, Z[new])
    goal = names[KERNEL[new][raw[-1]][ticket]]
    return visible, (pairs, old, new, noise, cover, goal)


def sample(group, index):
    """Teacher-only row. The registered forecast receives only pairs and a bit."""
    course = _course(group, index)
    old = draw(course, "law", 2)
    new = draw(course, "redraw", 2) if group == "R" else old ^ int(group == "F")
    raw = prefix(course, old)
    names = NAMES[draw(course, "names", 720)]
    noise = draw(course, "noise", 100)
    cover = draw(course, "cover", 100)
    return _lesson(raw, names, old, new, noise, cover, words(course, "goal"))[1]


def _audit_tables():
    assert len(H) == 15 and len(set(tuple(p.values()) for p in NAMES)) == 720
    for p in NAMES:
        assert set(p.values()) == set(H)
        assert all((a & b).bit_count() == (p[a] & p[b]).bit_count() for a in H for b in H)
    for k, w in enumerate(WEIGHTS):
        for a in H:
            row = KERNEL[k][a]
            assert len(row) == Z[k] and tuple(sorted(row)) == row
            assert Counter(row) == {h: w[(a & h).bit_count()] for h in H}
            assert all(row.count(h) == KERNEL[k][h].count(a) for h in H)
    for n in (1, 2, 15, 30, 33, 40, 100, 720, 1320, 65536):
        limit = (65536 // n) * n
        assert uniform(iter([limit - 1]), n) == n - 1
        if limit < 65536:
            assert uniform(iter([limit, 65535, 0]), n) == 0
    source = words("a", "b")
    octets = b"".join(sha256(b"a/b/" + i).digest() for i in (b"0", b"1"))
    assert [next(source) for _ in range(32)] == [
        int.from_bytes(octets[j:j + 2], "big") for j in range(0, 64, 2)
    ]


def _audit_channel():
    """Exhaust all laws, anchors, accepted tickets and both channel axes."""
    trials = errors = 0
    for old in (0, 1):
        for new in (0, 1):
            for i, anchor in enumerate(H):
                raw = H[:8] + (anchor,)
                names = NAMES[43 * i]
                pairs = tuple(names[h] for h in raw)
                for ticket, h in enumerate(KERNEL[new][anchor]):
                    flips = 0
                    for coin in range(100):
                        visible, row = _lesson(raw, names, old, new, coin, 0, iter([ticket]))
                        bit = (old ^ new) ^ int(coin < 20)
                        assert visible == (pairs, bit)
                        assert row == (pairs, old, new, coin, 0, names[h])
                        flips += visible[1] != (old ^ new)
                        covered, other = _lesson(raw, names, old, new, 0, coin, iter([ticket]))
                        assert covered == (pairs, 1 - (old ^ new))
                        assert other == (pairs, old, new, 0, coin, names[h])
                    assert flips == 20
                    trials += 100
                    errors += flips
    return dict(noise_cases=trials, cover_cases=trials, flips=errors, tickets=trials // 100)


def _audit_group(group):
    # The assignment key is the stream name, not the sampled sequence.
    assigned = set()
    changed = flips = 0
    digest, alt_digest = sha256(), sha256()
    for i in range(N):
        name = _course(group, i)
        assert name == f"i16.truth.v1/20261215/{group}/{i}"
        assigned.add(name)
        pairs, old, new, noise, cover, goal = sample(group, i)
        alt = alternate(group, i, pairs[-1])
        assert len(pairs) == len(alt) == 9 and pairs[-1] == alt[-1]
        assert all(h in H for h in (*pairs, *alt, goal))
        assert old in (0, 1) and new in (0, 1) and 0 <= noise < 100 and 0 <= cover < 100
        assert group == "R" or (old != new) == (group == "F")
        changed += old != new
        flips += noise < 20
        digest.update(bytes((*pairs, old, new, noise, cover, goal)))
        alt_digest.update(bytes(alt))
    assert len(assigned) == N
    return dict(assigned=N, changes=changed, flips=flips, sha256_14B=digest.hexdigest(),
                sha256_alternate_9B=alt_digest.hexdigest())


def audit():
    if not __debug__:
        raise RuntimeError("run checks without -O")
    _audit_tables()
    return dict(schema="i16.truth.v1", hypotheses=len(H), permutations=len(NAMES),
                channel=_audit_channel(), groups={g: _audit_group(g) for g in ("S", "R", "F")})


if __name__ == "__main__":
    sys.stdout.buffer.write((json.dumps(audit(), sort_keys=True, indent=2) + "\n").encode("ascii"))
