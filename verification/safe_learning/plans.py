"""One command produces the d6 witnesses, raw trajectories and certificates."""
from functools import cache
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bounds
import planner
from pack import encode, save, write_gz
from planner import FULL, H, YES


def legacy():
    """Rebuild the registered I16 no-error plans before applying protection."""
    recipes = dict(N=(1, 1), H0=(33**8, 160**8), H2=(330**8, 40**8))
    weights = {k: (33*u+160*v, 99*u+40*v, 330*u+40*v) for k, (u, v) in recipes.items()}
    weights['U'] = (1, 1, 1)
    result = {}
    for name, w in weights.items():
        @cache
        def exact(live, r):
            if live.bit_count() == 1:
                j = planner.CLASSES[live.bit_length()-1]
                # Base-16 class counts as in I16. At most 15 total.
                return (w[j] << 12) + (1 << (8-4*j)), ()
            if not r:
                return 0, ()
            best, plan = -1, ()
            for q, hit in enumerate(YES):
                y = hit & live
                if y and y != live:
                    x, left = exact(live ^ y, r-1)
                    z, right = exact(y, r-1)
                    if x + z > best:
                        best, plan = x + z, (q, left, right)
            return best, plan
        base = exact(FULL, 3)[1]
        exact.cache_clear()
        for anchor in ((0,) if name == 'U' else H):
            result[name, anchor] = planner._rename(base, anchor or 3, False)
    return result


def episode(b, mode, plan, goal, flip):
    a, d, events, repeats = FULL, 0, [], 0
    original = mode.startswith('original_')
    repeat = mode in ('repeat', 'original_repeat')

    def more():
        return len(events) < b and (original or mode == 'triple' or (a | d).bit_count() > 1)

    def ask(q):
        nonlocal a, d
        bit = int((q & goal == goal) != (len(events)+1 == flip))
        hits = YES[q] if bit else FULL ^ YES[q]
        a, d = a & hits, (a & ~hits) | (d & hits)
        events.append([q, bit, a, d])
        return bit

    if mode in ('list', 'triple'):
        for q in plan:
            if not more():
                break
            ask(q)
    else:
        p = plan
        while p and more():
            q = p[0]
            bit = ask(q)
            if repeat:
                if not more():
                    break
                repeats += 1
                if ask(q) != bit:
                    if not more():
                        break
                    repeats += 1
                    bit = ask(q)
            p = p[1 + bit]
    live = a | d
    proof = H[live.bit_length()-1] if live.bit_count() == 1 else 0
    if mode == 'triple':
        assert proof == (plan[0] if sum(e[1] for e in events) >= 2 else 0)
    return [goal, flip, events, proof, repeats]


def run(b, name, plan, mode='tree', anchor=0):
    paths = [episode(b, mode, plan, h, e) for h in H for e in range(b+1)]
    return dict(budget=b, name=name, anchor=anchor, mode=mode, plan=plan, paths=paths)


def original_trials(old):
    unique = {}
    for tree in old.values():
        unique.setdefault(encode(tree), tree)
    trials = []
    for mode, b in [('original_safe', 3), ('original_repeat', 7)]:
        for i, tree in enumerate(unique.values()):
            item = run(b, 'legacy', tree, mode, i)
            item['paths'] = [x for x in item['paths'] if x[1] <= len(x[2])]
            trials.append(item)
    return trials


def metrics(item):
    b = item['budget']
    ok = [0]*(b+1)
    lengths = [0]*(b+1)
    mass = cost = repetitions = errors = wrong = 0
    solved = set(H)
    for h, e, path, issued, r in item['paths']:
        w = 1 if e else b
        lengths[len(path)] += 1
        cost += w*len(path)
        repetitions += w*r
        if issued != h:
            solved.discard(h)
            if issued:
                wrong += 1
                errors += w
        else:
            mass += w
            ok[e] += 1
    return dict(M=mass, G=len(solved), correct=sum(ok), wrong=wrong, errors=errors,
                abstain=len(item['paths'])-sum(ok)-wrong, by_e=ok, worst=min(ok),
                lengths=lengths, cost=cost, repeats=repetitions,
                refusal_mass=30*b-mass-errors)


