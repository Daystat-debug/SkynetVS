"""Журнал переписки. Все изменения идут в транзакции board, без отправки в Codex."""
from datetime import datetime, timedelta, timezone
import re


COMMANDS = {"post", "attempt", "ack", "answer", "decline", "accept", "reassign", "dismiss"}
MAX_ATTEMPTS = 3


def register(command, Once, clean):
    post = command("post", "name target body")
    post.add_argument("--action", action="store_true")
    post.add_argument("--task", type=clean, action=Once)
    post.add_argument("--rev", type=int, action=Once)
    post.add_argument("--key", type=clean, action=Once, help="Уникальный ключ запроса на доске")
    for item in (post, command("reassign", "seq target reason")):
        item.add_argument("--minutes", type=int, action=Once, help="Срок ответа в минутах")
    attempt = command("attempt", "recipient seq")
    attempt.add_argument("route", choices=("direct", "relay", "resume"))
    attempt.add_argument("--try", type=int, action=Once, dest="number",
                         help="Для повтора укажите следующий номер попытки")
    command("ack", "name seq")
    command("answer", "name seq note").add_argument("--evidence", type=clean, action=Once,
                                                     required=True)
    command("decline", "name seq reason")
    accept = command("accept", "name seq note")
    accept.add_argument("--by", type=clean, action=Once)
    accept.add_argument("--source", type=clean, action=Once)
    command("dismiss", "seq reason")


def setup(conn):
    conn.execute("""CREATE TABLE deliveries (
        seq INTEGER NOT NULL, recipient TEXT NOT NULL, action INTEGER NOT NULL,
        ack INTEGER DEFAULT 0, answer TEXT, outcome TEXT,
        key TEXT UNIQUE, requester TEXT, thread INTEGER, previous INTEGER,
        minutes INTEGER, due TEXT, route TEXT, attempts INTEGER DEFAULT 0,
        latest INTEGER NOT NULL, reply INTEGER, evidence TEXT, refusal TEXT,
        reason TEXT, reviewer TEXT, source TEXT,
        PRIMARY KEY (seq, recipient))""")
    conn.execute("""CREATE INDEX pending ON deliveries(seq)
                    WHERE action=1 AND outcome IS NULL""")
    conn.execute("""CREATE INDEX inbox ON deliveries(recipient, action DESC, seq) WHERE ack=0""")


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _current(run, task, rev):
    t = run.tasks.get(task)
    return bool(t and t["rev"] == rev and not t.get("outdated")
                and t["state"] in {"working", "blocked", "submitted", "accepted"})


def _now():
    return datetime.now(timezone.utc)


def _rows(run, where, args=(), order="d.seq, d.recipient"):
    sql = """SELECT d.*, m.at, m.actor, m.kind, m.target, m.body, m.task, m.rev,
                    u.at AS updated, r.at AS replied
             FROM deliveries d JOIN log m USING(seq)
             JOIN log u ON u.seq=d.latest LEFT JOIN log r ON r.seq=d.reply
             WHERE """ + where + " ORDER BY " + order
    now = _now()
    for row in run.db.execute(sql, args):
        item = dict(row)
        stage = item["outcome"]
        if not stage:
            if item["refusal"]:
                stage = "declined"
            elif item["answer"]:
                stage = "answered"
            elif item["ack"]:
                stage = "read"
            else:
                stage = "attempted" if item["attempts"] else "recorded"
        stale = overdue = escalate = False
        if item["action"]:
            stale = not _current(run, item["task"], item["rev"])
            stop = item["replied"] or (item["updated"] if item["outcome"] else None)
            overdue = (datetime.fromisoformat(stop) if stop else now) >= datetime.fromisoformat(item["due"])
            escalate = not item["outcome"] and (
                stale or overdue or stage == "declined" or
                (not item["ack"] and item["attempts"] >= MAX_ATTEMPTS))
        item.update(stage=stage, stale=stale, overdue=overdue, escalate=escalate)
        yield item


def mail(run):
    return list(_rows(run, "1"))


def waiting(run):
    return list(_rows(run, "d.action=1 AND d.outcome IS NULL"))


