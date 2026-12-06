"""Known-address Core 0.36. Proof acquisition and independent closure admission."""
import ast
from time import perf_counter
from types import MappingProxyType

import skynet_relation_proof as old

lab = old.lab
MODES = ("original35", "local", "obligation")


class Snapshot(old.Snapshot):
    manifest = MappingProxyType({**old.Snapshot.manifest,
                                "modules/timer_service.py": "371a1ea0462e295fd1f2a0fb1c70b3512d54527f",
                                "modules/audio_control.py": "f022954018113b59e1a1e1c9c25db567a2bcf1c6"})


FIXTURE = "docs/maintenance/core_36/control_fixture.py"


class ControlSnapshot(old.Snapshot):
    commit = expected_commit = "c602429fb8d32ffc9d1635fe664470a2b6517621"
    manifest = MappingProxyType({FIXTURE: "017b7dcdb3807deafcd203b5d291a78436794f03"})


class Syntax:
    """A module-local AST ordinal distinguishes even identical extents and syntax."""
    def __init__(self, trees):
        self.ordinals = {p: {n: i for i, n in enumerate(ast.walk(tree))}
                         for p, tree in trees.items()}

    def address(self, fn, node):
        ids = self.ordinals[fn.path]
        return f"{fn.path}@{ids[fn.node]}/{ids[node]}"

    def key(self, fn, node, context):
        return ">".join((*context, self.address(fn, node)))


class Proof(old.Proof):
    def __init__(self, *args):
        super().__init__(*args)
        self.syntax = Syntax(self.trees)
        self.nodes = {}
        self.stack = []

    def discover(self, fn, expr, context):
        key = self.syntax.key(fn, expr, context)
        if key not in self.nodes:
            self.nodes[key] = dict(state="discovered", transitions=["discovered"], needs=[], facts=[],
                                   expression=ast.unparse(expr), syntax=type(expr).__name__, scope=fn.node.name)
        return key

    def source(self, fn, expr, local_depth=0, call_depth=0):
        context = ()
        if self.stack:
            enclosing, parent_site, context, depth = self.stack[-1]
            if call_depth > depth:
                context = (*context, parent_site)
        site = self.syntax.address(fn, expr)
        key = self.discover(fn, expr, context)
        if self.stack and key not in self.nodes[enclosing]["needs"]:
            self.nodes[enclosing]["needs"].append(key)
        record = self.nodes[key]
        if record["state"] == "proved":
            return
        if record["state"] != "discovered":
            raise old.Gap("open_dependency:" + record["state"])
        def enter(state):
            record["state"] = state
            record["transitions"].append(state)
        self.stack.append((key, site, context, call_depth))
        enter("investigating")
        try:
            record["anchor"] = self.pins(fn, expr)[0]
            if isinstance(expr, (ast.BinOp, ast.UnaryOp, ast.Compare, ast.Tuple, ast.BoolOp, ast.IfExp)):
                for child in ast.iter_child_nodes(expr):
                    if isinstance(child, ast.expr):
                        record["needs"].append(self.discover(fn, child, context))
            self.expand_source(fn, expr, local_depth, call_depth)
        except Exception:
            enter("unconfirmed")
            raise
        else:
            enter("proved")
        finally:
            self.stack.pop()

    def fact(self, fn, node, text, extras=()):
        super().fact(fn, node, text, extras)
        if self.stack:
            self.nodes[self.stack[-1][0]]["facts"].append(len(self.p.rows) - 1)

    def prove(self, row):
        super().prove(row)
        self.p.step("check_closure", str(row.subject))


def run(src, question, address, form, mode, budget, *, selector=None):
    if mode == "original35":
        return old.run(src, question, address, form, "obligation", budget)
    if mode not in MODES:
        raise ValueError("arm")
    from skynet_closure_check import check
    started = perf_counter()
    proofs = []
    def factory(*args):
        proof = Proof(*args)
        proofs.append(proof)
        return proof
    out = old.run(src, question, address, form, mode, budget, proof_factory=factory, selector=selector)
    out["nodes"] = proofs[0].nodes
    out["closure"] = dict(closed=False, reason="no_complete_proposal")
    if out["state"] == "answered":
        ob = old.Obligation.from_question(question, form)
        out["closure"] = check(src, out["selected"], ob, out)
        if perf_counter() - started > 25:
            out["closure"] = dict(closed=False, reason="deadline")
        if not out["closure"]["closed"]:
            out["state"] = "partial" if out["claims"] else "insufficient"
            out["gaps"].append("closure:" + out["closure"]["reason"])
    return out
