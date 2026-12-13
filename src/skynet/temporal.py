"""Parse complete temporal expressions. Freeze concrete deadlines before a consent prompt."""
from datetime import datetime
import re
from .civil import cardinal, parse_reminder_datetime
from .kernel.language import UNITS
from .intents import Intent,ReminderQuery


def quantity(s):
    if not re.fullmatch(r"[а-я0-9 ]+",s):
        return None
    words = s.split()
    if len(words)>1 and words[-1] in ("ноль","десять","одиннадцать","двенадцать","тринадцать",
                                     "четырнадцать","пятнадцать","шестнадцать","семнадцать",
                                     "восемнадцать","девятнадцать"):
        if (cardinal(words[:-1]) or 0)%100:
            return None
    return cardinal(words)


def duration(text):
    """Only descending units. Every token belongs to exactly one quantity or unit."""
    tokens = text.split()
    total,last = 0,86401
    start = 0
    for i,word in enumerate(tokens):
        if word not in UNITS:
            continue
        factor = UNITS[word]
        if factor>=last:
            return None
        words = tokens[start:i]
        implicit = word in ("час","минуту","секунду")
        count = quantity(" ".join(words)) if words or not implicit else 1
        if not count or (last!=86401 and count>=last//factor):
            return None
        total += count*factor
        last = factor
        start = i+1
        if start<len(tokens) and tokens[start]=="и":
            start += 1
            if start==len(tokens):
                return None
    return total if 0<total<=86400 and start==len(tokens) else None


def timer_reply(text):
    raw = " ".join(text.lower().replace("ё","е").split()).removesuffix(".")
    seconds = duration(raw.removeprefix("на "))
    return f"{seconds} секунд" if seconds else text


def reminder_query(s,now):
    """A date restricts local calendar days. Never drop an unsupported qualifier."""
    from datetime import timedelta
    date = r"(?: на (сегодня|завтра|послезавтра))?"
    search = re.fullmatch(r"(?:(?:найди|покажи) (?:мои )?напоминани(?:е|я)|какие (?:у меня )?напоминания)"
                          +date+r"(?: про (.+))?",s.removesuffix("?"))
    exact = False
    if search:
        skill = "LIST_REMINDERS"
        day,phrase = search.groups()
    else:
        cancel = re.fullmatch(r"(?:отмени|удали|сними) напоминание"+date+r"(?: (про )?(.+))?",s)
        if not cancel:
            return None
        skill = "CANCEL_REMINDER"
        day,marker,phrase = cancel.groups()
        # A dropped preposition must not turn a full-title request into a broad search.
        exact = bool(phrase and not marker)
        if exact and (day or phrase.startswith("на ")):
            return Intent("DENY")
    if not day and not phrase:
        if search and (s.startswith("найди ") or "напоминание" in s):
            return Intent("DENY")
        return Intent(skill)
    if phrase is not None and (not 1<=len(phrase)<=120 or
            not re.fullmatch(r"[а-яa-z0-9]+(?:[ -][а-яa-z0-9]+)*",phrase) or
            re.search(r"\b(?:не|нет|ни|если|или|либо|кроме|все|всех|вместо|но|потом|затем|"
                      r"пример|цитата|сказа\w*|отмени|удали|сними|да|про|и)\b",phrase)):
        return Intent("DENY")
    if day:
        try:
            today = (datetime.fromtimestamp(now) if now is not None else datetime.now()).date()
            day = (today+timedelta(days=("сегодня","завтра","послезавтра").index(day))).isoformat()
        except (OverflowError,ValueError,OSError):
            return Intent("DENY")
    return Intent(skill,ReminderQuery(phrase or "",day or "",exact))


def temporal(s,now=None):
    if s in ("выключи таймер","удали таймер"):
        return Intent("CANCEL_TIMER","отмени таймер")
    if m:=re.fullmatch(r"(?:(?:поставь|установи|запусти|заведи) )?таймер на (.+)",s):
        seconds = duration(m[1])
        if seconds:
            return Intent("SET_TIMER",f"поставь таймер на {seconds} секунд")
        n = quantity(m[1])
        if n and n<=86400:
            return Intent("SET_TIMER",f"поставь таймер на {n}")
        return Intent("DENY")
    if s in ("покажи напоминания","что у меня по напоминаниям","есть ли у меня напоминания"):
        return Intent("LIST_REMINDERS")
    if re.fullmatch(r"(?:отмени|удали|сними) последнее напоминание",s):
        return Intent("CANCEL_REMINDER","latest")
    if query:=reminder_query(s,now):
        return query
    if m:=re.fullmatch(r"(?:напомни|создай напоминание|поставь напоминание) (.+)",s):
        instant = datetime.fromtimestamp(now) if now is not None else datetime.now()
        try:
            item = parse_reminder_datetime("напомни "+m[1],now=instant)
            if (not item.ok or len(item.reminder_text)>120 or
                    datetime.fromtimestamp(item.due_at_epoch)!=item.due_at):
                return Intent("DENY")
            return Intent("CREATE_REMINDER",f"@{int(item.due_at_epoch)} {item.reminder_text}")
        except (OverflowError,ValueError,OSError):
            return Intent("DENY")
    return None
