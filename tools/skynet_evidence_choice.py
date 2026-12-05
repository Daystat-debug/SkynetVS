"""Bounded comparison of authenticated witnesses on the fixed Core 0.33 shortlist."""
import ast
from types import MappingProxyType

import skynet_semantic_binding as lab
from skynet_subject_snapshot import BLOBS, Snapshot

MODES = ("roles", "first", "sequential", "compare", "known")
ROLES = ("domain", "entity", "input", "relation", "result")


class ExpandedSnapshot(Snapshot):
    manifest = MappingProxyType({
        **BLOBS,
        "modules/duration_parser.py": "ed596f0387b9876224419026989e3112d4e5e737",
        "modules/command_outcome.py": "1af97dc987cef28b83c1a98297284ccb0d1ee16a",
    })


def span(fn, node, header=False):
    return fn, node.lineno, node.lineno if header else node.end_lineno


def local_type(node):
    if isinstance(node, ast.Constant):
        return {str: "text", bool: "boolean", int: "number", float: "number"}.get(type(node.value))
    if isinstance(node, ast.JoinedStr):
        return "text"
    if isinstance(node, (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.SetComp, ast.DictComp)):
        return "collection"
    if isinstance(node, ast.Tuple) and len(node.elts) == 2:
        return "pair"
    if isinstance(node, ast.Compare) or isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return "boolean"
    return None


def inspect_edge(edge, meaning, trees, planner, deep=False):
    r = edge.row
    fn = r.fn
    planner.step("follow_origins" if deep else "inspect_operation", str(r.subject))
    record = {role: dict(status="unknown", basis="no_link", anchors=[]) for role in ROLES}

    def mark(role, basis, pins, status="confirmed"):
        if record[role]["status"] == "confirmed":
            return
        anchors = [planner.research.anchor(owner, lo, hi) for owner, lo, hi in pins]
        record[role] = dict(status=status, basis=basis, anchors=anchors)

    owner = span(fn, fn.node, True)
    source = span(fn, r.operand)
    if lab.tokens(meaning.domain) & edge.domain:
        doc = fn.node.body[0]
        pins = [owner, span(fn, doc)] if ast.get_docstring(fn.node) else [owner]
        mark("domain", "operation_owner", pins)
    if meaning.relation in edge.relation:
        mark("relation", r.kind, [source, *(span(fn, n) for n in r.effects)])
    entity, operand = lab.tokens(meaning.entity), lab.tokens(meaning.operand)

    def visit(expr, pins, aliases=(), predicate=False, input_source=True):
        for node in ast.walk(expr):
            if not isinstance(node, ast.expr):
                continue
            names = lab.tokens(ast.unparse(node)) | set(aliases)
            if entity and entity <= names:
                mark("entity", "linked_expression", pins)
            if not input_source or not operand <= names:
                continue
            events = lab.node_events(node)
            if predicate and node is expr and isinstance(node, ast.Name):
                events.add("present")
            if meaning.event in events:
                mark("input", "operand_event", pins)
            elif predicate and node is expr and isinstance(node, ast.Name) and meaning.event == "empty":
                mark("input", "positive_truth_guard", pins, "contradicted")
            elif (predicate and node is expr and isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not)
                  and isinstance(node.operand, ast.Name) and meaning.event == "present"):
                mark("input", "negative_truth_guard", pins, "contradicted")

    visit(r.operand, [source], predicate=r.kind == "guard")
    for effect in r.effects:
        pin = span(fn, effect)
        val = getattr(effect, "value", None)
        if val is not None:
            visit(val, [pin], input_source=r.kind != "guard")
        if isinstance(effect, ast.Assign):
            for target in effect.targets:
                if entity and entity <= lab.tokens(ast.unparse(target)):
                    mark("entity", "assignment_target", [pin])
        if (meaning.result == "any" or
                meaning.result == "exception" and isinstance(effect, ast.Raise) or
                meaning.result == "update" and isinstance(effect, (ast.Assign, ast.AugAssign)) or
                meaning.result == "value" and isinstance(effect, (ast.Assign, ast.Return)) or
                meaning.result == local_type(val)):
            mark("result", "operation_effect", [pin])
        if isinstance(val, ast.Compare) and len(val.ops) == 1 and isinstance(val.ops[0], (ast.In, ast.NotIn)):
            container = val.comparators[0]
            producer = lab.definition(fn, container, trees) if isinstance(container, ast.Name) else None
            obj = producer.value if producer is not None else r.table if r.table is not None else container
            if meaning.result == "collection" and local_type(obj) == "collection":
                mark("result", "membership_collection", [pin, span(fn, obj)])
    for stmt in edge.defs:
        # Dependencies are computed from reads in this particular operation.
        use = next(node for node in (r.operand, *r.effects) if any(
            isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and lab.definition(fn, n, trees) is stmt
            for n in ast.walk(node)))
        visit(stmt.value, [span(fn, use), span(fn, stmt)], lab.tokens(ast.unparse(stmt.targets[0])),
              input_source=r.kind != "guard" or use is r.operand)
    if deep:
        for _, parent, side in lab.old.ctrl.position(fn.node.body, r.node) or ():
            if isinstance(parent, ast.If) and side == "body":
                visit(parent.test, [source, span(fn, parent.test)], predicate=True)
        for root in (r.operand, *r.effects, *edge.defs):
            for call in (n for n in ast.walk(root) if isinstance(n, ast.Call)):
                resolved = lab.direct_definition(fn, call, trees)
                if resolved is None:
                    continue
                callee, binding, bound = resolved
                if len(callee.node.body) != 1 or not isinstance(callee.node.body[0], ast.Return):
                    continue
                ret = callee.node.body[0]
                if ret.value is None:
                    continue
                pins = [source, span(fn, call), span(callee, callee.node, True), span(callee, ret)]
                if callee.path != fn.path:
                    pins.append(span(fn, binding))
                for formal, actual in bound.arguments.items():
                    # Only carry an actual into a subexpression reading its formal.
                    for sub in ast.walk(ret.value):
                        if isinstance(sub, ast.expr) and isinstance(actual, ast.expr) and any(
                                isinstance(n, ast.Name) and n.id == formal for n in ast.walk(sub)):
                            names = lab.tokens(ast.unparse(actual))
                            if (r.kind != "guard" or root is r.operand) and meaning.event in lab.node_events(sub) and operand <= names:
                                mark("input", "actual_to_return_operand", pins)
                            if entity and entity <= names:
                                mark("entity", "actual_to_return_operand", pins)
                if any(isinstance(n, (ast.Return, ast.Assign)) and n.value is call for n in r.effects):
                    if local_type(ret.value) == meaning.result:
                        mark("result", "direct_callee_return", pins)
    return dict(subject=r.subject, deep=deep, roles=record)


