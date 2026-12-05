"""Bounded inverse/forward and input-lookup hypotheses for a natural question."""
import ast
from collections import Counter
from dataclasses import dataclass
from math import log
import re

import skynet_control_path as ctrl
from skynet_subject_snapshot import BLOBS, MAIN, original30

local, flow, host, loop = ctrl.local, ctrl.flow, ctrl.host, ctrl.loop
calls = host.lab.cli.calls
MODES = ("core30", "core30_shared", "top3", "relations", "known")
QUOTED = re.compile(r'«([^»]*)»|"([^"]*)"|“([^”]*)”')
BOUNDARY = (ast.While, ast.Try, ast.TryStar, ast.With, ast.AsyncWith, ast.Match, ast.AsyncFor)


class CheckedPlanner(ctrl.Planner):
    """Cover both shortcuts from 0.31, including survival inside a completed for."""
    def prefix(self, fn, stmt):
        if any(isinstance(n, BOUNDARY) for n in ctrl.nodes(stmt)):
            raise ctrl.Gap("compound_control")
        super().prefix(fn, stmt)

    def survival(self, seq):
        if any(isinstance(n, BOUNDARY) for stmt in seq for n in ctrl.nodes(stmt)):
            raise ctrl.Gap("compound_control")
        return super().survival(seq)


@dataclass
class Frame:
    direction: str
    premise: str
    result: str
    inputs: tuple

    def record(self):
        return dict(direction=self.direction, premise=self.premise, result=self.result,
                    inputs=list(self.inputs))


def interpret(q):
    text = q.strip().rstrip("?").casefold()
    # Quoted user input is an operand, never evidence that a particular result was requested.
    values = tuple(next(v for v in m.groups() if v is not None) for m in QUOTED.finditer(q))
    plain = QUOTED.sub(" ", text)
    numbers = tuple(int(v) for v in re.findall(r"(?<![\w.])-?\b\d{1,8}\b(?!\.\d)", plain))
    inputs = values + numbers
    if local.prior.intent(text) == "runtime" or re.search(r"last run|actually|right now", text):
        return Frame("observation", "", plain, inputs)
    if len(inputs) == 2 and re.search(r"одинаков|одн[оу] и т[оу]|так же|то же|равнознач|same|equivalent", plain):
        return Frame("equivalence", plain, plain, inputs)
    if re.match(r"при как|в каком случае|когда |при каком|when (?:does|will|is)|under what", plain):
        return Frame("condition", "", plain, inputs)
    parts = re.split(r"\b(?:если|когда|if|when)\b", plain, maxsplit=1)
    if len(parts) == 2:
        result, premise = parts
        if not result.strip() and "," in premise:
            premise, result = premise.split(",", 1)
        return Frame("effect", premise, result, inputs)
    return Frame("lookup" if inputs else "value", plain, plain, inputs)


@dataclass
class Candidate:
    fn: object
    node: ast.stmt
    operand: ast.expr
    effects: tuple
    kind: str
    table: object = None
    key: object = None

    @property
    def subject(self):
        return [self.fn.path, self.fn.node.name, self.node.lineno]


def literal_table(tree, fn, expr):
    """Link an access to its single literal declaration in this source."""
    if isinstance(expr, ast.Name):
        if calls.bindings(fn, expr.id):
            return None
        name, owner = expr.id, tree
    elif (isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name)
          and fn.args.args and expr.value.id == fn.args.args[0].arg):
        owners = [n for n in tree.body if isinstance(n, ast.ClassDef) and fn in n.body]
        if len(owners) != 1 or calls.possible_attribute_write([tree], expr.attr):
            return None
        name, owner = expr.attr, owners[0]
    else:
        return None
    for stmt in owner.body:
        if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            if (len(targets) == 1 and isinstance(targets[0], ast.Name) and targets[0].id == name
                    and calls.bindings(owner, name) == targets and isinstance(stmt.value, (ast.Dict, ast.Set))):
                return stmt.value
    return None


