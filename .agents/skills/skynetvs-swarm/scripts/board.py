"""SkynetVS Swarm 0.3.1 · Локальная доска без сети и управления процессами."""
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

LEAD = "lead"
LOCKING = {"working", "blocked", "submitted"}
READ = {"status", "events", "inbox", "watch", "fingerprint"}
ACTIVE = {"active", "idle"}
LEGACY = "SkynetVS-Swarm-0.3"
FORMAT = "SkynetVS-Swarm-0.3.1"


def local_module(name):
    # Also works under python -I -S, without adding the working directory to sys.path.
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


artifacts = local_module("artifacts")
scope = artifacts.scope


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
    for cmd in ("status", "pause", "resume", "close", "refresh"):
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
    command("claim", "name").add_argument("task", nargs="?")
    command("block", "name task rev note")
    command("submit", "name task rev note").add_argument("--coauthors", nargs="+",
                                                         action="extend", default=[])
    for cmd in ("approve", "reject"):
        decision = command(cmd, "name task rev note")
        decision.add_argument("--by", action=Once, type=clean)
        decision.add_argument("--source", action=Once, type=clean)
    for cmd in ("requeue", "cancel", "invalidate"):
        command(cmd, "task rev reason")
    command("post", "name target body").add_argument("--action", action="store_true")
    command("ack", "name seq")
    command("answer", "name seq note")
    command("accept", "name seq note")
    command("reassign", "seq target reason")
    command("dismiss", "seq reason")
    return p


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def setup(conn, a):
    parallel = a.limit if a.parallel is None else a.parallel
    require(1 <= parallel <= a.limit <= 10, "require 1 <= parallel <= limit <= 10")
    conn.execute("CREATE TABLE state (id INTEGER PRIMARY KEY CHECK(id=1), doc TEXT NOT NULL)")
    conn.execute("""CREATE TABLE log (
        seq INTEGER PRIMARY KEY, at TEXT, actor TEXT, kind TEXT, target TEXT, body TEXT)""")
    conn.execute("""CREATE TABLE deliveries (
        seq INTEGER, recipient TEXT, action INTEGER, ack INTEGER DEFAULT 0,
        answer TEXT, outcome TEXT, PRIMARY KEY (seq, recipient))""")
    data = dict(format=FORMAT, goal=a.goal, status="open", limit=a.limit,
                parallel=parallel, workers={}, tasks={}, html=not a.no_html,
                root=a.root)
    conn.execute("INSERT INTO state VALUES(1,?)", (json.dumps(data),))


