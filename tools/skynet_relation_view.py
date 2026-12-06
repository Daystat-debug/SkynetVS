"""Closed output grammar for the Core 0.37 research client."""
import ast

from skynet_closure_check import Checker, Gap, lab, projection


def render(f):
    kind = f["kind"]
    if kind == "guard":
        return f"При достижении проверки и истинности {f['test']} ветвь содержит {f['effect']}."
    if kind == "argument":
        return f"В достигнутом вызове {f['callee']} для {f['slot']} задано выражение {f['value']}."
    if kind == "expression":
        label = "присваивании" if f["operation"] == "assign" else "возврате"
        return f"В достигнутом {label} вычисляется выражение {f['value']}."
    if kind == "formal":
        return f"Исходный операнд {f['name']} — параметр {f['owner']}."
    if kind == "local":
        return "Источник чтения задаётся присваиванием " + f["assignment"] + "."
    if kind == "literal":
        return "Источник имени в модуле — " + f["assignment"] + "."
    if kind == "call":
        bindings = ", ".join(f"{name} = {actual}" for name, actual in f["bindings"])
        return f"Вызов {f['call']} передаёт {bindings}. Выражение возврата {f['callee']}: {f['value']}."
    if kind == "normalize":
        return (f"Присваивание {f['assignment']} связывает {f['formal']} = {f['actual']}. "
                f"Преобразование строки задано как {f['value']}.")
    if kind == "concrete":
        return (f"При условии «{f['premise']}» срабатывает {f['test']}. Ветвь выполняет {f['effect']} "
                f"и возвращает нормализованный текст {f['source']}.")
    raise Gap("unrenderable_kind")


class View(Checker):
    def __init__(self, src, packet, address, ob):
        super().__init__(src, packet)
        rows = [r for r in lab.candidates(self.trees) if r.subject == address]
        if len(rows) != 1:
            raise Gap("unbound_address")
        self.row, = rows
        self.ob = ob
        self.stack = []
        self.checked = {}

    def source(self, fn, n, context=()):
        self.stack.append((fn, n))
        try:
            return super().source(fn, n, context)
        finally:
            self.stack.pop()

    def records(self):
        r, ob = self.row, self.ob
        if self.stack:
            fn, n = self.stack[-1]
            if isinstance(n, ast.Name):
                sites = lab.calls.bindings(fn.node, n.id)
                if len(sites) == 1 and isinstance(sites[0], ast.arg):
                    yield dict(kind="formal", name=n.id, owner=fn.node.name)
                elif sites:
                    decl = lab.definition(fn, n, self.trees)
                    if decl is not None:
                        yield dict(kind="local", assignment=ast.unparse(decl))
                else:
                    for decl in fn.tree.body:
                        if (isinstance(decl, ast.Assign) and len(decl.targets)==1
                                and isinstance(decl.targets[0], ast.Name) and decl.targets[0].id==n.id
                                and isinstance(decl.value, ast.Constant)):
                            yield dict(kind="literal", assignment=ast.unparse(decl))
            elif isinstance(n, ast.Call):
                resolved = lab.direct_definition(fn, n, self.trees)
                if resolved:
                    callee, _, bound = resolved
                    ret = callee.node.body[-1]
                    if isinstance(ret, ast.Return) and ret.value is not None:
                        yield dict(kind="call", call=ast.unparse(n), callee=callee.node.name,
                                   bindings=[[k,ast.unparse(v)] for k,v in bound.arguments.items()],
                                   value=ast.unparse(ret.value))
            return
        if ob.effect == "concrete_consequence":
            origins = {}
            for stmt in r.fn.node.body:
                if isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Call):
                    target = lab.direct_definition(r.fn, stmt.value, self.trees)
                    if target and lab.normalization(target[0]):
                        actual = ast.unparse(stmt.value.args[0])
                        origins[ast.unparse(stmt.targets[0])] = actual
                        yield dict(kind="normalize", assignment=ast.unparse(stmt), formal=next(iter(target[2].arguments)),
                                   actual=actual, value=ast.unparse(target[0].node.body[0].value))
                if stmt is r.node:
                    ret = stmt.body[0]
                    yield dict(kind="concrete", premise=ob.condition, test=ast.unparse(stmt.test),
                               effect=ast.unparse(ret), source=origins[ast.unparse(ret.value)])
                    return
            return
        obj = projection(r, ob)
        if ob.direction == "conditional":
            yield dict(kind="guard", test=ast.unparse(r.node.test), effect=ast.unparse(obj))
        elif ob.projection == "value":
            yield dict(kind="expression", operation="assign" if isinstance(r.node, ast.Assign) else "return",
                       value=ast.unparse(obj))
        else:
            yield dict(kind="argument", callee=ast.unparse(r.node.value.func),
                       slot=ob.key or str(int(ob.projection[-1])+1), value=ast.unparse(obj))

    def claim(self, parts, pins, indices=None):
        rows = self.packet["claims"]
        for fact in self.records():
            text = render(fact)
            if not all(p in text for p in parts):
                continue
            for i in range(len(rows)) if indices is None else indices:
                c = rows[i]
                if (set(c)=={"text","refs"} and text == c["text"]
                        and set(pins)=={r["id"] for r in c["refs"]}
                        and all(self.refs.get(r["id"])==r for r in c["refs"])):
                    self.checked[i] = dict(fact=fact, refs=[self.refs[k] for k in sorted(set(pins))])
                    return
        raise Gap("noncanonical_claim")


def public_view(src, address, ob, packet, binding=None, kind=None):
    empty = dict(state="insufficient", results=[], claims=[])
    if not address or not packet["claims"]:
        return empty
    complete = False
    try:
        gate = View(src, packet, address, ob)
    except (Gap, lab.host.Rejected, KeyError, TypeError, IndexError, ValueError):
        return empty
    try:
        gate.verify(address, ob)
        complete = (packet["state"] == "answered" and packet["actions"][-1]["tool"]=="check_closure"
                    and packet["actions"][-1]["target"]==str(address))
    except (Gap, lab.host.Rejected, KeyError, TypeError, IndexError, ValueError):
        pass
    if len(gate.checked) != len(packet["claims"]) or packet["state"]=="answered" and not complete:
        return empty
    results = [gate.checked[i] for i in sorted(gate.checked)]
    view = dict(state="answered" if complete else "partial", results=results,
                claims=[dict(text=render(rec["fact"]), refs=rec["refs"]) for rec in results])
    if binding is not None:
        row = gate.row
        obj = projection(row, ob)
        if ob.direction == "conditional":
            left, right = ast.unparse(row.node.test), ast.unparse(obj)
        elif ob.projection == "value":
            left = ast.unparse(obj)
            right = (ast.unparse(row.node.targets[0]) if isinstance(row.node, ast.Assign)
                     else "return " + row.fn.node.name)
        else:
            left = ast.unparse(obj)
            slot = ob.key or str(int(ob.projection[-1]) + 1)
            right = f"{ast.unparse(row.node.value.func)}[{slot}]"
        expected = dict(subject=row.subject, source=left, target=right, projection=ob.projection,
                        kind=kind)
        directions = {"pass":"use", "origin":"origin", "conditional":"conditional",
                      "transform":"compute", "produce":"compute"}
        if binding != expected or directions.get(expected["kind"]) != ob.direction:
            return empty
        view["relation"] = expected
        view["display"] = f"{left} → {right}"
    return view


def authentic_view(src, address, ob, packet, proposed, binding=None, kind=None):
    return proposed == public_view(src, address, ob, packet, binding, kind)