def catalog(trees):
    rows = []
    effects = set()
    for w in local.catalog(trees):
        if w.kind == "branch":
            stmt = next(n for n in ast.walk(w.fn.node) if isinstance(n, ast.If) and n.test is w.trigger)
            rows.append(Candidate(w.fn, stmt, w.trigger, w.effects, "guard"))
            effects.update(w.effects)
    for path, tree in sorted(trees.items()):
        for fn in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)):
            owner = flow.Function(path, tree, fn)
            for root in fn.body:
                for stmt in ctrl.nodes(root):
                    if not isinstance(stmt, ast.Return) or stmt in effects or stmt.value is None:
                        continue
                    v = stmt.value
                    table = key = None
                    if isinstance(v, ast.Compare) and len(v.ops) == 1 and isinstance(v.ops[0], ast.In):
                        table, key = literal_table(tree, fn, v.comparators[0]), v.left
                    elif (isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute)
                          and v.func.attr == "get" and len(v.args) == 2 and not v.keywords):
                        table, key = literal_table(tree, fn, v.func.value), v.args[0]
                    rows.append(Candidate(owner, stmt, key or v, (stmt,), "table" if table else "return", table, key))
    return rows


def origins(c):
    pins = []
    for n in ast.walk(c.operand):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
            source = flow.assigned(c.fn, n.id, n)
            if source and source[0] not in pins:
                pins.append(source[0])
    return pins


def owner_terms(c):
    # Examples in docstrings can repeat inputs or contain their labels.
    doc = re.split(r"пример|example", ast.get_docstring(c.fn.node) or "", flags=re.I)[0]
    return local.tokens(" ".join((c.fn.node.name, c.fn.path.split("/")[-1][:-3], doc)))


def parts(c):
    operand = local.signature([c.operand, *origins(c)])
    result = local.signature(c.effects)
    if c.table:
        result |= local.tokens(ast.unparse(c.node.value))
    return operand, result, owner_terms(c)


def hit(text, terms, weights):
    matches = set()
    for group in local.concepts(text):
        found = group & terms
        if found:
            matches.add(max(sorted(found), key=lambda t: weights.get(t, 0)))
    return sum(weights[t] for t in sorted(matches)), sorted(matches)


def input_key(c, value):
    """Prove the lookup key from a single scalar formal via supported call bindings."""
    fn, key = c.fn, c.key
    args = fn.node.args
    params = [a.arg for a in args.args if a.arg != "self"]
    if len(params) != 1 or args.kwonlyargs or len(calls.bindings(fn.node, params[0])) != 1:
        raise ctrl.Gap("operand_binding")
    if isinstance(key, ast.Call) and len(key.args) == 1 and not key.keywords and isinstance(key.func, ast.Name):
        inner = key.args[0]
        if isinstance(inner, ast.Name) and inner.id == params[0]:
            if (key.func.id == "int" and type(value) is int and calls.unique_binding(fn.tree, "int", None)
                    and not calls.bindings(fn.node, "int")):
                return value, []
            for other in fn.tree.body:
                if not isinstance(other, ast.FunctionDef) or key.func.id != other.name:
                    continue
                names = calls.resolved_names(fn.tree, fn.path, fn.path, other, fn.tree)
                if key.func.id not in names or calls.bindings(fn.node, key.func.id):
                    continue
                formal = calls.signature(other).bind(inner)
                if len(formal.arguments) != 1 or len(other.body) != 1 or not isinstance(other.body[0], ast.Return):
                    continue
                name = next(iter(formal.arguments))
                expected = ast.parse(f"' '.join(({name} or '').lower().split())", mode="eval").body
                if type(value) is str and ast.dump(other.body[0].value) == ast.dump(expected):
                    return " ".join(value.lower().split()), [other.body[0]]
    if isinstance(key, ast.Name) and key.id == params[0]:
        return value, []
    raise ctrl.Gap("operand_binding")


