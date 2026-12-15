"""Russian lesson controls over the unmodified CL4.2 reader and inference engine.

A single prefix owns its book. Commands never add facts directly to a proof.
The caller supplies synthetic teacher responses and an optional later probe.
"""
from dataclasses import dataclass
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "memory42"))
import engine42 as cl
from cognitive_core import digest
from language42 import acquire, readings


PERIODS = tuple("абвгдежзи")
GENITIVE = "первого второго третьего четвёртого пятого шестого седьмого восьмого девятого".split()
LOCATIVE = "первом втором третьем четвёртом пятом шестом седьмом восьмом девятом".split()
NUMBER = r"([1-9]|1[0-6])"
PERIOD = "([" + "".join(PERIODS) + "])"


@dataclass(frozen=True)
class Command:
    action: str
    target: int | None = None
    kind: str | None = None
    destination: str | None = None
    formula: str | list | None = None


REFUSED = Command("language")


def _number(words, locative=False):
    numeric = r"уроке " if locative else r"(?:из )?урока "
    if match := re.fullmatch(numeric + NUMBER, words):
        return int(match[1])
    forms, noun = (LOCATIVE, "уроке") if locative else (GENITIVE, "урока")
    first, _, tail = words.partition(" ")
    if tail == noun:
        for i, form in enumerate(forms, 1):
            if first == form or first == form.replace("ё", "е"):
                return i
    return None


def _control(text):
    if not text:
        return Command("ask")
    prefix, dot, body = text.partition(".")
    words = " ".join(prefix.casefold().split())
    if dot and body.strip():
        for pattern, locative in (
            (r"(?:исправляю|заменяю|уточняю) правило (.+)", False),
            (r"вместо правила (.+) предлагаю следующее", False),
            (r"в (.+) я ошибся", True),
        ):
            if match := re.fullmatch(pattern, words):
                return Command("replace", _number(match[1], locative), formula=body.strip())
    else:
        if match := re.fullmatch(r"(?:теперь условия|возвращаюсь к условиям) " + PERIOD, words):
            return Command("switch", destination=match[1])
        scope = r"правило (.+) (?:относится только к условиям|действует только в условиях) "
        if match := re.fullmatch(scope + PERIOD, words):
            return Command("rescope", _number(match[1]), destination=match[2])
        if match := re.fullmatch(r"отзываю правило (.+)", words):
            return Command("withdraw", _number(match[1]))
        case = r"отзываю (положительный|отрицательный) пример урока "
        if match := re.fullmatch(case + NUMBER, words):
            kind = "positive" if match[1] == "положительный" else "negative"
            return Command("retract", int(match[2]), kind=kind)
    return Command("learn", formula=text)


def _command(event, structured):
    if not structured:
        return _control(event["text"])
    action = event["action"]
    return Command(action, event.get("target"), event.get("kind"),
                   event.get("period" if action == "switch" else "destination"), event.get("text"))


def _resolve(cmd, book, period, withdraw, retract, structured):
    action = cmd.action
    if action in ("learn", "replace"):
        choices = cmd.formula if structured else readings(cmd.formula)
        if not choices or (action == "replace" and not all(t["body"] for t in choices)):
            return REFUSED
    if action in ("ask", "learn"):
        return cmd
    if action in ("rescope", "switch") and cmd.destination not in PERIODS:
        return REFUSED
    if action == "switch":
        return cmd
    if type(cmd.target) is not int or not 1 <= cmd.target <= len(book):
        return REFUSED
    i = cmd.target - 1
    if book[i]["period"] != period:
        return REFUSED
    session = book[i]["session"]
    if action == "retract":
        seen = {r["question"]["kind"] for r in session["history"]}
        if cmd.kind in ("positive", "negative") and cmd.kind in seen and [i, cmd.kind] not in retract:
            return cmd
        return REFUSED
    if i in withdraw or not session["saved"] or not session["tree"]["body"]:
        return REFUSED
    if action == "rescope" and cmd.destination != period:
        source = session["source"]
        return Command(action, cmd.target, destination=cmd.destination,
                       formula=source if structured else source["quote"])
    return cmd if action in ("replace", "withdraw") else REFUSED


