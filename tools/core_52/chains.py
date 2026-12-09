"""Common discovery, origin reconstruction, consumer binding and certificate admission."""
import ast
from collections import defaultdict
import hashlib
import json
from pathlib import Path, PurePosixPath
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "core_51"), str(HERE.parent)]
import application as base
from meaning import Undetermined
import skynet_call_sites as calls
import skynet_semantic_binding as binding
from skynet_data_flow import Function, assigned
from language import read
from theories import numeric_step, numeric_difference, text_step, text_difference, standard, string_literal


def scope(fn):
    n = fn.node
    if (n.decorator_list or not calls.unique_binding(fn.tree, n.name, n)
            or any(isinstance(v, (ast.Global, ast.Nonlocal, ast.ClassDef, ast.Lambda, ast.AsyncFunctionDef))
                   or isinstance(v, ast.FunctionDef) and v is not n for v in ast.walk(n))):
        raise Undetermined("scope_or_control_flow")
    for v in ast.walk(fn.tree):
        if (isinstance(v, ast.Name) and v.id in {"__builtins__", "__import__"}
                or isinstance(v, ast.alias) and (v.name in {"builtins", "*"} or v.asname == "__builtins__")
                or isinstance(v, ast.Attribute) and isinstance(v.ctx, (ast.Store, ast.Del))
                or isinstance(v, ast.Call) and isinstance(v.func, ast.Name)
                and v.func.id in {"exec", "eval", "setattr", "delattr", "globals", "locals", "vars"}):
            raise Undetermined("dynamic_namespace")


def assignment(fn, name):
    sites = calls.bindings(fn.node, name.id)
    if len(sites) != 1:
        raise Undetermined("binding_missing_or_reassigned")
    for stmt in fn.node.body:
        if isinstance(stmt, ast.Assign) and stmt.targets == sites and stmt.end_lineno < name.lineno:
            return stmt
    raise Undetermined("definition_not_dominating_local")


def exact_entry(fn, arg):
    """Sufficient entry guard; annotation never supplies runtime evidence."""
    first = fn.node.body[0]
    if (isinstance(first, ast.If) and not first.orelse and len(first.body) == 1
            and isinstance(first.body[0], (ast.Return, ast.Raise)) and standard(fn, "type") and standard(fn, "str")):
        expected = ast.parse(f"type({arg.arg}) is not str", mode="eval").body
        if ast.dump(first.test) == ast.dump(expected):
            return first
    return None


