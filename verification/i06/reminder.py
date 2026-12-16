"""Local calendar edits. No transport, consent, clock reads or mutable dialogue state."""
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
import re

from skynet.civil import MAX_REMINDER_HORIZON_SEC, MIN_REMINDER_LEAD_SEC
from skynet.temporal import duration, quantity


@dataclass(frozen=True)
class Plan:
    due: datetime
    topic: str


@dataclass(frozen=True)
class Change:
    day: date | None = None
    hour: int | None = None
    minute: int | None = None
    offset_minutes: int | None = None


@dataclass(frozen=True)
class Result:
    status: str
    reason: str
    plan: Plan | None = None
    change: Change | None = None
    utterance: str | None = None


DAYS = ("сегодня", "завтра", "послезавтра")
CREATE = r"(?:напомни(?: мне)?|(?:создай|поставь) напоминание)"
PREFIX = re.compile(r"(?:пожалуйста,? )?" + CREATE + r" (?:на )?(сегодня|завтра|послезавтра) в ", re.I)
PARTS = {"утра", "дня", "вечера", "ночи"}
HOURS = {"час", "часа", "часов"}
MINUTES = {"минута", "минуту", "минуты", "минут"}
FRACTIONS = {"половиной": 30, "четвертью": 15}
AMBIGUOUS = re.compile(r"\b(?:либо|или|не|кроме|примерно|около|где-то)\b")
CUES = re.compile(r"(?:(?:нет|и|а|теперь|тогда|лучше|давай(?:те)?|все-таки|точнее|пусть будет|"
                  r"просто|вместо этого|прошу(?: тебя| вас)?)[, ]+){0,7}")
ADDRESS = re.compile(r"(?:^|[, ]+)(?:(?:скайнет|пожалуйста|спасибо|будь добр(?:а)?|будьте добры)(?:[, !]+|$))+")
REPORTED = re.compile(r"[,—–] +(?:так |это )?(?:он |она |я )?(?:сказал|говорил|просил|написал|попросил)\w*\b")
CANCEL_VERB = (r"(?:(?:отмени|отменяй|забудь)(?:те|-ка)?|отменим|отменяем|(?:я )?отменяю|"
               r"(?:(?:я )?хочу )?отменить)")
LOCAL_OBJECT = (
    r"(?:все(?: это)?|это(?: все)?|его(?: создание)?|ее|"
    r"(?:(?:это|данное|мое|свое|текущее) )?напоминание|"
    r"(?:(?:этот|мой|свой|текущий) )?(?:запрос|проект|черновик)|"
    r"(?:(?:эту|мою|свою|текущую) )?(?:просьбу|задачу|заявку)|"
    r"(?:создание|установку) (?:(?:этого|моего|своего|данного) )?напоминания)"
)
CANCEL = re.compile(
    r"отмена|отбой|(?:я )?передумала?|не напоминай(?:те)?(?: мне)?(?: об этом)?|"
    r"не (?:надо|нужно)(?: (?:напоминать|напоминания|это напоминание))?|"
    rf"(?:(?:я )?передумала?[, ]+(?:давай(?:те)? )?)?"
    rf"(?:{CANCEL_VERB}(?: (?:мне )?{LOCAL_OBJECT})?|{LOCAL_OBJECT} {CANCEL_VERB})"
)
TASK_VERB = (r"(?:(?:поставь|установи|запусти|заведи|включи|создай)(?:те|-ка)?|"
             r"поставим|установим|запустим|заведем|создадим)")
RECIPIENT = r"(?:мне |нам )?"
MOVE = {"перенеси", "сдвинь", "отложи"}
VERB = re.compile(r"(?:(перенеси|сдвинь|отложи|исправь|поправь|измени|замени) )?"
                  r"(?:(время|день|дату|минуты) )?")
DIRECTION = {"раньше": -1, "назад": -1, "позже": 1, "позднее": 1}
INTERVALS = {"полчаса": 30, "четверть часа": 15, "полтора часа": 90, "час с половиной": 90,
             "сутки": 1440, "день": 1440}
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
    fraction = None
    if len(words) >= 3 and words[-2] == "с" and words[-1] in FRACTIONS:
        fraction = FRACTIONS[words[-1]]
        words = words[:-2]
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
    if fraction is not None:
        if minute is not None:
            return None
        minute = fraction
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
    result = _initial(text, now)
    return replace(result, utterance=text) if result.status == "clarify" else result


