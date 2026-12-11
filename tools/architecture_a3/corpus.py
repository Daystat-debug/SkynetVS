"""Author labels and open stress cases. No parser or model in the reference generator."""
from pathlib import Path
import json
import re


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "docs/maintenance/architecture_a3"
BASE = "f46cb67f749be83681e946d9487fa82de86f35d2"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def field(x):
    return None if x == "-" else int(x) if x.isdecimal() else x


def label(s):
    parts = s.split()
    require(1 <= len(parts) <= 5, s)
    fields = ["", "", None, None, ""]
    fields[:len(parts)] = map(field, parts)
    return fields


def examples():
    owners, seen, rows = {}, set(), []
    markers = re.compile(r"\[([^]]+)\]|\{([^}]+)\}|<([^>]+)>|!(не)")
    for i, line in enumerate((HERE / "examples.tsv").read_text(encoding="utf-8").splitlines()):
        split, group, gold, source = line.split("\t")
        require(owners.setdefault(group, split) == split, "group overlap")
        text, spans, end = "", [], 0
        for match in markers.finditer(source):
            text += source[end:match.start()]
            role = ("predicate", "target", "exclude", "negation")[match.lastindex-1]
            word = match[match.lastindex]
            spans.append([role, len(text), len(text) + len(word)])
            text += word
            end = match.end()
        text += source[end:]
        key = normalized(text)
        require(key not in seen, key)
        seen.add(key)
        rows.append(dict(id=f"author/{i}", group=group, split=split, text=text,
                         mode="command", frame=label(gold), spans=spans))
    return rows


def normalized(text):
    return " ".join(re.findall(r"\w+", text.lower().replace("ё", "е")))


def inventory():
    data = json.loads((ROOT / "data/intents.json").read_bytes())["intents"]
    groups = {}
    for item in data:
        for text in item["examples"]:
            key = normalized(text)
            groups.setdefault(key, []).append([item["intent"], text])
    require(len(data) == 51 and sum(map(len, groups.values())) == 799, "training inventory")
    return groups


def material():
    inputs, answers = [], []

    def add(group, text, gold, expected=None, *, mode="command", reply="", variants=None, fault=""):
        key = "open/" + str(len(inputs))
        frame = label(gold)
        inputs.append(dict(id=key, group=group, text=text, reply=reply, mode=mode,
                           variants=variants or [], fault=fault))
        if expected is None and frame[0] == "request" and not frame[4] and not fault:
            expected = frame[1:3]
        kind = "fault" if fault else "direct" if expected and not reply else "clarify" if expected else "blocked"
        answers.append(dict(id=key, frame=frame, expected=expected, kind=kind))

    base = json.loads((ROOT / "docs/maintenance/architecture_v2_01/baseline.json").read_bytes())
    # Manual bindings, including the swap they got wrong.
    skills = ["OPEN_APP notepad", "MUSIC_PLAY", "MUTE", "SCREENSHOT", "START_SCREEN_RECORDING",
              "PRESS_ENTER", "OPEN_APP calc", "SET_TIMER 300", "MUSIC_PAUSE", "CLOSE_ACTIVE_WINDOW"]
    for i, pair in enumerate(base["pairs"]):
        for act, row in zip(("request", "deny"), pair, strict=True):
            add("a0/" + str(i), row["text"], act + " " + skills[i])
    for row, target in zip(base["swaps"], ("notepad calc", "calc notepad"), strict=True):
        add("swap", row["text"], "request OPEN_APP " + target)

    names = [("калькулятор", "calc"), ("блокнот", "notepad"), ("дискорд", "discord"),
             ("проводник", "explorer"), ("хром", "chrome"), ("эдж", "edge"),
             ("пейнт", "paint"), ("редактор кода", "editor")]
    for i, (name, obj) in enumerate(names):
        for other, excluded in names:
            if obj == excluded:
                continue
            add("object-contrast", f"открой {name}, а не {other}", f"request OPEN_APP {obj} {excluded}")
            add("object-reverse", f"закрой не {other} а {name}", f"request CLOSE_APP {obj} {excluded}")
            add("object-prohibition", f"не открывай {name} а не {other}", f"deny OPEN_APP {obj} {excluded}")
            add("object-chain", f"закрой {name} и открой {other}", "compound")
        add("object-dictation", "открой " + name, "dictation", mode="dictation")
        add("object-condition", "если успеешь открой " + name, "condition")
        add("object-mention", "он сказал «закрой " + name + "»", "quote")
        add("object-request", "запусти " + name, "request OPEN_APP " + obj)
        add("object-question", "как закрыть " + name + "?", "question")
        add("missing", "открой приложение", "request OPEN_APP - - app", ["OPEN_APP", obj], reply=name)
    for n in range(1, 41):
        add("timer", f"установи таймер на {n} минут", f"request SET_TIMER {60*n}")
        add("timer-denied", f"не ставь таймер на {n} минут", f"deny SET_TIMER {60*n}")
        add("timer-change", f"поставь таймер на {n} секунд а не на {n+1} секунд",
            f"request SET_TIMER {n} {n+1}")
        add("timer-ambiguous", f"поставь на {n}", f"request SET_TIMER {n} - unit",
            ["SET_TIMER", n*60], reply="минут")
        add("timer-conditional", f"если скажу поставь таймер на {n} минут", "condition")
        add("timer-background", f"он поставил таймер на {n} минут", "unsupported")
    for s in ("открой неизвестное", "открой калькулятор потом", "запусти браузер завтра",
              "таймер на 0 минут", "таймер на 25 часов", "открой калькулятор не надо",
              "поставь таймер на 2 минуты нет", "таймер на 1 минуту 2 минуты",
              "не на пять, на семь", "открой блокнот закрывай", "привет", "откройте файл"):
        add("invalid", s, "unsupported")
    add("conflict", "закрой калькулятор а не calc", "conflict CLOSE_APP calc calc")
    add("uncertain", "открой браузер", "request OPEN_APP - - app")
    add("uncertain", "открой браузер", "request OPEN_APP - - app", reply="блокнот")
    add("uncertain", "открой браузер", "request OPEN_APP - - app", ["OPEN_APP", "edge"], reply="эдж")
    add("unit-change", "поставь на пять", "request SET_TIMER 5 - unit", ["SET_TIMER", 420],
        reply="не на пять, на семь минут")
    add("variants", "открой блокнот", "conflict", variants=["не открывай блокнот"])
    add("variants", "таймер на час", "conflict", variants=["таймер на минуту"])
    add("fault", "сделай скриншот", "request SCREENSHOT", fault="silent")
    add("fault", "закрой блокнот", "request CLOSE_APP notepad", fault="wrong")
    return inputs, answers
