"""Second implementation. No imports from the planner, search or stream writer."""
from collections import Counter
import copy
from functools import cache, lru_cache
import gzip
from hashlib import sha256
from itertools import combinations, permutations
import json
from math import comb
from pathlib import Path
import sys


PAIRS = sorted((1 << j) | (1 << i) for i in range(6) for j in range(i))
BITS = (1 << 15) - 1
QUERIES = range(64)


def answer(h, q):
    return int(h | q == q)


def canonical(obj):
    return (json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                       allow_nan=False) + '\n').encode()


def read(data):
    value = json.loads(data)
    assert canonical(value) == data
    return value


def validate_spec(tree, left):
    assert isinstance(tree, list)
    if tree:
        assert len(tree) == 3 and left > 0
        q, a, b = tree
        assert type(q) is int and q in QUERIES
        validate_spec(a, left-1)
        validate_spec(b, left-1)


@lru_cache(maxsize=60000)
def support(qs, bits):
    # Reconsider every pair from the entire observed prefix, not its parent.
    a = d = 0
    for i, h in enumerate(PAIRS):
        count = sum(answer(h, q) != y for q, y in zip(qs, bits))
        if count == 0:
            a |= 1 << i
        if count == 1:
            d |= 1 << i
    return a, d


def replay(item, stats):
    mode, b, p = item['mode'], item['budget'], item['plan']
    legacy = mode in ('original_safe', 'original_repeat')
    repeats = mode in ('original_repeat', 'repeat')
    seq = mode in ('list', 'triple')
    assert mode in ('tree', 'repeat', 'list', 'triple', 'original_safe', 'original_repeat')
    if seq:
        assert all(type(q) is int and q in QUERIES for q in p)
        if mode == 'triple':
            assert item['anchor'] in PAIRS and p == [item['anchor']]*3
        else:
            assert len(p) == b
    else:
        validate_spec(p, 3 if repeats or legacy else b)
    expected = {}

    def visit(t, qs, ys, trail, votes, paid, possible):
        depth = len(qs)
        assert not votes or repeats
        if (depth == b or not t or
                (not legacy and mode != 'triple' and possible.bit_count() <= 1)):
            stats['leaves'] += 1
            if not possible:
                stats['impossible'] += 1
                return
            issued = PAIRS[possible.bit_length()-1] if possible.bit_count() == 1 else 0
            if mode == 'triple':
                assert issued == (p[0] if sum(ys) >= 2 else 0)
            for i, h in enumerate(PAIRS):
                if possible & (1 << i):
                    errors = [j+1 for j, q in enumerate(qs) if answer(h, q) != ys[j]]
                    assert len(errors) <= 1
                    indices = errors or ([0] if legacy else [0, *range(depth+1, b+1)])
                    for e in indices:
                        assert (h, e) not in expected
                        expected[h, e] = [h, e, trail, issued, paid]
            return
        q = t[0]
        for y in (0, 1):
            questions, bits = qs+(q,), ys+(y,)
            a, d = support(questions, bits)
            next_votes, extra = (), 0
            if seq:
                branch = t[1:]
            elif repeats:
                extra = int(bool(votes))
                poll = votes + (y,)
                if max(poll.count(0), poll.count(1)) == 2:
                    branch = t[1 + int(sum(poll) == 2)]
                else:
                    branch, next_votes = t, poll
            else:
                branch = t[1+y]
            visit(branch, questions, bits, trail+[[q, y, a, d]], next_votes, paid+extra, a | d)

    visit(p, (), (), [], (), 0, BITS)
    assert item['paths'] == [expected[k] for k in sorted(expected)]
    if not legacy:
        assert len(expected) == 15*(b+1)
    else:
        for h in PAIRS:
            assert sorted(e for k, e in expected if k == h) == list(range(len(expected[h, 0][2])+1))
    by_e, length = [0]*(b+1), [0]*(b+1)
    saved = Counter()
    classes = [0]*3
    calls = duplicate = issued = utility = 0
    for h, e, log, chosen, paid in item['paths']:
        stats['cases'] += 1
        stats['bits'] += len(log)
        w = b if not e else 1
        length[len(log)] += 1
        calls += w*len(log)
        duplicate += w*paid
        if not chosen:
            continue
        assert chosen == h
        unseen = set(QUERIES) - {q for q, *_ in log}
        for world in QUERIES:
            assert answer(h, world) == int((chosen & world) == chosen)
        stats['issued'] += 1
        stats['worlds'] += len(QUERIES)
        stats['unseen'] += len(unseen)
        saved[h] += 1
        by_e[e] += 1
        issued += 1
        utility += w
        classes[(h & 3).bit_count()] += w
    if 'utilities' in item:
        assert classes == item['utilities']
    return dict(correct=issued, wrong=0, errors=0, M=utility, G=sum(v == b+1 for v in saved.values()),
                abstain=len(expected)-issued, lengths=length, cost=calls, repeats=duplicate,
                by_e=by_e, worst=min(by_e), refusal_mass=30*b-utility)