def clock_and_topic(raw):
    """Split once, at original character offsets. Reuse the same boundary rules after a correction."""
    spans = list(re.finditer(r"\S+", raw))
    words = [m[0].lower().rstrip(",") for m in spans]
    # A clock with a colon, day part, fraction or separator has a definite end.
    # Otherwise a second number could be minutes OR the start of the literal topic.
    n = 0
    while n < len(words):
        word = words[n]
        if word == "с" and n + 1 < len(words) and words[n + 1] in FRACTIONS:
            n += 2
            if n < len(words) and words[n] in PARTS and not spans[n - 1][0].endswith(","):
                n += 1
            break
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
    dash = words[n] in {"—", "–", "-"}
    separated = spans[n - 1][0].endswith(",") or dash
    if dash:
        n += 1
        if n == len(words):
            return ASK
    last = words[n - 1]
    if (not separated and ":" not in words[0] and last not in PARTS and last not in FRACTIONS
            and (fields[1] is not None or n == 2 and number(words[:n]) is not None)):
        return Result("clarify", "Где заканчивается время? Укажите часы и минуты через двоеточие.")
    if words[n] in {*DAYS, *PARTS, "через", "и", "или", "либо"}:
        return ASK
    return fields, raw[spans[n].start():]


# Only a continuation at the clock/topic boundary can revise the clock. Do not
# scan inside a topic for times, names, quotations or embedded instructions.
REPAIR = re.compile(r"(?:(?:а|ой|да нет|нет|то есть|давай(?:те)?|лучше|точнее|вернее|правильнее|"
                    r"все-таки|вместо этого|я имела? в виду|исправь|поправка|перенеси)[, —–]+)+")
QUALIFIER = re.compile(
    r"(?:(?:но|а|и|скорее(?: всего)?|примерно|приблизительно|около|где[ -]то|в районе|ровно|"
    r"может(?: быть)?|наверное|пожалуй|хотя|не|раньше|позже|позднее|ранее|ближе|чем|минимум|"
    r"максимум|между|с|только|желательно)[, —–]+)+"
)
CLOCK_PREP = re.compile(r"(в|во|к|на|до|после)(?: +|$)")
OTHER_CLOCK = re.compile(r"(?:без +(?:четверти|\d+|пяти|десяти|двадцати)|"
                         r"(?:пол-?|половин[ае] +|четверть +)(?:второго|третьего|"
                         r"четвертого|пятого|шестого|седьмого|восьмого|девятого|десятого|"
                         r"одиннадцатого|двенадцатого|первого))\b")
GENITIVE_HOUR = re.compile(r"(?:часа|двух|трех|четырех|пяти|шести|семи|восьми|девяти|десяти|"
                           r"одиннадцати|двенадцати|тринадцати|четырнадцати|пятнадцати|"
                           r"шестнадцати|семнадцати|восемнадцати|девятнадцати|двадцати)")


def continuation(topic):
    """Return a replacement clock span, a request to clarify, or None for literal text."""
    s = topic.lower().replace("ё", "е")
    repair = REPAIR.match(s)
    start = repair.end() if repair else 0
    qualifier = QUALIFIER.match(s, start)
    if qualifier:
        start = qualifier.end()
    prep = CLOCK_PREP.match(s, start)
    if prep:
        start = prep.end()
    if OTHER_CLOCK.match(s, start):
        return ASK
    if not start:
        return ASK if re.match(r"\d{1,2}:\d", s) else None
    words = s[start:].split()
    if not words:
        return ASK
    word = words[0].rstrip(",")
    if word in DAYS or word in {"полдень", "полудня", "полночь", "полуночи", "утром", "вечером",
                                "ночью", "через", "либо", "или"}:
        return ASK
    numeric = number([word]) is not None
    if not (numeric or word in HOURS or GENITIVE_HOUR.fullmatch(word) or re.match(r"\d+[:.]\d", word)):
        return None
    # Keep a multiplier or an approximate amount in the topic. A following
    # infinitive could instead be the body of a competing reminder.
    if numeric and len(words) > 1:
        unit = words[1].rstrip(",")
        if prep and prep[1] == "в" and unit in {"раз", "раза"}:
            return None
        if not prep and not repair and qualifier and qualifier[0].strip(" ,") in {
                "примерно", "приблизительно", "около", "где-то"}:
            if (unit not in HOURS | PARTS and number([unit]) is None
                    and not unit.endswith(("ть", "ться", "ти", "чь"))):
                return None
    if repair and not qualifier and prep and prep[1] == "в" and repair[0].strip(" ,—–") != "а":
        return topic[start:]
    return ASK


def _initial(text, now):
    raw = text.strip()
    start = PREFIX.match(raw)
    if not start:
        return ASK if re.match(CREATE + r" ", raw, re.I) else REFUSE
    parsed = clock_and_topic(raw[start.end():])
    if isinstance(parsed, Result):
        return parsed
    fields, topic = parsed
    correction = continuation(topic)
    if isinstance(correction, Result):
        return correction
    if correction:
        parsed = clock_and_topic(correction)
        if isinstance(parsed, Result):
            return parsed
        replacement, topic = parsed
        if fields[1] and replacement[1] is None:
            return ASK
        fields = replacement
        if continuation(topic) is not None:
            return ASK
    if not 1 <= len(topic) <= 120 or not any(c.isalpha() for c in topic):
        return ASK
    day = now.date() + timedelta(days=DAYS.index(start[1].lower()))
    hour, minute = fields
    plan = Plan(datetime.combine(day, time(hour, minute or 0), now.tzinfo), topic)
    return Result("preview", "initial", plan) if future(plan, now) else ASK


