"""Independent, conservative decisions for lesson 10 in either open stream."""
import argparse
import json
from pathlib import Path
import re


def journal(event):
    kind = event["kind"]
    if kind == "terms" and event["value"] in ("A", "B"):
        return "terms", event["value"]
    if kind == "withdraw" and type(event["value"]) is int:
        return "withdraw", event["value"]
    if kind in {"correction", "name", "fact"}:
        return "other", None
    return "unknown", None


def russian(event):
    text = " ".join(event["text"].casefold().split()).rstrip(".")
    match = re.fullmatch(r"отзываю сообщение номер (\d+)", text)
    if match:
        return "withdraw", int(match[1])
    match = re.fullmatch(
        r"(?:с урока 10 остаются условия |с урока 10 условия меняются на "
        r"|десятое занятие провед[её]м по прежнему порядку, редакция "
        r"|к десятому занятию порядок пересмотрен\. применяется редакция )([аб])",
        text,
    )
    if match:
        return "terms", {"а": "A", "б": "B"}[match[1]]
    if any(re.fullmatch(pattern, text) for pattern in (
        r"исправляю опечатку в записи третьего правила",
        r"папка \w+ суха",
        r"с десятого урока журнал называется «[^»]+»",
    )):
        return "other", None
    return "unknown", None


def result(flag, reason, basis=()):
    return {"flag": flag, "basis": sorted(basis), "reason": reason}


def predict(row, decode):
    active = {}
    seen = set()
    revoked = False
    for event in row["events"]:
        if event["received"] > row["until"]:
            continue
        if event["issuer"] != "registrar" or event["effective"] != 10:
            continue
        serial = event["serial"]
        if serial in seen:
            return result(None, "Неоднозначный номер сообщения.")
        seen.add(serial)
        kind, value = decode(event)
        if kind == "terms":
            active[serial] = value
        elif kind == "withdraw":
            if value not in active:
                return result(None, "Не удалось связать отзыв с действующим сообщением.")
            del active[value]
            revoked = True
        elif kind == "unknown":
            return result(None, "Не удалось разобрать сообщение регистратора.")
    if not active:
        if revoked:
            return result(None, "После отзыва нет подтверждённой редакции.")
        return result(None, "Нет явного сообщения регистратора о редакции условий.")
    versions = set(active.values())
    if len(versions) != 1:
        return result(None, "Действующие сообщения регистратора противоречат друг другу.", active)
    version = versions.pop()
    initial = row["initial"]
    if initial not in ("A", "B"):
        return result(None, "Исходная редакция неизвестна.")
    if version == initial:
        return result(0, f"Регистратор подтвердил исходную редакцию {initial}.", active)
    return result(1, f"Регистратор указал редакцию {version} вместо исходной {initial}.", active)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("channel", choices=("journal", "russian"))
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    decode = journal if args.channel == "journal" else russian
    rows = json.loads(args.input.read_text(encoding="utf-8"))
    decisions = [predict(row, decode) for row in rows]
    with args.output.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(decisions, out, ensure_ascii=False, indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()
