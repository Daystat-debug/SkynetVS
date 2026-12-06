"""Independently derive a required proof from fresh snapshot bytes and the question frame."""
import ast

from skynet_dependency_closure import Syntax, lab, old

Gap = old.Gap


def projection(row, ob):
    stmt = row.node
    kind = ob.projection
    if kind == "branch":
        if not isinstance(stmt, ast.If) or len(stmt.body) != 1 or not isinstance(
                stmt.body[0], (ast.Return, ast.Raise, ast.Assign)):
            raise Gap("branch")
        return stmt.body[0]
    if not isinstance(stmt, (ast.Assign, ast.Return)):
        raise Gap("operation")
    value = stmt.value
    if kind == "value":
        return value
    if not isinstance(value, ast.Call) or any(isinstance(v, ast.Starred) for v in value.args) or any(
            k.arg is None for k in value.keywords):
        raise Gap("call_shape")
    if kind in {"arg0", "arg1"}:
        pos = int(kind[-1])
        if pos >= len(value.args):
            raise Gap("argument")
        return value.args[pos]
    if kind == "keyword":
        choices = [k.value for k in value.keywords if k.arg == ob.key]
    else:
        ds = [v for v in (*value.args, *(k.value for k in value.keywords)) if isinstance(v, ast.Dict)]
        if len(ds) != 1 or any(not isinstance(k, ast.Constant) or type(k.value) != str for k in ds[0].keys):
            raise Gap("mapping")
        choices = [v for k, v in zip(ds[0].keys, ds[0].values) if k.value == ob.key]
    if len(choices) != 1:
        raise Gap("projection")
    return choices[0]