class Graph:
    def __init__(self, src, trees):
        self.src, self.trees = src, trees
        self.nodes, self.edges, self.ops, self.premises = {}, [], [], []
        self.producer = None
        self.producer_id = None

    def node(self, fn, n, context=()):
        location = f"{fn.path}/{fn.node.name}@{fn.node.lineno}/{type(n).__name__}@{n.lineno}.{n.col_offset}-{n.end_lineno}.{n.end_col_offset}"
        ident = "|".join((*context, location))
        if ident not in self.nodes:
            raw = self.src.span(fn.path, n.lineno, n.end_lineno)["ref"]
            ref = calls.with_url(self.src, raw, fn.path, n.lineno, n.end_lineno)
            base.relations.lab.host.checked_item(self.src, ref)
            self.nodes[ident] = dict(ref=ref, columns=[n.col_offset,n.end_col_offset], syntax=ast.unparse(n))
        return ident

    def edge(self, left, relation, right):
        self.edges.append([left, relation, right])

    def origin(self, fn, n, stage, context=(), caller=None, depth=0):
        if depth > 48:
            raise Undetermined("dependency_budget")
        here = self.node(fn, n, context)
        if isinstance(n, ast.Name):
            sites = calls.bindings(fn.node, n.id)
            positional = fn.node.args.posonlyargs + fn.node.args.args
            args = positional
            if stage == "text":
                args = args + fn.node.args.kwonlyargs
            if len(sites) == 1 and sites[0] in args and stage in ("text", "formal"):
                arg = sites[0]
                formal = self.node(fn, arg, context)
                self.edge(formal, "read_formal", here)
                if caller is not None:
                    parent, actual, outer, previous = caller
                    self.edge(self.node(parent, actual, outer), "actual_to_formal", formal)
                    return self.origin(parent, actual, stage, outer, previous, depth+1)
                if stage == "text":
                    guard = exact_entry(fn, arg)
                    if guard is None or n.lineno <= guard.end_lineno:
                        self.premises.append(dict(exact_type="str", formal=formal))
                    else:
                        self.edge(self.node(fn, guard), "exact_str_at_entry", formal)
                return positional.index(arg) if arg in positional else None, formal
            if stage == "formal":
                raise Undetermined("origin_not_unique")
            stmt = assignment(fn, n)
            if self.producer is None:
                self.producer = [fn.path, fn.node.name, stmt.lineno]
                self.producer_id = self.node(fn, stmt, context)
            definition = self.node(fn, stmt, context)
            self.edge(self.node(fn, stmt.value, context), "assigned_value", definition)
            self.edge(definition, "read_definition", here)
            return self.origin(fn, stmt.value, stage, context, caller, depth+1)
        if stage == "formal":
            raise Undetermined("origin_not_positional_formal")
        if stage == "text" and isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            resolved = binding.direct_definition(fn, n, self.trees)
            if not resolved:
                raise Undetermined("unresolved_direct_call")
            callee, imp, bound = resolved
            scope(callee)
            args = callee.node.args.posonlyargs + callee.node.args.args
            if (len(context) >= 3 or len(args) != 1 or len(calls.signature(callee.node).parameters) != 1
                    or set(bound.arguments) != {args[0].arg} or len(callee.node.body) != 1
                    or not isinstance(callee.node.body[0], ast.Return) or callee.node.body[0].value is None):
                raise Undetermined("helper_body_open")
            inner = (*context, here)
            ret = callee.node.body[0].value
            if callee.path != fn.path:
                self.edge(self.node(fn, imp, context), "resolves_import", here)
            self.edge(self.node(callee, ret, inner), "return_to_call", here)
            return self.origin(callee, ret, stage, inner, (fn, bound.arguments[args[0].arg], context, caller), depth+1)
        if stage == "text":
            op, child = text_step(n)
            next_stage = stage
        else:
            op, child, next_stage = numeric_step(fn, n, stage)
        self.edge(self.node(fn, child, context), "input_to_operation", here)
        result = self.origin(fn, child, next_stage, context, caller, depth+1)
        self.ops.append(op)
        return result


def discover(m, fn):
    nodes = (list(ast.walk(fn.node)) if m["use"] == "interval" else
             [node for statement in fn.node.body for node in ast.walk(statement)])
    has_mod = any(isinstance(v, ast.Mod) for v in nodes)
    for n in nodes:
        if m["use"] == "interval":
            if isinstance(n, ast.If) and (has_mod or base.written_bounds(n.test, m["interval"])):
                yield n
        elif m["use"].startswith("join."):
            if isinstance(n, ast.JoinedStr) or isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "join":
                yield n
        elif m["use"] == "prefix.receiver":
            if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "startswith":
                yield n
        elif isinstance(n, ast.Compare) and any(isinstance(op, (ast.In, ast.NotIn)) for op in n.ops):
            yield n


