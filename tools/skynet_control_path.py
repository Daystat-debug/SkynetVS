"""Opt-in lab: backward control obligations for a host-selected source statement."""
import ast
from dataclasses import dataclass

import skynet_behavior_witness as local

prior = local.prior
flow, loop, host = prior.flow, prior.loop, prior.host
MODES = ("local29", "local30", "flat", "path")
COMPOUND = (ast.For, ast.AsyncFor, ast.While, ast.Try, ast.TryStar, ast.With,
            ast.AsyncWith, ast.Match)
EXIT = (ast.Return, ast.Raise, ast.Break, ast.Continue, ast.Assert)
SCOPE = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


@dataclass(frozen=True)
class Subject:
    path: str
    line: int
    entry: str = ""


class Gap(Exception):
    pass


def nodes(stmt):
    yield stmt
    if not isinstance(stmt, SCOPE):
        for child in ast.iter_child_nodes(stmt):
            yield from nodes(child)


def locate(tree, line, path):
    found = []
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef):
            for stmt in fn.body:
                for n in nodes(stmt):
                    if isinstance(n, ast.stmt) and not isinstance(n, (*SCOPE, ast.If, *COMPOUND)) and n.lineno == line:
                        found.append((flow.Function(path, tree, fn), n))
    if len(found) != 1:
        raise Gap("endpoint_missing_or_ambiguous")
    return found[0]


def suites(stmt):
    for key in ("body", "orelse", "finalbody"):
        body = getattr(stmt, key, [])
        if key == "body" and isinstance(stmt, SCOPE):
            continue
        if isinstance(body, list) and body:
            yield key, body
    for handler in getattr(stmt, "handlers", []):
        yield "handler", handler.body
    for case in getattr(stmt, "cases", []):
        yield "case", case.body


def position(suite, target):
    """Return nested blocks leading to a statement by AST identity."""
    for idx, stmt in enumerate(suite):
        if stmt is target:
            return [(suite[:idx], None, None)]
        for side, body in suites(stmt):
            inside = position(body, target)
            if inside is not None:
                return [(suite[:idx], stmt, side), *inside]
    return None


def pure_exit(stmt):
    return isinstance(stmt, EXIT)


def predicate(node):
    return ast.unparse(node.test)


