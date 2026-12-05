"""Core 0.33 laboratory. Query a typed operation index, then check actual Git spans."""
import ast
from collections import Counter
from dataclasses import dataclass
from math import log
import re

import skynet_subject_inquiry as old
from skynet_subject_snapshot import MAIN, BLOBS

host, loop, calls = old.host, old.loop, old.calls
tokens = old.local.tokens
MODES = ("core32", "selector32", "text", "flat", "roles", "known")
RELATIONS = {"condition", "effect", "derive"}
EVENTS = {"any", "empty", "present", "missing", "equal", "different", "outside",
          "type", "membership", "prefix", "normalize", "compose", "minimum", "fallback"}
RESULTS = {"any", "exception", "boolean", "text", "number", "collection", "pair", "update", "value"}


@dataclass(frozen=True)
class Meaning:
    domain: str
    entity: str
    event: str
    operand: str
    relation: str
    result: str

    @classmethod
    def from_spans(cls, question, annotations):
        if set(annotations) != {"domain", "entity", "input", "relation", "result"}:
            raise ValueError("five fields required")
        values = {}
        for role, pair in annotations.items():
            value, quote = pair
            if not quote or quote not in question or not re.fullmatch(r"[a-z]+(?: [a-z]+)*", value):
                raise ValueError("invalid span or nonconcept value")
            values[role] = value
        event, _, operand = values["input"].partition(" ")
        obj = cls(values["domain"], values["entity"], event, operand, values["relation"], values["result"])
        if obj.event not in EVENTS or obj.relation not in RELATIONS or obj.result not in RESULTS:
            raise ValueError("unknown semantic type")
        return obj

    def plain(self):
        # No information-bearing values are omitted or supplemented in this arm.
        return f"In {self.domain}, consider {self.entity} with {self.event} {self.operand}. The question asks for {self.relation} and {self.result}."


def candidates(trees):
    rows = old.catalog(trees)
    claimed = {stmt for r in rows for stmt in r.effects}
    for path, tree in sorted(trees.items()):
        for fn in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)):
            owner = old.flow.Function(path, tree, fn)
            for root in fn.body:
                for n in old.ctrl.nodes(root):
                    if (isinstance(n, ast.Assign) and len(n.targets) == 1 and n not in claimed
                            and isinstance(n.value, (ast.Call, ast.BinOp, ast.IfExp, ast.JoinedStr))):
                        rows.append(old.Candidate(owner, n, n.value, (n,), "assign"))
    return rows


def call_name(n):
    if isinstance(n, ast.Call):
        if isinstance(n.func, ast.Name):
            return n.func.id
        if isinstance(n.func, ast.Attribute):
            return n.func.attr
    return ""


def node_events(n):
    kinds = {"any"}
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not) and isinstance(n.operand, ast.Name):
        kinds.update(("empty", "missing"))
    if isinstance(n, ast.Compare):
        for op in n.ops:
            if isinstance(op, (ast.Eq, ast.Is)):
                kinds.add("equal")
            if isinstance(op, (ast.NotEq, ast.IsNot)):
                kinds.add("different")
            if isinstance(op, (ast.In, ast.NotIn)):
                kinds.add("membership")
            if isinstance(op, (ast.Is, ast.NotIn)) and (isinstance(op, ast.NotIn) or
                    any(isinstance(v, ast.Constant) and v.value is None for v in n.comparators)):
                kinds.add("missing")
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not) and isinstance(n.operand, ast.Compare) and len(n.operand.ops) == 2:
        kinds.add("outside")
    method = call_name(n)
    if method == "isinstance":
        kinds.add("type")
    if method == "startswith":
        kinds.add("prefix")
    if method in {"strip", "lower", "upper", "split"}:
        kinds.add("normalize")
    if method == "join" or isinstance(n, ast.JoinedStr) or isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        kinds.add("compose")
    if method == "max":
        kinds.add("minimum")
    if isinstance(n, ast.IfExp) or isinstance(n, ast.BoolOp) and isinstance(n.op, ast.Or) or method == "get":
        kinds.add("fallback")
    return kinds