def positions(m, g, fn, n):
    """Validate whole use, then return its exact operand occurrences and local constraints."""
    use = m["use"]
    if use == "interval":
        if n not in fn.node.body:
            raise Undetermined("scope_or_control_flow")
        reads, bounds = base.interval(n.test)
        g.edge(g.node(fn, n.test), "guard_predicate", g.node(fn, n))
        return reads, bounds, []
    if use.startswith("join."):
        if (isinstance(n, ast.JoinedStr) and len(n.values) == 3 and string_literal(n.values[1], " ")
                and all(isinstance(v, ast.FormattedValue) and v.conversion == -1 and v.format_spec is None
                        for v in (n.values[0], n.values[2]))):
            values = [n.values[0].value, n.values[2].value]
        elif (isinstance(n, ast.Call) and string_literal(n.func.value, " ") and not n.keywords and len(n.args) == 1
              and isinstance(n.args[0], (ast.Tuple, ast.List)) and len(n.args[0].elts) == 2):
            values = n.args[0].elts
        else:
            raise Undetermined("join_positions_open")
        return [values[int(use[-1])]], None, []
    if use == "prefix.receiver":
        if len(n.args) != 1 or n.keywords or isinstance(n.args[0], ast.Starred):
            raise Undetermined("prefix_call_open")
        return [n.func.value], None, []
    if len(n.ops) != 1 or not isinstance(n.ops[0], ast.In):
        raise Undetermined("membership_form_open")
    container = n.comparators[0]
    if isinstance(container, ast.Name):
        if calls.bindings(fn.node, container.id):
            stmt = assignment(fn, container)
        else:
            stmt = next((s for s in fn.tree.body if isinstance(s, ast.Assign) and len(s.targets) == 1
                         and isinstance(s.targets[0], ast.Name) and s.targets[0].id == container.id
                         and calls.unique_binding(fn.tree, container.id, s.targets[0])), None)
            if stmt is None:
                raise Undetermined("container_origin_open")
        g.edge(g.node(fn, stmt.value), "assigned_value", g.node(fn, stmt))
        g.edge(g.node(fn, stmt), "container_definition", g.node(fn, container))
        container = stmt.value
    if string_literal(container):
        return [], None, [dict(rule="character_string_is_not_reply_set")]
    if not isinstance(container, ast.Set):
        raise Undetermined("reply_set_open")
    original = n.comparators[0]
    if isinstance(original, ast.Name) and not assigned(fn, original.id, original):
        raise Undetermined("reply_set_escape_or_mutation")
    for member in container.elts:
        if not string_literal(member):
            typed = Graph(g.src, g.trees)
            typed.origin(fn, member, "text")
            g.nodes.update(typed.nodes)
            g.edges.extend(typed.edges)
            g.premises.extend(typed.premises)
        g.edge(g.node(fn, member), "reply_member", g.node(fn, container))
    g.edge(g.node(fn, original), "membership_container", g.node(fn, n))
    return [n.left], None, []


def examine(src, trees, fn, site, m, type_policy):
    g = Graph(src, trees)
    use = g.node(fn, site)
    address = [fn.path, fn.node.name, site.lineno]
    row = dict(subject=address, consumer=use, role=m["use"], nodes=g.nodes, edges=g.edges, operations=g.ops,
               premises=g.premises, differences=[])
    try:
        scope(fn)
        reads, bounds, diff = positions(m, g, fn, site)
        if reads:
            stage = "mod" if m["theory"] == "integer" else "text"
            origin_slot, origin = g.origin(fn, reads[0], stage)
            row.update(origin=origin, slot=origin_slot, bounds=bounds, used_values=[])
            for i, operand in enumerate(reads):
                if i and (not isinstance(operand, ast.Name) or operand.id != reads[0].id):
                    raise Undetermined("multiple_comparison_operands")
                occurrence = g.node(fn, operand)
                row["used_values"].append(occurrence)
                if i:
                    g.edge(g.node(fn, assignment(fn, operand)), "read_definition", occurrence)
                g.edge(occurrence, f"{m['use']}[{i}]", use)
            definition = "lesson:" + m["event"]
            g.edge(definition, "applied_to", origin)
            if m["origin_slot"] is not None and m["origin_slot"] != origin_slot:
                diff.append(dict(rule="distinct_formal_slot", actual=origin_slot, wanted=m["origin_slot"]))
            if m["source_event"] and (len(fn.node.args.posonlyargs + fn.node.args.args) != 1 or fn.node.args.vararg):
                raise Undetermined("speech_interface_ambiguous")
            if m["theory"] == "integer":
                diff.extend(numeric_difference(m, g.ops, bounds, bool(diff)))
            else:
                if g.premises and type_policy != "conditional":
                    raise Undetermined("exact_str_unproved")
                diff.extend(text_difference([s["op"] for s in m["program"]], g.ops))
                if not g.producer:
                    raise Undetermined("producer_projection_open")
                row["subject"] = g.producer
            row["operation"] = use if m["use"] == "interval" else g.producer_id
            row["fact_id"] = "point:" + row["operation"] + ":" + m["form"]["effect"][0]
            g.edge(use, "supports_at_point", row["fact_id"])
        row.update(state="incompatible" if diff else "proved", differences=diff)
    except Undetermined as exc:
        row.update(state="unresolved", reason=str(exc))
    return row


