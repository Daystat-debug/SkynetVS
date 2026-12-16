"""Black-box dialogue, Host identity, journal and exact durable effects of the text-only edit path."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime
import json
from pathlib import Path
import sys
from threading import Barrier

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "src")]

from i06.control import ZONE, instant, sandbox, target
from i06.decisions import code, snapshot
from i06.replace_control import FIRST, EDITS
from i06.replacement import session
from skynet.interface import Console
from skynet.kernel.coordinator import digest
from skynet.profile import check


START = instant({})
DAY = "2026-12-17 "
D9, D10, NEXT = DAY + "09:00", DAY + "10:00", "2026-12-18 10:00"
TOPIC = "позвонить Сергею"
SKILL = "CREATE_REMINDER"


def epoch(local):
    return int(datetime.fromisoformat(local).replace(tzinfo=ZONE).timestamp())


class Trial:
    def __init__(self, stack, label, start, fault):
        self.stack = stack
        self.now = [start]
        self.log = dict(case=label, start=start, steps=[])
        self.entries = []
        self.receipts = []
        self.stages = []
        self.cards = []
        self.fault = fault
        self.c = stack.enter_context(session(self.now, step=self.inject))

    def inject(self, stage):
        self.stages.append(stage)
        if stage == self.fault:
            raise OSError("laboratory fault")

    def reopen(self):
        old = self.c.host
        name = old.profile.path.name.removeprefix("foundation-")
        old.close()
        self.c = self.stack.enter_context(session(self.now, name, step=self.inject))
        check(self.c.host.session != old.session and not self.c.host.pending, "restart")

    def call(self, *args):
        return self.c.invoke(*args)

    def state(self):
        h = self.c.host
        public, _ = snapshot(self.c)
        rows = h.read("LIST_REMINDERS")["value"]
        receipts = [tuple(row) for row in h.profile.db.execute(
            "SELECT id,skill,status FROM certainty ORDER BY rowid")]
        check(rows == sorted(self.entries, key=lambda x: x["deadline"]), "exact rows including id")
        check(public["writes"] == public["rows"] == len(rows) and not public["timer"], "effects")
        check(receipts == self.receipts and public["permits"] == len(receipts), "journal")
        return dict(at=self.now[0] - self.log["start"], kind=h.pending[2] if h.pending else None,
                    entries=[target(r["deadline"], r["body"]) for r in rows],
                    journal=[s for _, _, s in receipts], **public)

    def note(self, action, **data):
        self.log["steps"].append(dict(action=action, **data, state=self.state()))

    def frozen(self, action, expected, *args):
        before, private = snapshot(self.c)
        r = self.call(*args)
        after, final = snapshot(self.c)
        check(before == after and private == final and private[0] is final[0], action)
        check(code(r) == expected, (action, code(r), expected))
        self.log.setdefault("unchanged", []).append([action, code(r)])
        return r

    def stale(self, offer):
        key = offer["nonce"]
        for verb in ("approve", "reject", "dismiss"):
            self.frozen(verb, "stale", verb, key)
        self.frozen("answer", "expired_or_untrusted", "text", "минут", key)
        self.frozen("old_capture", "stale", "capture_edit", key, offer["version"], "в восемь")

    def begin(self, text=FIRST, local=D9, topic=TOPIC):
        self.cards = []
        self.topic = topic
        self.body = topic.lower().replace("ё", "е")
        r = self.call("begin_reminder", text)
        check(r.get("code") == "action", (text, r.get("code")))
        p = self.c.host.pending
        self.origin = p[3][0]
        self.basis = snapshot(self.c)
        check(self.origin.text == text and p[1] == self.now[0] + 15, "original")
        return self.offer(r, local, text)

    def offer(self, r, local, text):
        h = self.c.host
        p = h.pending
        n = len(self.cards) + 1
        check(code(r) == "action" and r["version"] == n and r["literal"] == self.topic, "revision")
        check(p[0] == r["nonce"] and all(p[0] != a["nonce"] for a in self.cards), "nonce")
        check(p[1] == r["until"] == self.origin.expires and p[2] == "action", "deadline")
        e, intent, fact, question = p[3]
        check(e is self.origin and not fact and not question and intent.skill == SKILL
              and intent.value == f"@{epoch(local)} {self.body}", "bound intent")
        shown = r["preview"]
        check(shown["skill"] == SKILL and shown["context"] == h.context and not shown["evidence"]
              and shown["target"] == dict(body=self.body, deadline=epoch(local),
                                          local=datetime.fromisoformat(local).strftime("%d.%m.%Y %H:%M:%S")),
              "display vs execution")
        public, private = snapshot(self.c)
        check(public == self.basis[0] and private[1:] == self.basis[1][1:], "only offer changed")
        self.cards.append(r)
        self.due = local
        self.note("ASK", text=text, literal=r["literal"], version=n, local=local,
                  topic=self.body, same_event=True)
        return r

    def capture(self, text):
        a = self.cards[-1]
        r = self.frozen("capture", "CAPTURED", "capture_edit", a["nonce"], a["version"], text)
        return r["ticket"]

    def edit(self, text, local):
        self.now[0] += 1
        ticket = self.capture(text)
        r = self.call("apply_edit", ticket)
        self.offer(r, local, text)
        self.frozen("replay", "stale", "apply_edit", ticket)
        return r

    def record(self, origin, local, body, result):
        op = digest([self.c.host.profile.scope, origin.id])[:32]
        check(result["status"] == "SUCCEEDED" and result["operation"] == op
              and result["skill"] == SKILL, "original operation")
        self.entries.append(dict(id=op, deadline=epoch(local), body=body))
        self.receipts.append((op, SKILL, "SUCCEEDED"))
        check(self.stages[-3:] == ["armed", "dispatch", "written"], "A2")

    def approve(self, result=None):
        key = self.cards[-1]["nonce"]
        if result is None:
            self.note("before_approval")
            result = self.call("approve", key)
        self.record(self.origin, self.due, self.body, result)
        check(not self.c.host.pending, "consumed")
        self.frozen("second_click", "stale", "approve", key)
        self.note("SUCCEEDED", from_original=True)

    def seed(self, local, body):
        q = self.call("text", f"Напомни завтра в {local[-5:]} {body}")
        event = self.c.host.pending[3][0]
        self.record(event, local, body, self.call("approve", q["nonce"]))
        self.note("fixture")

    def finish(self):
        check(not self.c.host.pending, "unresolved offer")
        if not self.c.host.closed:
            self.note("end")
        self.reopen()
        check(not self.c.host.pending, "unexpected recovery")
        self.log.update(reopened=self.state(), stages=self.stages)
        if not self.fault:
            check(self.stages == ["armed", "dispatch", "written"] * len(self.entries), "early permit")
        return self.log


def run(label, function, *args, start=START, fault=None):
    with ExitStack() as stack:
        t = Trial(stack, label, start, fault)
        function(t, *args)
        return t.finish()


def chain(t, reverse):
    a = t.begin()
    delayed = t.capture("на час позже")
    queued = t.c.host.event("минут", a["nonce"])
    b = t.edit(EDITS[reverse], "2026-12-18 09:00" if reverse else D10)
    t.stale(a)
    c = t.edit(EDITS[not reverse], NEXT)
    t.now[0] += 12
    t.stale(a)
    t.stale(b)
    t.frozen("delayed", "stale", "apply_edit", delayed)
    unchanged = snapshot(t.c)
    check(code(t.c.host.submit(queued)) == "expired_or_untrusted" and snapshot(t.c) == unchanged, "queued")
    t.frozen("old_version", "stale", "capture_edit", c["nonce"], 2, "в одиннадцать")
    t.approve()
    t.frozen("reused_id", "consumed", "begin_reminder", FIRST, t.origin.id)
    check(code(t.c.host.submit(t.origin)) == "REPLAY", "replayed origin")
    t.reopen()
    t.stale(c)
    check(code(t.c.host.submit(t.origin)) == "invalid", "old session")


def literal(t, hour, topic, edit, expected):
    t.begin(f"Напомни завтра в {hour} {topic}", DAY + hour, topic)
    t.edit(edit, DAY + expected)
    t.approve()


def shift(t):
    t.begin("Напомни завтра в 23:45 купить хлеб", "2026-12-31 23:45", "купить хлеб")
    t.edit("На полчаса позже", "2027-01-01 00:15")
    for words in ("На полчаса позже", "на 30 минут позже", "в 00:15"):
        t.frozen(words, "SAME", "apply_edit", t.capture(words))
    t.approve()


def midnight(t, after):
    t.begin(local="2027-01-01 09:00")
    t.now[0] += 7 if after else 3
    ticket = t.capture(EDITS[1])
    t.log["captured_at"] = t.now[0]
    t.now[0] = t.log["start"] + 8
    t.offer(t.call("apply_edit", ticket), "2027-01-03 09:00" if after else "2027-01-02 09:00", EDITS[1])
    t.approve()


def refused(t):
    for text, reason in (("Напомни завтра в 16:00 узнать время поезда в семь", "unsupported"),
                         ("Напомни послезавтра в 16:00 вернуть 2 ключа", "no_agreement"),
                         ("Напомни завтра в 9 или в 10 позвонить", "full_input"),
                         ("в десять", "full_input"), ("Поставь таймер на 7", "full_input")):
        r = t.frozen(text, "CLARIFY", "begin_reminder", text)
        check(r["code"] == reason and r["utterance"] == text and "nonce" not in r, "full input")
        t.note(r["code"], text=text)


def ambiguous(t):
    a = t.begin()
    t.frozen("bool_version", "stale", "capture_edit", a["nonce"], True, EDITS[0])
    t.frozen("plan", "invalid", "capture_edit", a["nonce"], 1, a["preview"])
    t.frozen("forged", "stale", "apply_edit", a["preview"])
    a["preview"]["target"]["body"] = "подмена"
    for text, expected in (("в 11 или в 12", "CLARIFY"), ("сегодня в 12:00", "CLARIFY"),
                           ("да", "not_edit"), ("в 10:00 позвонить Ивану", "not_edit"),
                           ("@1797577200 подмена", "not_edit"), ("в 09:00", "SAME")):
        r = t.frozen(text, expected, "apply_edit", t.capture(text))
        check("nonce" not in r and (expected == "SAME" or r["utterance"] == text), "retain text")
    t.edit(EDITS[0], D10)
    t.approve()


def past_on_delivery(t):
    t.begin()
    text = "сегодня в 14:00"
    ticket = t.capture(text)
    t.now[0] += 6
    r = t.frozen(text, "CLARIFY", "apply_edit", ticket)
    check(r["code"] == "past" and r["utterance"] == text, "actual time")
    t.approve()


def expires(t, which, seconds):
    t.begin()
    a = t.edit(EDITS[0], D10)
    ticket = t.capture(EDITS[1])
    t.now[0] = START + seconds
    if which == "edit":
        r = t.call("apply_edit", ticket)
        if seconds < 15:
            t.offer(r, NEXT, EDITS[1])
            t.stale(a)
            t.approve()
            return
    else:
        if seconds < 15:
            t.approve()
            t.frozen("late_edit", "stale", "apply_edit", ticket)
            return
        r = t.call("approve", a["nonce"])
    check(code(r) == "changed", "expiry")
    t.note("changed")
    t.stale(a)
    t.frozen("late", "stale", "apply_edit", ticket)


def invalidate(t, action):
    t.begin()
    a = t.edit(EDITS[0], D10)
    delayed = t.capture("на час позже")
    if action in ("cancel", "reject"):
        check(code(t.call(action, *([a["nonce"]] if action == "reject" else []))) == "CANCELLED", action)
    elif action in ("switch", "withdraw"):
        words = "Поставь таймер на десять минут" if action == "switch" else "Отмени это напоминание"
        r = t.call("apply_edit", t.capture(words))
        check(code(r) == "CANCELLED" and r["reason"] == ("switch" if action == "switch" else "cancel"), words)
    elif action == "context":
        t.call("context", "work")
        t.call("context", "home")
    elif action == "disable":
        t.call("disable", SKILL)
        t.frozen("disabled", "busy", "begin_reminder", FIRST)
        t.call("enable", SKILL)
    elif action == "restart":
        t.reopen()
    elif action == "unresolved":
        t.c.host.platform.uncertain = lambda: True
        check(code(t.call("apply_edit", delayed)) == "changed", action)
    elif action in ("generation", "generation_confirm"):
        # Simulate a change in the generation of the empty lab port.
        t.c.host.platform.generation += 1
        args = ("apply_edit", delayed) if action == "generation" else ("approve", a["nonce"])
        check(code(t.call(*args)) == "changed", action)
    t.stale(a)
    t.frozen("revoked", "stale", "apply_edit", delayed)
    t.note(action)


def displaced(t, kind):
    if kind == "choice":
        for local in ("11:00", "16:00"):
            t.seed(DAY + local, "купить хлеб")
    t.begin()
    a = t.edit(EDITS[0], D10)
    delayed = t.capture("на час позже")
    if kind in ("restart", "revised"):
        if kind == "restart":
            t.reopen()
        else:
            t.call("cancel")
        t.begin()
        b = t.edit(EDITS[0], D10)
    else:
        other = Console(t.c.host)
        if kind == "choice":
            b = other.invoke("text", "Отмени напоминание про хлеб")["followup"]
            check(code(b) == "ask_reminder", "choice")
        elif kind == "unit":
            b = other.invoke("text", "Поставь таймер на 7")
            check(code(b) == "ask_unit", "unit")
        else:
            b = other.invoke("text", "Напомни завтра в 10:00 проверить кассу")
            check(code(b) == "action", "ordinary")
            origin = t.c.host.pending[3][0]
        t.frozen("foreign", "stale", "capture_edit", b["nonce"], 1, EDITS[1])
    check(a["nonce"] != b["nonce"], "identity")
    t.note("B")
    t.now[0] = b["until"] - 1
    t.frozen("busy", "busy", "begin_reminder", FIRST)
    t.stale(a)
    t.frozen("held", "stale", "apply_edit", delayed)
    t.note("after_stale")
    if kind == "choice":
        selected = t.call("text", "второе", b["nonce"])
        preview = selected["preview"]
        check(preview["skill"] == "CANCEL_REMINDER" and preview["target"]["deadline"] == epoch(DAY + "16:00"),
              "correct selection")
        t.note("selected")
        t.stale(a)
        t.frozen("not_create", "stale", "capture_edit", selected["nonce"], 1, EDITS[0])
        check(code(t.call("reject", selected["nonce"])) == "CANCELLED", "preserve both")
    elif kind == "unit":
        check(t.c.host.answer_slot(b["nonce"])[0] == "ask_unit", "unit remains usable")
        check(code(t.call("dismiss", b["nonce"])) == "CANCELLED", "dismiss B")
    elif kind == "ordinary":
        t.record(origin, D10, "проверить кассу", t.call("approve", b["nonce"]))
    else:
        t.approve()


def similar(t, duplicate):
    t.seed(D10 if duplicate else DAY + "10:01", TOPIC.lower())
    t.begin()
    a = t.edit(EDITS[0], D10)
    if duplicate:
        check(code(t.call("approve", a["nonce"])) == "duplicate_reminder", "duplicate")
        t.stale(a)
        t.note("duplicate_reminder")
    else:
        t.approve()


def faulted(t):
    t.begin()
    a = t.edit(EDITS[0], D10)
    t.note("before_approval")
    h = t.c.host
    op = digest([h.profile.scope, t.origin.id])[:32]
    result = t.call("approve", a["nonce"])
    check(result["status"] == "UNKNOWN" and not h.pending, "no automatic retry")
    t.log["outcome"] = dict(initial=result["status"], reason=result["code"], closed=h.closed)
    check(code(t.call("approve", a["nonce"])) == "stale", "repeat after error")
    written = t.fault == "written"
    if written:
        t.entries.append(dict(id=op, deadline=epoch(D10), body=t.body))
    t.receipts.append((op, SKILL, "UNKNOWN"))
    if not h.closed:
        t.note("uncertain")
    t.reopen()
    if written:
        t.receipts[0] = (op, SKILL, "SUCCEEDED")
    check(t.c.host.recovery[1] == t.receipts[0][-1], "reconcile")
    t.log["outcome"]["recovery"] = t.c.host.recovery[1]
    t.stale(a)
    t.frozen("retry", "consumed" if written else "busy", "begin_reminder", FIRST, t.origin.id)
    t.note("reconciled")


def compete(t, order, reverse=False):
    a = t.begin()
    ticket = t.capture(EDITS[0])
    other = Console(t.c.host)
    gate = Barrier(2, timeout=15)

    def invoke(verb):
        if order == "race":
            gate.wait()
        if verb == "approve":
            return other.invoke("approve", a["nonce"])
        return t.call("apply_edit", ticket)

    verbs = ("approve", "edit") if order == "approve" else ("edit", "approve")
    if order == "race":
        if reverse:
            verbs = verbs[::-1]
        with ThreadPoolExecutor(max_workers=2) as pool:
            result = dict(zip(verbs, pool.map(invoke, verbs)))
    else:
        result = {v: invoke(v) for v in verbs}
    outcome = {v: code(r) for v, r in result.items()}
    t.log["outcome"] = outcome
    if outcome == {"edit": "action", "approve": "stale"}:
        check(order != "approve", "edit won out of order")
        t.offer(result["edit"], D10, EDITS[0])
        t.stale(a)
        t.approve()
    else:
        check(order != "edit" and outcome == {"edit": "stale", "approve": "SUCCEEDED"}, "linearization")
        t.approve(result["approve"])
    t.frozen("repeat_edit", "stale", "apply_edit", ticket)


def evaluate():
    cases = [run("time_day", chain, 0), run("day_time", chain, 1),
             run("clock_in_topic", literal, "09:00", "проверить билет на 18:30", "в десять", "10:00"),
             run("day_in_topic", literal, "16:00", "проверить список на послезавтра", "в восемь", "08:00"),
             run("quantity", literal, "18:25", "сверить остаток 18 коробок", "в восемь", "08:25"),
             run("case_and_yo", literal, "09:00", "позвонить Алёне", "в десять", "10:00"),
             run("past_on_delivery", past_on_delivery, start=epoch("2026-12-16 13:59:54")),
             run("shift", shift, start=epoch("2026-12-30 14:00")),
             run("unsupported", refused), run("ambiguous", ambiguous)]
    for after in (False, True):
        cases.append(run("after_midnight" if after else "delayed_midnight", midnight, after,
                         start=epoch("2026-12-31 23:59:54")))
    for which in ("edit", "approve"):
        for second in (14, 15, 16):
            cases.append(run(f"{which}_{second}", expires, which, second))
    for action in ("cancel", "reject", "withdraw", "switch", "context", "disable", "restart",
                   "generation", "generation_confirm", "unresolved"):
        cases.append(run(action, invalidate, action))
    for kind in ("ordinary", "revised", "restart", "unit", "choice"):
        cases.append(run("B_" + kind, displaced, kind))
    for duplicate in (False, True):
        cases.append(run("duplicate" if duplicate else "similar", similar, duplicate))
    for fault in ("armed", "dispatch", "written"):
        cases.append(run("error_" + fault, faulted, fault=fault))
    for order in ("approve", "edit"):
        cases.append(run("first_" + order, compete, order))
    return cases


if __name__ == "__main__":
    check(sys.argv[2:] in ([], ["--race"]), "usage: replacement_trials.py STAND [--race]")
    with sandbox(sys.argv[1]):
        results = ([run(f"race_{i}", compete, "race", i % 2) for i in range(8)] if sys.argv[2:] else evaluate())
    check(not {"PySide6", "vosk", "sounddevice", "skynet.native"}.intersection(sys.modules), "isolation")
    print(json.dumps(results, ensure_ascii=False, separators=(",", ":")))