def result_types(r):
    types = {"any"}
    for n in r.effects:
        if isinstance(n, ast.Raise):
            types.add("exception")
        if isinstance(n, (ast.Assign, ast.AugAssign, ast.Expr)):
            types.add("update")
        if isinstance(n, (ast.Assign, ast.Return)):
            types.add("value")
            val = n.value
            if isinstance(val, ast.Constant):
                tag = {str:"text", bool:"boolean", int:"number", float:"number"}.get(type(val.value))
                if tag:
                    types.add(tag)
            if isinstance(n, ast.Return) and r.fn.node.returns is not None:
                annotation = ast.unparse(r.fn.node.returns)
                tag = {"bool":"boolean", "str":"text", "float":"number", "int":"number"}.get(annotation)
                if tag:
                    types.add(tag)
            if isinstance(val, (ast.List, ast.Dict, ast.Set, ast.ListComp)):
                types.add("collection")
            if isinstance(val, ast.Tuple) and len(val.elts) == 2:
                types.add("pair")
            if call_name(val) in {"float", "int", "round", "max", "min"}:
                types.add("number")
            if call_name(val) in {"str", "strip", "join", "lower", "upper"}:
                types.add("text")
    return types


def direct_definition(fn, call, trees):
    """Resolve a bounded direct call using the existing import and signature checker."""
    if not isinstance(call.func, ast.Name) or calls.bindings(fn.node, call.func.id):
        return None
    if any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
        return None
    for path, tree in trees.items():
        for other in tree.body:
            if not isinstance(other, ast.FunctionDef):
                continue
            if other.name != call.func.id and not any(isinstance(s, ast.ImportFrom) and
                    any(a.asname == call.func.id and a.name == other.name for a in s.names) for s in fn.tree.body):
                continue
            binding = calls.resolved_names(fn.tree, fn.path, path, other, tree).get(call.func.id)
            if binding is None:
                continue
            try:
                bound = calls.signature(other).bind(*call.args, **{k.arg:k.value for k in call.keywords})
            except TypeError:
                return None
            return old.flow.Function(path, tree, other), binding, bound
    return None


def normalization(fn):
    args = fn.node.args.args
    if len(args) != 1 or len(fn.node.body) != 1 or not isinstance(fn.node.body[0], ast.Return):
        return False
    model = ast.parse(f"' '.join(({args[0].arg} or '').lower().split())", mode="eval").body
    return ast.dump(fn.node.body[0].value) == ast.dump(model)


def definition(fn, read, trees):
    found = old.flow.assigned(fn, read.id, read)
    if found:
        return found[0]
    # The old single-use slice drops D04's repeatedly read normalized strings.
    # An unmodified local bound once to a proven immutable str is safe across reads.
    sites = calls.bindings(fn.node, read.id)
    if len(sites) == 1:
        for stmt in fn.node.body:
            if (isinstance(stmt, ast.Assign) and stmt.targets == sites and stmt.end_lineno < read.lineno
                    and isinstance(stmt.value, ast.Call)):
                target = direct_definition(fn, stmt.value, trees)
                if target and normalization(target[0]):
                    return stmt
    return None


def dependencies(r, trees):
    """One local def-use hop for *both* the tested input and the actual effects."""
    defs, gaps = [], set()
    for expr in (r.operand, *r.effects):
        for name in ast.walk(expr):
            if not isinstance(name, ast.Name) or not isinstance(name.ctx, ast.Load):
                continue
            sites = calls.bindings(r.fn.node, name.id)
            if not sites or len(sites) == 1 and isinstance(sites[0], ast.arg):
                continue
            stmt = definition(r.fn, name, trees)
            if stmt is None:
                gaps.add("unresolved_local:" + name.id)
            elif stmt not in defs:
                defs.append(stmt)
    return defs, sorted(gaps)


@dataclass
class Edge:
    row: object
    domain: set
    entity: set
    operand: set
    relation: set
    inputs: list
    result: set
    words: set
    defs: list

    def matches(self, m):
        return dict(domain=bool(tokens(m.domain) & self.domain),
                    entity=bool(tokens(m.entity)) and tokens(m.entity) <= self.entity,
                    input=any(m.event in operators and tokens(m.operand) <= names
                              for operators, names in self.inputs),
                    relation=m.relation in self.relation, result=m.result in self.result)