def build(src, trees, m, type_policy):
    rows = []
    for path, tree in sorted(trees.items()):
        if m["domain"] not in PurePosixPath(path).stem.split("_"):
            continue
        for fn in tree.body:
            if isinstance(fn, ast.FunctionDef):
                owner = Function(path, tree, fn)
                rows.extend(examine(src, trees, owner, n, m, type_policy) for n in discover(m, owner))
    matches = [r for r in rows if r["state"] == "proved"]
    reason = None
    if any(r["state"] == "unresolved" for r in rows):
        reason = "unresolved_competitor"
    elif len(matches) != 1:
        reason = "ambiguous" if matches else "no_match_in_scope"
    return dict(snapshot=src.commit, manifest=dict(src.manifest), candidates=rows,
                selected=None if reason else matches[0]["subject"], reason=reason)


VALUE_EDGES = {"assigned_value", "read_definition", "actual_to_formal", "read_formal",
               "return_to_call", "input_to_operation"}


def verify_links(row, meaning):
    """Check graph connectivity independent of AST rebuilding, for either theory."""
    origin, consumer = row["origin"], row["consumer"]
    edges = row["edges"]
    if ["lesson:" + meaning["event"], "applied_to", origin] not in edges:
        raise Undetermined("unbound_origin")
    downstream = defaultdict(list)
    for parent, kind, child in edges:
        if kind in VALUE_EDGES:
            if parent not in row["nodes"] or child not in row["nodes"]:
                raise Undetermined("missing_value_witness")
            downstream[parent].append(child)
    reached, pending = {origin}, [origin]
    while pending:
        for child in downstream[pending.pop()]:
            if child not in reached:
                reached.add(child)
                pending.append(child)
    if not row["used_values"] or consumer not in row["nodes"]:
        raise Undetermined("unbound_consumer")
    for i, occurrence in enumerate(row["used_values"]):
        if occurrence not in reached or [occurrence, f"{meaning['use']}[{i}]", consumer] not in edges:
            raise Undetermined("unbound_consumer")
    if row["operation"] != consumer and row["operation"] not in reached:
        raise Undetermined("unbound_producer")
    if [consumer, "supports_at_point", row["fact_id"]] not in edges:
        raise Undetermined("unbound_fact")


def exact_operation(src, trees, catalog, certificate, meaning):
    winner, = [r for r in certificate["candidates"] if r["state"] == "proved"]
    matches = [r for r in catalog if r.subject == certificate["selected"]]
    kind = "guard" if meaning["use"] == "interval" else "assign"
    return (len(matches) == 1 and matches[0].kind == kind and
            Graph(src, trees).node(matches[0].fn, matches[0].node) == winner["operation"])


def application_refs(winner, candidates):
    """Project the reached use's prerequisites from the rebuilt, admitted graph."""
    required = VALUE_EDGES | {"guard_predicate", "membership_container", "container_definition",
                              "reply_member", "resolves_import", "exact_str_at_entry"}
    required.update(f"{winner['role']}[{i}]" for i in range(len(winner["used_values"])))
    parents = defaultdict(list)
    for parent, kind, child in winner["edges"]:
        if kind in required:
            parents[child].append(parent)

    pending = [winner["consumer"]]
    visited = set()
    refs = {}

    def cite(row, node):
        ref = row["nodes"][node]["ref"]
        refs[ref["path"], ref["start"], ref["end"]] = ref

    while pending:
        node = pending.pop()
        if node not in visited:
            visited.add(node)
            cite(winner, node)
            pending.extend(parents[node])

    for row in candidates:
        # Conditional inputs are named even when used to exclude a competitor.
        for premise in row["premises"]:
            cite(row, premise["formal"])
        if row is not winner and any(d["rule"] == "text_counterexample" for d in row["differences"]):
            for guard, kind, formal in row["edges"]:
                if kind == "exact_str_at_entry":
                    cite(row, guard)
                    cite(row, formal)
    return [refs[key] for key in sorted(refs)]