def lookup(c, inputs):
    if len(inputs) != 1:
        raise ctrl.Gap("one_input_required")
    value, pins = input_key(c, inputs[0])
    keys = c.table.keys if isinstance(c.table, ast.Dict) else c.table.elts
    if not keys or not all(isinstance(k, ast.Constant) and type(k.value) is type(value) for k in keys):
        raise ctrl.Gap("key_type")
    found = [i for i, k in enumerate(keys) if k.value == value]
    if len(found) > 1:
        raise ctrl.Gap("nonunique_key")
    if isinstance(c.table, ast.Set):
        answer = bool(found)
        pin = keys[found[0]] if found else c.table
    else:
        pin = c.table.values[found[0]] if found else c.node.value.args[1]
        if not isinstance(pin, ast.Constant):
            raise ctrl.Gap("nonliteral_value")
        answer = pin.value
        pins.append(keys[found[0]] if found else c.table)
    return value, answer, [*pins, pin, c.node]


def compare_inputs(c, inputs):
    first, prototype = [lookup(c, (v,)) for v in inputs]
    keys = c.table.keys if isinstance(c.table, ast.Dict) else c.table.elts
    if not any(k.value == prototype[0] for k in keys):
        raise ctrl.Gap("prototype_unbound")
    return first, prototype


def scalar_test(c, inputs):
    if len(inputs) != 1 or type(inputs[0]) is not int:
        return None
    names = {n.id for n in ast.walk(c.operand) if isinstance(n, ast.Name)}
    if len(names) != 1:
        return None
    value = local.prior.comparison(c.operand, {names.pop(): inputs[0]})
    return None if value is local.prior.UNKNOWN else value


def structural_checks(c, frame):
    """Translate a few grammatical constraints into tests on an edge, not search terms."""
    constraints = []
    kinds = {type(n) for n in ast.walk(c.operand)}
    for pattern, allowed in ((r"\bempty\b|пуст\w*", {ast.Not}),
                             (r"\b(?:differs?|unequal)\b|не совпада\w*", {ast.NotEq}),
                             (r"\bboolean\b|логическ\w*", {ast.Call, ast.Constant}),
                             (r"\bmissing\b|отсутств\w*", {ast.Not, ast.NotIn, ast.Is, ast.Compare})):
        if re.search(pattern, frame.premise):
            constraints.append(("predicate", bool(kinds & allowed)))
    if re.search(r"исключени\w*|\bexception\b|\braise[sd]?\b", frame.result):
        constraints.append(("exception", any(isinstance(n, ast.Raise) for n in c.effects)))
    if re.search(r"пропуст\w*|\bskip\w*\b", frame.result):
        constraints.append(("iteration", any(isinstance(n, ast.Continue) for n in c.effects)))
    if re.search(r"\breturn\w*\b|верн[её]т\w*", frame.result):
        constraints.append(("return", any(isinstance(n, ast.Return) for n in c.effects)))
    return constraints


def examine(c, frame, views, weights):
    left, right, context = views
    a, la = hit(frame.premise, left, weights)
    b, lb = hit(frame.result, right, weights)
    ctx, lc = hit(frame.premise + " " + frame.result, context, weights)
    # A hypothesis has a direction and a particular source operand and result.
    # A word that appears on the wrong side cannot discharge an obligation.
    checks = structural_checks(c, frame)
    proof = dict(kind=c.kind, premise=la, result=lb, context=lc, probe=None, constraints=checks)
    if any(not proved for _, proved in checks):
        return 0, proof
    if c.kind == "table" and frame.inputs:
        try:
            if frame.direction == "equivalence":
                first, prototype = compare_inputs(c, frame.inputs)
                proof["probe"] = [list(first[:2]), list(prototype[:2])]
                return 7 + b + .65 * ctx, proof
            key, answer, _ = lookup(c, frame.inputs)
            proof["probe"] = [key, answer]
            if not (lc or lb):
                return 0, proof
            return 5 + b + .65 * ctx, proof
        except ctrl.Gap as gap:
            proof["gap"] = str(gap)
            return 0, proof
    if frame.direction == "condition" and c.kind == "guard" and lb and (len(lb) >= 2 or lc):
        return b + .4 * ctx + len(checks), proof
    if frame.direction == "effect" and c.kind == "guard" and la and (len(la) >= 2 or lc or lb):
        test = scalar_test(c, frame.inputs)
        proof["probe"] = test
        if test is False:
            return 0, proof
        return a + .6 * b + .4 * ctx + len(checks) + (2 if test else 0), proof
    if frame.direction == "value" and c.kind == "return" and lb and (lc or len(lb) >= 2):
        return b + .4 * ctx, proof
    return 0, proof


