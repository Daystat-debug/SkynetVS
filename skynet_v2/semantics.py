"""A3. Pure local text analysis, no authority or executable object names."""
from dataclasses import dataclass
import re

from .language import NUMBERS, UNITS

OPEN, CLOSE, SET = "OPEN_APP", "CLOSE_APP", "SET_TIMER"
# IDs in a fixed, versioned laboratory snapshot. Never a path or a shell command.
NAMES = {
    "notepad": ("блокнот", "notepad"), "calc": ("калькулятор", "кальк", "calc"),
    "discord": ("дискорд", "discord"), "explorer": ("проводник",),
    "chrome": ("хром", "chrome", "гугл хром", "браузер"),
    "edge": ("эдж", "edge", "браузер", "майкрософт эдж"),
    "paint": ("пейнт", "paint"), "editor": ("редактор кода",),
}
ALIASES = {s: tuple(k for k, names in NAMES.items() if s in names)
           for names in NAMES.values() for s in names}
NUM = {**NUMBERS, "одна": 1, "одиннадцать": 11, "двенадцать": 12, "тринадцать": 13,
       "четырнадцать": 14, "шестнадцать": 16, "семнадцать": 17, "восемнадцать": 18,
       "девятнадцать": 19, "сорок": 40, "пятьдесят": 50, "шестьдесят": 60}
VERBS = {**dict.fromkeys("открой включи запусти".split(), OPEN),
         **dict.fromkeys("закрой выключи заверши".split(), CLOSE)}
NEGATIVE = {"открывай", "закрывай", "запускай", "ставь", "устанавливай", "включай",
            "выключай", "делай", "нажимай", "отменяй"}
EXTRA = {
    "включи музыку": "MUSIC_PLAY", "выключи звук": "MUTE", "сделай скриншот": "SCREENSHOT",
    "запусти запись экрана": "START_SCREEN_RECORDING", "нажми энтер": "PRESS_ENTER",
    "поставь музыку на паузу": "MUSIC_PAUSE", "закрой окно": "CLOSE_ACTIVE_WINDOW",
    **dict.fromkeys((v + " таймер" for v in ("отмени", "останови", "сбрось", "выключи",
                                             "удали", "отключи", "убери")), "CANCEL_TIMER"),
}
IMPERATIVE = dict(zip("открывай закрывай запускай ставь устанавливай включай выключай делай нажимай отменяй".split(),
                      "открой закрой запусти поставь установи включи выключи сделай нажми отмени".split()))
TOKEN = re.compile(r"[а-яёa-z]+|[0-9]+|[^\s]", re.I)


@dataclass(frozen=True)
class Frame:
    act: str
    skill: str = ""
    target: str | int | None = None
    exclude: str | int | None = None
    hole: str = ""

    def fields(self):
        return [self.act, self.skill, self.target, self.exclude, self.hole]


@dataclass(frozen=True)
class Reading:
    frame: Frame
    words: tuple
    spans: tuple
    choices: tuple = ()


def number(words):
    if len(words) == 1:
        s = words[0]
        if re.fullmatch("[1-9][0-9]{0,4}", s):
            return int(s)
        return NUM.get(s)
    if len(words) == 2 and NUM.get(words[0]) in (20, 30, 40, 50, 60) and 1 <= NUM.get(words[1], 0) <= 9:
        return NUM[words[0]] + NUM[words[1]]
    return None


def duration(words):
    if not words:
        return None, "duration"
    n = number(words)
    if n is not None:
        return (n, "unit") if n <= 86400 else (None, "invalid")
    total, last, start = 0, 3601, 0
    for i, w in enumerate(words):
        if w not in UNITS:
            continue
        unit = UNITS[w]
        value = number(words[start:i]) if start != i else (1 if w in ("час", "минуту", "секунду") else None)
        if not value or unit >= last:
            return None, "invalid"
        last, start, total = unit, i + 1, total + value * unit
    return (total, "") if start == len(words) and 0 < total <= 86400 else (None, "invalid")


def split_roles(words):
    if words[:1] == ["не"] and "а" in words:
        j = words.index("а")
        return (j + 1, len(words)), (1, j)
    for j in range(len(words) - 1):
        if words[j:j+2] == ["а", "не"]:
            return (0, j), (j+2, len(words))
    return (0, len(words)), None


