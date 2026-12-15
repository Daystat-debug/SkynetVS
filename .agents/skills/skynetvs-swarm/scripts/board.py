"""SkynetVS Swarm 1.0-rc1 · Локальная доска без сети и управления процессами."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import time

LEAD = "lead"
LOCKING = {"working", "blocked", "submitted"}
READ = {"status", "events", "inbox", "watch", "fingerprint", "verify", "next", "wait", "metrics"}
ACTIVE = {"active", "idle"}
LEGACY = "SkynetVS-Swarm-0.3"
PREVIOUS = "SkynetVS-Swarm-0.3.1"
FORMAT = "SkynetVS-Swarm-1.0-rc1"


def local_module(name):
    # Also works under python -I -S, without adding the working directory to sys.path.
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


artifacts = local_module("artifacts")
scope = artifacts.scope
messages = local_module("messages")
progress = local_module("progress")
archive = local_module("archive")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def label(s):
    require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}", s), "invalid name or key")
    return s


def clean(s, length=1000):
    s = s.strip()
    require(0 < len(s) <= length and s.isprintable(), "use one nonempty printable line")
    return s


def intersects(x, y):
    return (x + "/").startswith(y + "/") or (y + "/").startswith(x + "/")


class Once(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest) is not None:
            parser.error(f"duplicate {option_string}")
        setattr(namespace, self.dest, values)


def parser():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("directory", type=Path)
    sub = p.add_subparsers(dest="cmd", required=True)

    def command(name, params=""):
        item = sub.add_parser(name, allow_abbrev=False)
        for key in params.split():
            item.add_argument(key, type=int if key in {"rev", "seq"} else clean)
        return item

    init = command("init", "goal")
    init.add_argument("--limit", type=int, action=Once)
    init.add_argument("--parallel", type=int, action=Once)
    init.add_argument("--no-html", action="store_true")
    init.add_argument("--root", action=Once, help="Согласованный каталог входов и результатов")
    init.add_argument("--from-board", action=Once)
    init.add_argument("--sha256", action=Once)
    init.add_argument("--environment", type=int, action=Once)
    init.add_argument("--external", type=int, action=Once)
    limit = command("parallel")
    limit.add_argument("count", type=int)
    limit.add_argument("--environment", type=int, action=Once)
    limit.add_argument("--external", type=int, action=Once)
    command("stage", "note")
    command("finding", "note")
    command("role", "name role")
    command("verify").add_argument("--report", type=Path, action=Once)
    wait = command("wait")
    wait.add_argument("--seconds", type=float, default=15)
    wait.add_argument("--after", type=int, required=True)
    for cmd in ("next", "metrics", "status", "pause", "resume", "close", "refresh"):
        command(cmd)
    command("events").add_argument("--after", type=int, default=0)
    command("watch").add_argument("--minutes", type=int, default=10)
    command("reserve").add_argument("members", nargs="+")
    command("bind", "name native")
    command("failed", "name reason")
    for cmd in ("idle", "wake", "retire", "inbox"):
        command(cmd, "name")
    add = command("add", "task role title")
    add.add_argument("--needs", nargs="+", action="extend", default=[])
    add.add_argument("--files", nargs="+", action="extend", default=[])
    add.add_argument("--review", action="store_true")
    add.add_argument("--checks", nargs="+", action="extend", default=[],
                     help="Задачи, подлежащие независимому пересчёту")
    add.add_argument("--pin", action=Once, help="SHA-256 ранее зафиксированного снимка")
    for item in (add, command("fingerprint")):
        for flag in ("--inputs", "--outputs"):
            item.add_argument(flag, nargs="+", action="extend", default=[])
    add.add_argument("--scope-only", type=clean, action=Once)
    add.add_argument("--generate", type=clean, action=Once)
    claim = command("claim", "name")
    claim.add_argument("task", nargs="?")
    claim.add_argument("--fresh", type=clean, action=Once)
    command("block", "name task rev note")
    command("submit", "name task rev note").add_argument("--coauthors", nargs="+",
                                                         action="extend", default=[])
    for cmd in ("approve", "reject"):
        decision = command(cmd, "name task rev note")
        decision.add_argument("--by", action=Once, type=clean)
        decision.add_argument("--source", action=Once, type=clean)
    for cmd in ("requeue", "cancel", "invalidate"):
        command(cmd, "task rev reason")
    messages.register(command, Once, clean)
    return p


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def setup(conn, a):
    parallel = a.limit if a.parallel is None else a.parallel
    require(1 <= parallel <= a.limit <= 10, "require 1 <= parallel <= limit <= 10")
    conn.execute("CREATE TABLE state (id INTEGER PRIMARY KEY CHECK(id=1), doc TEXT NOT NULL)")
    conn.execute("""CREATE TABLE log (
        seq INTEGER PRIMARY KEY, at TEXT, actor TEXT, kind TEXT, target TEXT, body TEXT,
        task TEXT, rev INTEGER)""")
    messages.setup(conn)
    data = dict(format=FORMAT, goal=a.goal, status="open", limit=a.limit,
                parallel=parallel, workers={}, tasks={}, html=not a.no_html,
                stage="Старт", environment_source=("explicit" if a.environment is not None
                                                   else "parallel" if a.parallel is not None else "limit"),
                environment=a.environment if a.environment is not None else parallel,
                external=a.external if a.external is not None else 0, audit_at=None, root=a.root)
    data.update(a.roster)
    conn.execute("INSERT INTO state VALUES(1,?)", (json.dumps(data),))


class Run:
    def __init__(self, conn):
        self.db = conn
        row = conn.execute("SELECT doc FROM state WHERE id=1").fetchone()
        require(row, "missing run")
        self.s = json.loads(row[0])
        self.legacy = self.s["format"] == LEGACY
        self.old = self.s["format"] in {LEGACY, PREVIOUS}
        require(self.old or self.s["format"] == FORMAT, "Неизвестный формат доски")
        self.workers = self.s["workers"]
        self.tasks = self.s["tasks"]
        self.submission = self.submit_error = None

    def log(self, actor, kind, target, body, task=None, rev=None):
        if kind in {"add", "claim", "block", "submit", "approve", "reject", "requeue",
                    "cancel", "invalidate", "outdated", "ready", "defer"}:
            task = target
            if rev is None:
                rev = self.tasks[target]["rev"]
        return self.db.execute("INSERT INTO log VALUES(NULL,?,?,?,?,?,?,?)",
                               (now(), actor, kind, target, body, task, rev)).lastrowid

    def stats(self):
        names = list(self.workers.values())
        used = sum(w["native"] is not None for w in names)
        reserved = sum(w["state"] == "reserved" for w in names)
        active = sum(w["state"] == "active" for w in names)
        free = self.s["limit"] - used - reserved
        local = self.s["parallel"]
        environment = self.s.get("environment", local)
        external = self.s.get("external", 0)
        require(0 <= external <= environment and 0 <= local <= self.s["limit"],
                "Недопустимые границы параллельности")
        capacity = min(local, environment - external) - active - reserved
        require(free >= 0 and capacity >= 0, "Превышен бюджет или число доступных мест")
        condition = "ack=0" if self.legacy else "outcome IS NULL"
        pending = self.db.execute(
            "SELECT count(*) FROM deliveries WHERE action=1 AND " + condition).fetchone()[0]
        unread = self.db.execute("SELECT count(*) FROM deliveries WHERE ack=0").fetchone()[0]
        return dict(used=used, reserved=reserved, active=active, free=free,
                    capacity=capacity, pending=pending, unread=unread)

    def conflicts(self, task):
        def scopes(t):
            return t["files"], list(map(scope, t.get("inputs", [])))

        def collision(other):
            w, r = scopes(task)
            ow, other_reads = scopes(other)
            return (any(intersects(x, y) for x in w for y in ow + other_reads)
                    or any(intersects(x, y) for x in r for y in ow))

        return [other["id"] for other in self.tasks.values()
                if other is not task and other["state"] in LOCKING and collision(other)]

    def ready(self, record=False):
        for t in self.tasks.values():
            if t["state"] in {"queued", "ready"}:
                unlocked = all(self.tasks[k]["state"] == "accepted" and not self.tasks[k].get("outdated")
                               for k in t["needs"])
                state = "ready" if unlocked and not self.conflicts(t) else "queued"
                if record and state != t["state"]:
                    self.log(LEAD, "ready" if state == "ready" else "defer", t["id"], state)
                t["state"] = state

    def snapshot(self):
        if self.old:
            tasks = [dict(t, valid=None) for t in self.tasks.values()]
            return dict(self.s, **self.stats(), workers=list(self.workers.values()),
                        tasks=tasks, requests=self.waiting(), live=False,
                        archive=f"Архив {self.s['format']} · только чтение, без свежей сверки")
        self.ready()
        closed = self.s["status"] == "closed"
        tasks = [dict(t, independence=self.independence(t),
                      valid=None if closed else t["state"] == "accepted" and not t["outdated"])
                 for t in self.tasks.values()]
        stats = self.stats()
        return dict(self.s, **stats, workers=list(self.workers.values()), tasks=tasks,
                    requests=self.waiting(), outdated=self.outdated(), captured=now(),
                    live=self.s["html"] and not closed, mail=messages.mail(self),
                    **progress.agenda(self, stats))

    def events(self, after=None):
        if after is None:
            rows = self.db.execute("SELECT * FROM log ORDER BY seq DESC")
            return list(reversed([dict(r) for r in rows]))
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM log WHERE seq>? ORDER BY seq LIMIT 200", (after,))]

    def waiting(self):
        if not self.old:
            return messages.waiting(self)
        if self.legacy:
            return [dict(r) for r in self.db.execute(
                "SELECT seq,recipient FROM deliveries WHERE action=1 AND ack=0 ORDER BY seq")]
        return [dict(r) for r in self.db.execute("""
            SELECT seq,recipient,actor,body,answer,
                   CASE WHEN answer IS NOT NULL THEN 'answered'
                        WHEN ack=1 THEN 'read' ELSE 'unread' END AS stage
            FROM deliveries JOIN log USING(seq) WHERE action=1 AND outcome IS NULL ORDER BY seq""")]

    def member(self, name, active=False):
        if name == LEAD:
            return dict(name=LEAD, role=LEAD, state="active")
        w = self.workers.get(name)
        require(w and w["state"] in ACTIVE, "unknown or unavailable worker")
        require(not active or w["state"] == "active", "worker is idle")
        return w

    def staff(self, a):
        if a.cmd == "reserve":
            for spec in a.members:
                name, role = spec.split(":")
                require(label(name) not in self.workers and name not in {LEAD, "all"}
                        and name not in self.s.get("prior_names", [])
                        and not self.db.execute("SELECT 1 FROM log WHERE kind='reserve' AND target=?",
                                                (name,)).fetchone(),
                        "name taken")
                require(label(role) not in {LEAD, "all"}, "reserved role")
                self.workers[name] = dict(name=name, role=role, state="reserved", native=None)
                self.log(LEAD, "reserve", name, role)
            return
        w = self.workers.get(a.name)
        require(w, "unknown name")
        desc = w["role"]
        if a.cmd in {"bind", "failed"}:
            require(w["state"] == "reserved", "not a reservation")
            if a.cmd == "failed":
                desc = a.reason
                del self.workers[a.name]
            else:
                require(not any(x["native"] == a.native for x in self.workers.values()),
                        "ID already known, reuse its original name")
                w.update(native=a.native, state="active")
                desc = a.native
        elif a.cmd == "role":
            require(w["state"] == "idle" and label(a.role) not in {LEAD, "all"},
                    "Сменить роль можно только свободному участнику")
            require(not any(t["owner"] == a.name and t["state"] in LOCKING for t in self.tasks.values()),
                    "Есть незавершённое назначение")
            desc = w["role"] = a.role
        elif a.cmd == "wake":
            require(w["state"] == "idle", "not idle")
            w["state"] = "active"
        else:
            self.member(a.name, active=a.cmd == "idle")
            require(not any(t["owner"] == a.name and t["state"] == "working"
                            for t in self.tasks.values()), "submit, block or requeue first")
            if a.cmd == "retire":
                require(not any(x["recipient"] == a.name for x in self.waiting()),
                        "Сначала примите ответ, снимите или переназначьте запрос")
                require(not any(t["owner"] == a.name and t["state"] == "blocked"
                                for t in self.tasks.values()), "resolve blocked work first")
            w["state"] = "idle" if a.cmd == "idle" else "retired"
        self.log(LEAD, a.cmd, a.name, desc)

    def paths(self, a):
        names = [artifacts.relative(path) for path in a.inputs + a.outputs]
        require(not names or self.s["root"], "Для снимков нужен init --root")
        require(len(names) == len(set(map(scope, names))), "Путь указан несколько раз")
        return sorted(names[:len(a.inputs)]), sorted(names[len(a.inputs):])

    def fingerprint(self, a):
        inputs, outputs = self.paths(a)
        require(inputs or outputs, "Нужны входы или результаты")
        values, errors = artifacts.snapshots(self.s["root"], (inputs, outputs))
        if errors:
            raise ValueError(next(iter(errors.values())))
        return dict(inputs=inputs, outputs=outputs,
                    content=artifacts.digest([values[tuple(inputs)], values[tuple(outputs)]]))

    def add(self, a):
        require(label(a.task) not in self.tasks, "duplicate task")
        needs = a.needs + [k for k in a.checks if k not in a.needs]
        require(all(k in self.tasks and self.tasks[k]["state"] != "cancelled" for k in needs),
                "missing or cancelled dependency")
        require(len(needs) == len(set(needs)) and len(a.checks) == len(set(a.checks)),
                "duplicate dependency")
        require(label(a.role) != "all", "reserved role")
        if a.checks:
            require(set(needs) == set(a.checks), "Включите все опоры пересчёта в --checks")
        declared = list(map(artifacts.relative, a.files))
        files = sorted(set(map(scope, declared)))
        inputs, outputs = self.paths(a)
        require(all(any((path + "/").startswith(f + "/") for f in declared) for path in outputs),
                "Результат должен входить в область записи --files")
        require(not any(intersects(scope(path), f) for path in inputs for f in files),
                "Вход пересекается с областью записи")
        require(a.pin is None or ((inputs or outputs) and re.fullmatch("[0-9a-fA-F]{64}", a.pin)),
                "Для --pin нужны пути и SHA-256")
        if a.scope_only:
            require(files and not (inputs or outputs or a.generate or a.checks or a.review),
                    "--scope-only только для моделирования занятости без файлов")
        else:
            require(not files or outputs, "Для записи необходимы --outputs")
            require(not outputs or inputs or a.generate, "Укажите --inputs либо причину --generate")
            require(not a.generate or (outputs and not inputs), "Генерация без входов")
            require(all(any((path + "/").startswith(f + "/") for path in outputs)
                        for f in declared), "Область записи без проверяемого выхода")
            artifacts.writable(self.s["root"], a.files + outputs)
        for other in self.tasks.values():
            if other["state"] == "cancelled":
                continue
            if a.checks:
                require(not other["scope_only"] or other["id"] not in a.checks,
                        "Модель занятости не может быть опорой пересчёта")
                if any(intersects(scope(x), scope(y)) for x in inputs for y in other["outputs"]):
                    require(other["id"] in a.checks, f"Укажите опору {other['id']} в --checks")
            if other["checks"] and any(intersects(scope(x), scope(y))
                                       for x in other["inputs"] for y in outputs):
                raise ValueError(f"Новый выход перекрывает вход пересчёта {other['id']}")
        self.tasks[a.task] = dict(id=a.task, title=a.title, role=a.role,
            declared=a.files, scope_only=a.scope_only, generate=a.generate, prior=[], fresh_reason=None,
            needs=needs, files=files, review=a.review, checks=a.checks,
            inputs=inputs, outputs=outputs, pin=a.pin.lower() if a.pin else None,
            owner=None, state="queued", evidence="", reviewer=None, rev=1, authors=[], note="",
            basis={}, input_hash=None, content=None, stamp=None, outdated=None, history=[])
        self.log(LEAD, "add", a.task, a.title)

    def basis(self, task):
        return {key: dict(rev=self.tasks[key]["rev"], stamp=self.tasks[key]["stamp"])
                for key in task["needs"]}

    def outdated(self):
        return {k: t["outdated"] for k, t in self.tasks.items() if t.get("outdated")}

    def audit(self, a):
        """Check the whole accepted chain in dependency order, preserving assignments."""
        groups = []
        current = []
        for t in self.tasks.values():
            if t["state"] not in LOCKING | {"accepted"} or t["outdated"]:
                continue
            submitting = a.cmd == "submit" and t["id"] == a.task and t["owner"] == a.name
            include_result = t["state"] in {"submitted", "accepted"} or submitting
            current.append((t, include_result))
            groups.append(t["inputs"])
            if include_result:
                groups.append(t["outputs"])
        values, errors = artifacts.snapshots(self.s["root"], groups)
        if any(groups):
            self.s["audit_at"] = now()
        changed = []
        for t, include_result in current:
            inputs, outputs = tuple(t["inputs"]), tuple(t["outputs"])
            stale = next((key for key in t["needs"] if self.tasks[key]["outdated"]), None)
            if stale or t["basis"] != self.basis(t):
                reason = f"Изменилась опора {stale or t['needs']}"
            elif inputs in errors:
                reason = errors[inputs]
            elif values[inputs] != t["input_hash"]:
                reason = "Изменились входы после назначения"
            elif not include_result:
                continue
            elif outputs in errors:
                # Missing output on a first submission can still be supplied by its owner.
                if t["state"] in {"working", "blocked"}:
                    self.submit_error = errors[outputs]
                    continue
                reason = errors[outputs]
            else:
                content = artifacts.digest([values[inputs], values[outputs]]) if inputs or outputs else None
                if t["state"] in {"working", "blocked"}:
                    self.submission = content
                    continue
                if content == t["content"]:
                    continue
                reason = "Изменилось содержимое результата"
            t["outdated"] = reason
            changed.append(t)
        return changed

    def excluded(self, t):
        return {author for key in t["checks"] for author in self.tasks[key]["authors"]}

    def assignments(self, t, *, fresh=False, role_change=None):
        """For each eligible owner retain a possible distinct reviewer."""
        excluded = self.excluded(t)
        inherited = set() if fresh else set(t["authors"])
        if excluded & inherited:
            return set()
        eligible = {n for n, w in self.workers.items() if w["state"] in ACTIVE}
        eligible = (eligible | {LEAD}) - excluded
        judges = eligible - inherited
        if t["review"]:
            judges.discard(LEAD)
        return {n for n in eligible if (n in {LEAD, role_change} or self.workers[n]["role"] == t["role"])
                and judges - {n}}

    def reassignable(self, t):
        if t["role"] == LEAD:
            return []
        held = {job["owner"] for job in self.tasks.values() if job["state"] in LOCKING}
        return [n for n, w in self.workers.items() if w["state"] == "idle"
                and n not in held and n in self.assignments(t, role_change=n)]

    def independence(self, t):
        if t["state"] in {"accepted", "cancelled"}:
            return None
        if t["state"] in {"queued", "ready"}:
            if self.assignments(t) or self.reassignable(t):
                return None
            fresh = self.assignments(t, fresh=True)
            if t["prior"] and fresh:
                return ("Нет независимой пары при наследовании авторства. Нужен другой рецензент "
                        "или новый расчёт с --fresh после сохранения прежних выходов отдельно. "
                        "С нуля могут выполнить " + ", ".join(sorted(fresh)))
            authors = ", ".join(sorted(self.excluded(t))) or "нет"
            return "Нет независимой пары для исполнения и утверждения. Авторы опор " + authors
        judges = {n for n, w in self.workers.items() if w["state"] in ACTIVE}
        if not t["review"]:
            judges.add(LEAD)
        excluded = set(t["authors"]) | self.excluded(t)
        if not judges - excluded:
            return "Нет независимого участника для утверждения. Исключены " + ", ".join(sorted(excluded))
        return None

    def claim(self, a):
        role = self.member(a.name, active=True)["role"]
        require(not any(t["owner"] == a.name and t["state"] == "working"
                        for t in self.tasks.values()), "finish current task first")
        self.ready()
        for t in self.tasks.values():
            if a.task is not None and t["id"] != a.task:
                continue
            if t["state"] == "ready" and (role == t["role"] or a.name == LEAD):
                if a.fresh:
                    require(a.task and t["prior"], "Для полной замены нужна конкретная новая ревизия")
                    if t["outputs"]:
                        artifacts.writable(self.s["root"], t["outputs"])
                        require(not any((Path(self.s["root"]["path"]) / path).exists()
                                        for path in t["outputs"]),
                                "Перед пересчётом с нуля сохраните прежние выходы отдельно")
                    t.update(authors=[], fresh_reason=a.fresh)
                if self.excluded(t).intersection([a.name, *t["authors"]]):
                    if a.task is None:
                        continue
                    raise ValueError("Пересчёт запрещён, среди исполнителей есть автор опоры")
                if not t["scope_only"]:
                    artifacts.writable(self.s["root"], t["declared"] + t["outputs"])
                    for output in t["outputs"]:
                        if (Path(self.s["root"]["path"]) / output).is_dir():
                            artifacts.scan(self.s["root"], [output])
                hashes, errors = artifacts.snapshots(self.s["root"], [t["inputs"]])
                if errors:
                    raise ValueError(next(iter(errors.values())))
                input_hash = hashes[tuple(t["inputs"])]
                if t["pin"] and not t["outputs"]:
                    require(artifacts.digest([input_hash, None]) == t["pin"], "Входы не совпадают с --pin")
                t.update(owner=a.name, state="working", updated=now(), basis=self.basis(t),
                         input_hash=input_hash)
                if a.name not in t["authors"]:
                    t["authors"].append(a.name)
                self.log(a.name, "claim", t["id"], a.fresh or t["title"])
                return dict(task=t)
        raise ValueError("no matching ready task")

    @staticmethod
    def reset(t, note):
        t["prior"].append(dict({k: v for k, v in t.items() if k not in {"history", "prior"}},
                               reason=note, at=now()))
        t.update(state="queued", owner=None, fresh_reason=None, reviewer=None, note=note, evidence="", rev=t["rev"]+1,
                 basis={}, input_hash=None, content=None, stamp=None, outdated=None)

    def judge(self, t, a):
        reviewer = a.by or a.name
        if a.by or a.source:
            require(a.name == LEAD and a.by and a.by != LEAD and a.source,
                    "Только lead записывает чужое решение с --by и --source")
            self.member(reviewer)
        require(reviewer not in self.excluded(t), "Утверждение запрещено, рецензент — автор опоры")
        require(reviewer not in t["authors"],
                "Автор не может независимо проверить свою работу")
        require(not t["review"] or reviewer != LEAD, "Для --review нужен отдельный рецензент")
        return reviewer

    def change(self, a):
        t = self.tasks.get(a.task)
        require(t and t["rev"] == a.rev, "missing task or outdated revision")
        who = getattr(a, "name", LEAD)
        self.member(who, active=True)
        cmd, state = a.cmd, t["state"]
        note = a.note if hasattr(a, "note") else a.reason
        if cmd in {"block", "submit"}:
            require(t["owner"] == who and state in {"working", "blocked"}, "wrong owner or state")
            t.update(updated=now())
            if cmd == "block":
                t.update(state="blocked", note=note)
            else:
                require(not t["outdated"], f"Результат устарел: {t['outdated']}")
                if self.submit_error:
                    raise ValueError(self.submit_error)
                require(not t["pin"] or self.submission == t["pin"], "Снимок не совпадает с --pin")
                authors = list(dict.fromkeys(t["authors"] + a.coauthors))
                require(all(n == LEAD or (n in self.workers and self.workers[n]["native"])
                            for n in authors), "Неизвестный соавтор")
                require(not self.excluded(t).intersection(authors), "Соавтор пересчёта — автор опоры")
                t.update(state="submitted", evidence=note, note="", authors=authors,
                         content=self.submission)
                t["stamp"] = artifacts.digest({k: t[k] for k in
                    ("id", "rev", "owner", "authors", "basis", "content", "checks", "evidence", "fresh_reason")})
        elif cmd in {"approve", "reject"}:
            require(state == "submitted", "submit evidence first")
            reviewer = self.judge(t, a)
            if cmd == "approve":
                require(not t["outdated"], f"Результат устарел: {t['outdated']}")
                t.update(state="accepted", reviewer=reviewer, note=note)
                decision = {k: t[k] for k in ("id", "rev", "stamp", "content", "authors", "basis",
                                               "checks", "reviewer", "note", "evidence", "owner")}
                t["history"].append(dict(decision, recorded_by=who, source=a.source, at=now()))
            else:
                t["reviewer"] = reviewer
                self.reset(t, note)
                t["prior"][-1].update(recorded_by=who, source=a.source)
            if a.by:
                note = f"{reviewer} · {a.source} · {note}"
        elif cmd == "invalidate":
            require(state == "accepted", "not accepted")
            affected = {a.task}
            for z in self.tasks.values():  # insertion order is topological
                if affected.intersection(z["needs"]) and z["state"] != "cancelled":
                    affected.add(z["id"])
            for key in sorted(affected):
                z = self.tasks[key]
                require(z["state"] not in {"working", "blocked"},
                        f"Остановите исполнителя и верните {key} через requeue")
                self.reset(z, note)
                self.log(LEAD, "invalidate", key, f"v{z['rev'] - 1} · {note}", rev=z["rev"]-1)
            return
        elif cmd == "cancel":
            require(state in {"queued", "ready"}, "requeue or invalidate first")
            require(not any(a.task in z["needs"] and z["state"] != "cancelled"
                            for z in self.tasks.values()), "cancel dependents first")
            t.update(state="cancelled", note=note)
        else:
            require(state in LOCKING, "not assigned")
            self.reset(t, note)
        self.log(who, cmd, a.task, f"v{a.rev} · {note}", rev=a.rev)

    def execute(self, a):
        cmd = a.cmd
        if self.old:
            require(cmd in {"status", "events", "inbox", "watch", "verify"},
                    "Архив доступен только для чтения")
        if cmd == "verify":
            require(self.s["status"] == "closed", "Нужна закрытая доска")
            result = archive.verify(self, artifacts, now)
            if a.report:
                if self.old:
                    page = archive.old_report(result)
                else:
                    data = self.snapshot()
                    for t in data["tasks"]:
                        t.update(result["files"].get(t["id"], {}))
                    data.update(audit_at=result["audit_at"], events=self.events())
                    data["next"] = (["Проверить изменившиеся файлы и зависимые выводы"]
                                    if any(r["affected"] for r in result["files"].values())
                                    else ["Сохранить отчёт сверки вместе с описью"])
                    page = local_module("dashboard").render(data)
                target = archive.report_path(a.report, a.directory.resolve(), self.s.get("root"), artifacts)
                with target.open("x", encoding="utf-8") as out:
                    out.write(page)
            return result
        if cmd == "metrics":
            return progress.metrics(self.events(), messages.mail(self))
        if cmd == "next":
            self.ready()
            stats = self.stats()
            return dict(**stats, limits=progress.limits(self, stats), **progress.agenda(self, stats))
        if cmd == "fingerprint":
            return self.fingerprint(a)
        if cmd == "status":
            return self.snapshot()
        if cmd == "events":
            return dict(events=self.events(a.after))
        if cmd == "watch":
            require(a.minutes >= 0, "negative interval")
            stale = []
            for t in self.tasks.values():
                if t["state"] in LOCKING:
                    age = (datetime.now(timezone.utc) - datetime.fromisoformat(t["updated"]))
                    if age.total_seconds() >= a.minutes * 60:
                        stale.append(t["id"])
            self.ready()
            return dict(stale=stale, requests=self.waiting(), outdated=self.outdated(),
                        unread=self.stats()["unread"],
                        blocked=[k for k,t in self.tasks.items() if t["state"] == "blocked"],
                        ready=[k for k,t in self.tasks.items() if t["state"] == "ready"])
        if cmd == "inbox":
            if self.old:
                self.member(a.name)
                rows = self.db.execute("""SELECT log.*,action FROM deliveries JOIN log USING(seq)
                    WHERE recipient=? AND ack=0 ORDER BY action DESC,seq LIMIT 100""", (a.name,))
                return dict(messages=[dict(r) for r in rows])
            return messages.handle(self, a)
        if cmd == "refresh":
            require(self.s["html"], "Страница отключена")
            return
        status = self.s["status"]
        require(status == "open" or (status == "paused" and cmd in
                {"resume", "idle", "retire", "failed", "bind", "block", "submit", "ack", "answer", "decline", "requeue"}),
                "run is paused or closed")
        if cmd == "parallel":
            if a.environment is not None:
                self.s["environment_source"] = "explicit"
            for k in ("environment", "external"):
                if getattr(a, k) is not None:
                    self.s[k] = getattr(a, k)
            require(0 <= a.count <= self.s["environment"] - self.s["external"],
                    "Число ходов должно укладываться в свободные места")
            self.s["parallel"] = a.count
            self.log(LEAD, cmd, "", f"{a.count} / {self.s['environment']} · внешних {self.s['external']}")
            return
        if cmd in {"stage", "finding"}:
            if cmd == "stage":
                self.s["stage"] = a.note
            self.log(LEAD, cmd, "", a.note)
            return
        if cmd in {"role", "reserve", "bind", "failed", "idle", "retire", "wake"}:
            return self.staff(a)
        if cmd == "add":
            return self.add(a)
        if cmd == "claim":
            return self.claim(a)
        if cmd in {"submit", "block", "approve", "reject", "requeue", "cancel", "invalidate"}:
            return self.change(a)
        if cmd in messages.COMMANDS:
            return messages.handle(self, a)
        if cmd == "close":
            require(not self.outdated(), f"Результат устарел: {self.outdated()}")
            require(all(t["state"] in {"accepted","cancelled"} for t in self.tasks.values())
                    and any(t["state"] == "accepted" for t in self.tasks.values()),
                    "Нужна приёмка всех обязательных задач и хотя бы один результат")
            stats = self.stats()
            require(not stats["pending"], "Остались запросы без принятого ответа")
            require(not (stats["active"] or stats["reserved"]), "Остались активные ходы или резервы")
        if cmd == "resume":
            require(status == "paused", "not paused")
        self.s["status"] = {"pause":"paused", "resume":"open", "init":"open", "close":"closed"}[cmd]
        self.log(LEAD, cmd, "", self.s["goal"])
        if cmd == "init" and a.from_board:
            self.log(LEAD, "handover", "", a.sha256)


def render_board(root, db):
    # Reacquire the writer lock and read the newest state. An earlier command
    # cannot publish a stale page on top of a later committed transaction.
    ui = local_module("dashboard")
    db.execute("BEGIN IMMEDIATE")
    try:
        run = Run(db)
        page = ui.render(dict(run.snapshot(), events=run.events()))
        with tempfile.NamedTemporaryFile(dir=root, mode="w", encoding="utf-8",
                                         delete=False, suffix=".tmp") as tmp:
            tmp.write(page)
        try:
            os.replace(tmp.name, root / "board.html")
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    finally:
        db.rollback()


def run(args):
    a = parser().parse_args(args)
    root = artifacts.local_path(a.directory.absolute())
    ancestor = root
    while not ancestor.exists() and ancestor != ancestor.parent:
        artifacts.relative(ancestor.name)
        ancestor = ancestor.parent
    artifacts.root_info(ancestor)
    root = root.resolve()
    require(not any((p / ".git").exists() for p in (root, *root.parents)),
            "choose a private directory outside Git")
    dbpath = root / "board.sqlite3"
    initial = a.cmd == "init"
    if initial:
        if a.limit is None:
            a.limit = 10
        require(1 <= a.limit <= 10 and (a.parallel is None or 1 <= a.parallel <= a.limit),
                "require 1 <= parallel <= limit <= 10")
        if a.root is not None:
            a.root = artifacts.root_info(a.root)
        require(bool(a.from_board) == bool(a.sha256), "Нужны --from-board и --sha256")
        a.roster = {}
        if a.from_board:
            a.roster = archive.import_roster(dbpath, a.from_board, a.sha256,
                                             (PREVIOUS, FORMAT), a.limit, artifacts)
            require(a.goal == a.roster["goal"], "Не совпадает цель")
        environment = a.environment if a.environment is not None else (a.parallel or a.limit)
        external = a.external if a.external is not None else 0
        require(0 <= external and (a.parallel or a.limit) <= environment-external,
                "Недостаточно мест среды")
        require(not a.root or not (root.is_relative_to(a.root["path"])
                or Path(a.root["path"]).is_relative_to(root)), "Храните доску отдельно от данных")
        root.mkdir(mode=0o700, parents=True, exist_ok=False)
        archive.register(root, a.goal, a.roster, artifacts)
    else:
        require(dbpath.is_file() and not dbpath.is_symlink(), "missing or linked board")
        artifacts.inspect_path(dbpath)
        with closing(sqlite3.connect(dbpath.as_uri() + "?mode=ro", uri=True, timeout=3)) as probe:
            probe.execute("PRAGMA trusted_schema=OFF")
            probe.row_factory = sqlite3.Row
            current = Run(probe)
            if current.old:
                require(a.cmd in {"status", "watch", "inbox", "events", "verify"},
                        "Архив доступен только для чтения")
            if a.cmd == "wait":
                require(0 <= a.seconds <= 120 and a.after >= 0, "Интервал 0..120 секунд")
                deadline = time.monotonic() + a.seconds
                while True:
                    events = current.events(a.after)
                    left = deadline - time.monotonic()
                    if events or left <= 0:
                        return dict(events=events, after=events[-1]["seq"] if events else a.after)
                    time.sleep(min(left, .2))
    mode = "rwc" if initial else ("ro" if a.cmd in READ else "rw")
    with closing(sqlite3.connect(dbpath.as_uri() + "?mode=" + mode, uri=True, timeout=12)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN" if a.cmd in READ else "BEGIN IMMEDIATE")
        if initial:
            setup(db, a)
        session = Run(db)
        if a.cmd not in READ and not session.old:
            archive.authority(root, session.s, artifacts)
        changed = []
        if (not session.old and session.s["status"] != "closed"
                and a.cmd not in {"events", "inbox", "fingerprint"}):
            changed = session.audit(a)
        if a.cmd in READ:
            return session.execute(a)
        # If a command fails, persist only the observations made before it.
        # In particular a failed close must not leave the dashboard green.
        if changed:
            for t in changed:
                session.log(LEAD, "outdated", t["id"], f"v{t['rev']} · {t['outdated']}")
            db.execute("UPDATE state SET doc=? WHERE id=1", (json.dumps(session.s, ensure_ascii=False),))
            db.execute("SAVEPOINT command")
        failure = None
        try:
            result = session.execute(a) or {}
            stats = session.stats()
        except ValueError as exc:
            if not changed:
                raise
            failure = exc
            db.execute("ROLLBACK TO command")
            session = Run(db)
            stats = session.stats()
            result = {}
        session.ready(record=True)
        doc = json.dumps(session.s, ensure_ascii=False)
        db.execute("UPDATE state SET doc=? WHERE id=1", (doc,))
        db.commit()
        reply = dict(ok=True, **stats, **result)
        if session.s["html"]:
            try:
                render_board(root, db)
                if initial or a.cmd == "refresh":
                    reply["view"] = str(root / "board.html")
            except Exception as exc:
                reply["warning"] = f"Запись сохранена. Страница устарела, выполните refresh. {exc}"
        if failure:
            raise failure
        return reply


if __name__ == "__main__":
    try:
        print(json.dumps(run(sys.argv[1:]), ensure_ascii=False))
    except (ValueError, sqlite3.Error, OSError, KeyError, OverflowError) as err:
        print(json.dumps(dict(error=str(err)), ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
