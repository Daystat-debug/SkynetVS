"""Independent finite model checker. No import from the learner or its guards."""
from collections import defaultdict
from graphlib import TopologicalSorter, CycleError
from itertools import product


def flip(atom):
    return ("+" if atom[0] == "-" else "-", *atom[1:])


def signature(atom):
    return (atom[1], *(x.lstrip("?").split(":")[0] for x in atom[2:]))


def conditions(tree):
    return [*tree["body"], *([flip(tree["unless"])] if tree["unless"] else [])]


def instances(tree, universe):
    """Enumerate assignments even when a type has several named individuals."""
    atoms = [tree["head"], *conditions(tree)]
    variables = sorted({v for a in atoms for v in a[2:]})
    names = {x for a in universe for x in a[2:]}
    choices = [sorted(x for x in names if x.split(":")[0] == v[1:]) for v in variables]
    for values in product(*choices):
        binding = dict(zip(variables, values, strict=True))
        yield [(a[0], a[1], *(binding[v] for v in a[2:])) for a in atoms]


def audit(rows, question):
    q = question
    refused = set(map(tuple, q["retract"]))
    witnesses, versions = {}, {}
    for i, row in enumerate(rows[:q["at"]]):
        if any(row[k] != q[k] for k in ("source", "period")):
            continue
        intact = True
        for kind, sample in row["samples"].items():
            if (i, kind) in refused:
                intact = False
            elif sample:
                world = set(map(tuple, sample))
                if not world.intersection(map(flip, world)):
                    witnesses[i, kind] = world
        if intact and i not in q["withdraw"] and row["usable"]:
            versions[i] = row["tree"]

    blocked, admitted, facts = {}, [], defaultdict(set)
    rules = defaultdict(list)
    graph = TopologicalSorter()
    for i, tree in versions.items():
        head = tree["head"]
        if not tree["body"]:
            facts[tuple(head)].add(frozenset([i]))
        else:
            reasons = []
            for key, world in sorted(witnesses.items()):
                if any(flip(h) in world and world.issuperset(body)
                       for h, *body in instances(tree, world)):
                    reasons.append(list(key))
            if reasons:
                blocked[str(i)] = reasons
                continue
            graph.add(signature(head), *map(signature, conditions(tree)))
            rules[signature(head)].append((i, tree))
        admitted.append(i)

    result = dict(admitted=admitted, blocked=blocked, answer=None, supports={"+": [], "-": []})
    goal = q["goal"]
    if goal is None or q["context"] is None:
        return result
    for atom in q["context"]:
        facts[tuple(atom)].add(frozenset())
    universe = [*facts, goal]
    try:
        # Saturate in dependency order. Both signs are complete before use.
        for sig in graph.static_order():
            for i, rule in rules[sig]:
                for conclusion, *needs in instances(rule, universe):
                    if any(facts.get(flip(a)) for a in needs):
                        continue
                    for branch in product(*(facts.get(a, ()) for a in needs)):
                        facts[conclusion].add(frozenset([i]).union(*branch))
    except CycleError:
        return result
    for sign in "+-":
        result["supports"][sign] = sorted(sorted(s) for s in facts[(sign, *goal[1:])])
    a, b = result["supports"].values()
    if bool(a) != bool(b):
        result["answer"] = bool(result["supports"][goal[0]])
    return result