def new_task(s, now):
    """Recognize task boundaries only. Never submit the new request."""
    if re.match(rf"(?:напомни(?:те)? |{RECIPIENT}{TASK_VERB} {RECIPIENT}(?:таймер|напоминание)\b)", s):
        return True
    # Inverted order needs a complete interval, not a mention of a timer.
    if m := re.fullmatch(rf"(?:(?:мне|нам) таймер на (.+)|{RECIPIENT}{TASK_VERB} {RECIPIENT}на (.+) таймер|"
                         rf"таймер(?: на (.+))? {TASK_VERB}(?: мне| нам)?)", s):
        span = m[1] or m[2] or m[3]
        return not span or bool(duration(span)) or span in INTERVALS
    if re.fullmatch(rf"(?:отмени|выключи|останови)(?:те)? {RECIPIENT}(?:последний |текущий )?таймер", s):
        return True
    # A direct request for another object can be clear even if the app is unknown.
    if re.match(rf"(?:открой|закрой|покажи|найди|запусти)(?:те)? {RECIPIENT}(?!(?:не|мне|нам)\b)\w", s):
        return True
    # Ask the project's text parser only for the type of an independent request.
    if re.match(r"(?:какие|включи|выключи|"
                r"удали|отмени|сними|поставь|установи|заведи|сделай|таймер|список) ", s):
        from skynet.language import parse
        return parse(s, now.timestamp()).skill != "DENY"
    return False


def shift(verb, field, rest):
    """Only explicit intervals attach to the proposed deadline. Never reinterpret a failed interval."""
    words = rest.split()
    if not words or field or words[0] == "в" or words[-1] in PARTS:
        return None
    sign = None
    if words[0] in DIRECTION:
        sign = DIRECTION[words.pop(0)]
    if words and words[-1] in DIRECTION:
        if sign is not None:
            return ASK
        sign = DIRECTION[words.pop()]
    marked = words[:1] == ["на"]
    if marked:
        words.pop(0)
    if words and words[0] in DAYS:
        return None if sign is None else ASK
    interval = " ".join(words)
    if sign is None and (not marked or not (interval in INTERVALS or set(words) & (HOURS | MINUTES))):
        return None
    if sign is None and verb not in MOVE:
        return ASK
    minutes = INTERVALS.get(interval)
    if minutes is None:
        if not words or words[-1] not in HOURS | MINUTES:
            return ASK
        seconds = duration(interval)
        if not seconds or seconds % 60:
            return ASK
        minutes = seconds // 60
    return Change(offset_minutes=(sign or 1) * minutes)


def interpret(text, now):
    """A closed grammar consumes a whole reply. Only calendar fields can be returned."""
    if not valid(text):
        return REFUSE
    s = " ".join(text.lower().replace("ё", "е").split()).rstrip(".!")
    if re.search(r"""[«»"'“”„‘’\x60]""", s):
        return REFUSE
    if REPORTED.search(s):
        return REFUSE
    # Remove standalone address and courtesy phrases, never a negation or an object.
    s = ADDRESS.sub(" ", s).strip()
    s = s[CUES.match(s).end():]
    if "?" in s:
        if not (s.endswith("?") and s.startswith(("какие ", "покажи ", "найди "))):
            return REFUSE
        s = s[:-1]
    if CANCEL.fullmatch(s):
        return Result("cancel", "Предложение отменено.")
    if new_task(s, now):
        return Result("switch", "Введите новое поручение отдельно.")
    if AMBIGUOUS.search(s):
        return ASK
    lead = VERB.match(s)
    verb, field = lead.groups()
    rest = s[lead.end():]
    if delta := shift(verb, field, rest):
        return delta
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
        return replace(delta, utterance=text) if delta.status == "clarify" else delta
    if delta.offset_minutes is not None:
        due = plan.due + timedelta(minutes=delta.offset_minutes)
    else:
        day = delta.day or plan.due.date()
        hh = plan.due.hour if delta.hour is None else delta.hour
        mm = plan.due.minute if delta.minute is None else delta.minute
        due = datetime.combine(day, time(hh, mm), now.tzinfo)
    edited = replace(plan, due=due)
    if not future(edited, now):
        return replace(ASK, utterance=text)
    return Result("same" if plan == edited else "preview", "calendar", edited, delta)