def legacy_summary(trials):
    out = {}
    for mode in ('original_safe', 'original_repeat'):
        subset = [x for x in trials if x['mode'] == mode]
        cases = [p for item in subset for p in item['paths']]
        out[mode] = dict(plans=len(subset), cases=len(cases), lies=sum(p[1] > 0 for p in cases),
                         issued=sum(bool(p[3]) for p in cases),
                         wrong=sum(bool(p[3]) and p[0] != p[3] for p in cases))
    return out


def catalogue():
    entries = []
    for b in (3, 4):
        for as_list in (False, True):
            mode = 'list' if as_list else 'tree'
            for g, p in planner.library(b, as_list):
                item = run(b, 'classes', p, mode, 3)
                item['utilities'] = g
                entries.append(item)
    return entries


def evidence(directory):
    directory.mkdir()
    raw = dict(library=catalogue(), runs=[])
    old = legacy()
    raw['legacy'] = original_trials(old)
    certificates = {}
    summary = dict(legacy=legacy_summary(raw['legacy']), budgets={})
    lists = bounds.all_lists()
    for b in range(3, 8):
        best_tree, proof, nodes = bounds.mean(b)
        listed = lists[b]
        chosen = planner.plan([1]*15, b) if b <= 4 else best_tree
        chosen_list = planner.fixed([1]*15, b) if b <= 4 else listed['mean_plan']
        mean = run(b, 'mean', chosen)
        m = metrics(mean)
        assert m['M'] == proof['score']
        first = run(b, 'fixed', chosen_list, 'list')
        assert metrics(first)['M'] == listed['mean']
        robust_list = run(b, 'fixed_G', listed['safe_plan'], 'list')
        assert metrics(robust_list)['G'] == listed['guaranteed']
        if m['G'] >= listed['guaranteed']:
            incumbent = chosen
        else:
            incumbent = as_tree(listed['safe_plan'])
        lower = max(m['G'], listed['guaranteed'])
        robust, cert = bounds.guarantee(b, incumbent, lower, proof['score'])
        second = run(b, 'tree_G', robust)
        assert metrics(second)['G'] == cert['lower']
        assert cert['gap'] == 0 or b > 3
        group = [mean, second, first, robust_list, run(b, 'stop', [])]
        group.extend(run(b, 'triple', [a]*3, 'triple', a) for a in H)
        for (recipe, anchor), tree in old.items():
            group.append(run(b, recipe+'safe', tree, 'tree', anchor))
            group.append(run(b, recipe+'R', tree, 'repeat', anchor))
        raw['runs'].extend(group)
        totals = {}
        for item in group:
            counters = metrics(item)
            # All relabellings have the same counts, checked individually.
            assert totals.setdefault(item['name'], counters) == counters
        summary['budgets'][str(b)] = dict(mean=proof, guaranteed=cert, methods=totals,
                                          lists={k: v for k, v in listed.items()
                                                 if k not in ('distribution', 'mean_plan', 'safe_plan')})
        certificates[str(b)] = dict(bellman=nodes, lists=listed, guaranteed=cert)
    pins = {}
    for name, value in [('plans.json.gz', raw), ('bounds.json.gz', certificates)]:
        pins[name] = write_gz(directory / name, encode(value))
    save(directory / 'plans-pins.json', pins)
    save(directory / 'plans.json', summary)


def as_tree(cols, a=FULL, d=0):
    if not cols or (a | d).bit_count() <= 1:
        return []
    no, yes = bounds.children(a, d, YES[cols[0]])
    return [cols[0], as_tree(cols[1:], *no), as_tree(cols[1:], *yes)]


if __name__ == '__main__':
    if len(sys.argv) != 2 or not __debug__:
        raise SystemExit('usage: plans.py NEW_DIRECTORY (assertions required)')
    evidence(Path(sys.argv[1]))