def support(probe):
    return {role for role, fact in probe["roles"].items() if fact["status"] == "confirmed"}


def eligible(probe):
    proved = support(probe)
    return ({"domain", "entity", "relation"} <= proved and bool(proved & {"input", "result"})
            and all(fact["status"] != "contradicted" for fact in probe["roles"].values()))


def choose(top, mode, meaning, trees, planner, probes, budget):
    if mode == "first":
        return top[0][2].row
    viable = []
    for _, _, edge, _, _ in top:
        probe = inspect_edge(edge, meaning, trees, planner)
        probes.append(probe)
        if budget == 12 and len(support(probe)) < len(ROLES):
            probe = inspect_edge(edge, meaning, trees, planner, deep=True)
            probes.append(probe)
        if eligible(probe):
            if mode == "sequential":
                return edge.row
            viable.append((edge.row, support(probe)))
    winners = [row for row, evidence in viable if not any(evidence < rival for _, rival in viable)]
    if len(winners) != 1:
        raise lab.old.ctrl.Gap("ambiguous_subject" if winners else "binding_unproved")
    return winners[0]


def run(src, question, meaning, budget, mode, address=None):
    if budget not in (6, 12) or mode not in MODES or (address is not None) != (mode == "known"):
        raise ValueError("invalid experiment input")
    task = lab.host.Task(question, lab.loop.SOURCE, timeout=25)
    actions, checked, probes, gaps = [], [], [], []
    selected = search = planner = None

    def retrieve(req):
        nonlocal selected, search, planner
        src.current()
        search = lab.loop.arguments.Search(req, src, lab.calls.lookup, actions, budget, task.deadline,
                                           lambda s: s.current(), lab.loop.site_anchors)
        planner = lab.old.CheckedPlanner(search, "path")
        try:
            if lab.old.interpret(question).direction == "observation":
                raise lab.old.ctrl.Gap("observation_required")
            planner.step("index_operations", "authorized blobs")
            trees = search.index.trees
            rows = lab.candidates(trees)
            if mode == "known":
                matches = [r for r in rows if r.subject == address]
                if len(matches) != 1:
                    raise lab.old.ctrl.Gap("subject_unavailable")
                row, = matches
            else:
                text = question + " " + meaning.plain()
                top = lab.nominees([lab.edge(r, trees) for r in rows], text, "roles", meaning)
                checked.extend(dict(subject=e.row.subject, obligations=o, lexical=round(score, 5))
                               for _, score, e, _, o in top)
                if mode == "roles":
                    row = lab.check_nominees(top, text, "roles", planner, probes)
                else:
                    row = choose(top, mode, meaning, trees, planner, probes, budget)
            selected = row.subject
            planner.step("build_proof", str(selected))
            lab.explain(row, question, trees, planner)
        except (lab.old.ctrl.Gap, lab.loop.arguments.Limit) as exc:
            gaps.append(str(exc))
        gaps.extend(planner.gaps)
        obs = [dict(text=r["text"], anchors=r["anchors"]) for r in planner.rows]
        return lab.loop.packet(req, src, obs, list(search.items.values()), None if obs else (gaps or ["no_answer"])[0])

    receipt = task.run(retrieve, lab.host.propose, lambda *args: lab.host.verify_snapshot(src, *args))
    packet = receipt.get("evidence_set", {})
    refs = {i["ref_id"]: i["locator"] for i in packet.get("items", [])}
    claims = [dict(text=r["text"], refs=[refs[a["ref_id"]] for a in r["anchors"]]) for r in planner.rows
              ] if receipt["state"] == "answered" else []
    return dict(state="partial" if gaps and claims else receipt["state"], claims=claims, selected=selected,
                candidates=checked, probes=probes, actions=actions, steps=len(actions), gaps=gaps,
                reason=receipt.get("reason") or packet.get("analysis", {}).get("reason"),
                snapshot=src.commit, evidence_count=len(search.items), evidence=list(refs.values()))
