"""Local calendar edits. No transport, consent, clock reads or mutable dialogue state."""
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
import re

from skynet.civil import MAX_REMINDER_HORIZON_SEC, MIN_REMINDER_LEAD_SEC
from skynet.temporal import quantity


@dataclass(frozen=True)
class Plan:
    due: datetime
    topic: str


@dataclass(frozen=True)
class Change:
    day: date | None = None
    hour: int | None = None
    minute: int | None = None


@dataclass(frozen=True)
class Result:
    status: str
    reason: str
    plan: Plan | None = None
    change: Change | None = None


DAYS = ("сегодня", "завтра", "послезавтра")
CREATE = r"(?:напомни(?: мне)?|(?:создай|поставь) напоминание)"
PREFIX = re.compile(r"(?:пожалуйста,? )?" + CREATE + r" (?:на )?(сегодня|завтра|послезавтра) в ", re.I)
PARTS = {"утра", "дня", "вечера", "ночи"}
HOURS = {"час", "часа", "часов"}
MINUTES = {"минута", "минуту", "минуты", "минут"}
AMBIGUOUS = re.compile(r"\b(?:либо|или|не|кроме|примерно|около|где-то)\b")
CUES = re.compile(r"(?:(?:нет|и|а|тогда|лучше|давай|все-таки|точнее|пожалуйста|пусть будет),? ){0,5}")
VERB = re.compile(r"(?:(перенеси|исправь|поправь|измени|замени) )?(?:(время|день|дату|минуты) )?")
ASK = Result("clarify", "Уточните один день и точное время.")
REFUSE = Result("reject", "Поправка не распознана.")


def valid(text):
    return type(text) is str and 0 < len(text) <= 256 and text.isprintable()


def number(words):
    """Use the project's cardinal grammar, with at most two words for a clock field."""
    if not words or len(words) > 2:
        return None
    if len(words) == 2 and words[0] == "ноль":
        digit = quantity(words[1])
        return digit if digit is not None and 1 <= digit <= 9 else None
    if words[0].isdigit() and len(words[0]) > 2:
        return None
    return quantity(" ".join(words))


def clock(words):
    """Parse the entire clock span. An omitted minute stays absent in the delta."""
    if not words:
        return None
    part = words[-1] if words[-1] in PARTS else None
    if part:
        words = words[:-1]
    if not words:
        return None
    m = re.fullmatch(r"([0-9]{1,2}):([0-9]{2})", " ".join(words))
    if m:
        hour, minute = map(int, m.groups())
    else:
        size = 2 if len(words) >= 2 and number(words[:2]) is not None else 1
        hour = 1 if words[:size] == ["час"] else number(words[:size])
        tail = words[size:]
        if tail and tail[0] in HOURS and words[0] != "час":
            tail = tail[1:]
        if tail and tail[-1] in MINUTES:
            if len(tail) == 1:
                return None
            tail = tail[:-1]
        minute = number(tail)
        if hour is None or (tail and minute is None):
            return None
    if hour > 23 or minute is not None and minute > 59:
        return None
    if part:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if part in {"дня", "вечера"} else 0)
    return hour, minute


def future(plan, now):
    seconds = (plan.due - now).total_seconds()
    return MIN_REMINDER_LEAD_SEC <= seconds <= MAX_REMINDER_HORIZON_SEC


def initial(text, now):
    """Require a leading day/time block. The literal tail has no command semantics."""
    if not valid(text):
        return REFUSE
    raw = text.strip()
    start = PREFIX.match(raw)
    if not start:
        return ASK if re.match(CREATE + r" ", raw, re.I) else REFUSE
    spans = list(re.finditer(r"\S+", raw[start.end():]))
    words = [m[0].lower().rstrip(",") for m in spans]
    # Stop at the first non-clock token. Never scan the topic for another time.
    n = 0
    for word in words:
        if word not in PARTS | HOURS | MINUTES and ":" not in word and number([word]) is None:
            break
        n += 1
        if spans[n - 1][0].endswith(",") or word in PARTS:
            break
        if ":" in word and (n == len(words) or words[n] not in PARTS):
            break
    fields = clock(words[:n])
    if not fields or n == len(words) or any("," in s[0] for s in spans[:n-1]):
        return ASK
    if words[n] in {*DAYS, *PARTS, "в", "через", "и", "на", "или", "либо", "до", "после"}:
        return ASK
    topic = raw[start.end() + spans[n].start():]
    if not 1 <= len(topic) <= 120 or not any(c.isalpha() for c in topic):
        return ASK
    day = now.date() + timedelta(days=DAYS.index(start[1].lower()))
    hour, minute = fields
    plan = Plan(datetime.combine(day, time(hour, minute or 0), now.tzinfo), topic)
    return Result("preview", "initial", plan) if future(plan, now) else ASK


def interpret(text, now):
    """A closed grammar consumes a whole reply. Only calendar fields can be returned."""
    if not valid(text):
        return REFUSE
    s = " ".join(text.lower().replace("ё", "е").split()).removesuffix(".")
    if s in {"отмена", "отмени", "отмени все", "отмени напоминание", "отменяю",
             "не надо", "отбой", "забудь", "не напоминай"}:
        return Result("cancel", "Предложение отменено.")
    if re.match(CREATE + r" |(?:поставь|установи|запусти) таймер\b", s):
        return Result("switch", "Введите новое поручение отдельно.")
    if re.search(r'[«»"“”„?]', s):
        return REFUSE
    s = re.sub(r",? пожалуйста$", "", s)
    s = s[CUES.match(s).end():]
    if AMBIGUOUS.search(s):
        return ASK
    lead = VERB.match(s)
    verb, field = lead.groups()
    rest = s[lead.end():]
    prep = re.match(r"(в|на) ", rest)
    if prep:
        rest = rest[prep.end():]
    words = rest.split()
    if not words:
        return ASK if prep or field or verb else REFUSE
    if field == "минуты":
        value = number(words)
        if value is not None and value < 60 and (not prep or prep[1] == "на"):
            return Change(minute=value)
        return ASK
    day = None
    if words[0] in DAYS:
        if field == "время" or prep and prep[1] == "в":
            return ASK
        day = now.date() + timedelta(days=DAYS.index(words.pop(0)))
        if not words:
            return Change(day=day)
        if words.pop(0) not in {"в", "на"} or not words:
            return ASK
    elif field in {"день", "дату"}:
        return ASK
    elif not prep and not field:
        return ASK if s in {"утром", "вечером", "днем", "ночью", "нет"} or clock(words) else REFUSE
    if words[-1] in DAYS and day is None and not field:
        day = now.date() + timedelta(days=DAYS.index(words.pop()))
    if "и" in words:
        return REFUSE
    fields = clock(words)
    if fields is None:
        return ASK if all(w in PARTS or w in DAYS or w == "в" or
                          re.fullmatch("[0-9:]+", w) or number([w]) is not None for w in words) else REFUSE
    return Change(day, *fields)


def revise(plan, text, now):
    delta = interpret(text, now)
    if isinstance(delta, Result):
        return delta
    day = delta.day or plan.due.date()
    hh = plan.due.hour if delta.hour is None else delta.hour
    mm = plan.due.minute if delta.minute is None else delta.minute
    edited = replace(plan, due=datetime.combine(day, time(hh, mm), now.tzinfo))
    if not future(edited, now):
        return ASK
    return Result("same" if plan == edited else "preview", "calendar", edited, delta)