def read(text, mode="command"):
    if type(text) is not str or not 0 < len(text) <= 256:
        return Reading(Frame("unsupported"), (), ())
    tokens = list(TOKEN.finditer(text))
    words = tuple(t[0].lower().replace("ё", "е") for t in tokens)
    spans = []

    def result(act, skill="", value=None, excluded=None, hole="", choices=()):
        return Reading(Frame(act, skill, value, excluded, hole), words, tuple(spans), choices)

    def mark(role, start, end):
        if start < end:
            spans.append((role, ids[start], ids[end-1]+1, tokens[ids[start]].start(), tokens[ids[end-1]].end()))

    if mode != "command":
        return result("dictation" if mode == "dictation" else "unsupported")
    if set(words) & {'"', "«", "»", "“", "”", "'"} or words[:1] in (("цитата",), ("повтори",), ("напиши",)):
        return result("quote")
    if "?" in words or words[:1] in (("как",), ("зачем",), ("можно",), ("почему",), ("скажи",)):
        return result("question")
    if "если" in words or "когда" in words:
        return result("condition")
    if "и" in words or "затем" in words or ";" in words:
        return result("compound")
    ids = list(range(len(words)))
    if ids and words[-1] in (".", "!"):
        ids.pop()
    # Only commas at explicit clause boundaries may be consumed.
    ids = [i for i in ids if not (words[i] == "," and i > 0 and
           (words[i+1:i+2] in (("а",), ("пожалуйста",)) or words[i-1] == "пожалуйста"))]
    for end in (0, -1):
        if ids and words[ids[end]] == "пожалуйста":
            ids.pop(end)
    w = [words[i] for i in ids]
    if not w:
        return result("unsupported")
    neg = w[0] == "не"
    pos = int(neg)
    if neg:
        mark("negation", 0, 1)
    if len(w) <= pos:
        return result("unsupported")
    v = w[pos]
    if v in NEGATIVE:
        if not neg:
            return result("unsupported")
        v = IMPERATIVE[v]
    act = "deny" if neg else "request"
    extra = EXTRA.get(" ".join([v] + w[pos+1:]))
    if extra:
        mark("predicate", pos, len(w))
        return result(act, extra)
    timer = v in ("поставь", "установи", "таймер") or (v == "запусти" and w[pos+1:pos+2] == ["таймер"])
    if not timer and v not in VERBS:
        return result("unsupported")
    skill = SET if timer else VERBS[v]
    i = pos + 1
    if timer and v != "таймер" and w[i:i+1] == ["таймер"]:
        i += 1
    elif timer and v != "таймер" and w[i:i+1] != ["на"]:
        return result("unsupported")
    elif not timer and w[i:i+1] in (["приложение"], ["программу"]):
        i += 1
    mark("predicate", pos, i)
    main, other = split_roles(w[i:])
    if other and (main[0] == main[1] or other[0] == other[1]):
        return result("unsupported")
    values, hole, choices = [], "", ()
    for role, bounds in (("target", main), ("exclude", other)):
        if not bounds:
            continue
        a, b = (i + x for x in bounds)
        if timer and a < b and w[a] == "на":
            a += 1
        mark(role, a, b)
        if timer:
            value, missing = duration(w[a:b])
            if missing == "invalid" or (missing and other):
                return result("unsupported")
            hole = missing
        else:
            ids_found = ALIASES.get(" ".join(w[a:b]), ())
            if len(ids_found) != 1:
                if other or (not ids_found and a != b):
                    return result("unsupported")
                hole, choices, value = "app", ids_found or tuple(NAMES), None
            else:
                value, choices = ids_found[0], choices or ids_found
        values.append(value)
    if other and values[0] == values[1]:
        return result("conflict", skill, *values)
    return result(act, skill, *values, hole=hole, choices=choices)


def resolve(reading, reply):
    """Single fresh answer in the same simulated dialogue, no free-standing continuation."""
    f = reading.frame
    if f.act != "request" or not f.hole or not reply or len(reply) > 256:
        return None
    words = reply.lower().replace("ё", "е").replace(",", " , ").split()
    if f.hole == "app":
        ids = ALIASES.get(" ".join(words), ())
        if len(ids) == 1 and ids[0] in reading.choices:
            return Frame("request", f.skill, ids[0])
    elif f.hole in ("unit", "duration"):
        if f.hole == "unit" and len(words) == 1 and words[0] in UNITS:
            value = f.target * UNITS[words[0]]
            if value <= 86400:
                return Frame("request", SET, value)
        if words[:1] == ["не"] and words.count(",") == 1:
            j = words.index(",")
            if number(words[2:j] if words[1:2] == ["на"] else words[1:j]) != f.target or not f.target:
                return None
            words = words[j+1:]
        value, missing = duration(words[1:] if words[:1] == ["на"] else words)
        if not missing:
            return Frame("request", SET, value)
    return None
