"""Cross-product checks of the local grammar only. No Console, Host or dispatch."""
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "src")]

from i06.control import ZONE
from i06.reminder import initial, revise
from skynet.profile import check


def clocks(now, counts):
    for hour in range(24):
        first = f"{hour:02}:35"
        for other in range(24):
            second = f"{other:02}:05"
            topic = f"Взять {other + 1} кг груза к поезду в {first}"
            for intro, expected in (
                ("нет, в", second), ("а лучше в", second), ("точнее — в", second),
                ("не раньше", None), ("примерно в", None), ("не позднее чем в", None),
                ("скорее всего в", None), ("может быть в", None),
                ("узнать, уедет ли поезд в", first), ("не забыть в", first),
            ):
                tail = f"{intro} {second} {topic}"
                text = f"Напомни завтра в {first}, {tail}"
                r = initial(text, now)
                if expected is None:
                    check(r.status == "clarify" and r.utterance == text and not r.plan, text)
                    counts["conflict"] += 1
                else:
                    body = tail if expected == first else topic
                    check(r.status == "preview" and r.plan.topic == body
                          and r.plan.due.strftime("%Y-%m-%d %H:%M") == "2027-01-01 " + expected, text)
                    counts["literal" if expected == first else "correction"] += 1
    for topic in ("лучше в три раза увеличить сумму", "в офисе забрать накладные к 10:00",
                  "четверть часа на зарядку", "примерно 15 минут на сборы", "нет билетов на рейс в пять"):
        p = initial("Напомни завтра в 08:00 " + topic, now).plan
        check(p and p.topic == topic and p.due.hour == 8, topic)
        counts["literal"] += 1
    for tail in ("без четверти десять написать", "не позднее полудня заказать",
                 "точнее в полдевятого заехать", "нет, в девять отправить отчёт", "09:45 ответить"):
        text = f"Напомни завтра в 08:35 {tail}"
        r = initial(text, now)
        check(r.status == "clarify" and r.utterance == text and not r.plan, text)
        counts["conflict"] += 1


def replies(now, counts):
    plan = initial("Напомни завтра в 11:10 отправить накладную", now).plan
    for verb, obj, decision in (
        ("Отмени", "его", "cancel"), ("Отмените", "мою просьбу", "cancel"),
        ("Давайте отменим", "создание этого напоминания", "cancel"),
        ("Давай его", "отменим", "cancel"), ("Запустите", "мне таймер на полчаса", "switch"),
        ("Мне поставь", "таймер на три минуты", "switch"), ("Поставь мне", "на три минуты таймер", "switch"),
        ("Откройте", "мне календарь", "switch"), ("Не отменяй", "его", "clarify"),
        ("Не надо", "отменять напоминание", "clarify"),
    ):
        for prefix, mid, suffix in (("Скайнет, ", " ", ""), ("", ", пожалуйста, ", ", Скайнет"),
                                    ("Пожалуйста, ", ", Скайнет, ", ", спасибо"), ("", " ", "")):
            body = prefix + verb + mid + obj + suffix
            for text, expected in ((body + "!", decision), (body + "?", "reject"),
                                   ("«" + body + "»", "reject"), ("Она сказала, " + body, "preserve"),
                                   (body + ", сказал он", "reject")):
                r = revise(plan, text, now)
                if expected == "preserve":
                    check(r.status in {"reject", "clarify"} and not r.plan, text)
                else:
                    check(r.status == expected and not r.plan, text)
                counts[r.status] += 1


if __name__ == "__main__":
    now = datetime(2026, 12, 31, 14, tzinfo=ZONE)
    counts, decisions = Counter(), Counter()
    clocks(now, counts)
    replies(now, decisions)
    print(json.dumps(dict(clocks=counts, replies=decisions), indent=2))