class Checker:
    def __init__(self, src, packet):
        self.src, self.packet = src, packet
        self.trees = {p: ast.parse(raw) for p, raw in src.raw.items()}
        self.syntax = Syntax(self.trees)
        self.refs = {lab.host.checked_item(src, ref)["ref_id"]: ref for ref in packet["evidence"]}
        self.required = set()
        self.pending = set()

    def pin(self, fn, n, header=False):
        return self.src.span(fn.path, n.lineno, n.lineno if header else n.end_lineno)["ref"]["id"]

    def claim(self, parts, pins, indices=None):
        rows = self.packet["claims"]
        for i in range(len(rows)) if indices is None else indices:
            if type(i) != int or not 0 <= i < len(rows):
                raise Gap("claim_index")
            c = rows[i]
            ids = {r["id"] for r in c["refs"] if self.refs.get(r["id"]) == r}
            if set(pins) <= ids and all(part in c["text"] for part in parts):
                return
        raise Gap("missing_claim:" + parts[0])

    def source(self, fn, n, context=()):
        key = self.syntax.key(fn, n, context)
        if key in self.pending:
            raise Gap("cycle")
        if key in self.required:
            return key
        self.pending.add(key)
        rec = self.packet["nodes"].get(key)
        pin = self.pin(fn, n)
        if (not rec or rec.get("anchor", {}).get("ref_id") != pin or pin not in self.refs
                or rec.get("expression") != ast.unparse(n) or rec.get("syntax") != type(n).__name__):
            raise Gap("missing_node:" + key)
        facts = rec["facts"]
        children = []
        if isinstance(n, ast.Name):
            sites = lab.calls.bindings(fn.node, n.id)
            if len(sites) == 1 and isinstance(sites[0], ast.arg):
                self.claim([f"операнд {n.id} — параметр {fn.node.name}"], [pin, self.pin(fn, sites[0])], facts)
            else:
                decl = lab.definition(fn, n, self.trees) if sites else None
                if decl is not None and len(decl.targets) == 1 and isinstance(decl.targets[0], ast.Name):
                    self.claim([ast.unparse(decl)], [pin, self.pin(fn, decl)], facts)
                    children.append((fn, decl.value, context))
                else:
                    literal = [s for s in fn.tree.body if isinstance(s, ast.Assign) and len(s.targets) == 1
                               and isinstance(s.targets[0], ast.Name) and s.targets[0].id == n.id
                               and isinstance(s.value, ast.Constant) and lab.calls.unique_binding(fn.tree, n.id, s.targets[0])]
                    if sites or len(literal) != 1:
                        raise Gap("unresolved_name:" + n.id)
                    self.claim([ast.unparse(literal[0])], [pin, self.pin(fn, literal[0])], facts)
        elif isinstance(n, ast.Call):
            target = lab.direct_definition(fn, n, self.trees)
            if target:
                callee, imp, bound = target
                body = list(callee.node.body)
                if ast.get_docstring(callee.node) is not None:
                    body = body[1:]
                if len(body) != 1 or not isinstance(body[0], ast.Return) or body[0].value is None:
                    raise Gap("callee_paths")
                ret = body[0]
                reads = {x.id for x in ast.walk(ret.value) if isinstance(x, ast.Name)}
                formals = set(lab.calls.signature(callee.node).parameters)
                if (reads & formals) - set(bound.arguments):
                    raise Gap("missing_actual")
                pins = [pin, self.pin(callee, ret), self.pin(callee, callee.node, True)]
                if fn.path != callee.path:
                    pins.append(self.pin(fn, imp))
                binding = []
                for formal, actual in bound.arguments.items():
                    if not isinstance(actual, ast.expr):
                        raise Gap("variadic_actual")
                    binding.append(f"{formal} = {ast.unparse(actual)}")
                    if formal in reads:
                        children.append((fn, actual, context))
                    elif not isinstance(actual, ast.Constant):
                        raise Gap("unused_operand_effect")
                self.claim([ast.unparse(n), ast.unparse(ret.value), *binding], pins, facts)
                children.append((callee, ret.value, (*context, self.syntax.address(fn, n))))
            elif lab.normalization(fn) and n is fn.node.body[0].value:
                children.extend((fn, v, context) for v in ast.walk(n) if isinstance(v, ast.Name))
            elif (isinstance(n.func, ast.Name) and n.func.id in {"abs","int","float","max","min","len","round","str"}
                  and not lab.calls.bindings(fn.node, n.func.id) and lab.calls.unique_binding(fn.tree, n.func.id, None)
                  and not n.keywords):
                children.extend((fn, arg, context) for arg in n.args)
            else:
                raise Gap("unknown_call")
        elif isinstance(n, (ast.BinOp, ast.UnaryOp, ast.Compare, ast.Tuple, ast.BoolOp, ast.IfExp)):
            children.extend((fn, v, context) for v in ast.iter_child_nodes(n) if isinstance(v, ast.expr))
        elif not isinstance(n, ast.Constant):
            raise Gap("unsupported_expression")
        expected = {self.source(*child) for child in children}
        if not expected <= set(rec["needs"]):
            raise Gap("missing_edge:" + key)
        self.pending.remove(key)
        self.required.add(key)
        return key

    def concrete(self, r, ob):
        # Re-evaluate the specific premise algebra on this snapshot, including earlier exits.
        fn = r.fn
        if ob.premise_kind != "first_text_second_spaces" or len(fn.node.args.args) != 2:
            raise Gap("concrete_premise")
        left, right = (a.arg for a in fn.node.args.args)
        origins, path_pins = {}, []
        for s in fn.node.body:
            if s is fn.node.body[0] and ast.get_docstring(fn.node) is not None:
                continue
            if isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name):
                call = s.value
                if not isinstance(call, ast.Call) or len(call.args) != 1 or not isinstance(call.args[0], ast.Name):
                    raise Gap("concrete_binding")
                target = lab.direct_definition(fn, call, self.trees)
                raw = call.args[0].id
                if not target or not lab.normalization(target[0]) or raw not in {left, right} or s.targets[0].id in {left, right}:
                    raise Gap("concrete_source")
                callee, imp, _ = target
                pins = [self.pin(fn, s), self.pin(callee, callee.node.body[0])]
                if callee.path != fn.path:
                    pins.append(self.pin(fn, imp))
                self.claim([ast.unparse(s), ast.unparse(callee.node.body[0].value)], pins)
                origins[s.targets[0].id] = raw
                path_pins.extend(pins)
                continue
            if not (isinstance(s, ast.If) and not s.orelse and isinstance(s.test, ast.UnaryOp)
                    and isinstance(s.test.op, ast.Not) and isinstance(s.test.operand, ast.Name)
                    and s.test.operand.id in origins and len(s.body) == 1 and isinstance(s.body[0], ast.Return)):
                raise Gap("concrete_control")
            path_pins.append(self.pin(fn, s.test))
            if origins[s.test.operand.id] == right:
                ret = s.body[0]
                if s is not r.node or not isinstance(ret.value, ast.Name) or ret.value.id not in origins:
                    raise Gap("concrete_target")
                self.claim([ast.unparse(s.test), ast.unparse(ret), "нормализованный текст " + origins[ret.value.id]],
                           [*path_pins, self.pin(fn, ret)])
                return
        raise Gap("missing_concrete_exit")

    def verify(self, address, ob):
        rows = [r for r in lab.candidates(self.trees) if r.subject == address]
        if len(rows) != 1 or ob.direction == "actual" or ob.boundary == "observed":
            raise Gap("unavailable_scope")
        r, = rows
        if ob.effect == "concrete_consequence":
            self.concrete(r, ob)
            return
        obj = projection(r, ob)
        if ob.boundary == "entry":
            prior = r.fn.node.body[:r.fn.node.body.index(r.node)] if r.node in r.fn.node.body else [r.node]
            if ast.get_docstring(r.fn.node) and prior and prior[0] is r.fn.node.body[0]:
                prior = prior[1:]
            if prior or not isinstance(obj, ast.Constant):
                raise Gap("entry_unproved")
        pins = [self.pin(r.fn, obj)]
        if ob.direction == "conditional":
            parts = [ast.unparse(r.node.test), ast.unparse(obj)]
            pins.append(self.pin(r.fn, r.node.test))
        elif ob.projection == "value":
            parts = ["вычисляется выражение " + ast.unparse(obj)]
            pins.append(self.pin(r.fn, r.node))
        else:
            call = r.node.value
            label = ob.key or str(int(ob.projection[-1]) + 1)
            parts = [f"вызове {ast.unparse(call.func)} для {label} задано выражение {ast.unparse(obj)}."]
            pins.append(self.pin(r.fn, call))
            if ob.direction == "origin" and not isinstance(obj, ast.Constant):
                siblings = [*call.args, *(k.value for k in call.keywords)]
                for v in siblings:
                    if v is obj:
                        continue
                    others = v.values if isinstance(v, ast.Dict) and obj in v.values else [v]
                    if any(x is not obj and not isinstance(x, (ast.Name, ast.Constant)) for x in others):
                        raise Gap("sibling_effect")
        self.claim(parts, pins)
        if ob.direction == "origin":
            self.source(r.fn, obj)


def check(src, address, obligation, packet):
    try:
        gate = Checker(src, packet)
        gate.verify(address, obligation)
        if not packet["actions"] or packet["actions"][-1]["tool"] != "check_closure" or packet["actions"][-1]["target"] != str(address):
            raise Gap("admission_step_unavailable")
    except (Gap, lab.host.Rejected, KeyError, TypeError, ValueError, IndexError, RecursionError) as exc:
        return dict(closed=False, reason=str(exc))
    return dict(closed=True, required_nodes=len(gate.required))
