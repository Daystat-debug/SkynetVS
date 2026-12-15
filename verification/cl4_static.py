"""Independent bottom-up control over the admitted CL4 trees and current facts."""
from collections import defaultdict
from graphlib import CycleError, TopologicalSorter
from itertools import product


def signature(atom):
    # Both signs belong to one level, even when produced by different rules.
    return (atom[1], *(v.removeprefix("?").partition(":")[0] for v in atom[2:]))


def static(trees, context, goal):
    """Rebuild the full finite model. Only unopposed evidence can propagate."""
    signs = defaultdict(set)
    objects = defaultdict(set)
    by_head = defaultdict(list)
    order = TopologicalSorter()
    facts = list(context)
    for tree in trees:
        head = tree["head"]
        if not tree["body"]:
            facts.append(head)
            continue
        conditions = list(tree["body"])
        exception = tree["unless"]
        if exception:
            opposite = "-" if exception[0] == "+" else "+"
            conditions.append([opposite, *exception[1:]])
        key = signature(head)
        order.add(key, *(signature(a) for a in conditions))
        by_head[key].append((conditions, head))

    try:
        levels = list(order.static_order())
    except CycleError:
        return None

    for atom in facts:
        signs[tuple(atom[1:])].add(atom[0])
        for obj in atom[2:]:
            objects["?" + obj.partition(":")[0]].add(obj)

    # Rules are range-restricted. No new individual can arise from a conclusion.
    for key in levels:
        for conditions, head in by_head[key]:
            roles = sorted({v for a in conditions for v in a[2:]})
            for values in product(*(objects[v] for v in roles)):
                binding = dict(zip(roles, values))

                def instance(atom):
                    return (atom[1], *(binding[v] for v in atom[2:]))

                if all(signs.get(instance(a)) == {a[0]} for a in conditions):
                    signs[instance(head)].add(head[0])

    result = signs.get(tuple(goal[1:]), set())
    return goal[0] in result if len(result) == 1 else None
