"""Local unary operation rules. No catalog, selector, admission or renderer."""
import ast
from itertools import product

import skynet_call_sites as calls
from meaning import Undetermined
from application import literal


def standard(fn, name):
    return not calls.bindings(fn.node, name) and calls.unique_binding(fn.tree, name, None)


def numeric_step(fn, node, stage):
    if stage == "mod":
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and (literal(node.right) or 0) >= 2:
            return ("mod", literal(node.right)), node.left, "division"
        raise Undetermined("modulo_not_established")
    if stage == "division" and isinstance(node, ast.BinOp) and isinstance(node.op, ast.FloorDiv) and (literal(node.right) or 0) > 0:
        return ("div", literal(node.right)), node.left, "division"
    symbol, following = ("abs", "conversion") if stage == "division" else ("int", "formal")
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == symbol
            and standard(fn, symbol) and not node.keywords and len(node.args) == 1):
        return (symbol, None), node.args[0], following
    raise Undetermined("unproved_builtin_" + symbol)


def string_literal(n, value=None):
    return isinstance(n, ast.Constant) and type(n.value) is str and (value is None or n.value == value)


def text_step(node):
    if (isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or) and len(node.values) == 2
            and string_literal(node.values[1], "")):
        return "identity", node.values[0]
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or node.keywords:
        raise Undetermined("opaque_text_expression")
    method, receiver = node.func.attr, node.func.value
    if method in {"strip", "lower", "upper", "casefold"} and not node.args:
        return method, receiver
    if (method == "replace" and len(node.args) == 2 and string_literal(node.args[0])
            and len(node.args[0].value) == 1 and string_literal(node.args[1], "")):
        return "delete:" + node.args[0].value, receiver
    if method == "join" and string_literal(receiver, " ") and len(node.args) == 1:
        split = node.args[0]
        if (isinstance(split, ast.Call) and isinstance(split.func, ast.Attribute) and split.func.attr == "split"
                and not split.args and not split.keywords):
            return "collapse", split.func.value
    raise Undetermined("unsupported_text_operation")


def numeric_difference(m, steps, bounds, distinct_origin):
    divisor = 1
    for op, value in steps:
        if op == "div":
            divisor *= value
    modulus = steps[-1][1]
    result = []
    d, b = m["divisor"], m["base"]
    if (divisor, modulus) != (d, b):
        n = min(d, divisor) if d != divisor else d * min(b, modulus)
        result.append(dict(rule="quantity_counterexample", integer=n, actual=n // divisor % modulus, wanted=n // d % b))
    if bounds != m["interval"]:
        lo, hi = bounds
        a, z = m["interval"]
        for digit in range(b):
            if ((lo is None or lo <= digit) and (hi is None or digit <= hi)) != (a <= digit <= z):
                result.append(dict(rule="different_written_integer_constraint", actual=bounds, wanted=[a,z], digit=digit))
                break
        else:
            if not result and not distinct_origin:
                raise Undetermined("different_bounds_equivalent_on_digit_domain")
    return result


def normal(steps):
    result = []
    for op in steps:
        if op == "identity" or op.startswith("keep:"):
            continue
        if result and result[-1] in ("strip", "collapse") and op in ("strip", "collapse"):
            result[-1] = "collapse" if "collapse" in (result[-1], op) else "strip"
        else:
            result.append(op)
    return result


def evaluate(steps, s):
    for op in steps:
        if op == "collapse":
            s = " ".join(s.split())
        elif op.startswith("delete:"):
            s = s.replace(op[7:], "")
        elif op != "identity" and not op.startswith("keep:"):
            s = {"lower":str.lower, "upper":str.upper, "casefold":str.casefold, "strip":str.strip}[op](s)
    return s


def text_difference(wanted, actual):
    if normal(wanted) == normal(actual):
        return []
    chars = ["A", "ß", "\t", " ", *(s[7:] for s in wanted + actual if s.startswith("delete:"))]
    for width in range(1, 4):
        for letters in product(dict.fromkeys(chars), repeat=width):
            s = "".join(letters)
            a, b = evaluate(actual, s), evaluate(wanted, s)
            if a != b:
                return [dict(rule="text_counterexample", input=s, actual=a, wanted=b)]
    raise Undetermined("text_equivalence_open")
