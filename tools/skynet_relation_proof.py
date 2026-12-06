"""Known-address static proofs for Core 0.35. No selector, model or rubric input."""
import ast
from dataclasses import dataclass
from types import MappingProxyType

import skynet_evidence_choice as prior

lab = prior.lab
Gap = lab.old.ctrl.Gap
MODES = ("common", "local", "obligation")


class Snapshot(prior.ExpandedSnapshot):
    manifest = MappingProxyType({
        **prior.ExpandedSnapshot.manifest,
        "modules/command_processor.py": "4d625d1e8442073b9133d032053bd05146fa55b3",
    })


@dataclass(frozen=True)
class Obligation:
    condition: str
    premise_kind: str
    object: str
    direction: str
    effect: str
    boundary: str
    projection: str
    key: str

    @classmethod
    def from_question(cls, question, form):
        if set(form) != {"condition", "object", "direction", "effect", "boundary"}:
            raise ValueError("five fields required")
        for value, quote in form.values():
            if not quote or quote not in question:
                raise ValueError("field must cite the question")
        direction, effect, boundary = (form[k][0] for k in ("direction", "effect", "boundary"))
        projection, obj = form["object"]
        condition, premise = form["condition"]
        concrete = effect == "concrete_consequence" and condition == "first_text_second_spaces" and boundary == "entry"
        if not concrete and condition != {"point": "reached", "entry": "invoked", "observed": "run"}.get(boundary):
            raise ValueError("inconsistent premise")
        if direction not in {"compute", "use", "origin", "conditional", "actual"}:
            raise ValueError("direction")
        if effect not in dict(compute={"expression"}, use={"argument"}, origin={"source"},
                              conditional={"consequence", "concrete_consequence"}, actual={"observation"})[direction]:
            raise ValueError("consequence")
        if projection not in {"value", "branch", "arg0", "arg1", "keyword", "item"}:
            raise ValueError("object")
        if (projection == "branch") != (direction == "conditional"):
            raise ValueError("branch projection")
        if direction == "use" and projection == "value":
            raise ValueError("argument required")
        key = obj if projection in {"keyword", "item"} else ""
        if key and not key.isidentifier():
            raise ValueError("quote the requested key itself")
        return cls(premise, condition, obj, direction, effect, boundary, projection, key)


def expression_at(r, ob):
    if ob.projection == "branch":
        if r.kind != "guard" or len(r.node.body) != 1 or len(r.effects) != 1:
            raise Gap("branch_shape")
        stmt = r.effects[0]
        if not isinstance(stmt, (ast.Assign, ast.Return, ast.Raise)):
            raise Gap("branch_effect")
        return stmt
    if isinstance(r.node, ast.If):
        raise Gap("guard_is_not_value")
    value = r.node.value
    if ob.projection == "value":
        return value
    if not isinstance(value, ast.Call) or any(isinstance(a, ast.Starred) for a in value.args):
        raise Gap("dynamic_argument")
    if any(k.arg is None for k in value.keywords):
        raise Gap("dynamic_keyword")
    if ob.projection.startswith("arg"):
        idx = int(ob.projection[-1])
        if idx >= len(value.args):
            raise Gap("argument_absent")
        return value.args[idx]
    if ob.projection == "keyword":
        options = [k.value for k in value.keywords if k.arg == ob.key]
    else:
        dicts = [n for n in [*value.args, *(k.value for k in value.keywords)] if isinstance(n, ast.Dict)]
        if len(dicts) != 1 or any(not isinstance(k, ast.Constant) or type(k.value) is not str for k in dicts[0].keys):
            raise Gap("dynamic_mapping")
        options = [v for k, v in zip(dicts[0].keys, dicts[0].values) if k.value == ob.key]
    if len(options) != 1:
        raise Gap("field_not_unique")
    return options[0]


