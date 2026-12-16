"""Live and stale card controls. The only devices are the disposable SQLite stores."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "src")]

from i06.control import client, observation, sandbox
from i06.decisions import A, B, UNIT, START, code, snapshot, readback
from skynet.interface import Console
from skynet.profile import check


def intact(c, verb, *args):
    before = snapshot(c)
    r = c.invoke(verb, *args)
    after = snapshot(c)
    check(r["status"] == "DENIED" and after == before and after[1][0] is before[1][0], verb)
    return code(r)


def addressed(verb, offset):
    question = verb == "dismiss"
    now = [START]
    with client(now) as a:
        b = Console(a.host)
        q = a.invoke("text", UNIT if question else A)
        key = q["nonce"]
        ticket = a.invoke("listen")["id"] if question else None
        wrong = "reject" if question else "dismiss"
        check(intact(a, wrong, key) == "stale", "wrong kind")
        for value in (None, "", 0, [key]):
            check(intact(a, verb, value) == "stale" and intact(a, "approve", value) == "stale", "wrong id")
        now[0] += offset
        result = code(a.invoke(verb, key))
        check(result == ("CANCELLED" if offset < 15 else "changed"), "deadline")
        check(not any(observation(a).values()), "local decline")
        if question:
            check(a.invoke("final", ticket, "минут")["status"] == "IGNORED", "live audio ticket")
            check(intact(a, "text", "минут", key) == "expired_or_untrusted", "withdrawn slot")
        check(intact(a, verb, key) == intact(a, "approve", key) == "stale", "repeat")
        offer = b.invoke("text", B)
        check(intact(a, verb, key) == "stale" and intact(a, "text", B, key) == "expired_or_untrusted",
              "stale input was not a new task")
        check(not observation(b)["rows"] and b.invoke("approve", offer["nonce"])["status"] == "SUCCEEDED",
              "B remains valid")
        check(intact(b, "approve", offer["nonce"]) == "stale" and readback(b, True)[1], "once")
        name = b.host.profile.path.name.removeprefix("foundation-")
        b.host.close()
        with client(now, name) as reopened:
            targets, ok = readback(reopened, True)
            check(ok, "reopen")
        return dict(verb=verb, second=offset, result=result, wrong_kind="stale", old_as_command=False,
                    before_b=0, reopened=targets)


def question(kind, action):
    now = [START]
    with client(now) as a:
        h = a.host
        b = Console(h)
        old = a.invoke("text", UNIT)
        q = b.invoke("text", "Поставь таймер на 4" if kind == "ask_unit" else "Поставь таймер")
        check(q["code"] == kind, "new question")
        nonce = q["nonce"]
        review = b.invoke("final", b.invoke("listen")["id"], "секунд")
        slot = h.answer_slot(nonce)
        check(slot and slot[0] == kind and h.pending[1] == START + 15, "missing slot")
        for verb in ("approve", "reject", "dismiss"):
            check(intact(a, verb, old["nonce"]) == "stale", "wrong card")
        check(intact(a, "text", "минут", old["nonce"]) == "expired_or_untrusted" and
              slot == h.answer_slot(nonce) and b.voice.inspect_review(review["review"]), "lost slot")
        now[0] += 1
        if action == "answer":
            value = "минут" if kind == "ask_unit" else "четыре минуты"
            result = b.invoke("review_answer", review["review"], value)
            check(result["status"] == "SUCCEEDED" and h.read("TIMER_STATUS")["value"] == 240, "valid answer")
        elif action == "dismiss":
            result = b.invoke("dismiss", nonce)
            check(result["status"] == "CANCELLED", "dismiss")
        else:
            result = b.invoke("approve", nonce)
            check(result["code"] == "not_confirmation", "cannot approve a question")
        check(b.invoke("review", review["review"])["code"] == "late_voice", "old review")
        check(not h.pending and not h.answer_slot(nonce), "no live slot")
        check(intact(a, "text", "минут", nonce) == "expired_or_untrusted", "second answer")
        state = observation(a)
        check(state["timer"] == int(action == "answer") and not state["rows"] and not state["permits"],
              "unexpected action")
        return dict(kind=kind, action=action, outcome=code(result), state=state)


def replacement():
    with client([START]) as c:
        check(c.invoke("text", "Поставь таймер на пять минут")["status"] == "SUCCEEDED", "setup")
        original = c.host.world.reader.read()
        plan = c.invoke("text", "Поставь таймер на две минуты")
        check(plan["code"] == "replace" and intact(c, "dismiss", plan["nonce"]) == "stale", "replace")
        check(c.invoke("reject", plan["nonce"])["status"] == "CANCELLED"
              and intact(c, "approve", plan["nonce"]) == "stale"
              and c.host.world.reader.read() == original, "preserve timer")
        return dict(rejected=True, seconds=c.host.read("TIMER_STATUS")["value"], state=observation(c))


if __name__ == "__main__":
    with sandbox(sys.argv[1]):
        report = dict(cards=[addressed(v, t) for v in ("reject", "dismiss") for t in (1, 14, 15, 16)],
                      questions=[question(k, a) for k in ("ask_unit", "ask_duration")
                                 for a in ("answer", "dismiss", "approve")], replace=replacement())
    print(json.dumps(report, ensure_ascii=False, indent=2))