class Run:
    def __init__(self, conn):
        self.db = conn
        row = conn.execute("SELECT doc FROM state WHERE id=1").fetchone()
        require(row, "missing run")
        self.s = json.loads(row[0])
        self.legacy = self.s["format"] == LEGACY
        require(self.legacy or self.s["format"] == FORMAT, "Неизвестный формат доски")
        self.workers = self.s["workers"]
        self.tasks = self.s["tasks"]
        self.submission = self.submit_error = None

    def log(self, actor, kind, target, body):
        return self.db.execute("INSERT INTO log VALUES(NULL,?,?,?,?,?)",
                               (now(), actor, kind, target, body)).lastrowid

    def stats(self):
        names = list(self.workers.values())
        used = sum(w["native"] is not None for w in names)
        reserved = sum(w["state"] == "reserved" for w in names)
        active = sum(w["state"] == "active" for w in names)
        free = self.s["limit"] - used - reserved
        capacity = self.s["parallel"] - active - reserved
        require(free >= 0 and capacity >= 0, "ledger budget violation")
        condition = "ack=0" if self.legacy else "outcome IS NULL"
        pending = self.db.execute(
            "SELECT count(*) FROM deliveries WHERE action=1 AND " + condition).fetchone()[0]
        unread = self.db.execute("SELECT count(*) FROM deliveries WHERE ack=0").fetchone()[0]
        return dict(used=used, reserved=reserved, active=active, free=free,
                    capacity=capacity, pending=pending, unread=unread)

    def conflicts(self, task):
        return [other["id"] for other in self.tasks.values()
                if other is not task and other["state"] in LOCKING and
                any(intersects(x, y) for x in task["files"] for y in other["files"])]

    def ready(self):
        for t in self.tasks.values():
            if t["state"] in {"queued", "ready"}:
                unlocked = all(self.tasks[k]["state"] == "accepted" and not self.tasks[k].get("outdated")
                               for k in t["needs"])
                t["state"] = "ready" if unlocked and not self.conflicts(t) else "queued"

    def snapshot(self):
        self.ready()
        if self.legacy:
            return dict(self.s, **self.stats(), workers=list(self.workers.values()),
                        tasks=list(self.tasks.values()), requests=self.waiting(), live=False,
                        archive="Только чтение. Действуют правила 0.3, без гарантий 0.3.1.")
        tasks = [dict(t, independence=self.independence(t),
                      valid=t["state"] == "accepted" and not t["outdated"]) for t in self.tasks.values()]
        return dict(self.s, **self.stats(), workers=list(self.workers.values()),
                    tasks=tasks, requests=self.waiting(), outdated=self.outdated(),
                    live=self.s["html"] and self.s["status"] != "closed")

    def events(self, after=None):
        if after is None:
            rows = self.db.execute("SELECT * FROM log ORDER BY seq DESC LIMIT 200")
            return list(reversed([dict(r) for r in rows]))
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM log WHERE seq>? ORDER BY seq LIMIT 200", (after,))]

    def waiting(self):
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
        files = sorted(set(map(scope, a.files)))
        inputs, outputs = self.paths(a)
        require(all(any((scope(path) + "/").startswith(f + "/") for f in files) for path in outputs),
                "Результат должен входить в область записи --files")
        require(not any(intersects(scope(path), f) for path in inputs for f in files),
                "Вход пересекается с областью записи")
        require(a.pin is None or ((inputs or outputs) and re.fullmatch("[0-9a-fA-F]{64}", a.pin)),
                "Для --pin нужны пути и SHA-256")
        self.tasks[a.task] = dict(id=a.task, title=a.title, role=a.role,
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

    def independence(self, t):
        if t["state"] in {"accepted", "cancelled"} or not (t["checks"] or t["review"]):
            return None
        available = {w["name"] for w in self.workers.values() if w["state"] in ACTIVE}
        eligible = (available | {LEAD}) - self.excluded(t)
        judges = eligible.difference(t["authors"])
        if t["review"]:
            judges.discard(LEAD)
        if t["state"] in {"queued", "ready"}:
            candidates = {n for n in eligible if n == LEAD or self.workers[n]["role"] == t["role"]}
            if not candidates or self.excluded(t).intersection(t["authors"]):
                return "Нет независимого исполнителя пересчёта"
            if not any(judges - {owner} for owner in candidates):
                return "Нет независимой пары для исполнения и утверждения"
        if not judges:
            return "Нет независимого участника для утверждения"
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
                if self.excluded(t).intersection([a.name, *t["authors"]]):
                    if a.task is None:
                        continue
                    raise ValueError("Пересчёт запрещён, среди исполнителей есть автор опоры")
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
                self.log(a.name, "claim", t["id"], t["title"])
                return dict(task=t)
        raise ValueError("no matching ready task")

    @staticmethod
    def reset(t, note):
        t.update(state="queued", owner=None, reviewer=None, note=note, evidence="", rev=t["rev"]+1,
                 basis={}, input_hash=None, content=None, stamp=None, outdated=None)

    def judge(self, t, a):
        reviewer = a.by or a.name
        if a.by or a.source:
            require(a.name == LEAD and a.by and a.by != LEAD and a.source,
                    "Только lead записывает чужое решение с --by и --source")
            self.member(reviewer)
        require(reviewer not in self.excluded(t), "Утверждение запрещено, рецензент — автор опоры")
        require(reviewer not in t["authors"] or (reviewer == LEAD and not t["review"] and not t["checks"]),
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
                    ("id", "rev", "owner", "authors", "basis", "content", "checks", "evidence")})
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
                self.reset(t, note)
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
                self.log(LEAD, "invalidate", key, f"v{z['rev'] - 1} · {note}")
            return
        elif cmd == "cancel":
            require(state in {"queued", "ready"}, "requeue or invalidate first")
            require(not any(a.task in z["needs"] and z["state"] != "cancelled"
                            for z in self.tasks.values()), "cancel dependents first")
            t.update(state="cancelled", note=note)
        else:
            require(state in LOCKING, "not assigned")
            self.reset(t, note)
        self.log(who, cmd, a.task, f"v{a.rev} · {note}")

    def messaging(self, a):
        if a.cmd in {"dismiss", "reassign"}:
            request = self.db.execute("""SELECT recipient,body FROM deliveries JOIN log USING(seq)
                WHERE seq=? AND action=1 AND outcome IS NULL""", (a.seq,)).fetchone()
            require(request, "Запрос уже закрыт или отсутствует")
            self.db.execute("""UPDATE deliveries SET outcome=?,ack=CASE WHEN ack=0 THEN 2 ELSE ack END
                               WHERE seq=?""", (a.cmd, a.seq))
            if a.cmd == "reassign":
                self.member(a.target)
                require(a.target != request["recipient"], "Нужен другой получатель")
                # A new sequence number prevents late replies/acceptances of an old assignment.
                new = self.log(LEAD, "message", a.target, request["body"])
                self.db.execute("INSERT INTO deliveries(seq,recipient,action) VALUES(?,?,1)",
                                (new, a.target))
                self.log(LEAD, "reassign", str(a.seq), f"→ #{new} · {a.target} · {a.reason}")
                return dict(seq=new, replaced=a.seq, recipients=[a.target])
            self.log(LEAD, a.cmd, str(a.seq), a.reason)
            return
        self.member(a.name, active=a.cmd != "inbox")
        if a.cmd == "inbox":
            rows = self.db.execute("""SELECT log.*,action FROM deliveries JOIN log USING(seq)
                WHERE recipient=? AND ack=0 ORDER BY action DESC,seq LIMIT 100""", (a.name,))
            return dict(messages=[dict(r) for r in rows])
        if a.cmd == "ack":
            changed = self.db.execute("UPDATE deliveries SET ack=1 WHERE seq=? AND recipient=? AND ack=0",
                                      (a.seq, a.name)).rowcount
            require(changed, "Нет непрочитанного сообщения для этого получателя")
            self.log(a.name, "ack", str(a.seq), "Получено")
            return
        if a.cmd == "answer":
            changed = self.db.execute("""UPDATE deliveries SET answer=?
                WHERE seq=? AND recipient=? AND action=1 AND ack=1 AND outcome IS NULL AND answer IS NULL""",
                (a.note, a.seq, a.name)).rowcount
            require(changed, "Нужен свой прочитанный запрос без ответа")
            self.log(a.name, "answer", str(a.seq), a.note)
            return
        if a.cmd == "accept":
            require(a.name == LEAD, "Ответ принимает только lead")
            changed = self.db.execute("""UPDATE deliveries SET outcome='accepted'
                WHERE seq=? AND action=1 AND answer IS NOT NULL AND outcome IS NULL""", (a.seq,)).rowcount
            require(changed, "Нет ответа для приёмки")
            self.log(LEAD, "accept", str(a.seq), a.note)
            return
        if a.target.startswith("@"):
            require(not a.action, "address an action to one member")
            names = [LEAD] if a.target == "@all" else []
            names += [w["name"] for w in self.workers.values() if w["state"] in ACTIVE
                      and a.target in {"@all", "@" + w["role"]}]
        else:
            self.member(a.target)
            names = [a.target]
        names = [n for n in names if n != a.name]
        require(names, "no recipients")
        seq = self.log(a.name, "message", a.target, a.body)
        self.db.executemany("INSERT INTO deliveries(seq,recipient,action) VALUES(?,?,?)",
                            [(seq, name, int(a.action)) for name in names])
        return dict(seq=seq, recipients=names, delivery="recorded", action=a.action)

    def execute(self, a):
        cmd = a.cmd
        if self.legacy:
            require(cmd in READ - {"fingerprint"}, "Архив 0.3 доступен только для чтения")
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
            return self.messaging(a)
        if cmd == "refresh":
            require(self.s["html"], "Страница отключена")
            return
        status = self.s["status"]
        require(status == "open" or (status == "paused" and cmd in
                {"resume", "idle", "retire", "failed", "bind", "block", "submit", "ack", "answer", "requeue"}),
                "run is paused or closed")
        if cmd in {"reserve", "bind", "failed", "idle", "retire", "wake"}:
            return self.staff(a)
        if cmd == "add":
            return self.add(a)
        if cmd == "claim":
            return self.claim(a)
        if cmd in {"submit", "block", "approve", "reject", "requeue", "cancel", "invalidate"}:
            return self.change(a)
        if cmd in {"post", "ack", "answer", "accept", "dismiss", "reassign"}:
            return self.messaging(a)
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
    root = a.directory.resolve()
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
        root.mkdir(mode=0o700, parents=True, exist_ok=False)
    else:
        require(dbpath.is_file() and not dbpath.is_symlink(), "missing or linked board")
    mode = "rwc" if initial else ("ro" if a.cmd in READ else "rw")
    with closing(sqlite3.connect(dbpath.as_uri() + "?mode=" + mode, uri=True, timeout=12)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN" if a.cmd in READ else "BEGIN IMMEDIATE")
        if initial:
            setup(db, a)
        session = Run(db)
        changed = []
        if (not session.legacy and session.s["status"] != "closed"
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