class Proof:
    def __init__(self, planner, trees, mode, obligation):
        self.p, self.trees, self.mode, self.ob = planner, trees, mode, obligation
        self.exclusions = []
        self.visited = set()

    def pins(self, fn, *nodes):
        return [self.p.research.anchor(fn, n.lineno, n.end_lineno) for n in nodes]

    def exclude(self, rule, fn, site, node):
        self.exclusions.append(dict(rule=rule, premise=self.ob.condition, object=self.ob.object,
                                    expression=ast.unparse(node), anchors=self.pins(fn, site, node)))

    def fact(self, fn, node, text, extras=()):
        self.p.add(fn, node.lineno, "relation", ast.unparse(node), text, [node], extras)

    def extent(self, r):
        route = lab.old.ctrl.position(r.fn.node.body, r.node)
        if route is None:
            raise Gap("statement_identity")
        # A point premise supplies reachability only. It never binds any value.
        for before, parent, _ in route:
            previous = [s for s in before if not (isinstance(s, ast.Expr) and
                        isinstance(s.value, ast.Constant) and isinstance(s.value.value, str))]
            if self.ob.boundary == "entry" and (parent or previous):
                raise Gap("entry_reachability_unproved")
            if self.mode == "obligation":
                for stmt in previous:
                    if isinstance(stmt, (ast.If, ast.Try, ast.For, ast.While, ast.With, ast.Raise, ast.Return)):
                        self.exclude("reach_given_at_point", r.fn, r.operand, stmt)
                if parent is not None:
                    self.exclude("reach_given_at_point", r.fn, r.operand, parent)

    def source(self, fn, expr, local_depth=0, call_depth=0):
        """Trace a symbolic source to formals/constants or justified direct returns."""
        key = (fn.path, fn.node.name, expr.lineno, expr.col_offset, local_depth, call_depth)
        if key in self.visited:
            return
        self.visited.add(key)
        self.expand_source(fn, expr, local_depth, call_depth)

    def expand_source(self, fn, expr, local_depth, call_depth):
        if isinstance(expr, ast.Constant):
            return
        if isinstance(expr, ast.Name):
            sites = lab.calls.bindings(fn.node, expr.id)
            if len(sites) == 1 and isinstance(sites[0], ast.arg):
                a = sites[0]
                self.fact(fn, expr, f"Исходный операнд {expr.id} — параметр {fn.node.name}.", self.pins(fn, a))
                return
            if not sites:
                for decl in fn.tree.body:
                    if (isinstance(decl, ast.Assign) and len(decl.targets) == 1
                            and isinstance(decl.targets[0], ast.Name) and decl.targets[0].id == expr.id
                            and lab.calls.unique_binding(fn.tree, expr.id, decl.targets[0])
                            and isinstance(decl.value, ast.Constant)):
                        self.p.step("literal_definition", expr.id)
                        self.fact(fn, decl, "Источник имени в модуле — " + ast.unparse(decl) + ".",
                                  self.pins(fn, expr))
                        return
            stmt = lab.definition(fn, expr, self.trees)
            if stmt is None or len(stmt.targets) != 1 or not isinstance(stmt.targets[0], ast.Name):
                raise Gap("source_unresolved:" + expr.id)
            if self.mode == "local" and local_depth >= 1:
                raise Gap("one_local_hop")
            self.p.step("local_definition", expr.id)
            self.fact(fn, stmt, "Источник чтения задаётся присваиванием " + ast.unparse(stmt) + ".",
                      self.pins(fn, expr))
            self.source(fn, stmt.value, local_depth + 1, call_depth)
            return
        if isinstance(expr, ast.Call):
            target = lab.direct_definition(fn, expr, self.trees)
            if target:
                if self.mode == "local" and call_depth >= 1:
                    raise Gap("one_call_hop")
                self.p.step("direct_return", ast.unparse(expr.func))
                callee, imp, bound = target
                body = [s for s in callee.node.body if not (isinstance(s, ast.Expr) and
                        isinstance(s.value, ast.Constant) and isinstance(s.value.value, str))]
                if len(body) != 1 or not isinstance(body[0], ast.Return) or body[0].value is None:
                    raise Gap("callee_paths_open")
                ret = body[0]
                args = [(k, v) for k, v in bound.arguments.items() if isinstance(v, ast.expr)]
                if len(args) != len(bound.arguments):
                    raise Gap("variadic_binding")
                extra = self.pins(callee, ret)
                if fn.path != callee.path:
                    extra += self.pins(fn, imp)
                extra.append(self.p.research.anchor(callee, callee.node.lineno, callee.node.lineno))
                binding = ", ".join(f"{k} = {ast.unparse(v)}" for k, v in args)
                self.fact(fn, expr, f"Вызов {ast.unparse(expr)} передаёт {binding}. "
                          f"Выражение возврата {callee.node.name}: {ast.unparse(ret.value)}.", extra)
                reads = {n.id for n in ast.walk(ret.value) if isinstance(n, ast.Name)}
                for name, actual in args:
                    if name in reads or self.mode == "local":
                        self.source(fn, actual, local_depth, call_depth)
                    else:
                        # An unused argument may mutate another argument. No heap/alias proof here.
                        if not isinstance(actual, ast.Constant):
                            raise Gap("argument_side_effect_open")
                        self.exclude("unused_literal_actual", fn, expr, actual)
                self.source(callee, ret.value, 0, call_depth + 1)
                return
            # Admit this specific closed string transformer via the old structural checker.
            if lab.normalization(fn) and expr is fn.node.body[0].value:
                self.source(fn, next(n for n in ast.walk(expr) if isinstance(n, ast.Name)), local_depth, call_depth)
                return
            if (isinstance(expr.func, ast.Name) and expr.func.id in {"int","str","float","round","abs","max","min","len"}
                    and not lab.calls.bindings(fn.node, expr.func.id)
                    and lab.calls.unique_binding(fn.tree, expr.func.id, None) and not expr.keywords):
                for arg in expr.args:
                    self.source(fn, arg, local_depth, call_depth)
                return
            raise Gap("call_result_unresolved:" + ast.unparse(expr.func))
        if isinstance(expr, (ast.BinOp, ast.UnaryOp, ast.Compare, ast.Tuple, ast.BoolOp, ast.IfExp)):
            for child in ast.iter_child_nodes(expr):
                if isinstance(child, ast.expr):
                    self.source(fn, child, local_depth, call_depth)
            return
        raise Gap("source_expression_open:" + type(expr).__name__)

    def prove(self, r):
        ob = self.ob
        if ob.direction == "actual" or ob.boundary == "observed":
            raise Gap("observation_required")
        self.p.step("bind_obligation", ob.direction)
        if ob.effect == "concrete_consequence":
            self.concrete_branch(r)
            return
        self.extent(r)
        obj = expression_at(r, ob)
        if ob.boundary == "entry" and not isinstance(obj, ast.Constant):
            raise Gap("normal_evaluation_unproved")
        self.p.step("inspect_relation", ob.projection)
        if ob.direction == "conditional":
            text = f"При достижении проверки и истинности {ast.unparse(r.operand)} ветвь содержит {ast.unparse(obj)}."
            self.fact(r.fn, obj, text, self.pins(r.fn, r.operand))
        elif ob.direction == "use" or ob.projection != "value":
            # Use only the immediate call. Its return and the other arguments are outside this syntax claim.
            call = r.node.value
            field = ob.key or str(int(ob.projection[-1]) + 1)
            text = f"В достигнутом вызове {ast.unparse(call.func)} для {field} задано выражение {ast.unparse(obj)}."
            self.fact(r.fn, obj, text, self.pins(r.fn, call))
            if self.mode == "obligation":
                self.exclude("argument_expression_independent_of_callee_return", r.fn, obj, call.func)
                for sibling in [*call.args, *(k.value for k in call.keywords)]:
                    if not any(n is obj for n in ast.walk(sibling)):
                        if (ob.direction == "origin" and not isinstance(obj, ast.Constant)
                                and not isinstance(sibling, (ast.Name, ast.Constant))):
                            raise Gap("sibling_effect_unproved")
                        self.exclude("outside_requested_argument", r.fn, obj, sibling)
                if ob.projection == "item":
                    container = next(n for n in ast.walk(call) if isinstance(n, ast.Dict) and obj in n.values)
                    for other in container.values:
                        if other is not obj:
                            if (ob.direction == "origin" and not isinstance(obj, ast.Constant)
                                    and not isinstance(other, (ast.Name, ast.Constant))):
                                raise Gap("mapping_effect_unproved")
                            self.exclude("other_literal_key", r.fn, obj, other)
        else:
            label = "В достигнутом присваивании" if isinstance(r.node, ast.Assign) else "В достигнутом возврате"
            self.fact(r.fn, obj, f"{label} вычисляется выражение {ast.unparse(obj)}.", self.pins(r.fn, r.node))
        if ob.direction == "origin":
            if self.mode == "local" and ob.projection != "value":
                # Whole-call local slice, including the other actual operands.
                for arg in [*r.node.value.args, *(k.value for k in r.node.value.keywords)]:
                    if arg is not obj:
                        self.source(r.fn, arg)
            self.source(r.fn, obj)
        elif self.mode == "obligation":
            for node in ast.walk(obj):
                if isinstance(node, (ast.Name, ast.Call)) and isinstance(getattr(node, "ctx", ast.Load()), ast.Load):
                    self.exclude("symbolic_expression_only", r.fn, obj, node)

    def concrete_branch(self, r):
        """Two positional strings, normalization and early exits only (D04)."""
        fn = r.fn
        args = fn.node.args.args
        if (self.ob.premise_kind != "first_text_second_spaces" or len(args) != 2 or r.kind != "guard"):
            raise Gap("concrete_premise_requires_evaluation")
        raw = {args[0].arg: True, args[1].arg: False}
        values = {}
        proof = []
        for stmt in fn.node.body:
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                continue
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                call = stmt.value
                if not isinstance(call, ast.Call) or len(call.args) != 1 or not isinstance(call.args[0], ast.Name):
                    raise Gap("concrete_transform_open")
                target = lab.direct_definition(fn, call, self.trees)
                name = call.args[0].id
                if not target or not lab.normalization(target[0]) or name not in raw or stmt.targets[0].id in raw:
                    raise Gap("concrete_transform_open")
                self.p.step("normalize_input", name)
                callee, imp, bound = target
                ret = callee.node.body[0]
                pins = self.pins(callee, ret)
                if fn.path != callee.path:
                    pins += self.pins(fn, imp)
                pins += self.pins(fn, stmt)
                values[stmt.targets[0].id] = (name, raw[name])
                proof.extend(pins)
                self.fact(fn, stmt, f"Присваивание {ast.unparse(stmt)} связывает {next(iter(bound.arguments))} = {name}. "
                          f"Преобразование строки задано как {ast.unparse(ret.value)}.", pins)
                continue
            if not (isinstance(stmt, ast.If) and not stmt.orelse and isinstance(stmt.test, ast.UnaryOp)
                    and isinstance(stmt.test.op, ast.Not) and isinstance(stmt.test.operand, ast.Name)
                    and stmt.test.operand.id in values and len(stmt.body) == 1 and isinstance(stmt.body[0], ast.Return)):
                raise Gap("concrete_path_open")
            proof.extend(self.pins(fn, stmt.test))
            if values[stmt.test.operand.id][1]:
                continue
            ret = stmt.body[0]
            if stmt is not r.node or not isinstance(ret.value, ast.Name) or ret.value.id not in values:
                raise Gap("concrete_target_open")
            self.p.step("conditional_return", ret.value.id)
            original, _ = values[ret.value.id]
            self.fact(fn, ret, f"При условии «{self.ob.condition}» срабатывает {ast.unparse(stmt.test)}. "
                      f"Ветвь выполняет {ast.unparse(ret)} и возвращает нормализованный текст {original}.", proof)
            return
        raise Gap("concrete_target_open")