class Planner:
    def __init__(self, search, mode):
        self.search = search
        self.mode = mode
        self.research = prior.core.route.Research(search, None, None)
        self.rows = []
        self.gaps = []
        self.scanned = 0

    def step(self, action, detail):
        self.research.step(action, detail)

    def add(self, fn, line, kind, value, message, pins, extra=()):
        anchors = list(extra)
        for n in pins:
            anchors.append(self.research.anchor(fn, n.lineno, n.end_lineno))
        anchors = list({a["ref_id"]:a for a in anchors}.values())
        self.rows.append(dict(key=[fn.path, line, kind, value], text=message, anchors=anchors))

    def route(self, entry, owner):
        if not entry or entry == owner.node.name:
            return []
        if not self.search.unique(entry) or not self.search.unique(owner.node.name):
            raise Gap("entry_or_callee_ambiguous")
        known = self.search.unique(owner.node.name)
        if known.node is not owner.node:
            raise Gap("callee_identity")
        # Find one shortest witnessed path. Multiple shortest paths need clarification.
        layer = [(owner.node.name, [], {owner.node.name})]
        while layer:
            found = []
            later = []
            for name, suffix, visited in layer:
                for site in self.search.incoming(name):
                    caller = site.caller.node.name
                    if caller in visited:
                        continue
                    path = [site, *suffix]
                    if caller == entry:
                        found.append(path)
                    else:
                        later.append((caller, path, visited | {caller}))
            if found:
                if len(found) != 1:
                    raise Gap("multiple_routes")
                return found[0]
            layer = later
        raise Gap("route_unproved")

    def survival(self, seq):
        """Boolean normal continuation of one suite; leaves carry the explicit exits."""
        parts, pins = [], []
        for stmt in seq:
            self.scanned += 1
            if isinstance(stmt, ast.Assert):
                raise Gap("assertion_mode_unknown")
            if pure_exit(stmt):
                return "0", [stmt]
            if isinstance(stmt, ast.If):
                if not any(pure_exit(n) for n in nodes(stmt)):
                    continue
                self.step("inspect_control", str(stmt.lineno))
                yes, py = self.survival(stmt.body)
                no, pn = self.survival(stmt.orelse)
                expr = predicate(stmt)
                if yes == no:
                    if yes == "1":
                        continue
                    term = yes
                elif yes == "0" and no == "1":
                    term = f"НЕ ({expr})"
                elif yes == "1" and no == "0":
                    term = f"({expr})"
                elif no == "1":
                    term = f"(НЕ ({expr}) ИЛИ {yes})"
                elif yes == "1":
                    term = f"(({expr}) ИЛИ {no})"
                elif yes == "0":
                    term = f"(НЕ ({expr}) И {no})"
                elif no == "0":
                    term = f"(({expr}) И {yes})"
                else:
                    term = f"((({expr}) И {yes}) ИЛИ (НЕ ({expr}) И {no}))"
                parts.append(term)
                pins.extend([stmt.test, *py, *pn])
                if term == "0":
                    return "0", pins
            elif isinstance(stmt, COMPOUND) and any(pure_exit(n) for n in nodes(stmt)):
                raise Gap("compound_control")
        return " И ".join(parts) or "1", pins

    def guard(self, fn, stmt, side):
        self.step("inspect_control", str(stmt.lineno))
        polarity = side == "body"
        self.add(fn, stmt.lineno, "branch", polarity,
                 f"В {fn.node.name} маршрут входит в ветвь, где «{predicate(stmt)}» "
                 + ("истинно." if polarity else "ложно."), [stmt.test])

    def prefix(self, fn, stmt):
        if isinstance(stmt, ast.While):
            raise Gap("loop_termination_unknown")
        if isinstance(stmt, ast.Assert):
            raise Gap("assertion_mode_unknown")
        if pure_exit(stmt):
            raise Gap("endpoint_unreachable")
        if not isinstance(stmt, (ast.If, *COMPOUND)) or not any(pure_exit(n) for n in nodes(stmt)):
            return
        if isinstance(stmt, ast.For) and self.mode == "path":
            self.loop_pass(fn, stmt, "all")
            return
        if self.mode == "flat" and not (isinstance(stmt, ast.If) and not stmt.orelse
                                         and len(stmt.body) == 1 and pure_exit(stmt.body[0])):
            self.gaps.append("nonflat_control")
            return
        formula, pins = self.survival([stmt])
        if formula == "1":
            return
        if formula == "0":
            raise Gap("endpoint_unreachable")
        exits = [ast.unparse(n) for n in pins if pure_exit(n)]
        self.add(fn, stmt.lineno, "pass", formula,
                 f"В {fn.node.name} для продолжения за этой проверкой требуется {formula}. "
                 f"Явные выходы в рассмотренных ветвях: {', '.join(exits)}.", pins)

    def loop_pass(self, fn, stmt, extent):
        """Quantify tests in their evaluation state for completed iterations."""
        self.step("inspect_loop", str(stmt.lineno))
        if stmt.orelse or any(isinstance(n,(ast.Break,ast.Continue,ast.Assert)) for n in nodes(stmt)):
            raise Gap("complex_loop_exit")
        formula, pins = self.survival(stmt.body)
        if formula == "0":
            raise Gap("loop_needs_empty_prefix")
        if formula != "1":
            scope = "каждой" if extent=="all" else "каждой предыдущей"
            exits = ", ".join(ast.unparse(n) for n in pins if pure_exit(n))
            self.add(fn, stmt.lineno, "loop_"+extent, formula,
                     f"В {fn.node.name} на {scope} завершённой итерации "
                     f"«for {ast.unparse(stmt.target)} in {ast.unparse(stmt.iter)}» "
                     f"при соответствующих проверках требуется {formula}. Явные выходы: {exits}.",
                     [stmt.iter,*pins])

    def local_fact(self, fn, steps):
        # Give prior extractors the known address and strongest simple local nomination.
        options = []
        for before, parent, side in steps:
            for stmt in before:
                if isinstance(stmt, ast.If) and len(stmt.body)==1 and pure_exit(stmt.body[0]) and not stmt.orelse:
                    options.append((stmt, "pass"))
            if isinstance(parent, ast.If):
                options.append((parent, side))
        if not options:
            raise Gap("no_local_guard")
        stmt, side = options[-1]
        self.step("inspect_local_guard", str(stmt.lineno))
        if self.mode == "local30":
            rows = local.catalog({fn.path:fn.tree})
            selected = [w for w in rows if w.fn.node is fn.node and w.kind=="branch" and w.trigger is stmt.test]
            if len(selected)!=1:
                raise Gap("unsupported_local_witness")
        else:
            cards = prior.catalogue(self.search)
            card = next((c for c in cards if c.fn.node is fn.node and c.node is stmt and c.kind=="branch"),None)
            if not card:
                raise Gap("unsupported_local_card")
            engine = prior.Inquiry(self.search)
            engine.inspect(card, ["test","effect"])
            if not any(e["kind"]=="test" for e in engine.links):
                raise Gap("unverified_local_guard")
        if side == "pass":
            self.prefix(fn, stmt)
        else:
            self.guard(fn, stmt, side)
        self.gaps.append("single_site_only")

    def segment(self, fn, target):
        steps = position(fn.node.body, target)
        if steps is None:
            raise Gap("statement_identity")
        if self.mode.startswith("local"):
            return self.local_fact(fn, steps)
        for before, parent, side in steps:
            for stmt in before:
                try:
                    self.prefix(fn, stmt)
                except Gap as exc:
                    if str(exc) not in ("compound_control","complex_loop_exit","loop_needs_empty_prefix",
                                        "loop_termination_unknown"):
                        raise
                    self.gaps.append(str(exc))
            if isinstance(parent, ast.If):
                self.guard(fn, parent, side)
            elif isinstance(parent, ast.For) and side=="body":
                self.add(fn, parent.lineno,"iteration",ast.unparse(parent.iter),
                         f"Для входа в текущую итерацию {fn.node.name} очередной элемент из "
                         f"{ast.unparse(parent.iter)} присваивается {ast.unparse(parent.target)}.",[parent.iter,parent.target])
                if self.mode=="path":
                    try:
                        self.loop_pass(fn,parent,"previous")
                    except Gap as exc:
                        self.gaps.append(str(exc))
                elif any(pure_exit(n) for n in nodes(parent)):
                    self.gaps.append("prior_iterations_unproved")
            elif parent is not None:
                self.gaps.append("enclosing_compound")

    def solve(self, subject):
        self.step("resolve_subject", str(subject.line))
        tree = self.search.index.trees.get(subject.path)
        if tree is None or type(subject.line) is not int or subject.line < 1:
            raise Gap("outside_profile_or_invalid_subject")
        owner, endpoint = locate(tree, subject.line, subject.path)
        route = self.route(subject.entry, owner)
        for site in route:
            fn = site.caller
            self.add(fn, site.call.lineno, "call", site.callee.node.name,
                     f"При нормальном вычислении вызова {ast.unparse(site.call)} в {fn.node.name} "
                     f"управление передаётся в {site.callee.node.name}.", [], site.anchors)
        for site in route:
            if self.mode.startswith("local"):
                break
            matches = [n for s in site.caller.node.body for n in nodes(s) if isinstance(n, (ast.Assign, ast.Expr))
                       and n.value is site.call]
            if len(matches) != 1:
                raise Gap("non_statement_call")
            self.segment(site.caller, matches[0])
        self.segment(owner, endpoint)
        self.add(owner, endpoint.lineno, "target", subject.line,
                 f"Конечная инструкция в {owner.node.name}: {ast.unparse(endpoint)}. "
                 "Объяснение относится к нормальному вычислению выражений на указанном маршруте.",
                 [endpoint])