def admit(src, events, question, knowledge, record, type_policy="conditional"):
    try:
        return checked_view(src, events, question, knowledge, record, type_policy)
    except (KeyError, IndexError, TypeError) as exc:
        raise Undetermined("malformed_certificate") from exc


def checked_view(src, events, question, knowledge, record, type_policy):
    meaning = read(events, question, knowledge)
    for row in record["application"]["candidates"]:
        if row["state"] == "proved":
            verify_links(row, meaning)
    src.current()
    trees = {p:ast.parse(b) for p,b in src.raw.items()}
    actual = build(src, trees, meaning, type_policy)
    if not base.identical(record["meaning"], meaning) or not base.identical(record["application"], actual):
        raise Undetermined("application_certificate_mismatch")
    address, packet = actual["selected"], record["proof"]
    if (not address or packet["selected"] != address or packet["snapshot"] != src.commit
            or packet["state"] != "answered" or not packet["closure"]["closed"]):
        raise Undetermined(actual["reason"] or "executor_incomplete")
    if not exact_operation(src, trees, binding.candidates(trees), actual, meaning):
        raise Undetermined("operation_unavailable")
    ob = base.relations.old.Obligation.from_question(question, meaning["form"])
    if not base.check(src, address, ob, packet)["closed"]:
        raise Undetermined("closure_refusal")
    view = base.public_view(src, address, ob, packet)
    if view["state"] != "answered":
        raise Undetermined("public_view_refusal")
    winner, = [r for r in actual["candidates"] if r["state"] == "proved"]
    premises = {p["formal"]: p for r in actual["candidates"] for p in r["premises"]}
    view["application_fact"] = dict(confirmed=meaning["event"], source=winner["origin"], role=winner["role"],
                                    consumer=winner["consumer"], premises=list(premises.values()), boundary="at reached use",
                                    operations=winner["operations"], fact=winner["fact_id"],
                                    refs=application_refs(winner, actual["candidates"]))
    encoded = json.dumps([meaning,actual], ensure_ascii=False, sort_keys=True, separators=(",",":")).encode()
    view["application_fact"]["certificate_sha256"] = hashlib.sha256(encoded).hexdigest()
    if meaning["theory"] == "text":
        subject = winner["nodes"][winner["origin"]]["syntax"].split(":")[0]
        names = []
        for key in premises:
            owner = next(row for row in actual["candidates"] if key in row["nodes"])
            names.append(key.split("/")[-2].split("@")[0] + "." + owner["nodes"][key]["syntax"].split(":")[0])
        condition = "При точном типе str входов " + ", ".join(names) + ", " if names else ""
        if meaning["source_event"]:
            condition += "при привязке входной речевой фразы к единственному позиционному параметру, "
        role = {"join.0":"первый фрагмент", "join.1":"второй фрагмент", "prefix.receiver":"проверяемая строка",
                "membership.needle":"искомый элемент"}[winner["role"]]
        view["application_fact"]["text"] = (condition + "в достигнутой операции "
            + winner["nodes"][winner["consumer"]]["syntax"] + " роль «" + role
            + "» занимает результат преобразования " + subject + " по подтверждённому определению "
            + meaning["event"] + ".")
    if "public" in record and not base.identical(record["public"], view):
        raise Undetermined("public_view_mismatch")
    return view


def apply(src, events, question, knowledge=True, type_policy="conditional"):
    record = dict(state="insufficient")
    try:
        m = read(events, question, knowledge)
        record["meaning"] = m
        def select(rows, trees, planner):
            cert = build(src, trees, m, type_policy)
            record["application"] = cert
            if cert["reason"]:
                raise base.relations.old.Gap(cert["reason"])
            if not exact_operation(src, trees, rows, cert, m):
                raise base.relations.old.Gap("operation_unavailable")
            return cert["selected"]
        record["proof"] = base.relations.core.run(src, question, None, m["form"], "obligation", 6, selector=select)
        record["public"] = admit(src, events, question, knowledge, record, type_policy)
        record["state"] = "answered"
    except Undetermined as exc:
        record["reason"] = str(exc)
    return record