def negative(raw):
    base = next(x for x in raw['runs'] if x['name'] == 'mean' and x['budget'] == 3)
    for problem in range(4):
        item = copy.deepcopy(base)
        path = next(x for x in item['paths'] if x[3])
        if problem == 0:
            path[2][0][2] = 0
        elif problem == 1:
            path[3] = next(h for h in PAIRS if h != path[3])
        elif problem == 2:
            path[2] += [path[2][-1]] * 3
        else:
            item['plan'][1] = []
        try:
            replay(item, Counter())
        except AssertionError:
            continue
        raise AssertionError('mutant accepted')


def check_runs(raw, summary):
    names = {name: ('list' if name.startswith('fixed') else 'tree', [0])
             for name in ('mean', 'tree_G', 'fixed', 'fixed_G', 'stop')}
    names['triple'] = 'triple', PAIRS
    for base in ('H0', 'H2', 'N', 'U'):
        for suffix, mode in [('R', 'repeat'), ('safe', 'tree')]:
            names[base+suffix] = mode, ([0] if base == 'U' else PAIRS)
    required = {(b, name, a, kind) for b in range(3, 8)
                for name, (kind, anchors) in names.items() for a in anchors}
    stats = Counter()
    controls = {}
    for item in raw['runs']:
        b, name, a, mode = (item[k] for k in ('budget', 'name', 'anchor', 'mode'))
        required.remove((b, name, a, mode))
        if name.endswith(('safe', 'R')):
            key = name.removesuffix('safe').removesuffix('R'), a
            assert controls.setdefault(key, item['plan']) == item['plan']
        if name == 'stop':
            assert item['plan'] == []
        assert replay(item, stats) == summary['budgets'][str(b)]['methods'][name]
    assert not required
    independent = Counter()
    for item in raw['library']:
        assert item['name'] == 'classes'
        result = replay(item, independent)
        assert result['M'] == sum(item['utilities'])
    unique = {canonical(t) for t in controls.values()}
    old = Counter()
    for mode, b in [('original_safe', 3), ('original_repeat', 7)]:
        trials = [t for t in raw['legacy'] if t['mode'] == mode]
        assert len(trials) == len(unique) and {canonical(t['plan']) for t in trials} == unique
        for t in trials:
            assert t['budget'] == b
            replay(t, old)
        paths = [p for t in trials for p in t['paths']]
        assert summary['legacy'][mode] == dict(plans=len(unique), cases=len(paths),
            issued=sum(p[3] != 0 for p in paths), lies=sum(p[1] > 0 for p in paths), wrong=0)
    assert len(raw['legacy']) == 2*len(unique)
    negative(raw)
    return dict(runs=stats, library=independent, legacy=old, rejected_mutants=4)


def direct_three():
    """Enumerate all 64 choices after every observed prefix. No renaming."""
    @cache
    def solve(left, distances):
        if len(distances) < 2:
            return (3+left if distances[0][1] == 0 else 1) if distances else 0
        if not left:
            return 0
        best = 0
        for q in QUERIES:
            no, yes = [], []
            for h, d in distances:
                if answer(h, q):
                    yes.append((h, d))
                    if not d:
                        no.append((h, 1))
                else:
                    no.append((h, d))
                    if not d:
                        yes.append((h, 1))
            best = max(best, solve(left-1, tuple(no)) + solve(left-1, tuple(yes)))
        return best
    score = solve(3, tuple((h, 0) for h in PAIRS))
    n = solve.cache_info().currsize
    solve.cache_clear()
    return score, n