def edge(r, trees):
    defs, _ = dependencies(r, trees)
    left_defs = {s for n in ast.walk(r.operand) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
                 for s in [definition(r.fn, n, trees)] if s is not None}
    domain = old.owner_terms(r)
    left = tokens(ast.unparse(r.operand))
    inputs = []
    def collect(expr, origin_words=()):
        for n in ast.walk(expr):
            if not isinstance(n, ast.expr):
                continue
            names = tokens(ast.unparse(n)) | set(origin_words)
            for read in ast.walk(n):
                if isinstance(read, ast.Name) and isinstance(read.ctx, ast.Load):
                    for stmt in left_defs:
                        if any(read.id == stored.id for t in stmt.targets for stored in ast.walk(t)
                               if isinstance(stored, ast.Name) and isinstance(stored.ctx, ast.Store)):
                            names |= tokens(ast.unparse(stmt.value))
            operators = node_events(n)
            if (r.kind == "guard" and expr is r.operand and isinstance(n, ast.Name)
                    and (n is expr or isinstance(expr, ast.BoolOp) and n in expr.values)):
                operators.add("present")
            inputs.append((operators, names))
    collect(r.operand)
    for stmt in left_defs:
        left |= tokens(ast.unparse(stmt.value))
        collect(stmt.value, tokens(ast.unparse(stmt.targets[0])))
    right = set().union(*(tokens(ast.unparse(n)) for n in r.effects))
    relation = {"condition", "effect"} if r.kind == "guard" else {"derive"}
    result = result_types(r)
    entity = left | right | domain
    events = set().union(*(operators for operators, _ in inputs))
    words = set.union(entity, old.local.signature([r.operand, *r.effects, *defs]), events, result, relation)
    return Edge(r, domain, entity, left, relation, inputs, result, words, defs)


def check_edge(planner, e):
    fn = e.row.fn
    spans = [(fn.node.lineno, fn.node.lineno)]
    spans.extend((n.lineno, n.end_lineno) for n in (e.row.operand, *e.row.effects, *e.defs))
    return [planner.research.anchor(fn, lo, hi) for lo, hi in dict.fromkeys(spans)]


def nominees(edges, text, mode, meaning):
    freq = Counter(w for e in edges for w in e.words)
    weights = {w: 1 + log((1+len(edges))/(1+n)) for w,n in freq.items()}
    ranked = []
    for e in edges:
        score, terms = old.hit(text, e.words, weights)
        obligations = e.matches(meaning) if mode == "roles" else {}
        ranked.append((sum(obligations.values()), score, e, terms, obligations))
    ranked.sort(key=lambda t: (-t[0], -t[1], t[2].row.subject))
    return ranked[:3]


def select(edges, text, mode, meaning, planner, logbook):
    return check_nominees(nominees(edges, text, mode, meaning), text, mode, planner, logbook)


def check_nominees(top, text, mode, planner, logbook):
    passing = []
    for count, score, e, terms, obligations in top:
        planner.step("verify_edge", str(e.row.subject))
        anchors = check_edge(planner, e)
        # Text modes may use explicit type words anywhere in the ordinary text.
        # Flattening gives them every human-supplied type and operand.
        inferred = (tokens(text) & (RESULTS - {"any", "value"}))
        type_ok = not inferred or bool(inferred & e.result)
        valid = all(obligations.values()) if mode == "roles" else len(terms) >= 2 and type_ok
        logbook.append(dict(subject=e.row.subject, obligations=obligations, lexical=round(score,5),
                            terms=terms, type_ok=type_ok, valid=valid, anchors=anchors))
        if valid:
            passing.append((score, e.row))
    if not passing:
        raise old.ctrl.Gap("binding_unproved")
    if len(passing) > 1 and (mode == "roles" or passing[0][0] - passing[1][0] < 1):
        raise old.ctrl.Gap("ambiguous_subject")
    return passing[0][1]


