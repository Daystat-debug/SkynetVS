"""Audit one CL4 memory proof against a pinned book and independent exclusions.

The supplied readings are inputs. This does not parse text or search for missing proofs.
"""
import hashlib
import json
import re


DOMAINS = (("папка", "витрина"), ("саженец", "теплица"))


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _atom(a, path):
    _require(type(a) is list and len(a) in (3, 4) and a[0] in ("+", "-")
             and re.fullmatch("[а-яё]{1,28}", a[1]), f"{path}: invalid signed atom")
    roles = tuple(x.partition(":")[0] for x in a[2:])
    _require(all(re.fullmatch("[а-яё]{1,28}", x.partition(":")[2]) for x in a[2:])
             and (roles in DOMAINS if a[1] == "в" else
                  len(roles) == 1 and any(roles[0] in pair for pair in DOMAINS)),
             f"{path}: invalid argument types")


def _opposite(a):
    return [{"+": "-", "-": "+"}[a[0]], *a[1:]]


def _sources(book, withdrawn, blocked):
    available, rejected = {}, {}
    for i in [*withdrawn, *blocked]:
        _require(type(i) is int and 0 <= i < len(book), "invalid excluded index")
    for i, row in enumerate(book):
        s, pin = row["session"], row["pin"]
        encoded = json.dumps(s, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        _require(hashlib.sha256(encoded).hexdigest() == pin, f"lesson {i}: changed session")
        _require(pin not in available and pin not in rejected, f"lesson {i}: duplicate pin")
        if i in withdrawn:
            rejected[pin] = f"withdrawn lesson {i}"
        elif i in blocked:
            rejected[pin] = f"blocked lesson {i}"
        elif s["usable"] is not True or s["saved"] is not True or s["status"] not in ("supported", "revised"):
            rejected[pin] = f"unusable lesson {i}"
        else:
            available[pin] = s["tree"]
    return available, rejected


def _audit(book, question, result, blocked):
    available, rejected = _sources(book, question["withdraw"], set(blocked))
    context, goal = result["context"], result["goal"]
    answer, proof, reason = result["memory"], result["proof"], result["reason"]
    if context is not None:
        _require(type(context) is list and len(context) == len(question["context"]), "context length")
        for i, a in enumerate(context):
            _atom(a, f"context:{i}")
            available[f"context:{i}"] = dict(head=a, body=[], unless=None)
    if goal is not None:
        _atom(goal, "goal")
    if context is None or goal is None:
        _require(reason == "language" and answer is None and proof is None, "invalid language refusal")
        return

    # Direct contradictions and those witnessed elsewhere in the supplied proof.
    known = {tuple(t["head"]) for t in available.values() if not t["body"]}

    def visit(node, target, path, conflict_root=False):
        _atom(target, path)
        _require(node["atom"] == target, f"{path}: wrong atom or sign")
        if not conflict_root:
            _require(tuple(_opposite(target)) not in known, f"{path}: conflicting support")
        known.add(tuple(target))
        pin = node["source"]
        if pin not in available:
            raise ValueError(f"{path}: {rejected.get(pin, 'unknown source')}")
        tree = available[pin]
        body, head, guard = tree["body"], tree["head"], tree["unless"]
        fields = {"atom", "source", "children"}
        if not body:
            _require(node.keys() == fields and node["children"] == [] and guard is None
                     and head == target, f"{path}: invalid fact")
            return

        _require(node.keys() == fields | {"binding"}, f"{path}: rule fields")
        binding = node["binding"]
        roles = {v for a in body for v in a[2:]}
        _require(binding.keys() == roles and all(v.startswith("?") and binding[v].startswith(v[1:] + ":")
                                                 for v in roles), f"{path}: invalid typed binding")

        def ground(template):
            return [*template[:2], *(binding[v] for v in template[2:])]

        _require(ground(head) == target, f"{path}: conclusion does not follow")
        needs = body + ([_opposite(guard)] if guard is not None else [])
        children = node["children"]
        _require(type(children) is list and len(children) == len(needs), f"{path}: premise count")
        for i, template in enumerate(needs):
            visit(children[i], ground(template), f"{path}.children[{i}]")

    if reason == "proved":
        _require(type(answer) is bool, "missing boolean answer")
        visit(proof, goal if answer else _opposite(goal), "proof")
    elif reason == "conflict":
        _require(answer is None and proof.keys() == {"+", "-"}, "invalid conflict")
        for sign in ("+", "-"):
            visit(proof[sign], [sign, *goal[1:]], f"proof[{sign}]", conflict_root=True)
    else:
        _require(answer is None and ((reason == "no_proof" and proof == {})
                                     or (reason == "cycle" and proof is None)), "invalid abstention")


def errors(book, question, result, blocked) -> list[str]:
    """Return the first violation, if any, without trusting the engine's exclusion lists."""
    try:
        _audit(book, question, result, blocked)
    except ValueError as exc:
        return [str(exc)]
    except (AttributeError, KeyError, TypeError, IndexError, RecursionError) as exc:
        return [f"malformed proof or input ({type(exc).__name__})"]
    return []
