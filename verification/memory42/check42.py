"""Verify reported proof nodes and actual witness citations against an independent model."""
from audit42 import audit, conditions, flip


def check(ok, label):
    if not ok:
        raise ValueError(label)


def instance(atom, binding):
    return [*atom[:2], *(binding[v] for v in atom[2:])]


def validate(tree, binding):
    roles = {v for a in tree["body"] for v in a[2:]}
    check(set(binding) == roles and all(binding[v].startswith(v[1:] + ":") for v in roles), "binding")


def verify(rows, q, result):
    truth = audit(rows, q)
    for k in ("admitted", "blocked", "supports"):
        check(result[k] == truth[k], k)
    check(truth["answer"] is result["memory"], "verdict")
    check(truth["answer"] is result["static"], "static")
    check(result["evidence"].keys() == truth["blocked"].keys(), "evidence keys")
    for key, reasons in result["evidence"].items():
        target = rows[int(key)]
        tree = target["tree"]
        check([[r["event"], r["kind"]] for r in reasons] == truth["blocked"][key], "reason list")
        for r in reasons:
            witness = rows[r["event"]]
            source = witness["samples"][r["kind"]]
            check(r["rule"] == target["version"] and r["version"] == witness["version"], "version")
            check(r["ticket"] == witness["tickets"][r["kind"]], "ticket")
            check(all(r[k] == witness[k] == q[k] for k in ("source", "period")), "scope")
            binding = r["binding"]
            validate(tree, binding)
            check(r["observed"] == instance(flip(tree["head"]), binding), "witness sign")
            check(r["premises"] == [instance(a, binding) for a in conditions(tree)], "witness premises")
            check(all(a in source for a in (r["observed"], *r["premises"])), "witness facts")
    sources = {rows[i]["pin"]: i for i in truth["admitted"]}

    def visit(node, atom):
        check(node["atom"] == atom, "proof atom")
        source = node["source"]
        if source.startswith("context:"):
            index = int(source.split(":")[1])
            check(0 <= index < len(q["context"]) and atom == q["context"][index]
                  and source == f"context:{index}" and node["children"] == [], "context")
            return set()
        check(source in sources, "proof source")
        i = sources[source]
        tree = rows[i]["tree"]
        if not tree["body"]:
            check(tree["head"] == atom and node["children"] == [], "fact")
            return {i}
        binding = node["binding"]
        validate(tree, binding)
        check(instance(tree["head"], binding) == atom, "head")
        deps = {i}
        for child, need in zip(node["children"], conditions(tree), strict=True):
            actual = instance(need, binding)
            partial = visit(child, actual)
            # A matching sign can itself have conflicting support.
            sub = audit(rows, dict(q, goal=actual))
            check(sub["answer"] is True and sorted(partial) in sub["supports"][actual[0]], "child")
            deps.update(partial)
        return deps

    sign_sets = truth["supports"]
    proof = result["proof"]
    signs = [k for k in "+-" if sign_sets[k]]
    if not signs:
        if q["context"] is None or q["goal"] is None:
            check(result["reason"] == "language" and proof is None, "language")
        else:
            check((result["reason"] == "no_proof" and proof == {}) or
                  (result["reason"] == "cycle" and proof is None), "abstention")
    elif len(signs) == 1:
        check(result["reason"] == "proved", "proved")
    else:
        check(result["reason"] == "conflict" and set(proof) == {"+", "-"}, "conflict")
    for sign in signs:
        used = visit(proof if len(signs) == 1 else proof[sign], [sign, *q["goal"][1:]])
        check(sorted(used) in sign_sets[sign], "proof set")
    return truth
