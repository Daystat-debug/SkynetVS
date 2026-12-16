"""Two real Console clients, controlled ordering, immutable observations, fresh SQLite per case."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime
import json
from pathlib import Path
import sys
from threading import Barrier

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "src")]

from i06.control import client, instant, observation, sandbox, ZONE
from skynet.interface import Console
from skynet.profile import check


START = instant({"now": "2026-12-30 14:00:00"})
A = "Напомни завтра в 09:00 проверить кассу"
B = "Напомни завтра в 10:25 забрать письмо"
UNIT = "Поставь таймер на 7"
EXPECTED = {"body": "забрать письмо", "deadline": int(datetime(2026, 12, 31, 10, 25, tzinfo=ZONE).timestamp())}
KINDS = ("approve", "answer", "queued", "voice", "reject", "dismiss")
ORDERS = ("before_submit", "old_first", "approve_first", "new_session", "new_context",
          "second14", "second15", "second16", "reject_b", "general", "disable", "context_return", "restart")


def snapshot(c):
    """Compare full in-process state privately. Emit only stable counters, never capabilities."""
    h = c.host
    db, journal = h.profile.db, h.timer.journal.db
    public = dict(epoch=h.epoch, version=h.profile.version, events=db.execute("SELECT COUNT(*) FROM events").fetchone()[0],
                  watermark=db.execute("SELECT watermark FROM meta").fetchone()[0],
                  until=h.pending[1] if h.pending else None, timer_epoch=h.timer.epoch, **observation(c))
    private = (h.pending, h.context, h.session, h.stamp(), db.total_changes, journal.total_changes,
               tuple(db.execute("SELECT * FROM events ORDER BY id")), tuple(h.timer.journal.state()),
               tuple(journal.execute("SELECT * FROM operations ORDER BY key")))
    return public, private


def code(reply):
    return reply.get("code", reply["status"]) if reply["status"] in {"DENIED", "ASK"} else reply["status"]


def old_request(c, kind):
    q = c.invoke("text", A if kind in ("approve", "reject") else UNIT)
    check(q["code"] == ("action" if kind in ("approve", "reject") else "ask_unit"), "A")
    nonce = q["nonce"]
    if kind == "queued":
        event = c.host.event("минут", nonce)
        return lambda a: a.host.submit(event)
    if kind == "voice":
        review = c.invoke("final", c.invoke("listen")["id"], "минут")
        return lambda a: c.invoke("review_answer", review["review"], "минут")
    if kind == "answer":
        return lambda a: a.invoke("text", "минут", nonce)
    return lambda a: a.invoke(kind, nonce)


def stale_step(a, send):
    before, state = snapshot(a)
    results = []
    stable = True
    for _ in range(2):
        r = send(a)
        check(r["status"] in ("DENIED", "REPLAY"), "old action executed")
        results.append(code(r))
        after, final = snapshot(a)
        stable &= before == after and state == final and state[0] is final[0]
    return dict(before=before, replies=results, after=after, unchanged=stable)


def readback(c, one):
    state = observation(c)
    rows = c.host.read("LIST_REMINDERS")["value"]
    targets = [{k: row[k] for k in EXPECTED} for row in rows]
    check(not state["pending"] and state["timer"] == 0 and
          state["permits"] == state["writes"] == state["rows"] == len(rows) <= 1, "unexpected authority")
    check(not rows or targets == [EXPECTED], "wrong reminder")
    return targets, targets == ([EXPECTED] if one else [])


def run(kind, order):
    now = [START]
    with ExitStack() as stack:
        a = stack.enter_context(client(now))
        name = a.host.profile.path.name.removeprefix("foundation-")

        def reopen(c):
            session = c.host.session
            c.host.close()
            other = stack.enter_context(client(now, name))
            check(session != other.host.session, "session")
            return other

        send = old_request(a, kind)
        now[0] += 1
        if order == "new_session":
            a = reopen(a)
        if order == "new_context":
            a.invoke("context", "work")
        b = Console(a.host)
        if order == "before_submit":
            # A explicitly withdrawn. Even a B already captured but not delivered must survive.
            a.invoke("cancel")
            held = b.host.event(B)
            step = stale_step(a, send)
            offer = b.host.submit(held)
        else:
            offer = b.invoke("text", B)
        live = offer["status"] == "ASK"
        if live:
            shown = offer["preview"]["target"]
            check(offer["code"] == "action" and offer["until"] == now[0] + 15
                  and all(shown[k] == v for k, v in EXPECTED.items()), "B")
        now[0] += int(order[6:]) if order.startswith("second") else 1
        if order == "restart":
            a = reopen(a)
            b = Console(a.host)
        elif order == "context_return":
            b.invoke("context", "work")
            b.invoke("context", "home")
        elif order == "disable":
            b.invoke("disable", "CREATE_REMINDER")
            b.invoke("enable", "CREATE_REMINDER")
        elif order == "general":
            check(b.invoke("cancel")["status"] == "CANCELLED", "global")
        if order not in ("before_submit", "approve_first"):
            step = stale_step(a, send)
        before = observation(b)
        check(not any(v for k, v in before.items() if k != "pending"), "early effect")
        one = order not in {"second15", "second16", "reject_b", "general", "disable", "context_return", "restart"}
        decisions = []
        if live:
            nonce = offer["nonce"]
            if order == "reject_b":
                decisions += [code(b.invoke("reject", nonce)), code(b.invoke("reject", nonce))]
            decisions.append(code(b.invoke("approve", nonce)))
            if order == "approve_first":
                step = stale_step(a, send)
            decisions.append(code(b.invoke("approve", nonce)))
        expected = (["CANCELLED", "stale", "stale", "stale"] if order == "reject_b" else
                    ["SUCCEEDED" if one else "changed" if order in ("second15", "second16") else "stale", "stale"])
        current, ok = readback(b, one)
        targets, persisted = readback(reopen(b), one)
        check(current == targets, "persistence")
        return dict(kind=kind, order=order, old=step, offer=code(offer), before_decision=before,
                    expected=expected, decisions=decisions, reopened=targets,
                    ok=bool(live and step["unchanged"] and decisions == expected and ok and persisted))


def race(kind):
    now = [START]
    with client(now) as a:
        send = old_request(a, kind)
        b = Console(a.host)
        nonce = b.invoke("text", B)["nonce"]
        gate = Barrier(8, timeout=15)

        def compete(i):
            gate.wait()
            return (send(a) if i % 2 else b.invoke("approve", nonce))["status"]

        with ThreadPoolExecutor(max_workers=8) as pool:
            outcomes = Counter(pool.map(compete, range(8)))
        check(outcomes == {"SUCCEEDED": 1, "DENIED": 7} and readback(b, True)[1], "race")
        name = a.host.profile.path.name.removeprefix("foundation-")
        a.host.close()
        with client(now, name) as reopened:
            check(readback(reopened, True)[1], "race persistence")
        return dict(kind=kind, outcomes=dict(sorted(outcomes.items())))


def evaluate(parent):
    kinds = KINDS[:-2] if parent else KINDS
    orders = [s for s in ORDERS if not (parent and s == "reject_b")]
    rows = [run(kind, order) for kind in kinds for order in orders]
    return dict(unavailable=["reject", "dismiss", "reject_b"] if parent else [],
                passed=sum(r["ok"] for r in rows), total=len(rows),
                persisted=sum(bool(r["reopened"]) for r in rows), rows=rows,
                races=[] if parent else [race(k) for k in KINDS])


if __name__ == "__main__":
    parent = sys.argv[2:] == ["--parent"]
    with sandbox(sys.argv[1]):
        report = evaluate(parent)
    check(not {"PySide6", "vosk", "sounddevice", "skynet.native"}.intersection(sys.modules), "isolation")
    print(json.dumps(report, ensure_ascii=False, separators=(",", ":")))
    check(parent or report["passed"] == report["total"], "lost or modified decision")