# The verification code maps vertices first, then whole subsets of edges.
def mapping(order):
    return tuple(sum(1 << order[j] for j in range(6) if q >> j & 1) for q in QUERIES)


TRANSFORMS = tuple(mapping(perm) for perm in permutations(range(6)))
INDICES = tuple(range(len(TRANSFORMS)))
SPLITS = tuple((sum(1 << j for j, h in enumerate(PAIRS) if not answer(h, q)),
                sum(1 << j for j, h in enumerate(PAIRS) if answer(h, q))) for q in QUERIES)


@cache
def images(block):
    occupied = [h for j, h in enumerate(PAIRS) if block >> j & 1]
    return tuple(sum(1 << PAIRS.index(p[h]) for h in occupied) for p in TRANSFORMS)


@lru_cache(maxsize=60000)
def minimal(s, indices):
    if s in (0, BITS):
        return s, indices
    x, y, z = images(s & 31), images(s & 992), images(s & 31744)
    v = min(x[i] + y[i] + z[i] for i in indices)
    return v, tuple(i for i in indices if x[i]+y[i]+z[i] == v)


@lru_cache(maxsize=140000)
def reduce_pair(a, d):
    x, ids = minimal(a, INDICES)
    y, ids = minimal(d, ids)
    return x, y, ids