def run(src, question, address, form, mode, budget, *, proof_factory=Proof, selector=None):
    if mode not in MODES or budget not in (6, 12):
        raise ValueError("arm or budget")
    obligation = Obligation.from_question(question, form)
    if mode == "common":
        return prior.run(src, question, None, budget, "known", address)
    task = lab.host.Task(question, lab.loop.SOURCE, timeout=25)
    actions, gaps = [], []
    selected = planner = search = proof = None

    def retrieve(req):
        nonlocal selected, planner, search, proof
        src.current()
        search = lab.loop.arguments.Search(req, src, lab.calls.lookup, actions, budget, task.deadline,
                                           lambda s: s.current(), lab.loop.site_anchors)
        planner = lab.old.CheckedPlanner(search, "path")
        proof = proof_factory(planner, search.index.trees, mode, obligation)
        try:
            planner.step("index_operations", "authorized blobs")
            catalog = lab.candidates(search.index.trees)
            target = address
            if selector is not None:
                planner.step("select_relation", "operation index")
                target = selector(catalog, search.index.trees, planner)
            rows = [r for r in catalog if r.subject == target]
            if len(rows) != 1:
                raise Gap("subject_unavailable")
            selected = rows[0].subject
            proof.prove(rows[0])
        except (Gap, lab.loop.arguments.Limit) as exc:
            gaps.append(str(exc))
        obs = [dict(text=r["text"], anchors=r["anchors"]) for r in planner.rows]
        return lab.loop.packet(req, src, obs, list(search.items.values()), None if obs else (gaps or ["no_answer"])[0])

    receipt = task.run(retrieve, lab.host.propose, lambda *args: lab.host.verify_snapshot(src, *args))
    packet = receipt.get("evidence_set", {})
    refs = {i["ref_id"]: i["locator"] for i in packet.get("items", [])}
    claims = [dict(text=r["text"], refs=[refs[a["ref_id"]] for a in r["anchors"]]) for r in planner.rows
              ] if receipt["state"] == "answered" else []
    return dict(state="partial" if gaps and claims else receipt["state"], claims=claims, selected=selected,
                actions=actions, steps=len(actions), gaps=gaps, exclusions=proof.exclusions,
                snapshot=src.commit, evidence_count=len(search.items), evidence=list(refs.values()),
                reason=receipt.get("reason") or packet.get("analysis", {}).get("reason"))