def investigate(root, subject, mode="path"):
    if mode not in MODES:
        raise ValueError("unknown mode")
    task = host.Task("Статические проверки до выбранной инструкции", loop.SOURCE, timeout=loop.TIME_LIMIT)
    trace = []
    src = planner = None
    def retrieve(req):
        nonlocal src, planner
        src, _ = loop.read_head(root)
        if req.source_id != loop.SOURCE or src.commit != prior.previous.BASE or set(src.raw) != host.lab.SCOPE:
            raise host.Rejected("snapshot_policy")
        search = loop.arguments.Search(req,src,host.lab.cli.calls.lookup,trace,6,task.deadline,
                                       loop.head_current,loop.site_anchors)
        planner = Planner(search, mode)
        try:
            planner.solve(subject)
        except (Gap, loop.arguments.Limit) as exc:
            planner.gaps.append(str(exc))
        usable = any(row["key"][2] != "target" for row in planner.rows)
        rows = planner.rows if usable else []
        observations = [dict(text=r["text"], anchors=r["anchors"]) for r in rows]
        ids = sorted({a["ref_id"] for r in rows for a in r["anchors"]})
        return loop.packet(req,src,observations,[search.items[i] for i in ids],
                           None if rows else (planner.gaps or ["no_control_evidence"])[0])
    def verify(req, evidence, proposal, delivered):
        assessment = host.verify_snapshot(src,req,evidence,proposal,delivered)
        loop.head_current(src)
        return assessment
    result = task.run(retrieve, host.propose, verify)
    packet = result.get("evidence_set", {})
    refs = {item["ref_id"]:item["locator"] for item in packet.get("items", [])}
    claims = []
    if result["state"] == "answered":
        claims = [dict(text=row["text"],key=row["key"],refs=[refs[a["ref_id"]] for a in row["anchors"]])
                  for row in planner.rows]
    gaps = planner.gaps if planner else []
    return dict(state="partial" if gaps and claims else result["state"], claims=claims, gaps=gaps,
                reason=result.get("reason") or packet.get("analysis", {}).get("reason"),
                steps=len(trace), actions=trace, snapshot=packet.get("snapshot_id"),
                inspected=planner.scanned if planner else 0)