def select(rows, frame, mode, planner, journal):
    views = [parts(c) for c in rows]
    documents = [set.union(*v) for v in views]
    freq = Counter(t for terms in documents for t in terms)
    weights = {t: 1 + log((len(rows) + 1) / (n + 1)) for t, n in freq.items()}
    text = frame.result + " " + frame.premise
    ranked = []
    for i, (c, v, terms) in enumerate(zip(rows, views, documents)):
        score, matches = hit(text, terms, weights)
        # Lexical baseline also indexes the declaration attached to a lookup.
        if c.table and any(isinstance(n, ast.Constant) and n.value in frame.inputs for n in ast.walk(c.table)):
            score += 2
        proposal = score
        if mode == "relations":
            left, right, ctx = v
            if frame.direction == "condition":
                proposal = hit(frame.result, right, weights)[0] + .4 * hit(text, ctx, weights)[0]
            elif frame.direction == "effect":
                proposal = hit(frame.premise, left, weights)[0] + .6 * hit(frame.result, right, weights)[0]
            if frame.inputs and c.table:
                proposal += 2
        ranked.append((proposal, i, matches))
    top = sorted(ranked, key=lambda x: (-x[0], rows[x[1]].subject))[:3]
    accepted = []
    for lexical, i, matches in top:
        c = rows[i]
        planner.step("check_candidate", str(c.subject))
        pins = [c.operand, *c.effects, *origins(c)]
        if c.table and frame.inputs:
            try:
                for value in frame.inputs:
                    pins.extend(lookup(c, (value,))[2])
            except ctrl.Gap:
                pass
        anchors = [planner.research.anchor(c.fn, n.lineno, n.end_lineno) for n in dict.fromkeys(pins)]
        verified, proof = examine(c, frame, views[i], weights)
        score = verified if mode == "relations" else lexical
        journal.append(dict(subject=c.subject, proposal=round(lexical, 4), verified=round(verified, 4),
                            terms=matches, proof=proof, checked=anchors))
        if verified > 0 and score >= 3:
            accepted.append((score, c))
    accepted.sort(key=lambda v: -v[0])
    if not accepted or len(accepted) > 1 and accepted[0][0] - accepted[1][0] < 1:
        raise ctrl.Gap("ambiguous_or_unbound")
    return accepted[0][1]


def shared30(q, trees, rows, info):
    ranked = local.rank(q, "", local.catalog(trees))
    info.extend(dict(subject=w.identity(), score=s) for s, w, _, _ in ranked[:3])
    if len(ranked) < 2:
        raise ctrl.Gap("no_candidates")
    score, w, terms, both = ranked[0]
    if (score < 5 or len(terms) < 2 or score - ranked[1][0] < 1.25 or not both
            or not local.premise_supported(q, "", w)):
        raise ctrl.Gap("insufficient_discrimination")
    selected = [c for c in rows if c.fn.node is w.fn.node and c.node.lineno == w.trigger.lineno]
    if len(selected) != 1:
        raise ctrl.Gap("executor_subject_unsupported")
    return selected[0]