def explain(r, question, trees, planner):
    """Shared proof stage sees original question and selected AST operation only."""
    defs, unknown = dependencies(r, trees)
    planner.gaps.extend(unknown)
    for stmt in defs:
        extra = []
        text = "Значение связано присваиванием " + ast.unparse(stmt) + "."
        if isinstance(stmt.value, ast.Call):
            target = direct_definition(r.fn, stmt.value, trees)
            if target:
                callee, imp, bound = target
                actuals = ", ".join(f"{key} = {ast.unparse(value)}" for key,value in bound.arguments.items()
                                    if isinstance(value, ast.AST))
                text += f" В вызове {callee.node.name} передаётся {actuals}."
                if callee.path != r.fn.path:
                    extra.append(planner.research.anchor(r.fn, imp.lineno, imp.end_lineno))
                extra.append(planner.research.anchor(callee, callee.node.lineno, callee.node.lineno))
                if normalization(callee):
                    ret = callee.node.body[0]
                    extra.append(planner.research.anchor(callee, ret.lineno, ret.end_lineno))
                    text += " Преобразование строки: " + ast.unparse(ret) + "."
                else:
                    planner.gaps.append("callee_body_open")
            elif (isinstance(stmt.value.func, ast.Name) and call_name(stmt.value) not in
                  {"int", "str", "float", "len", "max", "min", "round", "dict", "set", "list", "tuple"}):
                planner.gaps.append("unresolved_call")
        planner.add(r.fn, stmt.lineno, "source", ast.unparse(stmt), text, [stmt], extra)
    frame = old.interpret(question)
    if r.kind == "assign":
        planner.add(r.fn, r.node.lineno, "assignment", ast.unparse(r.node),
                    "Значение вычисляется присваиванием " + ast.unparse(r.node) + ".", [r.node])
        planner.segment(r.fn, r.node)
        if frame.inputs or frame.direction != "value":
            planner.gaps.append("assignment_scope")
    else:
        old.explain(r, frame, planner)
    if re.search(r"всегда|гарант| и (как|что|почему)|затем|после этого", question, re.I):
        planner.gaps.append("additional_obligation")


def investigate(src, question, mode, *, meaning=None, address=None):
    if mode not in MODES or (meaning is not None) != (mode in {"roles","flat"}) or (address is not None and mode != "known"):
        raise ValueError("strategy input boundary")
    if mode == "core32":
        return old.investigate(src, question, "relations")
    task = host.Task(question, loop.SOURCE, timeout=25)
    actions, checked, gaps = [], [], []
    selected = search = planner = None

    def retrieve(req):
        nonlocal selected, search, planner
        if src.commit != MAIN or set(src.raw) != set(BLOBS):
            raise host.Rejected("snapshot_policy")
        search = loop.arguments.Search(req, src, calls.lookup, actions, 6, task.deadline,
                                       lambda s:s.current(), loop.site_anchors)
        planner = old.CheckedPlanner(search, "path")
        try:
            if old.interpret(question).direction == "observation":
                raise old.ctrl.Gap("observation_required")
            planner.step("index_operations", "authorized blobs")
            if mode == "selector32":
                rows = old.catalog(search.index.trees)
                row = old.select(rows, old.interpret(question), "relations", planner, checked)
            else:
                rows = candidates(search.index.trees)
                if mode == "known":
                    matches = [r for r in rows if r.subject == address]
                    if len(matches) != 1:
                        raise old.ctrl.Gap("subject_unavailable")
                    row, = matches
                else:
                    text = question if meaning is None else question + " " + meaning.plain()
                    roles = meaning if mode == "roles" else None
                    row = select([edge(r, search.index.trees) for r in rows], text, mode, roles, planner, checked)
            selected = row.subject
            planner.step("build_proof", str(selected))
            explain(row, question, search.index.trees, planner)
        except (old.ctrl.Gap, loop.arguments.Limit) as exc:
            gaps.append(str(exc))
        gaps.extend(planner.gaps)
        obs = [dict(text=r["text"], anchors=r["anchors"]) for r in planner.rows]
        return loop.packet(req, src, obs, list(search.items.values()), None if obs else (gaps or ["no_answer"])[0])

    receipt = task.run(retrieve, host.propose, lambda *args: host.verify_snapshot(src, *args))
    packet = receipt.get("evidence_set", {})
    refs = {i["ref_id"]:i["locator"] for i in packet.get("items", [])}
    claims = [dict(text=r["text"], refs=[refs[a["ref_id"]] for a in r["anchors"]]) for r in planner.rows
              ] if receipt["state"] == "answered" else []
    return dict(state="partial" if gaps and claims else receipt["state"], claims=claims, selected=selected,
                candidates=checked, actions=actions, steps=len(actions), gaps=gaps,
                reason=receipt.get("reason") or packet.get("analysis", {}).get("reason"),
                snapshot=src.commit, evidence_count=len(search.items) if search else 0,
                evidence=list(refs.values()))
