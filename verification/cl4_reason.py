"""Query-directed proofs over a finite, typed, signed relation vocabulary."""
from functools import lru_cache
from itertools import product
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cl4_dialogue import active, facts, ground, opposite, premises
from cl4_static import static


def role(obj):
    return "?" + obj.lstrip("?").split(":")[0]


def signature(atom):
    return (atom[1], *map(role, atom[2:]))


def acyclic(rules):
    graph = {}
    for tree in rules.values():
        graph.setdefault(signature(tree["head"]), set()).update(map(signature, premises(tree)))
    while graph:
        leaves = [node for node, deps in graph.items() if not deps.intersection(graph)]
        if not leaves:
            return False
        for leaf in leaves:
            del graph[leaf]
    return True


def prove(knowledge, context, goal):
    rules = {k: t for k, t in knowledge.items() if t["body"]}
    if not acyclic(rules):
        return dict(answer=None, reason="cycle", proof=None)
    fixed = {tuple(t["head"]): k for k, t in knowledge.items() if not t["body"]}
    fixed.update({tuple(a): f"context:{i}" for i, a in enumerate(context)})
    objects = {}
    for fact in [*fixed, goal]:
        for obj in fact[2:]:
            objects.setdefault(role(obj), set()).add(obj)

    @lru_cache(None)
    def lookup(unsigned):
        found = {}
        for sign in ("+", "-"):
            target = [sign, *unsigned]
            pin = fixed.get(tuple(target))
            if pin:
                found[sign] = dict(atom=target, source=pin, children=[])
                continue
            for key, tree in rules.items():
                head = tree["head"]
                if head[0] != sign or signature(head) != signature(target):
                    continue
                bound = dict(zip(head[2:], target[2:], strict=True))
                needs = premises(tree)
                free = sorted({v for atom in needs for v in atom[2:]} - bound.keys())
                for values in product(*(sorted(objects.get(v, ())) for v in free)):
                    binding = {**bound, **dict(zip(free, values))}
                    children = []
                    for atom in needs:
                        need = ground(atom, binding)
                        known = lookup(tuple(need[1:]))
                        if len(known) != 1 or need[0] not in known:
                            break
                        children.append(known[need[0]])
                    else:
                        found[sign] = dict(atom=target, source=key, binding=binding, children=children)
                        break
                if sign in found:
                    break
        return found

    proofs = lookup(tuple(goal[1:]))
    if len(proofs) != 1:
        return dict(answer=None, reason="conflict" if proofs else "no_proof", proof=proofs)
    return dict(answer=goal[0] in proofs, reason="proved", proof=next(iter(proofs.values())))


def interpret(question):
    context = facts(question["context"])
    text = question["query"]
    query = facts([text[:-1] if text.endswith("?") else text])
    return context, query[0] if query else None


def predict(book, question):
    revoked = [book[i]["pin"] for i in question["withdraw"]]
    active(book, revoked)  # integrity and version checks
    # Keep both signs until local resolution, even if an additional proof exists.
    available = {r["pin"]: r["session"] for r in book
                 if r["session"]["usable"] and r["pin"] not in revoked}
    # A witnessed failed implication retires its previous exact versions.
    # Withdrawing the revision must not silently revive a refuted rule.
    suspended = set()
    for i, row in enumerate(book):
        s = row["session"]
        search = s.get("search", {})
        if search.get("challenged") or s["status"] == "counterexample":
            refuted = search.get("original", s["tree"])
            suspended.update(r["pin"] for r in book[:i] if r["session"]["tree"] == refuted)
    source = {k: s["tree"] for k, s in available.items() if k not in suspended}
    context, goal = interpret(question)
    result = dict(context=context, goal=goal, revoked=revoked, suspended=sorted(suspended))
    if context is None or goal is None:
        return dict(result, memory=None, static=None, exact=None, scratch=None, empty=None, reason="language", proof=None)
    proof = prove(source, context, goal)
    # Exact retrieval sees the same surface evidence, including newly supplied facts.
    texts = [s["source"]["quote"] for s in available.values() if not s["tree"]["body"]] + question["context"]
    heads = [t["head"] for t in source.values() if not t["body"]] + context
    exact = True if question["query"] in texts and opposite(goal) not in heads else None
    # Each lesson is learned independently in train(). Keep just the newest
    # lesson, including its whole dialogue, for the no-prefix comparison.
    last = book[-1]["pin"] if book else None
    scratch = {last: source[last]} if last in source else {}
    return dict(result, memory=proof["answer"], proof=proof["proof"], reason=proof["reason"],
                static=static(list(source.values()), context, goal), exact=exact,
                scratch=prove(scratch, context, goal)["answer"], empty=prove({}, context, goal)["answer"])
