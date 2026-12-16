"""Supplementary controls for ambiguous clock boundaries and same-shift redelivery."""
import json
from datetime import datetime
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "src")]

from i06.adapter import Preview
from i06.control import ZONE, client, observation, sandbox, target
from i06.reminder import initial, revise
from skynet.profile import check


def boundaries(at):
    pairs = 0
    for hour in range(24):
        for count in range(1, 60):
            topic = f"{count} минут на прогулку"
            for clock in (f"{hour}:00", f"{hour},", f"{hour} —"):
                src = f"Напомни завтра в {clock} {topic}"
                p = initial(src, at).plan
                check(p and p.topic == topic and p.due == datetime(2026, 12, 17, hour, tzinfo=ZONE), src)
            src = f"Напомни завтра в {hour} {topic}"
            r = initial(src, at)
            check(r.status == "clarify" and r.utterance == src and not r.plan, src)
            pairs += 1
    for topic in ("две коробки", "одну коробку", "три коробки"):
        src = f"Напомни завтра в двадцать {topic} заказать"
        check(initial(src, at).status == "clarify", src)
    return pairs


def check_edits(at):
    p = initial("Напомни завтра в 09:35 оплатить счёт", at).plan
    rows = []
    for text, expected in [
            ("На завтра в восемь часов", "17 08:35"),
            ("На завтра в 08:00", "17 08:00"),
            ("На час назад", "17 08:35"),
            ("Сдвинь на час с половиной", "17 11:05"),
            ("В час с половиной", "17 01:30"),
            ("Перенеси на два часа дня", "17 14:35"),
            ("Перенеси на 1,5 часа", "clarify"),
            ("На час раньше или на час позже", "clarify"),
            ("На сутки раньше", "clarify"),
            ("Покажи напоминания на сегодня?", "switch"),
            ("Открой заметки к совещанию", "switch"),
            ("Она сказала открыть заметки к совещанию", "reject"),
            ("Напомни завтра в 10:00 не забыть папку", "switch"),
            ("Он сказал «Отмени всё!»", "reject"),
            ("Не отменяй, пожалуйста.", "clarify"),
            ("Не надо, давай в семь", "clarify")]:
        result = revise(p, text, at)
        actual = result.plan.due.strftime("%d %H:%M") if result.plan else result.status
        check(actual == expected and (not result.plan or result.plan.topic == p.topic), text)
        rows.append([text, expected, actual])
    return rows


def replay(at):
    now = [int(at.timestamp())]
    with client(now) as c:
        p = Preview(c, ZONE)
        p.start("Напомни завтра в 09:35 оплатить счёт", "a")
        first = p.draft
        stale = p.reply("В 16:00", "queued")
        event = p.reply("Перенеси на час", "b")
        now[0] += 1
        check(p.apply(event).status == "preview", "offset")
        edited = p.draft
        check(p.apply(stale).status == p.apply(p.reply("В 16:00", "queued")).status == "reject", "rebind")
        attempts = [p.apply(event), p.apply(p.reply("В 11:22", "b")),
                    p.apply(p.reply("На 60 минут позже", "c"))]
        check([r.status for r in attempts] == ["reject", "reject", "same"] and p.draft == edited,
              "duplicate shift")
        check(edited.original == first.original and edited.until == first.until
              and edited.version.number == 2 and edited.version.proposal == first.version.proposal
              and edited.plan.due.strftime("%H:%M") == "10:35", "identity")
        before = observation(c)
        check(not any(before.values()), "unrequested effect")
        late = p.reply("Отмени", "d")
        other = c.invoke("text", "Напомни завтра в 15:10 проверить почту")
        check(p.apply(late).status == "inactive" and c.host.pending[0] == other["nonce"], "other offer")
        c.invoke("cancel")
        check(observation(c) == before, "effect")
        return dict(version=edited.version.number, deadline=edited.until,
                    plan=target(edited.plan.due.timestamp(), edited.plan.topic),
                    replay=[r.status for r in attempts], other_intact=True, db=before)


if __name__ == "__main__":
    at = datetime(2026, 12, 16, 14, tzinfo=ZONE)
    with sandbox(sys.argv[1]):
        result = dict(boundary_groups=boundaries(at), edits=check_edits(at), replay=replay(at))
    print(json.dumps(result, indent=2, ensure_ascii=False))