def _check_path(run, sender, target, previous=None):
    """No recipient may wait for its own answer through a chain of pending requests."""
    edges = {}
    for seq, src, dst in run.db.execute("""
            SELECT seq,requester,recipient FROM deliveries WHERE action=1 AND outcome IS NULL
            AND reply IS NULL"""):
        if seq != previous:
            edges.setdefault(src, set()).add(dst)
    seen, todo = set(), [target]
    while todo:
        node = todo.pop()
        _require(node != sender, "Цикл ожидания ответа, передайте вопрос координатору")
        if node not in seen:
            seen.add(node)
            todo.extend(edges.get(node, ()))


def _request(run, actor, target, body, task, rev, key, minutes, old=None):
    _require(_current(run, task, rev), "Запросу нужна действующая назначенная ревизия")
    _require(1 <= minutes <= 10080, "Срок ответа от 1 до 10080 минут")
    run.member(target)
    _require(actor != target, "Нельзя направить запрос самому себе")
    previous = old["seq"] if old else None
    sender = old["requester"] if old else actor
    if old:
        used = run.db.execute("SELECT 1 FROM deliveries WHERE thread=? AND recipient=?",
                              (old["thread"], target)).fetchone()
        _require(not used, "Этот участник уже получал запрос, нужна сверка координатора")
    else:
        _require(key and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}", key),
                 "Запросу нужен --key по правилам имён доски")
        prior = next(_rows(run, "d.key=?", (key,)), None)
        if prior:
            _require((prior["actor"], prior["recipient"], prior["body"], prior["task"],
                      prior["rev"], prior["minutes"]) == (actor, target, body, task, rev, minutes),
                     "Ключ уже занят другим запросом")
            _require(not prior["outcome"], "Ключ закрытого или переданного запроса")
            return dict(seq=prior["seq"], recipients=[target], key=key, due=prior["due"],
                        action=True, duplicate=True, delivery=prior["stage"])
    _check_path(run, sender, target, previous)
    seq = run.log(actor, "message", target, body, task, rev)
    at = run.db.execute("SELECT at FROM log WHERE seq=?", (seq,)).fetchone()[0]
    due = (datetime.fromisoformat(at) + timedelta(minutes=minutes)).isoformat()
    # User keys cannot contain ':'. Each handoff gets a fresh delivery identity.
    if old:
        key = f'{old["key"].split(":")[0]}:{seq}'
    run.db.execute("""INSERT INTO deliveries
                      (seq,recipient,action,key,requester,thread,previous,minutes,due,latest)
                      VALUES(?,?,1,?,?,?,?,?,?,?)""",
                   (seq, target, key, sender, old["thread"] if old else seq,
                    previous, minutes, due, seq))
    return dict(seq=seq, recipients=[target], key=key, due=due, action=True, duplicate=False,
                delivery="recorded")


def _post(run, a):
    run.member(a.name, active=True)
    if a.action:
        _require(a.task and a.rev is not None and not a.target.startswith("@"),
                 "Укажите адресата, --task, --rev и --key для запроса")
        return _request(run, a.name, a.target, a.body, a.task, a.rev, a.key,
                        10 if a.minutes is None else a.minutes)
    _require(all(v is None for v in (a.task, a.rev, a.key, a.minutes)),
             "Параметры запроса требуют --action")
    if a.target.startswith("@"):
        names = ["lead"] if a.target == "@all" else []
        names.extend(w["name"] for w in run.workers.values() if w["state"] in {"active", "idle"}
                     and a.target in {"@all", "@" + w["role"]})
    else:
        run.member(a.target)
        names = [a.target]
    names = [n for n in names if n != a.name]
    _require(names, "Нет получателей")
    seq = run.log(a.name, "message", a.target, a.body)
    run.db.executemany("INSERT INTO deliveries(seq,recipient,action,latest) VALUES(?,?,0,?)",
                       [(seq, name, seq) for name in names])
    return dict(seq=seq, recipients=names, delivery="recorded", action=False)


