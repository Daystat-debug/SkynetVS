"""Bounded timer language. No extraction from embedded commands or loose substrings."""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Meaning:
    act: str
    seconds: int | None = None
    number: int | None = None


NUMBERS = {"один": 1, "одну": 1, "два": 2, "две": 2, "три": 3, "четыре": 4,
           "пять": 5, "шесть": 6, "семь": 7, "восемь": 8, "девять": 9,
           "десять": 10, "пятнадцать": 15, "двадцать": 20, "тридцать": 30}
UNITS = {**dict.fromkeys(("секунда", "секунду", "секунды", "секунд"), 1),
         **dict.fromkeys(("минута", "минуту", "минуты", "минут"), 60),
         **dict.fromkeys(("час", "часа", "часов"), 3600)}
START = re.compile(r"(?:поставь|установи|запусти)(?: таймер)? на (.+)")


def parse(text: str) -> Meaning:
    if type(text) is not str or len(text) > 256:
        return Meaning("reject")
    s = " ".join(text.lower().replace("ё", "е").split()).removesuffix(".")
    if s in {"не ставь", "отмена", "нет", "не надо", "отмени"}:
        return Meaning("withdraw")
    if s in {"да", "подтверждаю"}:
        return Meaning("yes")
    if s in {"отмени таймер", "останови таймер", "сбрось таймер"}:
        return Meaning("cancel")
    if s in {"поставь таймер", "установи таймер", "запусти таймер"}:
        return Meaning("ask_duration")
    if s in UNITS:
        return Meaning("unit", number=UNITS[s])
    start = START.fullmatch(s)
    arg = start[1] if start else s.removeprefix("на ")
    parts = arg.split()
    if not 1 <= len(parts) <= 2:
        return Meaning("reject")
    word = parts[0]
    n = int(word) if re.fullmatch("[1-9][0-9]{0,4}", word) else NUMBERS.get(word)
    if n is None or n > 86400:
        return Meaning("reject")
    if len(parts) == 1:
        return Meaning("ask_unit", number=n) if start else Meaning("reject")
    if parts[1] not in UNITS:
        return Meaning("reject")
    duration = n * UNITS[parts[1]]
    return Meaning("set" if start else "duration", seconds=duration)


def resolve(meaning: Meaning, pending: dict | None) -> Meaning:
    if pending is None:
        return meaning if meaning.act in {"ask_duration", "ask_unit", "set", "cancel", "withdraw"} else Meaning("reject")
    if meaning.act == "withdraw":
        return meaning
    if pending["kind"] == "replace" and meaning.act == "yes":
        return Meaning("replace", pending["seconds"])
    if pending["kind"] in {"ask_duration", "ask_unit"} and meaning.act == "duration":
        return Meaning("set", meaning.seconds)
    if pending["kind"] == "ask_unit" and meaning.act == "unit":
        return Meaning("set", pending["number"] * meaning.number)
    return Meaning("reject")
