"""Bounded AST proof of applicability. Never executes inspected source."""
import ast
import json
from pathlib import PurePosixPath

import skynet_call_sites as calls
import skynet_relation_search as relations
from skynet_closure_check import check
from skynet_relation_view import public_view

from meaning import Undetermined, interpret


def literal(n):
    return n.value if isinstance(n, ast.Constant) and type(n.value) is int else None


def interval(test):
    """Reduce integer comparisons to closed bounds on one repeated local read."""
    parts = test.values if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And) else [test]
    reads, lower, upper = [], [], []
    for part in parts:
        if not isinstance(part, ast.Compare):
            raise Undetermined("opaque_predicate")
        for left, op, right in zip([part.left, *part.comparators], part.ops, part.comparators):
            reversed_order = literal(left) is not None
            name, number = (right, literal(left)) if reversed_order else (left, literal(right))
            if not isinstance(name, ast.Name) or number is None:
                raise Undetermined("nonliteral_or_indirect_bound")
            reads.append(name)
            if isinstance(op, ast.Eq):
                lower.append(number)
                upper.append(number)
            elif isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)):
                strict = isinstance(op, (ast.Lt, ast.Gt))
                is_lower = isinstance(op, (ast.Gt, ast.GtE)) != reversed_order
                if is_lower:
                    lower.append(number + strict)
                else:
                    upper.append(number - strict)
            else:
                raise Undetermined("comparison_operator")
    if len({n.id for n in reads}) != 1:
        raise Undetermined("multiple_comparison_operands")
    return reads, [max(lower) if lower else None, min(upper) if upper else None]


def written_integer(node):
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = literal(node.operand)
        if value is not None:
            return -value if isinstance(node.op, ast.USub) else value
    return literal(node)


def written_bounds(test, requested):
    """Nominate on visible comparisons. These signals never certify a predicate."""
    pending = [test]
    lower = upper = False
    all_literal = True
    equality = False
    while pending:
        part = pending.pop()
        if isinstance(part, ast.BoolOp):
            pending.extend(part.values)
            continue
        if isinstance(part, ast.UnaryOp) and isinstance(part.op, ast.Not):
            pending.append(part.operand)
            continue
        if not isinstance(part, ast.Compare):
            all_literal = False
            continue
        for left, op, right in zip([part.left, *part.comparators], part.ops, part.comparators):
            left_bound, right_bound = written_integer(left), written_integer(right)
            number_first = left_bound is not None
            if number_first == (right_bound is not None):
                all_literal = False
                continue
            if isinstance(op, ast.Eq):
                equality = True
                operand, value = (right, left_bound) if number_first else (left, right_bound)
                if isinstance(operand, ast.Name) or requested[0] <= value <= requested[1]:
                    return True
            elif isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)):
                if isinstance(op, (ast.Gt, ast.GtE)) != number_first:
                    lower = True
                else:
                    upper = True
            else:
                all_literal = False
    # Keep whole literal equality predicates even for an indirect operand outside the range.
    # Opposite bound directions merely nominate; interval() later checks the whole guard.
    return (lower and upper) or (all_literal and equality)