def _deliver(run, a, item):
    target = item["recipient"]
    run.member(target, active=True)
    _require(not item["ack"], "Сообщение уже прочитано")
    ref = (a.seq, target)
    if a.cmd == "ack":
        _require(not item["action"] or item["attempts"], "Сначала укажите попытку доставки")
        event = run.log(target, "ack", str(a.seq), "Прочитано", item["task"], item["rev"])
        run.db.execute("UPDATE deliveries SET ack=1,latest=? WHERE seq=? AND recipient=?",
                       (event, *ref))
        return
    sender = item["actor"] if a.route == "direct" else "lead"
    run.member(sender, active=True)
    _require(target != "lead" or a.route == "direct", "Запрос координатору передают напрямую")
    _require(not item["overdue"], "Срок ответа истёк, сверьтесь с координатором")
    n = item["attempts"] + 1
    _require(n <= MAX_ATTEMPTS, "Лимит попыток исчерпан, сверьтесь с координатором")
    _require(n == (1 if a.number is None else a.number),
             "Сверьте доставку и следующий номер --try перед повтором")
    event = run.log(sender, "attempt", str(a.seq), f"{target} · {a.route} · {n}",
                    item["task"], item["rev"])
    run.db.execute("""UPDATE deliveries SET route=?,attempts=?,latest=?
                      WHERE seq=? AND recipient=?""", (a.route, n, event, *ref))
    return dict(seq=a.seq, recipient=target, key=item["key"], attempt=n, route=a.route,
                delivery="attempted", escalate=bool(item["action"] and n == MAX_ATTEMPTS))


def _reply(run, a, item):
    run.member(a.name, active=True)
    _require(item["ack"] == 1 and not item["reply"], "Нужен свой прочитанный запрос без ответа")
    answer = a.cmd == "answer"
    note = a.note if answer else a.reason
    event = run.log(a.name, a.cmd, str(a.seq), note, item["task"], item["rev"])
    run.db.execute("""UPDATE deliveries SET answer=?,evidence=?,refusal=?,reply=?,latest=?
                      WHERE seq=?""", (note if answer else None, a.evidence if answer else None,
                                       None if answer else note, event, event, a.seq))


def _decide(run, a, item):
    reviewer = source = result = None
    if a.cmd == "accept":
        _require(a.name == "lead", "Приёмку фиксирует только lead")
        _require(item["answer"] and item["evidence"], "Нужен ответ со свидетельством")
        reviewer = a.by or "lead"
        source = a.source
        if a.by or source:
            _require(a.by and a.by != "lead" and source, "Для чужого решения нужны --by и --source")
            run.member(reviewer)
        _require(reviewer != item["recipient"], "Нельзя принять собственный ответ")
        outcome = "accepted"
        reason = f"{reviewer} · {source} · {a.note}" if source else a.note
    else:
        outcome, reason = a.cmd, a.reason
        if a.cmd == "reassign":
            result = _request(run, "lead", a.target, item["body"], item["task"], item["rev"],
                              None, item["minutes"] if a.minutes is None else a.minutes, item)
            result["replaced"] = a.seq
            reason = f'→ #{result["seq"]} · {a.target} · {a.reason}'
    event = run.log("lead", a.cmd, str(a.seq), reason, item["task"], item["rev"])
    run.db.execute("""UPDATE deliveries SET outcome=?,ack=CASE WHEN ack=0 THEN 2 ELSE ack END,
                      reason=?,reviewer=?,source=?,latest=? WHERE seq=?""",
                   (outcome, reason, reviewer, source, event, a.seq))
    return result


def handle(run, a):
    if a.cmd == "inbox":
        run.member(a.name)
        return dict(messages=list(_rows(run, "d.recipient=? AND d.ack=0", (a.name,),
                                        "d.action DESC, d.seq LIMIT 100")))
    if a.cmd == "post":
        return _post(run, a)
    if a.cmd in {"attempt", "ack", "answer", "decline"}:
        name = a.recipient if a.cmd == "attempt" else a.name
        item = next(_rows(run, "d.seq=? AND d.recipient=?", (a.seq, name)), None)
    else:
        item = next(_rows(run, "d.seq=? AND d.action=1", (a.seq,)), None)
    _require(item and not item["outcome"], "Нет открытого сообщения для этого получателя")
    _require(not item["stale"] or a.cmd == "dismiss", "Ревизия устарела, требуется решение lead")
    if a.cmd in {"attempt", "ack"}:
        return _deliver(run, a, item)
    _require(item["action"], "Нужен адресный запрос с действием")
    if a.cmd in {"answer", "decline"}:
        return _reply(run, a, item)
    _require(a.cmd in {"accept", "reassign", "dismiss"}, "Неизвестная команда")
    return _decide(run, a, item)
