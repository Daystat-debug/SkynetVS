"""State transitions and persistence controls on disposable SQLite profiles only."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from threading import Barrier

from .adapter import Preview
from .reminder import initial, revise
from .control import ZONE, cases, client, instant, observation, target
from skynet.profile import check


MAIN = cases("open")[0]
FIRST, HOUR, DAY = (step[0] for step in MAIN["steps"])
START = instant(MAIN)
# Independent complete command. At 14:00 on the 16th, +44 hours is 10:00 on the 18th.
FULL = "Напомни через сорок четыре часа позвонить Сергею"


def empty(c):
    state = observation(c)
    check(not any(state.values()), "unexpected effect or live offer")
    return state


def start(c):
    p = Preview(c, ZONE)
    check(p.start(FIRST, "original").status == "preview" and p.source == "host", "setup")
    check(not c.host.pending and p.draft.version.proposal == p.base["nonce"], "withdrawal")
    return p


def changed(c, now, kind):
    p = start(c)
    old = p.draft
    reply = p.reply(HOUR, "first")
    if kind == "boundary":
        now[0] = old.until
    elif kind == "before":
        now[0] = old.until - 1
    elif kind == "context":
        c.invoke("context", "work")
    elif kind == "return":
        c.invoke("context", "work")
        c.invoke("context", "home")
    elif kind == "epoch":
        c.invoke("cancel")
    elif kind == "generation":
        c.host.platform.generation += 1
    elif kind == "other":
        other = c.invoke("text", "Напомни завтра в 12:00 купить чай")
    elif kind == "disabled":
        c.invoke("disable", "CREATE_REMINDER")
    result = p.apply(reply)
    row = dict(case=kind, status=result.status, reason=result.reason, at=now[0], until=old.until)
    if kind == "before":
        check(result.status == "preview" and p.draft.until == old.until, kind)
        now[0] += 1
        check(p.apply(p.reply(DAY)).reason == "expired", "no extension")
    else:
        check(result.status == "inactive" and not p.draft, kind)
    if kind == "other":
        check(c.host.pending[0] == other["nonce"], "competitor displaced")
        row["other_intact"] = True
        c.invoke("cancel")
    check(p.start(FIRST, "original").status == "inactive", "cannot restart")
    return dict(row, **empty(c))


def competing(c):
    p = start(c)
    a, b = p.reply(HOUR), p.reply(DAY)
    gate = Barrier(2)

    def send(reply):
        gate.wait(5)
        return p.apply(reply).status

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = sorted(pool.map(send, [a, b]))
    check(outcomes == ["preview", "reject"] and p.draft.version.number == 2, "race")
    check(p.draft.plan.due.strftime("%d %H:%M") in {"17 10:00", "18 09:00"}, "mixed edits")
    return dict(case="concurrent", outcomes=outcomes, **empty(c))


def versions(c, now):
    p = start(c)
    v1 = p.draft
    a = p.reply(HOUR, "a")
    stale = p.reply(DAY, "b")
    first = p.apply(a)
    denied = [p.apply(a), p.apply(stale), p.apply(p.reply(DAY, "original")),
              p.apply(p.reply(DAY, "a")), p.apply(replace(p.reply(DAY), version=v1.version))]
    check(all(r.status == "reject" for r in denied), "repeat")
    same = p.apply(p.reply("В 10:00"))
    check(first.status == "preview" and same.status == "same" and p.draft.version.number == 2, "idempotence")
    now[0] += 3
    final = p.apply(p.reply(DAY))
    check(final.plan.due.isoformat() == "2026-12-18T10:00:00+03:00"
          and final.plan.topic == MAIN["topic"] and p.draft.original == v1.original
          and p.draft.version.number == 3 and p.draft.until == v1.until, "final")
    # The withdrawn token has no authority, even to revoke the current local preview.
    latest = p.draft
    approval = c.invoke("approve", p.base["nonce"])
    check(approval["code"] == "stale" and p.apply(p.reply(DAY)).status == "same"
          and p.draft == latest, "old decision")
    c.invoke("cancel")
    check(p.apply(p.reply(DAY)).status == "inactive", "explicit withdrawal")
    return dict(case="version", rejected=[r.reason for r in denied], repeat=same.status, old=approval["code"],
                final=target(final.plan.due.timestamp(), final.plan.topic), **empty(c))


def terminal(c, now, kind):
    name = c.host.profile.path.name.removeprefix("foundation-")
    p = start(c)
    reply = p.reply(HOUR)
    if kind == "cancel":
        check(p.apply(p.reply("Отмени всё")).status == "cancel", "cancel")
    elif kind == "new_session":
        c.host.close()
    else:
        old = p.base["nonce"]
        epoch = c.host.epoch
        check(c.invoke("approve", old)["code"] == "stale" and c.host.epoch == epoch, "revoked")
        c.invoke("cancel")
    check(p.apply(reply).status == "inactive", "late")
    c.host.close()
    with client(now, name) as reopened:
        check(reopened.host.session != reply.event.session, "session")
        after = empty(reopened)
        if kind == "new_session":
            check(reopened.host.submit(reply.event)["code"] == "invalid", "foreign event")
            new = Preview(reopened, ZONE)
            check(new.start(FIRST).status == "preview" and new.apply(reply).status == "reject", "foreign draft")
    return dict(case=kind, reopened=after)


def approved(c, now):
    name = c.host.profile.path.name.removeprefix("foundation-")
    q = c.invoke("text", FULL, "", "standalone")
    body = MAIN["topic"].lower()
    due = int(datetime(2026, 12, 18, 10, tzinfo=ZONE).timestamp())
    shown = q["preview"]["target"]
    check(shown["body"] == body and shown["deadline"] == due, "separate control")
    check(not observation(c)["writes"], "early write")
    approved = c.invoke("approve", q["nonce"])
    repeat = c.invoke("approve", q["nonce"])
    check(approved["status"] == "SUCCEEDED" and repeat["code"] == "stale", "one decision")
    check(Preview(c, ZONE).apply(None).status == "inactive", "completed")
    c.host.close()
    with client(now, name) as reopened:
        rows = reopened.host.read("LIST_REMINDERS")["value"]
        check(len(rows) == 1 and (rows[0]["deadline"], rows[0]["body"]) == (due, body), "readback")
        state = observation(reopened)
        check(state["writes"] == state["permits"] == 1, "one local write")
    return dict(case="standalone_control", text=FULL, preview=shown, decision=approved["status"],
                repeat=repeat["code"], reopened=dict(state, **target(due, body)))


def selection(c):
    p = Preview(c, ZONE)
    for hour in (16, 17):
        q = c.invoke("text", f"Напомни завтра в {hour}:00 купить хлеб")
        check(c.invoke("approve", q["nonce"])["status"] == "SUCCEEDED", "selection fixture")
    before = c.host.world.snapshot()
    request = "Какие напоминания на завтра?"
    check(p.start(request).status == "reject", "not a creation")
    listing = c.invoke("text", request)
    check(listing["skill"] == "LIST_REMINDERS" and len(listing["value"]) == 2, "list")
    q = c.invoke("text", "отмени напоминание про хлеб")
    follow = q["followup"]
    check(q["code"] == "ambiguous_reminder" and follow["code"] == "ask_reminder", "choice")
    check(p.start(FIRST).status == "inactive" and p.apply(None).status == "inactive", "busy")
    answer = c.invoke("text", "второе", follow["nonce"])
    check(answer["preview"]["skill"] == "CANCEL_REMINDER" and
          answer["preview"]["target"]["id"] == listing["value"][1]["id"], "target")
    check(p.start(FIRST).status == "inactive", "deletion plan")
    c.invoke("cancel")
    check(c.host.world.snapshot() == before, "selection effect")
    return dict(case="agenda", matched=2, choice=follow["code"], selected=2, **observation(c))


def calendar():
    now = datetime.fromtimestamp(START, ZONE)
    topic = "перенести вторую встречу на завтра в пять"
    original = initial("Напомни завтра в 12:34 " + topic, now).plan
    checks = 0
    for hour in range(24):
        for minute in range(60):
            clock = f"в {hour:02}:{minute:02}"
            day = "послезавтра"
            a = revise(revise(original, clock, now).plan, day, now).plan
            b = revise(revise(original, day, now).plan, clock, now).plan
            check(a == b and a.topic == topic and a.due == datetime(2026, 12, 18, hour, minute, tzinfo=ZONE),
                  "independent fields")
            checks += 1
    extra = []
    for text, expected in (("в пять часов сорок минут вечера", "17 17:40"),
                           ("в 00:01 послезавтра", "18 00:01"), ("на сегодня в 14:01", "16 14:01"),
                           ("в 10:60", None), ("в 24:00", None), ("на сегодня в 14:00", None),
                           ("в пять и в семь", None), ("измени 5", None), ("в десять?", None),
                           ("в 12:00. Отмени все", None), ("не в девять, а в пять", None),
                           ("он сказал в семь", None), ("в пять\\nотмена", None)):
        r = revise(original, text, now)
        actual = r.plan.due.strftime("%d %H:%M") if r.plan else None
        check(actual == expected and (not r.plan or r.plan.topic == topic), text)
        extra.append([text, expected, r.status, actual])
    for topic in ("3 билета на сегодня", "купить два батона, сыр и чай", "обсудить «в пять или в десять»"):
        r = initial("Напомни завтра в 16:15 " + topic, now)
        check(r.plan and r.plan.topic == topic, topic)
        extra.append([topic, topic, r.status, r.plan.topic])
    return dict(case="calendar", commuting_pairs=checks, probes=extra)


def exercise():
    rows = [calendar()]
    for kind in ("boundary", "before", "context", "return", "epoch", "generation", "other", "disabled"):
        now = [START]
        with client(now) as c:
            rows.append(changed(c, now, kind))
    for kind in ("cancel", "new_session", "revoked"):
        now = [START]
        with client(now) as c:
            rows.append(terminal(c, now, kind))
    for scenario in (versions, approved):
        now = [START]
        with client(now) as c:
            rows.append(scenario(c, now))
    for scenario in (competing, selection):
        with client([START]) as c:
            rows.append(scenario(c))
    now = [instant({"now": "2026-12-31 23:59:59"})]
    with client(now) as c:
        p = Preview(c, ZONE)
        check(p.apply(None).status == "inactive", "no draft")
        p = start(c)
        reply = p.reply(DAY)
        now[0] += 3
        result = p.apply(reply)
        check(result.plan.due.isoformat() == "2027-01-02T09:00:00+03:00", "speech time")
        rows.append(dict(case="delayed", spoken=reply.spoken_at, received=now[0],
                         due=result.plan.due.isoformat(), **empty(c)))
    return dict(summary=dict(passed=len(rows), standalone_writes=1, selection_fixtures=2), rows=rows)