class Derivation:
    def __init__(self, src, path, tree, fn, guard):
        self.src, self.path, self.tree, self.fn, self.guard = src, path, tree, fn, guard
        self.steps = []

    def pin(self, node):
        raw = self.src.span(self.path, node.lineno, node.end_lineno)["ref"]
        locator = calls.with_url(self.src, raw, self.path, node.lineno, node.end_lineno)
        relations.lab.host.checked_item(self.src, locator)
        return dict(ref=locator, columns=[node.col_offset, node.end_col_offset], syntax=ast.unparse(node))

    def local(self, name):
        sites = calls.bindings(self.fn, name.id)
        if len(sites) != 1:
            raise Undetermined("binding_missing_or_reassigned")
        for stmt in self.fn.body:
            if (isinstance(stmt, ast.Assign) and stmt.targets == sites and stmt.end_lineno < name.lineno
                    and stmt.end_lineno < self.guard.lineno):
                self.steps.append(dict(rule="single_dominating_local", read=self.pin(name), definition=self.pin(stmt)))
                return stmt.value
        raise Undetermined("definition_not_dominating_local")

    def builtin(self, n, symbol):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == symbol
                and len(n.args) == 1 and not n.keywords and not calls.bindings(self.fn, symbol)
                and calls.unique_binding(self.tree, symbol, None)):
            raise Undetermined("unproved_builtin_" + symbol)
        self.steps.append(dict(rule="standard_builtin_" + symbol, site=self.pin(n)))
        return n.args[0]

    def expand(self, n):
        while isinstance(n, ast.Name):
            n = self.local(n)
        return n

    def value(self, read):
        n = self.expand(read)
        if not isinstance(n, ast.BinOp) or not isinstance(n.op, ast.Mod) or (literal(n.right) or 0) < 2:
            raise Undetermined("modulo_not_established")
        modulus = literal(n.right)
        self.steps.append(dict(rule="exact_integer_modulo", site=self.pin(n)))
        n = self.expand(n.left)
        divisor = 1
        while isinstance(n, ast.BinOp) and isinstance(n.op, ast.FloorDiv) and (literal(n.right) or 0) > 0:
            divisor *= literal(n.right)
            self.steps.append(dict(rule="positive_floor_division", site=self.pin(n)))
            n = self.expand(n.left)
        conversion = self.expand(self.builtin(n, "abs"))
        raw = self.builtin(conversion, "int")
        args = self.fn.args.posonlyargs + self.fn.args.args
        if not isinstance(raw, ast.Name):
            raise Undetermined("origin_not_positional_formal")
        slots = [i for i, a in enumerate(args) if a.arg == raw.id and calls.bindings(self.fn, raw.id) == [a]]
        if len(slots) != 1:
            raise Undetermined("origin_not_unique")
        slot, = slots
        self.steps.append(dict(rule="positional_formal", read=self.pin(raw), formal=self.pin(args[slot])))
        return dict(slot=slot, formal=raw.id, conversion=self.pin(conversion), divisor=divisor, modulus=modulus)

    def assess(self, meaning):
        fn = self.fn
        if (fn.decorator_list or self.guard not in fn.body or not calls.unique_binding(self.tree, fn.name, fn)
                or any(isinstance(n, (ast.Global, ast.Nonlocal, ast.ClassDef, ast.Lambda, ast.AsyncFunctionDef))
                       or isinstance(n, ast.FunctionDef) and n is not fn for n in ast.walk(fn))):
            raise Undetermined("scope_or_control_flow")
        for n in ast.walk(self.tree):
            if (isinstance(n, ast.Name) and n.id in {"__builtins__", "__import__"}
                    or isinstance(n, ast.alias) and (n.name in {"builtins", "*"} or n.asname == "__builtins__")
                    or isinstance(n, ast.Attribute) and isinstance(n.ctx, (ast.Store, ast.Del))
                    or isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                    and n.func.id in {"exec", "eval", "setattr", "delattr", "globals", "locals", "vars"}):
                raise Undetermined("dynamic_namespace")
        reads, bounds = interval(self.guard.test)
        value = self.value(reads[0])
        # All comparisons read the same uniquely bound, exact immutable int. Pin every occurrence.
        facts = dict(operands=[self.pin(n) for n in reads], bounds=bounds, value=value)
        differences = []
        if meaning["origin_slot"] is not None and value["slot"] != meaning["origin_slot"]:
            differences.append(dict(rule="distinct_formal_slot", actual=value["slot"], wanted=meaning["origin_slot"]))
        d, m, wanted_d, b = value["divisor"], value["modulus"], meaning["divisor"], meaning["base"]
        if (d, m) != (wanted_d, b):
            # First increment or first wrap distinguishes these positive-divisor functions.
            n = min(d, wanted_d) if d != wanted_d else d * min(m, b)
            actual, wanted = n // d % m, n // wanted_d % b
            if actual == wanted:
                raise Undetermined("quantity_difference_unproved")
            differences.append(dict(rule="quantity_counterexample", integer=n, actual=actual, wanted=wanted))
        if bounds != meaning["interval"]:
            lo, hi = bounds
            want_lo, want_hi = meaning["interval"]
            for digit in range(b):
                inside = (lo is None or lo <= digit) and (hi is None or digit <= hi)
                if inside != (want_lo <= digit <= want_hi):
                    differences.append(dict(rule="different_written_integer_constraint", actual=bounds,
                                            wanted=meaning["interval"], digit=digit))
                    break
            else:
                # The written bounds differ only outside the digit's domain. No counterexample.
                if not differences:
                    raise Undetermined("different_bounds_equivalent_on_digit_domain")
        return dict(**facts, state="incompatible" if differences else "proved", differences=differences)