def orbit_populations():
    # Burnside on multisets. A fixed multiset has constant multiplicity on
    # every cycle of question masks, including the sole constant representative.
    population = [0]*8
    for p in TRANSFORMS:
        unseen = {m for m in QUERIES if m.bit_count() in (0, 2, 3, 4, 5)}
        coeff = [1] + [0]*7
        while unseen:
            first = q = min(unseen)
            step = 0
            while q in unseen:
                unseen.remove(q)
                step += 1
                q = p[q]
            assert first == q
            for b in range(step, 8):
                coeff[b] += coeff[b-step]
        for b in range(8):
            population[b] += coeff[b]
    assert all(v % 720 == 0 for v in population)
    return [v//720 for v in population]


def verify_dp(rows, b):
    # Rebuild the recurrence, including all 64 choices. Check that the proof
    # is closed under both branches and contains no unvisited states.
    values = {(r, a, d): m for r, a, d, m in rows}
    assert len(values) == len(rows)
    seen = set()

    def verify(r, a, d):
        a, d, _ = reduce_pair(a, d)
        key = r, a, d
        value = values[key]
        if key in seen:
            return value
        seen.add(key)
        if a+d == 0 or (a+d).bit_count() == 1:
            assert value == (b+r if a else int(d > 0))
        elif r == 0 or (r == 1 and a.bit_count() > 1):
            assert value == 0
        else:
            assert value == max(
                verify(r-1, a & u, (d & u) + (a & v)) +
                verify(r-1, a & v, (d & v) + (a & u))
                for u, v in SPLITS)
        return value

    result = verify(b, BITS, 0)
    assert seen == values.keys()
    return result


def exclude_larger_set(b, limit):
    """Use only the string count and a full search at the next cardinality."""
    @cache
    def possible(r, a, d, required):
        for split in SPLITS:
            for agree in split:
                x = a & agree
                y = (d & agree) | (a - x)
                k = required & (x | y)
                if not k or (x | y).bit_count() == 1:
                    continue
                need = r * (x & k).bit_count() + (y & k).bit_count()
                need += r if x & ~k else int(bool(y & ~k))
                if not (r-1) or need > 2**(r-1):
                    break
                x, y, ids = reduce_pair(x, y)
                k, _ = minimal(k, ids)
                if not possible(r-1, x, y, k):
                    break
            else:
                return True
        return False

    count = 0
    for selected in combinations(range(15), limit+1):
        k = sum(1 << j for j in selected)
        rep, _ = minimal(k, INDICES)
        assert not possible(b, BITS, 0, rep)
        count += 1
    assert count == comb(15, limit+1)
    n = possible.cache_info().currsize
    possible.cache_clear()
    return count, n



def check_small_lists(b, published):
    """No orbit reduction. Count words belonging to exactly one decoding ball."""
    masks = [q for q in QUERIES if q == 0 or q.bit_count() in (2, 3, 4, 5)]
    columns = {q: tuple(answer(h, q) for h in PAIRS) for q in masks}
    balls = [sum(1 << (code ^ e) for e in [0] + [1 << i for i in range(b)])
             for code in range(1 << b)]
    result = Counter()

    def extend(codes, start, depth):
        if depth:
            for j in range(start, len(masks)):
                col = columns[masks[j]]
                extend(tuple(2*x+y for x, y in zip(codes, col)), j, depth-1)
            return
        centers = seen = conflict = 0
        for code in codes:
            centers |= 1 << code
            conflict |= seen & balls[code]
            seen |= balls[code]
        clean = seen ^ conflict
        m = clean.bit_count() + (b-1)*(clean & centers).bit_count()
        g = sum(not conflict & balls[code] for code in codes)
        result[m, g] += 1

    extend((0,)*15, 0, b)
    assert [[m, g, n] for (m, g), n in sorted(result.items())] == published


def verify_bounds(bounds, summary):
    proof = {}
    n = orbit_populations()
    v, states = direct_three()
    for b in range(3, 8):
        record = bounds[str(b)]
        row = summary['budgets'][str(b)]
        methods = row['methods']
        m = verify_dp(record['bellman'], b)
        assert m == row['mean']['score'] == methods['mean']['M']
        assert len(record['bellman']) == row['mean']['states']
        assert m <= row['mean']['unrestricted']
        g = record['guaranteed']
        assert g == row['guaranteed'] and g['gap'] == 0
        assert g['upper'] == g['lower'] == methods['tree_G']['G']
        assert g['upper'] <= g['unrestricted']
        if b == 3:
            assert m == v
            # Every guaranteed pair must be separated even from an optional pair.
            assert g['lower'] == 1 and 2**b < 3*(b+1)
        sets, tests = exclude_larger_set(b, g['lower'])
        fixed = record['lists']
        if b <= 4:
            check_small_lists(b, fixed['distribution'])
        assert row['lists']['orbits'] == fixed['orbits'] == n[b]
        assert row['lists']['total'] == fixed['total'] == comb(56+b, b)
        assert sum(count for _, _, count in fixed['distribution']) == fixed['total']
        assert max(t[0] for t in fixed['distribution']) == fixed['mean'] == methods['fixed']['M']
        assert max(t[1] for t in fixed['distribution']) == fixed['guaranteed'] == methods['fixed_G']['G']
        for field in ('mean_plan', 'safe_plan'):
            test = dict(budget=b, mode='list', plan=fixed[field], anchor=0)
            rows = []
            for h in PAIRS:
                patterns = {other: tuple(answer(other, q) for q in test['plan']) for other in PAIRS}
                successes = 0
                for e in range(b+1):
                    data = [v ^ int(i == e) for i, v in enumerate(patterns[h], 1)]
                    if all(other == h or sum(a != c for a, c in zip(code, data)) >= 2
                           for other, code in patterns.items()):
                        successes += 1 if e else b
                rows.append(successes)
            if field == 'mean_plan':
                assert sum(rows) == fixed['mean']
            else:
                assert sum(rows) == methods['fixed_G']['M']
                assert rows.count(2*b) == fixed['guaranteed']
        proof[b] = dict(M=m, G=g['upper'], list_orbits=n[b], excluded_sets=sets, queries=tests)
    return dict(budgets=proof, direct_three_states=states)


def check(folder):
    pins = read((folder / 'plans-pins.json').read_bytes())
    summary = read((folder / 'plans.json').read_bytes())
    data = {}
    assert set(pins) == {'plans.json.gz', 'bounds.json.gz'}
    for name, pin in pins.items():
        blob = (folder / name).read_bytes()
        raw = gzip.decompress(blob)
        assert pin == dict(name=name, bytes=len(blob), raw_bytes=len(raw),
                           sha256=sha256(blob).hexdigest(), raw_sha256=sha256(raw).hexdigest())
        data[name] = read(raw)
    audit = check_runs(data['plans.json.gz'], summary)
    audit['certificate'] = verify_bounds(data['bounds.json.gz'], summary)
    return audit


if __name__ == '__main__':
    if len(sys.argv) != 2 or not __debug__:
        raise SystemExit('usage: check_plans.py DIRECTORY (assertions required)')
    sys.stdout.buffer.write(canonical(check(Path(sys.argv[1]))))