def explain(c, frame, planner):
    pins = origins(c)
    gaps = planner.gaps
    if c.kind == "table":
        if frame.direction == "equivalence":
            first, prototype = compare_inputs(c, frame.inputs)
            text = (f"Для {first[0]!r} результат {first[1]!r}, для {prototype[0]!r} результат {prototype[1]!r}. "
                    f"По выражению {ast.unparse(c.node.value)} результаты "
                    + ("совпадают." if first[1] == prototype[1] else "различаются."))
            pins += first[2] + prototype[2]
        else:
            key, value, sites = lookup(c, frame.inputs)
            text = f"Для входа {frame.inputs[0]!r} ключ равен {key!r}. Выражение {ast.unparse(c.node.value)} даёт {value!r}."
            pins += sites
    elif c.kind == "guard":
        text = f"Если при проверке {ast.unparse(c.operand)}, " + ", затем ".join(local.describe_effect(n) for n in c.effects) + "."
        pins += [c.operand, *c.effects]
        if frame.direction not in ("effect", "condition") or frame.inputs:
            gaps.append("question_not_fully_bound")
        if len(c.effects) != len(c.node.body):
            gaps.append("branch_suffix")
    else:
        text = local.describe_effect(c.node) + "."
        pins.append(c.node)
        if frame.direction != "value" or isinstance(c.node.value, (ast.Call, ast.Name)):
            gaps.append("value_origin_open")
    for stmt in origins(c):
        text += " Источник операнда: " + ast.unparse(stmt) + "."
    # The same executor checks the prefix/enclosing suites in all selector arms.
    # Present earlier restrictions as conditions on reaching this local operation.
    target = c.effects[0] if c.kind == "guard" else c.node
    # Append the local fact even if traversal subsequently finds a gap.
    planner.add(c.fn, c.node.lineno, c.kind, ast.unparse(c.operand), text, pins)
    planner.segment(c.fn, target)


def investigate(src, q, mode, known=None):
    if mode not in MODES or (known is not None and mode != "known"):
        raise ValueError("invalid strategy or privileged input")
    if mode == "core30":
        return original30(src, q)
    task = host.Task(q, loop.SOURCE, timeout=25)
    trace, candidates, gaps = [], [], []
    selected = planner = search = None
    frame = interpret(q)

    def retrieve(req):
        nonlocal selected, planner, search
        if src.commit != MAIN or set(src.raw) != set(BLOBS):
            raise host.Rejected("snapshot_policy")
        search = loop.arguments.Search(req, src, calls.lookup, trace, 6, task.deadline,
                                       lambda s: s.current(), loop.site_anchors)
        planner = CheckedPlanner(search, "path")
        try:
            if frame.direction == "observation":
                raise ctrl.Gap("observation_required")
            planner.step("index_relations", "authorized blobs")
            rows = catalog(search.index.trees)
            if mode == "known":
                matches = [c for c in rows if c.subject == known]
                if not matches:
                    raise ctrl.Gap("no_known_subject")
                c, = matches
            elif mode == "core30_shared":
                planner.step("compare_roles", "0.30")
                c = shared30(q, search.index.trees, rows, candidates)
            else:
                c = select(rows, frame, mode, planner, candidates)
            selected = c.subject
            planner.step("build_answer", str(selected))
            explain(c, frame, planner)
            if re.search(r"всегда|гарант|always|guarantee| и (как|что|почему)| and (how|why|what)", q, re.I):
                gaps.append("additional_obligation")
        except (ctrl.Gap, loop.arguments.Limit) as exc:
            gaps.append(str(exc))
        gaps.extend(planner.gaps)
        obs = [dict(text=r["text"], anchors=r["anchors"]) for r in planner.rows]
        return loop.packet(req, src, obs, list(search.items.values()), None if obs else (gaps or ["no_answer"])[0])

    receipt = task.run(retrieve, host.propose, lambda *args: host.verify_snapshot(src, *args))
    packet = receipt.get("evidence_set", {})
    refs = {i["ref_id"]: i["locator"] for i in packet.get("items", [])}
    claims = []
    if receipt["state"] == "answered":
        claims = [dict(text=r["text"], refs=[refs[a["ref_id"]] for a in r["anchors"]]) for r in planner.rows]
    return dict(state="partial" if gaps and claims else receipt["state"], claims=claims, gaps=gaps,
                reason=receipt.get("reason") or packet.get("analysis", {}).get("reason"),
                snapshot=src.commit, frame=frame.record(), candidates=candidates, selected=selected,
                steps=len(trace), actions=trace, evidence_count=len(search.items) if search else 0,
                evidence=[item["locator"] for item in search.items.values()] if search else [])
