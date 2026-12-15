"""Reconstruct the signed finite model, independently of CL4's inference and guard."""
from collections import defaultdict
from hashlib import sha256
from itertools import product
from stream import encode


def require(condition, label):
    if not condition:
        raise ValueError(label)


def flip(atom):
    return ["-" if atom[0] == "+" else "+", *atom[1:]]


def needs(tree):
    return tree["body"] + ([flip(tree["unless"])] if tree["unless"] else [])


def shape(tree):
    return tuple(tree["head"]), frozenset(tuple(a) for a in needs(tree))


def sources(book, question, answer):
    veto = set()
    for entry in book:
        state = entry["session"]
        require(sha256(encode(state)[:-1]).hexdigest() == entry["pin"], "session")
        search = state.get("search", {})
        if search.get("challenged") or state["status"] == "counterexample":
            veto.add(shape(search.get("original", state["tree"])))
    pool = {}
    banned = set()
    for entry in book:
        s = entry["session"]
        if s["usable"]:
            require(s["saved"] and s["status"] in ("supported", "revised"), "admission")
            if shape(s["tree"]) in veto:
                banned.add(entry["pin"])
            else:
                pool[entry["pin"]] = s["tree"]
    revoked = [book[i]["pin"] for i in question["withdraw"]]
    require(answer["revoked"] == revoked and banned <= set(answer["suspended"]), "veto")
    return {k: v for k, v in pool.items() if k not in revoked}


def instance(atom, binding):
    return atom[:2] + [binding.get(v, v) for v in atom[2:]]


def variables(tree):
    return sorted({v for a in needs(tree) for v in a[2:]})


def model(pool, context):
    worlds = set(map(tuple, context))
    rules = []
    for tree in pool.values():
        if tree["body"]:
            rules.append(tree)
        else:
            worlds.add(tuple(tree["head"]))
    entities = defaultdict(set)
    for fact in worlds:
        for obj in fact[2:]:
            entities["?" + obj.split(":")[0]].add(obj)
    # Do not fire a rule until all producers of every signed premise have run.
    while rules:
        heads = {tuple(t["head"][1:]) for t in rules}
        ready = [t for t in rules if all(tuple(a[1:]) not in heads for a in needs(t))]
        if not ready:
            return None
        for tree in ready:
            roles = variables(tree)
            for vals in product(*(entities[k] for k in roles)):
                b = dict(zip(roles, vals, strict=True))
                atoms = [instance(a, b) for a in needs(tree)]
                if all(tuple(a) in worlds and tuple(flip(a)) not in worlds for a in atoms):
                    worlds.add(tuple(instance(tree["head"], b)))
            rules.remove(tree)
    return worlds


def check(book, question, answer):
    pool = sources(book, question, answer)
    context, goal = answer["context"], answer["goal"]
    yes = answer["memory"]
    if goal is None or context is None:
        require(yes is None and answer["reason"] == "language", "language")
        return None
    facts = model(pool, context)
    if facts is None:
        require(yes is None and answer["reason"] == "cycle", "cycle")
        return None
    pro, con = tuple(goal) in facts, tuple(flip(goal)) in facts
    require(yes is (None if pro == con else pro), "entailment")
    if yes is None:
        require(answer["reason"] == ("conflict" if pro else "no_proof"), "abstention")
        return None

    def walk(node, atom):
        require(node["atom"] == atom and tuple(atom) in facts and tuple(flip(atom)) not in facts, "atom")
        source, children = node["source"], node["children"]
        if source.startswith("context:"):
            index = int(source[8:])
            require(0 <= index < len(context) and context[index] == atom and not children, "context")
            return 0
        require(source in pool, "version")
        tree, b = pool[source], node.get("binding", {})
        require(sorted(b) == variables(tree) and
                all(name.startswith(key[1:] + ":") for key, name in b.items()), "binding")
        require(instance(tree["head"], b) == atom, "head")
        required = needs(tree)
        require(len(children) == len(required), "arity")
        return 1 + max((walk(child, instance(req, b))
                        for child, req in zip(children, required, strict=True)), default=-1)

    return walk(answer["proof"], goal if yes else flip(goal))