class _Teacher:
    """Expose exactly one requested answer at a time to CL4.2."""
    def __init__(self, formula, event):
        self.text = formula
        self._event = event

    def __contains__(self, kind):
        return kind in ("text", "clarify", "consent", "positive", "negative")

    def __getitem__(self, kind):
        if kind == "text":
            return self.text
        if kind not in self:
            raise KeyError(kind)
        default = {"consent": True, "clarify": None, "positive": [], "negative": []}
        value = self._event.get(kind, default[kind])
        if kind in ("positive", "negative") and value is not None and len(value) > 10:
            raise ValueError("sample size")
        return value


def _probe(book, rows, scope, event, structured):
    if "query" not in event:
        return None
    context = event.get("context", [])
    if context is not None and len(context) > 16:
        raise ValueError("context size")
    question = dict(scope, context=context, query=event["query"])
    if structured:
        question["goal"] = question["query"]
    result = cl.review(book, question, structured)
    # Diagnostic only. Do not feed this counterfactual into the decision or book.
    blocked = set(map(int, result["blocked"]))
    would_use = False
    if blocked:
        source = {i: rows[i]["tree"] for i in [*result["admitted"], *sorted(blocked)]}
        possible = cl.all_supports(source, result["context"], result["goal"])
        would_use = any(blocked.intersection(path) for paths in possible.values() for path in paths)
    state = result["reason"]
    if state == "proved":
        state = "yes" if result["memory"] else "no"
    elif state == "no_proof":
        state = "suspended" if would_use else "insufficient"
    return dict(result, state=state, alternative=would_use and result["memory"] is not None)


def run(events, structured=False):
    """Run one course in order. Book indices are zero-based, spoken references one-based."""
    book, steps, sources = [], [], []
    withdraw, retract = [], []
    period = PERIODS[0]
    total = 0
    for event in events:
        cmd = _resolve(_command(event, structured), book, period, withdraw, retract, structured)
        origin = event.get("origin", "teacher")
        if cmd.action == "switch":
            period = cmd.destination
        elif cmd.action in ("replace", "rescope", "withdraw"):
            withdraw.append(cmd.target - 1)
        elif cmd.action == "retract":
            retract.append([cmd.target - 1, cmd.kind])
        index, cost = None, 0
        if cmd.action in ("learn", "replace", "rescope"):
            index = len(book)
            if index >= 16:
                raise ValueError("course size")
            teacher = _Teacher(cmd.formula, event)
            session = acquire(["class", index], teacher, "adaptive", structured)
            row = dict(session=session, pin=digest(session), source="class",
                       period=cmd.destination if cmd.action == "rescope" else period)
            book.append(dict(row, version=digest(row)))
            sources.append(origin)
            cost = session["cost"]
            total += cost

        scope = dict(at=len(book), source="class", period=period,
                     withdraw=withdraw.copy(), retract=retract.copy())
        rows = cl.project(book, structured)
        indices = cl.scope(rows, scope)
        status = cl.admit(rows, scope, indices)
        active = status["admitted"]
        origins = {str(i): sources[i] for i in active}
        corroboration = {str(i): sorted({sources[j] for j in active
                                         if rows[i]["tree"] == rows[j]["tree"]}) for i in active}
        answer = _probe(book, rows, scope, event, structured)
        steps.append(dict(action=cmd.action, target=cmd.target, kind=cmd.kind,
                          destination=cmd.destination if cmd.action == "rescope" else None,
                          period=period, origin=origin, index=index, cost=cost, total=total,
                          withdraw=scope["withdraw"], retract=scope["retract"],
                          admit=status, origins=origins, corroboration=corroboration, answer=answer))
    return dict(book=book, steps=steps)