def census(src, trees, meaning):
    candidates, scopes = [], []
    for path, tree in sorted(trees.items()):
        if meaning["domain"] not in PurePosixPath(path).stem.split("_"):
            continue
        for fn in tree.body:
            if not isinstance(fn, ast.FunctionDef):
                continue
            nodes = list(ast.walk(fn))
            has_mod = any(isinstance(n, ast.Mod) for n in nodes)
            guards = [n for n in nodes if isinstance(n, ast.If)
                      and (has_mod or written_bounds(n.test, meaning["interval"]))]
            if not guards:
                continue
            scopes.append([path, fn.name, fn.lineno])
            for guard in guards:
                derivation = Derivation(src, path, tree, fn, guard)
                row = dict(subject=[path, fn.name, guard.lineno], guard=derivation.pin(guard.test))
                try:
                    row.update(derivation.assess(meaning))
                except Undetermined as exc:
                    row.update(state="unresolved", reason=str(exc))
                candidates.append(dict(**row, steps=derivation.steps))
    matches = [r["subject"] for r in candidates if r["state"] == "proved"]
    if any(r["state"] == "unresolved" for r in candidates):
        reason = "unresolved_competitor"
    elif len(matches) > 1:
        reason = "ambiguous"
    elif not matches:
        reason = "no_match_in_scope"
    else:
        reason = None
    return dict(snapshot=src.commit, scopes=scopes, candidates=candidates, reason=reason,
                selected=None if reason else matches[0])


def from_bytes(src, meaning):
    src.current()
    return census(src, {p: ast.parse(raw) for p, raw in src.raw.items()}, meaning)


def identical(left, right):
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(right, sort_keys=True, allow_nan=False)


def admit(src, events, question, arithmetic, record):
    """Replay the language and application certificate before admitting the old client view."""
    meaning = interpret(events, question, arithmetic)
    if not identical(record["meaning"], meaning):
        raise Undetermined("meaning_mismatch")
    canonical = from_bytes(src, meaning)
    if not identical(record["application"], canonical):
        raise Undetermined("application_certificate_mismatch")
    address, packet = canonical["selected"], record["proof"]
    if (not address or packet["selected"] != address or packet["snapshot"] != src.commit
            or packet["state"] != "answered" or not packet["closure"]["closed"]):
        raise Undetermined(canonical["reason"] or "executor_incomplete")
    ob = relations.old.Obligation.from_question(question, meaning["form"])
    if not check(src, address, ob, packet)["closed"]:
        raise Undetermined("closure_refusal")
    view = public_view(src, address, ob, packet)
    if view["state"] != "answered":
        raise Undetermined("public_view_refusal")
    return view


def apply(src, events, question, arithmetic=True):
    record = dict(state="insufficient")
    try:
        meaning = interpret(events, question, arithmetic)
        record["meaning"] = meaning

        def select(rows, trees, planner):
            result = census(src, trees, meaning)
            record["application"] = result
            if result["reason"]:
                raise relations.old.Gap(result["reason"])
            if sum(r.subject == result["selected"] and r.kind == "guard" for r in rows) != 1:
                raise relations.old.Gap("operation_unavailable")
            return result["selected"]

        record["proof"] = relations.core.run(src, question, None, meaning["form"], "obligation", 6, selector=select)
        record["public"] = admit(src, events, question, arithmetic, record)
        record["state"] = "answered"
    except Undetermined as exc:
        record["reason"] = str(exc)
    return record
