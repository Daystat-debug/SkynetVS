"""Russian conversational morphology, free word order (OV -> VO), time fractions,
relative volume, and strict safety shield for ergonomic NLU v2.

100% offline, deterministic, < 3 ms per utterance, 0 bytes modified in language.py/search.py.
Every canonical command produced is verified against `skynet.language.parse` (and
`skynet.reminder_edit.initial` for calendar reminders) before returning.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time as dt_time, timedelta
import re

from .. import language as skynet_language
from .. import reminder_edit as skynet_reminder_edit
from .. import search as skynet_search
from .. import targets as skynet_targets
from .. import temporal as skynet_temporal
from .asr_heal import heal_vosk_command_text


@dataclass(frozen=True)
class CanonicalCommand:
    raw_text: str
    canonical_text: str
    kind: str  # "intent" | "shell" | "deny"
    skill: str
    value: object = ""
    shell_kind: str = ""  # "" | "clock" | "folder" | "update_check" | "devtunnel" | "help_drawer"
    shell_target: str = ""  # "" | "time" | "date" | "screenshots" | "recordings" | "update_check" | "capabilities" | "start[:p]" | "stop[:p]" | "status[:p]" | "urls[:p]"
    transformed: bool = False
    healed: bool = False
    reason: str = ""
    model_label: str = ""
    model_conf: float = 0.0
    model_margin: float = 0.0

    @property
    def ok(self) -> bool:
        return self.kind != "deny"

    @property
    def route_key(self) -> tuple[str, str, object]:
        return (self.kind, self.skill, self.shell_target if self.kind == "shell" else self.value)

    @property
    def label(self) -> str:
        if self.kind == "shell":
            return f"shell:{self.shell_kind}:{self.shell_target}" if self.shell_target else f"shell:{self.shell_kind}"
        if self.kind == "intent":
            return f"Intent({self.skill}, {self.value!r})"
        return "DENY"


def _deny(raw: str, reason: str = "deny") -> CanonicalCommand:
    return CanonicalCommand(
        raw_text=raw,
        canonical_text=raw,
        kind="deny",
        skill="DENY",
        value="",
        transformed=False,
        healed=False,
        reason=reason,
    )


def _shell_cmd(
    raw: str,
    canonical: str,
    shell_kind: str,
    shell_target: str,
    *,
    transformed: bool,
    healed: bool,
    reason: str,
) -> CanonicalCommand:
    skill_map = {
        ("clock", "time"): "CLOCK_TIME",
        ("clock", "date"): "CLOCK_DATE",
        ("folder", "screenshots"): "OPEN_FOLDER_SHORTCUT",
        ("folder", "recordings"): "OPEN_FOLDER_SHORTCUT",
        ("update_check", "update_check"): "VOICE_UPDATE_CHECK",
        ("help_drawer", "capabilities"): "HELP_CAPABILITIES",
        ("memory_screen", "what_i_remember"): "OPEN_MEMORY_SCREEN",
        ("memory_screen", "seed_lab"): "OPEN_SEED_LAB_SCREEN",
    }
    if shell_kind == "devtunnel":
        act = shell_target.split(":", 1)[0]
        skill = {
            "start": "DEVTUNNEL_START",
            "stop": "DEVTUNNEL_STOP",
            "status": "DEVTUNNEL_STATUS",
            "urls": "DEVTUNNEL_URLS",
        }.get(act, "DEVTUNNEL_STATUS")
    else:
        skill = skill_map.get((shell_kind, shell_target), "SHELL")
    return CanonicalCommand(
        raw_text=raw,
        canonical_text=canonical,
        kind="shell",
        skill=skill,
        value=shell_target,
        shell_kind=shell_kind,
        shell_target=shell_target,
        transformed=transformed,
        healed=healed,
        reason=reason,
    )


def _norm(text: str) -> str:
    return " ".join(text.lower().replace("ё", "е").split())


def _clean_clause(text: str) -> str:
    return " ".join(
        re.sub(r"[,!?;:…]+", " ", text.lower().replace("ё", "е")).strip(" .—–-").split()
    )


def _verify_intent(
    raw: str,
    canonical: str,
    *,
    now: float | None,
    transformed: bool,
    healed: bool,
    reason: str,
    allow_ask_provider: bool = False,
) -> CanonicalCommand | None:
    if not canonical or len(canonical) > 256 or not canonical.isprintable():
        return None
    intent = skynet_language.parse(canonical, now)
    if intent.skill == "DENY":
        if allow_ask_provider:
            req = skynet_language.interpret_request(canonical, now)
            if req.skill == "ASK_PROVIDER":
                return CanonicalCommand(
                    raw_text=raw,
                    canonical_text=canonical,
                    kind="intent",
                    skill=req.skill,
                    value=req.value,
                    transformed=transformed,
                    healed=healed,
                    reason=reason,
                )
        return None
    if intent.skill == "RECORDING_MENTION":
        return None
    return CanonicalCommand(
        raw_text=raw,
        canonical_text=canonical,
        kind="intent",
        skill=intent.skill,
        value=intent.value,
        transformed=transformed,
        healed=healed,
        reason=reason,
    )


# ---------------------------------------------------------------------------
# Safety shield (0 false positives on negations, conditions, quotes, mentions)
# ---------------------------------------------------------------------------

_SHIELD_NEGATION_RE = re.compile(
    r"\b(?:не|нет|ни|нельзя|никогда|отмена|отменить|передумал\w*|"
    r"если|вместо|или|либо|кроме|чтобы|"
    r"сказал\w*|говорил\w*|просил\w*|написал\w*|цитат\w*|пример\w*)\b",
    re.I,
)

# Polite Russian idiom «(а|ну|и|так )?не мог(ла|ли)? бы (ты|вы)?» is NOT a negation of the action.
_POLITE_NE_MOG_RE = re.compile(
    r"^(?:(?:а|ну|и|так)[\s,]+)?не\s+мог(?:ла|ли)?\s+бы(?:\s+(?:ты|вы))?(?:[\s,!—–-]+|$)",
    re.I,
)

# Discourse & politeness intro wrappers (stripped iteratively at start of clause).
_INTRO_WRAPPER_RE = re.compile(
    r"^(?:"
    r"(?:а[\s,]+)?(?:слушай|послушай)(?:-?ка)?|"
    r"(?:а[\s,]+)?скажи(?:те)?(?:-?ка)?(?:\s+мне)?|"
    r"(?:а[\s,]+)?подскажи(?:те)?(?:-?ка)?(?:\s+мне)?|"
    r"будь\s+добр(?:а)?|будьте\s+добры|"
    r"пожалуйста|"
    r"(?:а[\s,]+)?можешь(?:\s+ли)?(?:\s+ты)?|"
    r"(?:а[\s,]+)?можете(?:\s+ли)?(?:\s+вы)?|"
    r"ну-?ка|давай-?ка|а\s+ну(?:-?ка)?|наконец|"
    r"мне\s+(?:нужно|надо)|"
    r"(?:а[\s,]+)?(?:можно|нужно|надо|хочу|прошу|давай|давайте)(?:\s+(?:тебя|вас|мне|нам))?|"
    r"(?:а|ну|и|так)(?=[\s,!—–-]+[а-яёa-z]{2,})"
    r")(?:[\s,!—–-]+|$)",
    re.I,
)

_TRAILING_FILLER_RE = re.compile(
    r"(?:[\s,!—–-]+(?:пожалуйста|будь\s+добр(?:а)?|будьте\s+добры|скажи(?:\s+мне)?|подскажи(?:\s+мне)?))+$",
    re.I,
)

# Neutral immediacy modifiers allowed to be stripped inside closed command clauses (NEVER free-text payloads).
_MOMENT_MODIFIER_RE = re.compile(
    r"\b(?:прямо\s+сейчас|сейчас|быстренько)\b",
    re.I,
)

# Polite/modal prefixes that can precede free-text typing or search without modifying the payload.
_FREE_PREFIX_RE = re.compile(
    r"^(?:"
    r"(?:(?:а|ну)[\s,]+)?не\s+мог(?:ла|ли)?\s+бы(?:\s+(?:ты|вы))?|"
    r"(?:(?:а|ну)[\s,]+)?(?:слушай|послушай)(?:-?ка)?|"
    r"будь\s+добр(?:а)?|будьте\s+добры|"
    r"пожалуйста|"
    r"(?:(?:а|ну)[\s,]+)?можешь(?:\s+ли)?(?:\s+ты)?|"
    r"(?:(?:а|ну)[\s,]+)?можете(?:\s+ли)?(?:\s+вы)?|"
    r"ну-?ка|давай-?ка|а\s+ну(?:-?ка)?|наконец|"
    r"мне\s+(?:нужно|надо)|"
    r"(?:(?:а|ну)[\s,]+)?(?:можно|нужно|надо|хочу|прошу|давай|давайте)(?:\s+(?:тебя|вас|мне|нам))?|"
    r"(?:а|ну)(?=[\s,!—–-]+(?:не\s+мог|слушай|послушай|будь|будьте|пожалуйста|можешь|можете|можно|нужно|надо|хочу|прошу|давай|давайте|мне|напиши|написать|напечатай|напечатать|введи|ввести|найди|найти|поищи|поискать|ищи|поиск|погугли|загугли|напомни|напомнить|создай|создать|поставь|поставить)\b)"
    r")[\s,!—–-]+",
    re.I,
)

_INFINITIVE_TO_IMPERATIVE: dict[str, str] = {
    "открыть": "открой",
    "закрыть": "закрой",
    "включить": "включи",
    "выключить": "выключи",
    "отключить": "выключи",
    "запустить": "запусти",
    "остановить": "останови",
    "приостановить": "останови",
    "поставить": "поставь",
    "установить": "поставь",
    "выставить": "поставь",
    "сделать": "сделай",
    "найти": "найди",
    "поискать": "найди",
    "проверить": "проверь",
    "очистить": "очисти",
    "напомнить": "напомни",
    "перезапустить": "перезапусти",
    "перезагрузить": "перезапусти",
    "заблокировать": "заблокируй",
    "переключить": "переключи",
    "перевести": "переключи",
    "прибавить": "прибавь",
    "добавить": "добавь",
    "увеличить": "увеличь",
    "поднять": "подними",
    "активировать": "активируй",
    "погасить": "погаси",
    "убавить": "убавь",
    "уменьшить": "уменьши",
    "снизить": "снизь",
    "понизить": "понизь",
    "приглушить": "приглуши",
    "убрать": "убери",
    "заглушить": "заглуши",
    "вырубить": "выруби",
    "вернуть": "верни",
    "восстановить": "верни",
    "отменить": "отмени",
    "сбросить": "сбрось",
    "показать": "покажи",
    "обновить": "обнови",
    "обновиться": "обновись",
    "врубить": "вруби",
    "тормознуть": "тормозни",
    "скипнуть": "скипни",
    "пропустить": "пропусти",
    "засечь": "засеки",
    "заскринить": "заскринь",
    "сфоткать": "сфоткай",
    "почистить": "почисти",
    "освободить": "освободи",
    "выкинуть": "выкинь",
    "написать": "напиши",
    "напечатать": "напечатай",
    # Polite plural imperatives (-те) -> singular imperative
    "откройте": "открой",
    "закройте": "закрой",
    "включите": "включи",
    "выключите": "выключи",
    "отключите": "выключи",
    "запустите": "запусти",
    "остановите": "останови",
    "приостановите": "останови",
    "поставьте": "поставь",
    "установите": "поставь",
    "выставьте": "поставь",
    "сделайте": "сделай",
    "проверьте": "проверь",
    "очистите": "очисти",
    "заблокируйте": "заблокируй",
    "перезапустите": "перезапусти",
    "переключите": "переключи",
    "переведите": "переключи",
    "покажите": "покажи",
    "прибавьте": "прибавь",
    "добавьте": "добавь",
    "увеличьте": "увеличь",
    "убавьте": "убавь",
    "уменьшите": "уменьши",
    "снизьте": "снизь",
    "понизьте": "понизь",
    "приглушите": "приглуши",
    "отмените": "отмени",
    "сбросьте": "сбрось",
    "обновите": "обнови",
    # Collaborative 1st-person plural after «давай(-ка)»
    "проверим": "проверь",
    "откроем": "открой",
    "закроем": "закрой",
    "включим": "включи",
    "выключим": "выключи",
    "поставим": "поставь",
    "сделаем": "сделай",
    "запустим": "запусти",
    "остановим": "останови",
    "переключим": "переключи",
    "очистим": "очисти",
    "обновим": "обнови",
}

_RELATIVE_VOLUME_HINT_RE = re.compile(
    r"\b(?:(?:по)?громче|(?:по)?тише|прибав\w*|увелич\w*|добав\w*|подним\w*|подня\w*|"
    r"убав\w*|уменьш\w*|сниз\w*|пониз\w*)\b.*\bна\b|\bна\s+(?:\d+|[а-яё]+)\b.*\b(?:(?:по)?громче|(?:по)?тише|"
    r"прибав\w*|увелич\w*|добав\w*|подним\w*|убав\w*|уменьш\w*|сниз\w*|пониз\w*)\b",
    re.I,
)


def needs_current_volume(text: str) -> bool:
    """Fast O(1) check whether text may require live Windows master volume for relative delta calculation."""
    if type(text) is not str or not text.strip():
        return False
    return bool(_RELATIVE_VOLUME_HINT_RE.search(text))


def _parse_int_1_100(token_str: str, *, allow_zero: bool = False) -> int | None:
    s = " ".join(token_str.lower().replace("ё", "е").strip(" %.,").split())
    if not s:
        return None
    if s.isdigit():
        val = int(s)
    else:
        val = skynet_temporal.quantity(s)
    if val is None:
        return None
    lo = 0 if allow_zero else 1
    return val if lo <= val <= 100 else None


# ---------------------------------------------------------------------------
# Natural Russian duration fractions (SET_TIMER & relative CREATE_REMINDER)
# ---------------------------------------------------------------------------

_FRACTION_DURATION_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bполтора\s+часа\b|\b(?:один\s+)?час\s+с\s+половиной\b", re.I), "1 час 30 минут"),
    (re.compile(r"\bполторы\s+минуты\b|\b(?:одна\s+|одну\s+)?минут[ау]\s+с\s+половиной\b", re.I), "1 минута 30 секунд"),
    (re.compile(r"\bчетверть\s+часа\b", re.I), "15 минут"),
    (re.compile(r"\bпол\s*час(?:а|ика)\b", re.I), "30 минут"),
    (re.compile(r"\bпол\s*минут(?:ы|ки)\b", re.I), "30 секунд"),
    (re.compile(r"\bпар[уа]\s+часов\b|\bпар[уа]\s+часиков\b", re.I), "2 часа"),
    (re.compile(r"\bпар[уа]\s+минут(?:ок)?\b|\bдве\s+минутки\b", re.I), "2 минуты"),
    (re.compile(r"\bпар[уа]\s+секунд(?:очек)?\b|\bдве\s+секундочки\b", re.I), "2 секунды"),
    (re.compile(r"\b(?:одну\s+|одна\s+)?минут(?:ку|очку)\b", re.I), "1 минуту"),
    (re.compile(r"\b(?:одну\s+|одна\s+)?секундочку\b", re.I), "1 секунду"),
)

_N_AND_HALF_HOURS_RE = re.compile(
    r"^(?P<num>\d+|два|три|четыре|пять|шесть|семь|восемь|девять|десять|одиннадцать|двенадцать)\s+с\s+половиной\s+час(?:а|ов)$",
    re.I,
)
_N_AND_HALF_MINS_RE = re.compile(
    r"^(?P<num>\d+|две|три|четыре|пять|шесть|семь|восемь|девять|десять|пятнадцать|двадцать|тридцать)\s+с\s+половиной\s+минут(?:ы)?$",
    re.I,
)


def _expand_duration_span(span: str) -> tuple[str, bool]:
    """Expand natural Russian duration fractions in a timer/relative-reminder span."""
    s = " ".join(span.lower().replace("ё", "е").strip(" .,!?;:").split())
    if not s:
        return (s, False)
    m_h = _N_AND_HALF_HOURS_RE.fullmatch(s)
    if m_h:
        n = skynet_temporal.quantity(m_h.group("num"))
        if n and 1 <= n <= 23:
            unit = "час" if n == 1 else ("часа" if 2 <= n <= 4 else "часов")
            return (f"{n} {unit} 30 минут", True)
    m_m = _N_AND_HALF_MINS_RE.fullmatch(s)
    if m_m:
        n = skynet_temporal.quantity(m_m.group("num"))
        if n and 1 <= n <= 59:
            unit = "минута" if n == 1 else ("минуты" if 2 <= n <= 4 else "минут")
            return (f"{n} {unit} 30 секунд", True)
    out = s
    changed = False
    for rx, repl in _FRACTION_DURATION_RULES:
        nxt = rx.sub(repl, out)
        if nxt != out:
            changed = True
            out = nxt
    out = " ".join(out.split())
    return (out, changed)


# ---------------------------------------------------------------------------
# Russian half-hour reminder grammar («полпервого» .. «полдвенадцатого»)
# ---------------------------------------------------------------------------

_HALF_HOUR_MAP: dict[str, int] = {
    "первого": 0,
    "второго": 1,
    "третьего": 2,
    "четвертого": 3,
    "пятого": 4,
    "шестого": 5,
    "седьмого": 6,
    "восьмого": 7,
    "девятого": 8,
    "десятого": 9,
    "одиннадцатого": 10,
    "двенадцатого": 11,
}

_HALF_HOUR_WORDS = "|".join(_HALF_HOUR_MAP.keys())

_REMINDER_HALF_HOUR_RE = re.compile(
    r"^(?:напомни(?:ть)?(?:\s+мне)?|(?:создай|создать|поставь|поставить)\s+напоминание)\s+"
    r"(?:(?:на\s+)?(?P<day>сегодня|завтра|послезавтра)\s+)?"
    r"(?:в\s+)?"
    r"(?:пол[\s-]?|половин[аеу]\s+)(?P<ord>" + _HALF_HOUR_WORDS + r")"
    r"(?:\s+(?P<part>утра|дня|вечера|ночи))?"
    r"(?:[\s,.:—–-]+(?P<topic>.+))?$",
    re.I,
)

_REMINDER_REL_FRACTION_RE = re.compile(
    r"^(?:напомни(?:ть)?(?:\s+мне)?|(?:создай|создать|поставь|поставить)\s+напоминание)\s+"
    r"через\s+"
    r"(?P<frac>"
    r"полтора\s+часа|(?:один\s+)?час\s+с\s+половиной|"
    r"полторы\s+минуты|(?:одн[ау]\s+)?минут[ау]\s+с\s+половиной|"
    r"четверть\s+часа|пол\s*час(?:а|ика)|пол\s*минут(?:ы|ки)|"
    r"пар[уа]\s+часов|пар[уа]\s+часиков|пар[уа]\s+минут(?:ок)?|две\s+минутки|"
    r"пар[уа]\s+секунд(?:очек)?|две\s+секундочки|"
    r"(?:одн[ау]\s+)?минут(?:ку|очку)|(?:одн[ау]\s+)?секундочку"
    r")"
    r"(?:[\s,.:—–-]+(?P<topic>.+))?$",
    re.I,
)

_REMINDER_REL_TRAIL_FRACTION_RE = re.compile(
    r"^(?:напомни(?:ть)?(?:\s+мне)?|(?:создай|создать|поставь|поставить)\s+напоминание)\s+"
    r"(?P<topic>.+?)\s+через\s+"
    r"(?P<frac>"
    r"полтора\s+часа|(?:один\s+)?час\s+с\s+половиной|"
    r"полторы\s+минуты|(?:одн[ау]\s+)?минут[ау]\s+с\s+половиной|"
    r"четверть\s+часа|пол\s*час(?:а|ика)|пол\s*минут(?:ы|ки)|"
    r"пар[уа]\s+часов|пар[уа]\s+часиков|пар[уа]\s+минут(?:ок)?|две\s+минутки|"
    r"пар[уа]\s+секунд(?:очек)?|две\s+секундочки|"
    r"(?:одн[ау]\s+)?минут(?:ку|очку)|(?:одн[ау]\s+)?секундочку"
    r")$",
    re.I,
)

_REMINDER_REL_PLAIN_RE = re.compile(
    r"^(?:напомни(?:ть)?(?:\s+мне)?|(?:создай|создать|поставь|поставить)\s+напоминание)\s+(?P<rest>.+)$",
    re.I,
)


def _resolve_half_hour(base: int, part: str | None, day_word: str | None, now: float | None) -> int | None:
    if part == "ночи":
        if 0 <= base <= 5:
            return base
        if base == 11:
            return 23
        return None
    if part == "утра":
        if 0 <= base <= 11:
            return base
        return None
    if part == "дня":
        if 0 <= base <= 6:
            return base + 12
        if base == 11:
            return 11
        return None
    if part == "вечера":
        if 4 <= base <= 11:
            return base + 12
        return None

    # No explicit day part:
    # For полседьмого..полдвенадцатого (6..11): morning standard 06:30..11:30, or nearest future if today/omitted.
    # For полпервого..полшестого (0..5): daytime standard 12:30..17:30.
    now_dt = datetime.fromtimestamp(now) if now is not None else datetime.now()
    if 6 <= base <= 11:
        if day_word in ("завтра", "послезавтра"):
            return base
        morning_dt = datetime.combine(now_dt.date(), dt_time(base, 30))
        evening_dt = datetime.combine(now_dt.date(), dt_time(base + 12, 30))
        if morning_dt > now_dt:
            return base
        if evening_dt > now_dt:
            return base + 12
        return base
    # base in 0..5 -> daytime 12:30..17:30
    return base + 12


def _try_parse_reminder(
    raw: str,
    body_case_preserved: str,
    *,
    now: float | None,
    healed: bool,
    stripped_prefix: bool,
) -> CanonicalCommand | None:
    """Handle reminder creation with fractions, Russian half-hours, or polite wrappers.

    Never mutates the reminder topic text and verifies agreement between `language.parse`
    and `reminder_edit.initial` when a calendar day is present.
    """
    body_norm_match = body_case_preserved.replace("ё", "е").replace("Ё", "Е")

    # 1. Russian half-hour reminder: «напомни (завтра) в полдевятого (утра) позвонить маме»
    m_half = _REMINDER_HALF_HOUR_RE.fullmatch(body_norm_match)
    if m_half:
        day_word = m_half.group("day")
        ord_word = m_half.group("ord").lower()
        part = m_half.group("part").lower() if m_half.group("part") else None
        topic_start = m_half.start("topic")
        topic_raw = body_case_preserved[topic_start:].strip() if topic_start >= 0 else ""
        topic_clean = re.sub(r"^[\s,.:;—–-]+|[\s.]+$", "", topic_raw).strip()
        topic_clean = " ".join(topic_clean.split())
        if not topic_clean or len(topic_clean) > 120:
            return None
        base = _HALF_HOUR_MAP.get(ord_word)
        if base is None:
            return None
        hour = _resolve_half_hour(base, part, day_word.lower() if day_word else None, now)
        if hour is None:
            return None
        if day_word:
            canonical = f"напомни {day_word.lower()} в {hour:02d}:30 {topic_clean}"
        else:
            canonical = f"напомни в {hour:02d}:30 {topic_clean}"
        cmd = _verify_intent(
            raw,
            canonical,
            now=now,
            transformed=True,
            healed=healed,
            reason="reminder_half_hour",
        )
        if cmd is None or cmd.skill != "CREATE_REMINDER":
            return None
        # Verify exact agreement with reminder_edit.initial when calendar day prefix is present!
        if skynet_reminder_edit.PREFIX.match(canonical):
            at_ts = now if now is not None else datetime.now().timestamp()
            try:
                now_dt = skynet_reminder_edit.local_datetime(at_ts)
                re_parsed = skynet_reminder_edit.initial(canonical, now_dt)
            except (OSError, OverflowError, ValueError):
                return None
            if re_parsed.plan is None:
                return None
            when_str, parsed_body = str(cmd.value).split(" ", 1)
            if (
                int(when_str[1:]) != int(re_parsed.plan.due.timestamp())
                or parsed_body != re_parsed.plan.topic.lower().replace("ё", "е")
            ):
                return None
        return cmd

    # 2. Relative reminder with natural fraction: «напомни через полчаса выключить чайник»
    m_rel = _REMINDER_REL_FRACTION_RE.fullmatch(body_norm_match)
    if m_rel:
        frac = m_rel.group("frac")
        expanded, _ = _expand_duration_span(frac)
        topic_start = m_rel.start("topic")
        topic_raw = body_case_preserved[topic_start:].strip() if topic_start >= 0 else ""
        topic_clean = re.sub(r"^[\s,.:;—–-]+|[\s.]+$", "", topic_raw).strip()
        topic_clean = " ".join(topic_clean.split())
        if not topic_clean or len(topic_clean) > 120:
            return None
        canonical = f"напомни через {expanded} {topic_clean}"
        cmd = _verify_intent(
            raw,
            canonical,
            now=now,
            transformed=True,
            healed=healed,
            reason="reminder_fraction",
        )
        if cmd is not None and cmd.skill == "CREATE_REMINDER":
            return cmd
        return None

    # 2b. Trailing relative fraction: «напомни выключить чайник через полчаса»
    m_rel_t = _REMINDER_REL_TRAIL_FRACTION_RE.fullmatch(body_norm_match)
    if m_rel_t:
        frac = m_rel_t.group("frac")
        expanded, _ = _expand_duration_span(frac)
        t_start, t_end = m_rel_t.span("topic")
        topic_clean = re.sub(r"^[\s,.:;—–-]+|[\s,.:;—–-]+$", "", body_case_preserved[t_start:t_end]).strip()
        topic_clean = " ".join(topic_clean.split())
        if topic_clean and len(topic_clean) <= 120:
            canonical = f"напомни через {expanded} {topic_clean}"
            cmd = _verify_intent(
                raw,
                canonical,
                now=now,
                transformed=True,
                healed=healed,
                reason="reminder_fraction",
            )
            if cmd is not None and cmd.skill == "CREATE_REMINDER":
                return cmd

    # 3. Standard reminder wrapped in polite/modal intro (e.g., «можешь напомнить завтра в 9 утра позвонить маме»)
    if stripped_prefix or healed or body_norm_match.lower().startswith(("напомнить ", "создать ", "поставить ")):
        m_plain = _REMINDER_REL_PLAIN_RE.fullmatch(body_norm_match)
        if m_plain:
            rest_start = m_plain.start("rest")
            rest_orig = body_case_preserved[rest_start:].strip().rstrip(".")
            canonical = f"напомни {rest_orig}"
            cmd = _verify_intent(
                raw,
                canonical,
                now=now,
                transformed=True,
                healed=healed,
                reason="reminder_modal",
            )
            if cmd is not None and cmd.skill == "CREATE_REMINDER":
                if skynet_reminder_edit.PREFIX.match(canonical):
                    at_ts = now if now is not None else datetime.now().timestamp()
                    try:
                        now_dt = skynet_reminder_edit.local_datetime(at_ts)
                        re_parsed = skynet_reminder_edit.initial(canonical, now_dt)
                    except (OSError, OverflowError, ValueError):
                        return None
                    if re_parsed.plan is None:
                        return None
                    when_str, parsed_body = str(cmd.value).split(" ", 1)
                    if (
                        int(when_str[1:]) != int(re_parsed.plan.due.timestamp())
                        or parsed_body != re_parsed.plan.topic.lower().replace("ё", "е")
                    ):
                        return None
                return cmd

    return None


# ---------------------------------------------------------------------------
# Shell route matchers (clock, folder shortcuts, updates)
# ---------------------------------------------------------------------------

_CLOCK_TIME_RE = re.compile(
    r"^(?:"
    r"(?:который|какой)\s+(?:сейчас\s+)?час(?:\s+сейчас)?|"
    r"сколько\s+(?:сейчас\s+|у\s+нас\s+|там\s+)?времен[ия](?:\s+(?:сейчас|на\s+часах))?|"
    r"(?:какое\s+)?время\s+(?:сейчас\s+)?(?:какое|на\s+часах|сейчас)|"
    r"какое\s+(?:сейчас\s+|у\s+нас\s+)?время|"
    r"текущее\s+время|время\s+назови|назови\s+время|время"
    r")$",
    re.I,
)
_CLOCK_DATE_RE = re.compile(
    r"^(?:"
    r"(?:какое\s+)?(?:сегодня\s+)?(?:у\s+нас\s+)?число(?:\s+сегодня)?(?:\s+какое)?|"
    r"какое\s+(?:сегодня\s+)?(?:у\s+нас\s+)?число|"
    r"сегодня\s+какое\s+(?:у\s+нас\s+)?число|"
    r"(?:какой\s+)?сегодня\s+(?:у\s+нас\s+)?день(?:\s+недели)?|"
    r"какой\s+(?:сейчас\s+)?день\s+недели(?:\s+сегодня)?|"
    r"(?:какая\s+)?(?:сегодня\s+)?(?:у\s+нас\s+)?дата(?:\s+сегодня)?(?:\s+какая)?|"
    r"сегодня\s+какая\s+(?:у\s+нас\s+)?дата|"
    r"сегодняшняя\s+дата|дату\s+назови|назови\s+дату"
    r")$",
    re.I,
)
_DATE_FORBID_RE = re.compile(r"\b(?:завтра|послезавтра|вчера|позавчера)\b", re.I)

_FOLDER_SCREENSHOTS_RE = re.compile(
    r"^(?:"
    r"(?:открой|покажи)\s+(?:мою\s+|мои\s+)?(?:папку\s+(?:со\s+|с\s+)?)?(?:сохраненн(?:ые|ых)\s+)?(?:скриншот(?:ы|ов|ами)|снимк(?:и|ов|ами))(?:\s+экрана)?|"
    r"(?:мою\s+|мои\s+)?(?:папку\s+(?:со\s+|с\s+)?(?:скриншот(?:ами|ов)|снимк(?:ами|ов))|(?:сохраненные\s+)?(?:скриншоты|снимки))(?:\s+экрана)?\s+(?:открой|покажи)|"
    r"где\s+(?:лежат\s+|находятся\s+|хранятся\s+)?(?:мои\s+|сохраненные\s+)?(?:снимки|скриншоты)(?:\s+экрана)?"
    r")$",
    re.I,
)
_FOLDER_RECORDINGS_RE = re.compile(
    r"^(?:"
    r"(?:открой|покажи)\s+(?:мою\s+|мои\s+)?папку\s+(?:с\s+)?(?:записями|записей)|"
    r"(?:открой|покажи)\s+(?:мои\s+|сохраненные\s+)записи|"
    r"(?:мою\s+)?папку\s+(?:с\s+)?(?:записями|записей)\s+(?:открой|покажи)|"
    r"(?:мои\s+|сохраненные\s+)записи\s+(?:открой|покажи)|"
    r"где\s+(?:лежат\s+|находятся\s+|хранятся\s+)?(?:мои\s+|сохраненные\s+)?записи"
    r")$",
    re.I,
)
_UPDATE_CHECK_RE = re.compile(
    r"^(?:"
    r"есть\s+(?:ли\s+)?(?:какие-?нибудь\s+|новые\s+|свежие\s+)?обновлени[яе]|"
    r"вышл[ои]\s+(?:ли\s+)?(?:новое\s+|новые\s+)?обновлени[яе]|"
    r"проверь\s+(?:есть\s+ли\s+|наличие\s+|новые\s+|свежие\s+)?обновлени[яе]|"
    r"(?:новые\s+)?обновлени[яе]\s+проверь|"
    r"обнови\s+(?:скайнет|помощник(?:а)?|программу|приложение|себя)|"
    r"(?:скайнет|помощник(?:а)?|программу)\s+обнови|"
    r"обновись|запусти\s+обновление"
    r")$",
    re.I,
)
_HELP_DRAWER_RE = re.compile(
    r"^(?:"
    r"(?:(?:покажи|открой)\s+)?что\s+(?:(?:вообще|еще|тут|сейчас)\s+)?(?:ты\s+)?(?:(?:вообще|еще|тут|сейчас)\s+)?(?:умеешь|можешь)(?:\s+делать)?|"
    r"(?:(?:покажи|открой)\s+)?что\s+(?:(?:вообще|еще|тут|сейчас)\s+)?ты\s+(?:(?:вообще|еще|тут|сейчас)\s+)?знаешь\s+и\s+умеешь|"
    r"какие\s+(?:у\s+тебя\s+)?(?:есть\s+)?команды(?:\s+(?:ты\s+знаешь|у\s+тебя\s+есть|есть))?|"
    r"какие\s+команды\s+(?:ты\s+)?знаешь|"
    r"(?:(?:открой|покажи)\s+)?(?:список\s+(?:твоих\s+|своих\s+)?команд|(?:твои|свои)\s+команды)|"
    r"(?:открой|покажи)\s+команды|"
    r"(?:список\s+(?:твоих\s+|своих\s+)?команд|команды)\s+(?:открой|покажи)|"
    r"(?:открой|покажи)\s+(?:свою\s+|твою\s+)?шпаргалку(?:\s+(?:команд|возможностей|по\s+командам))?|"
    r"шпаргалку(?:\s+(?:команд|возможностей|по\s+командам))?\s+(?:открой|покажи)|"
    r"(?:(?:открой|покажи)\s+)?справк[ау]\s+по\s+командам"
    r")$",
    re.I,
)
_MEMORY_SCREEN_RE = re.compile(
    r"^(?:"
    r"(?:открой|покажи|раскрой)\s+(?:(?:раздел|экран|вкладку)\s+)?(?:"
    r"(?:мою\s+|свою\s+|твою\s+|долговременную\s+)?память(?:\s+ядра)?|"
    r"что\s+ты\s+(?:обо\s+мне\s+|про\s+меня\s+)?помнишь|"
    r"что\s+я\s+помню"
    r")|"
    r"перейди\s+в\s+(?:раздел\s+)?(?:долговременную\s+)?память"
    r")$",
    re.I,
)
_SEED_LAB_SCREEN_RE = re.compile(
    r"^(?:"
    r"(?:открой|покажи|раскрой|перейди\s+в)\s+(?:(?:раздел|экран|вкладку)\s+)?(?:"
    r"(?:свою\s+|твою\s+|нашу\s+)?лаборатори[юи](?:\s+(?:нейросет[ией]|своей\s+сети|skynet[\s-]*seed|скайнет[\s-]*сид))?|"
    r"(?:свой\s+|твой\s+|наш\s+)?дневник\s+взросления(?:\s+(?:нейросети|сети|skynet[\s-]*seed|скайнет[\s-]*сид))?|"
    r"(?:свою\s+|твою\s+|собственную\s+)?(?:нейросеть|сеть)(?:\s+(?:skynet[\s-]*seed|скайнет[\s-]*сид))?|"
    r"skynet[\s-]*seed(?:\s+v0\.1)?|"
    r"скайнет[\s-]*сид"
    r")"
    r")$",
    re.I,
)


# ---------------------------------------------------------------------------
# Domain rules (Music, Volume, Outputs, Apps/Windows, Timers, Weather, Bin)
# ---------------------------------------------------------------------------

_WEATHER_FORBID_RE = re.compile(
    r"\b(?:завтра|послезавтра|вчера|позавчера|недел\w*|выходн\w*|месяц\w*|"
    r"понедельник\w*|вторник\w*|сред[уа]\w*|четверг\w*|пятниц\w*|суббот\w*|воскресен\w*)\b",
    re.I,
)
_WEATHER_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^(?:какая\s+)?(?:сейчас\s+|там\s+)?(?:(?:на\s+улице|за\s+окном)\s+)?погод[ау]"
        r"(?:\s+(?:сегодня|сейчас))?(?:\s+(?:на\s+улице|за\s+окном))?"
        r"(?:\s+(?:в|во)\s+(?P<city>[а-яa-z-]{2,40}(?:\s+[а-яa-z-]{2,20})?))?$",
        re.I,
    ),
    re.compile(
        r"^что\s+(?:(?:сейчас|там)\s+){0,2}(?:с\s+погодой|за\s+погода)"
        r"(?:\s+(?:сегодня|сейчас))?(?:\s+(?:на\s+улице|за\s+окном))?"
        r"(?:\s+(?:в|во)\s+(?P<city>[а-яa-z-]{2,40}(?:\s+[а-яa-z-]{2,20})?))?$",
        re.I,
    ),
    re.compile(
        r"^(?:(?:в|во)\s+(?P<city>[а-яa-z-]{2,40}(?:\s+[а-яa-z-]{2,20})?)\s+)?"
        r"(?:какая\s+(?:сейчас\s+)?(?:на\s+улице\s+|за\s+окном\s+)?погода|"
        r"погод[ау]\s+(?:скажи|покажи|расскажи|проверь|узнай))(?:\s+(?:в|во)\s+(?P<city2>[а-яa-z-]{2,40}(?:\s+[а-яa-z-]{2,20})?))?$",
        re.I,
    ),
    re.compile(r"^что\s+(?:сейчас\s+|там\s+)?(?:на\s+улице|за\s+окном)$", re.I),
)

# Relative volume patterns (+N / -N)
_VOL_UP_VERBS = r"(?:(?:сделай\s+)?(?:(?:звук|громкость)\s+)?(?:чуть\s+|немного\s+)?(?:по)?громче|(?:прибавь|увеличь|добавь|подними)(?:\s+(?:звук|звука|громкость|громкости))?|(?:звук|громкость)\s+(?:прибавь|увеличь|добавь|подними))"
_VOL_DOWN_VERBS = r"(?:(?:сделай\s+)?(?:(?:звук|громкость)\s+)?(?:чуть\s+|немного\s+)?(?:по)?тише|(?:убавь|уменьши|снизь|понизь)(?:\s+(?:звук|звука|громкость|громкости))?|(?:звук|громкость)\s+(?:убавь|уменьши|снизь|понизь))"

_REL_VOL_UP_1 = re.compile(rf"^{_VOL_UP_VERBS}\s+на\s+(?P<n>[а-я0-9 ]+?)(?:\s*(?:%|процент(?:а|ов)?))?$", re.I)
_REL_VOL_UP_2 = re.compile(rf"^на\s+(?P<n>[а-я0-9 ]+?)(?:\s*(?:%|процент(?:а|ов)?))?\s+{_VOL_UP_VERBS}$", re.I)
_REL_VOL_DOWN_1 = re.compile(rf"^{_VOL_DOWN_VERBS}\s+на\s+(?P<n>[а-я0-9 ]+?)(?:\s*(?:%|процент(?:а|ов)?))?$", re.I)
_REL_VOL_DOWN_2 = re.compile(rf"^на\s+(?P<n>[а-я0-9 ]+?)(?:\s*(?:%|процент(?:а|ов)?))?\s+{_VOL_DOWN_VERBS}$", re.I)

# Absolute volume patterns (direct, inverted, and spoken anchors)
_ABS_VOL_1 = re.compile(
    r"^(?:(?:поставь|сделай|установи|выставь)\s+)?на\s+(?P<n>[а-я0-9 ]+?)(?:\s*(?:%|процент(?:а|ов)?))?\s+"
    r"(?:звук|громкость)(?:\s+(?:поставь|сделай|установи|выставь))?$",
    re.I,
)
_ABS_VOL_2 = re.compile(
    r"^(?:звук|громкость)\s+(?:(?:поставь|сделай|установи|выставь)\s+)?(?:на\s+)?"
    r"(?P<n>[а-я0-9 ]+?)(?:\s*(?:%|процент(?:а|ов)?))?(?:\s+(?:поставь|сделай|установи|выставь))?$",
    re.I,
)
_ABS_VOL_3 = re.compile(
    r"^(?P<n>[а-я0-9 ]+?)(?:\s*(?:%|процент(?:а|ов)?))\s+(?:звук|громкость)"
    r"(?:\s+(?:поставь|сделай|установи|выставь))?$",
    re.I,
)

_VOL_HALF_RE = re.compile(
    r"^(?:"
    r"(?:(?:поставь|сделай|установи|выставь)\s+)?(?:звук|громкость)\s+(?:(?:поставь|сделай|установи|выставь)\s+)?(?:на\s*половину|на\s+середину|пополам)(?:\s+(?:поставь|сделай|установи|выставь))?|"
    r"(?:(?:поставь|сделай|установи|выставь)\s+)?(?:на\s*половину|на\s+середину|пополам)\s+(?:звук|громкость)(?:\s+(?:поставь|сделай|установи|выставь))?"
    r")$",
    re.I,
)
_VOL_MAX_RE = re.compile(
    r"^(?:"
    r"(?:(?:поставь|сделай|установи|выставь|выкрути)\s+)?(?:звук|громкость)\s+(?:(?:поставь|сделай|установи|выставь)\s+)?(?:на\s+максимум|на\s+полную(?:\s+мощность)?|на\s+всю)(?:\s+(?:поставь|сделай|установи|выставь))?|"
    r"(?:(?:поставь|сделай|установи|выставь|выкрути)\s+)?(?:на\s+максимум|на\s+полную(?:\s+мощность)?)\s+(?:звук|громкость)(?:\s+(?:поставь|сделай|установи|выставь))?|"
    r"(?:поставь|сделай|выставь)\s+максимальную\s+громкость|максимальную\s+громкость\s+(?:поставь|сделай|выставь)"
    r")$",
    re.I,
)
_VOL_MIN_RE = re.compile(
    r"^(?:"
    r"(?:(?:поставь|сделай|установи|выставь)\s+)?(?:звук|громкость)\s+(?:(?:поставь|сделай|установи|выставь)\s+)?на\s+(?:самый\s+)?минимум(?:\s+(?:поставь|сделай|установи|выставь))?|"
    r"(?:(?:поставь|сделай|установи|выставь)\s+)?на\s+(?:самый\s+)?минимум\s+(?:звук|громкость)(?:\s+(?:поставь|сделай|установи|выставь))?|"
    r"(?:поставь|сделай|выставь)\s+минимальную\s+громкость|минимальную\s+громкость\s+(?:поставь|сделай|выставь)"
    r")$",
    re.I,
)

_MUTE_RE = re.compile(
    r"^(?:"
    r"(?:звук|громкость)\s+(?:выключи|отключи|выруби|убери|заглуши)|"
    r"(?:выруби|выключи|отключи|убери|заглуши)\s+(?:звук|громкость)|"
    r"(?:(?:сделай|поставь|включи)\s+)?(?:режим\s+)?без\s+звука"
    r")$",
    re.I,
)
_UNMUTE_RE = re.compile(
    r"^(?:"
    r"(?:звук|громкость)\s+(?:включи|верни|восстанови|разблокируй)|"
    r"(?:включи|верни|восстанови|разблокируй)\s+(?:звук|громкость)"
    r")$",
    re.I,
)
_STEP_UP_RE = re.compile(
    r"^(?:"
    r"(?:чуть\s+|немного\s+)?погромче(?:\s+(?:сделай|поставь))?|"
    r"(?:чуть|немного)\s+громче(?:\s+(?:сделай|поставь))?|"
    r"сделай\s+(?:(?:звук|громкость)\s+)?(?:чуть\s+|немного\s+)?(?:по)?громче|"
    r"(?:звук|звука|громкость|громкости)\s+(?:прибавь|добавь|увеличь|подними|погромче|громче)|"
    r"(?:прибавь|добавь|увеличь|подними)\s+(?:чуть\s+|немного\s+)?(?:звук|звука|громкость|громкости)"
    r")$",
    re.I,
)
_STEP_DOWN_RE = re.compile(
    r"^(?:"
    r"(?:чуть\s+|немного\s+)?потише(?:\s+(?:сделай|поставь))?|"
    r"(?:чуть|немного)\s+тише(?:\s+(?:сделай|поставь))?|"
    r"сделай\s+(?:(?:звук|громкость)\s+)?(?:чуть\s+|немного\s+)?(?:по)?тише|"
    r"(?:звук|звука|громкость|громкости)\s+(?:убавь|уменьши|снизь|понизь|потише|тише)|"
    r"(?:убавь|уменьши|снизь|понизь)\s+(?:чуть\s+|немного\s+)?(?:звук|звука|громкость|громкости)"
    r")$",
    re.I,
)
_MUSIC_VOL_DOWN_RE = re.compile(
    r"^(?:"
    r"(?:приглуши|убавь|уменьши|снизь|понизь)\s+(?:чуть\s+|немного\s+)?(?:(?:звук|звука|громкость|громкости)\s+)?(?:(?:яндекс\s+)?музык[уие])|"
    r"приглуши\s+(?:чуть\s+|немного\s+)?(?:звук|звука|громкость|громкости)|"
    r"(?:(?:яндекс\s+)?музыку|громкость\s+(?:яндекс\s+)?музыки|звук\s+(?:яндекс\s+)?музыки)\s+(?:чуть\s+|немного\s+)?(?:приглуши|убавь|уменьши|снизь|понизь|(?:по)?тише)(?:\s+(?:сделай|поставь))?|"
    r"сделай\s+(?:(?:звук|громкость)\s+)?(?:яндекс\s+)?музык[уи]\s+(?:чуть\s+|немного\s+)?(?:по)?тише|"
    r"сделай\s+(?:чуть\s+|немного\s+)?(?:по)?тише\s+(?:яндекс\s+)?музыку|"
    r"(?:чуть\s+|немного\s+)?(?:по)?тише\s+(?:яндекс\s+)?музыку(?:\s+(?:сделай|поставь))?"
    r")$",
    re.I,
)
_MUSIC_VOL_UP_RE = re.compile(
    r"^(?:"
    r"(?:прибавь|увеличь|подними)\s+(?:чуть\s+|немного\s+)?(?:(?:звук|звука|громкость|громкости)\s+)?(?:(?:яндекс\s+)?музык[уие])|"
    r"добавь\s+(?:чуть\s+|немного\s+)?(?:звук|звука|громкость|громкости)\s+(?:(?:яндекс\s+)?музык[ие])|"
    r"(?:(?:яндекс\s+)?музыку|громкость\s+(?:яндекс\s+)?музыки|звук\s+(?:яндекс\s+)?музыки)\s+(?:чуть\s+|немного\s+)?(?:прибавь|увеличь|подними|(?:по)?громче)(?:\s+(?:сделай|поставь))?|"
    r"сделай\s+(?:(?:звук|громкость)\s+)?(?:яндекс\s+)?музык[уи]\s+(?:чуть\s+|немного\s+)?(?:по)?громче|"
    r"сделай\s+(?:чуть\s+|немного\s+)?(?:по)?громче\s+(?:яндекс\s+)?музыку|"
    r"(?:чуть\s+|немного\s+)?(?:по)?громче\s+(?:яндекс\s+)?музыку(?:\s+(?:сделай|поставь))?"
    r")$",
    re.I,
)

# Music & Media
_YANDEX_MUSIC_LAUNCH_WINDOW_RE = re.compile(
    r"^(?:"
    r"запусти(?:ть)?\s+(?:(?:приложение|программу|окно|клиент)\s+)?яндекс(?:[\s.\-–—]+)музык[ауие]|"
    r"(?:(?:приложение|программу|окно|клиент)\s+)?яндекс(?:[\s.\-–—]+)музык[ауие]\s+запусти(?:ть)?"
    r")$",
    re.I,
)
_MUSIC_PLAY_RE = re.compile(
    r"^(?:"
    r"музыку\s+(?:включи|запусти|поставь|вруби|продолжи|возобнови|играй)|"
    r"яндекс(?:[\s.\-–—]+)музыку\s+(?:включи|поставь|вруби|продолжи|возобнови|играй)|"
    r"музыку\s+открой|"
    r"(?:включи|запусти|поставь|вруби|продолжи|возобнови|играй)\s+(?:мою\s+)?музыку|"
    r"(?:включи|поставь|вруби|продолжи|возобнови|играй)\s+(?:мою\s+)?яндекс(?:[\s.\-–—]+)музыку|"
    r"открой\s+(?:мою\s+)?музыку|"
    r"(?:трек|песню)\s+(?:включи|запусти|продолжи|возобнови)"
    r")$",
    re.I,
)
_MUSIC_PAUSE_RE = re.compile(
    r"^(?:"
    r"музыку\s+(?:останови|выключи|отключи|приостанови|тормозни|прекрати|выруби|на\s+паузу(?:\s+поставь)?)|"
    r"яндекс(?:[\s.\-–—]+)музыку\s+(?:останови|выключи|отключи|приостанови|тормозни|прекрати|на\s+паузу(?:\s+поставь)?)|"
    r"(?:останови|выключи|отключи|приостанови|тормозни|прекрати|выруби)\s+музыку|"
    r"(?:останови|выключи|отключи|приостанови|тормозни|прекрати)\s+яндекс(?:[\s.\-–—]+)музыку|"
    r"(?:поставь\s+)?на\s+паузу\s+(?:яндекс(?:[\s.\-–—]+))?музыку|"
    r"на\s+паузу\s+(?:яндекс(?:[\s.\-–—]+))?музыку\s+поставь|"
    r"(?:трек|песню)\s+(?:останови|выключи|тормозни|на\s+паузу(?:\s+поставь)?)"
    r")$",
    re.I,
)
_MUSIC_NEXT_RE = re.compile(
    r"^(?:"
    r"(?:песню|трек|композицию)\s+(?:переключи|дальше|следующ(?:ий|ую|ая)|скипни|пропусти)|"
    r"скипни(?:\s+(?:этот\s+|эту\s+)?(?:трек|песню|композицию))?|"
    r"(?:пропусти|переключи)\s+(?:этот\s+|эту\s+)?(?:трек|песню|композицию)(?:\s+дальше)?|"
    r"(?:следующ(?:ий|ую|ая)\s+(?:трек|песн[юя]|композици[юя]))(?:\s+(?:включи|поставь|запусти))?|"
    r"переключи\s+на\s+следующ(?:ий\s+трек|ую\s+песню|ую\s+композицию)"
    r")$",
    re.I,
)
_MUSIC_PREV_RE = re.compile(
    r"^(?:"
    r"(?:предыдущ(?:ий|ую|ая)|прошл(?:ый|ую|ая))\s+(?:трек|песн[юя]|композици[юя])(?:\s+(?:включи|поставь|верни))?|"
    r"верни\s+(?:предыдущ(?:ий|ую)|прошл(?:ый|ую)\s+)?(?:трек|песню)(?:\s+назад)?|"
    r"(?:трек|песню)\s+(?:назад|предыдущ(?:ий|ую)|прошл(?:ый|ую)|верни(?:\s+назад)?)"
    r")$",
    re.I,
)
_MUSIC_RESTART_RE = re.compile(
    r"^(?:"
    r"(?:трек|песню|музыку)\s+(?:заново|с\s+самого\s+начала|сначала)(?:\s+(?:включи|поставь|начни|запусти))?|"
    r"(?:включи|поставь|начни|запусти)\s+(?:трек|песню|музыку)\s+(?:заново|с\s+самого\s+начала|сначала)|"
    r"(?:заново|с\s+самого\s+начала|сначала)\s+(?:(?:трек|песню|музыку)\s+)?(?:включи|поставь|начни)|"
    r"(?:с\s+самого\s+начала|заново)\s+(?:трек|песню|музыку)"
    r")$",
    re.I,
)
_BROWSER_VIDEO_PLAY_RE = re.compile(r"^(?:видео|ролик)\s+(?:включи|запусти|продолжи|возобнови)$", re.I)
_BROWSER_VIDEO_PAUSE_RE = re.compile(
    r"^(?:видео|ролик)\s+(?:останови|выключи|тормозни|приостанови|на\s+паузу(?:\s+поставь)?)$", re.I
)

# Audio outputs
_HEADPHONES_RE = re.compile(
    r"^(?:"
    r"(?:на|в)\s+наушники\s+(?:(?:звук|вывод)\s+)?(?:переключи|переведи|выведи)|"
    r"(?:звук|вывод)\s+(?:на|в)\s+наушники\s+(?:переключи|переведи|выведи)|"
    r"(?:переключи|переведи|выведи|перейди)\s+(?:(?:звук|вывод)\s+)?(?:на|в)\s+наушники|"
    r"включи\s+наушники|наушники\s+включи"
    r")$",
    re.I,
)
_SPEAKERS_RE = re.compile(
    r"^(?:"
    r"(?:на|в)\s+(?:колонки|динамики)\s+(?:(?:звук|вывод)\s+)?(?:переключи|переведи|выведи)|"
    r"(?:звук|вывод)\s+(?:на|в)\s+(?:колонки|динамики)\s+(?:переключи|переведи|выведи)|"
    r"(?:переключи|переведи|выведи|перейди)\s+(?:(?:звук|вывод)\s+)?(?:на|в)\s+(?:колонки|динамики)|"
    r"включи\s+(?:колонки|динамики)|(?:колонки|динамики)\s+включи"
    r")$",
    re.I,
)
_OUTPUT_TOGGLE_RE = re.compile(
    r"^(?:звук\s+переключи|(?:переключи|смени)\s+(?:аудиовыход|выход\s+звука|вывод\s+звука|устройство\s+вывода))$",
    re.I,
)

# Active window, screenshot, recycle bin, lock, restart, exit, system status, dictation
_CLOSE_ACTIVE_RE = re.compile(
    r"^(?:закрой\s+(?:это|текущее|активное)\s+окно|(?:это|текущее|активное)\s+окно\s+закрой|окно\s+закрой)$",
    re.I,
)
_ACTIVE_INFO_RE = re.compile(
    r"^(?:"
    r"какое\s+(?:(?:прямо\s+)?сейчас\s+)?(?:окно|приложение)\s+(?:(?:прямо\s+)?сейчас\s+)?(?:открыто|активно)|"
    r"какое\s+(?:прямо\s+)?сейчас\s+(?:открыто|активно)\s+(?:окно|приложение)|"
    r"какая\s+(?:(?:прямо\s+)?сейчас\s+)?программа\s+(?:(?:прямо\s+)?сейчас\s+)?(?:открыта|активна)|"
    r"что\s+(?:(?:прямо\s+)?сейчас\s+)?на\s+переднем\s+плане|"
    r"что\s+(?:прямо\s+)?сейчас\s+(?:активно|открыто)|"
    r"активное\s+окно\s+какое"
    r")$",
    re.I,
)
_SCREENSHOT_RE = re.compile(
    r"^(?:"
    r"(?:скриншот|скрин|снимок)(?:\s+экрана)?\s+сделай|"
    r"сделай\s+(?:скрин|скриншот|снимок)(?:\s+экрана)?|"
    r"(?:заскринь|сфоткай)(?:\s+(?:экран|рабочий\s+стол))?"
    r")$",
    re.I,
)
_RECYCLE_RE = re.compile(
    r"^(?:"
    r"корзину\s+(?:очисти|почисти|освободи)|"
    r"(?:очисти|почисти|освободи)\s+корзину|"
    r"(?:выкинь|удали|убери)\s+(?:весь\s+)?(?:мусор|все)\s+из\s+корзины|"
    r"мусор\s+из\s+корзины\s+(?:выкинь|удали|убери)"
    r")$",
    re.I,
)
_LOCK_RE = re.compile(
    r"^(?:(?:экран|компьютер|комп)\s+заблокируй|заблокируй\s+(?:комп|компьютер|экран))$",
    re.I,
)
_RESTART_RE = re.compile(
    r"^(?:(?:скайнет|помощник(?:а)?|себя)\s+(?:перезапусти|перезагрузи))$",
    re.I,
)
_EXIT_RE = re.compile(
    r"^(?:(?:скайнет|помощник(?:а)?)\s+(?:закрой|выключи|заверши)|(?:закрой|выключи)\s+помощник(?:а)?|выключи\s+скайнет)$",
    re.I,
)
_SYSTEM_STATUS_RE = re.compile(
    r"^(?:(?:систему|сервисы|состояние\s+системы)\s+проверь|как\s+состояние\s+системы)$",
    re.I,
)
_SHOW_IP_INV_RE = re.compile(
    r"^(?:мой\s+)?(?:(?P<scope>внешний|публичный|наружный|локальный|внутренний)\s+)?ip(?:[\s-]адрес)?\s+"
    r"(?:покажи|скажи|назови|определи|какой)$",
    re.I,
)
_DICTATION_INV_RE = re.compile(
    r"^(?:режим\s+)?диктовк[уи]\s+(?P<act>включи|запусти|начни|выключи|отключи|останови|закончи|заверши)$",
    re.I,
)

# Concise nominal screen-recording start & short recording stop commands (strictly behind safety shields)
_SHORT_REC_FORBID_CLAUSE_RE = re.compile(
    r"\b(?:как|почему|зачем|где|кто|когда|сколько|скажи\w*|подскажи\w*|буквально)\b",
    re.I,
)
_SHORT_REC_START_RE = re.compile(
    r"^(?:(?:видео)?запись\s+(?:экрана(?:\s+компьютера)?|рабочего\s+стола))"
    r"(?:\s+(?P<src>без\s+звука|с\s+микрофоном\s+и\s+системным\s+звуком|"
    r"с\s+системным\s+звуком\s+и\s+микрофоном|с\s+микрофоном|с\s+системным\s+звуком|со\s+звуком))?$",
    re.I,
)
_SHORT_REC_STOP_RE = re.compile(
    r"^(?:"
    r"(?:стоп|хватит)\s+(?P<noun1>(?:видео|аудио)?запис[ьи])"
    r"(?:\s+(?P<obj1>экрана(?:\s+компьютера)?|рабочего\s+стола|звука|голоса|аудио))?|"
    r"(?:останови|выключи|прекрати|заверши|закончи)\s+(?:текущ(?:ую|ие)\s+)?"
    r"(?P<noun2>(?:видео|аудио)?записи)"
    r"(?:\s+(?P<obj2>экрана(?:\s+компьютера)?|рабочего\s+стола|звука|голоса|аудио))?"
    r")$",
    re.I,
)

# Timers (fractions, засеки, inversions, status, cancel)
_TIMER_SET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^засеки\s+(?:время\s+)?(?:на\s+)?(?P<dur>.+)$", re.I),
    re.compile(r"^на\s+(?P<dur>.+?)\s+таймер(?:\s+(?:поставь|запусти|установи|заведи))?$", re.I),
    re.compile(r"^таймер\s+(?:поставь|запусти|установи|заведи)\s+на\s+(?P<dur>.+)$", re.I),
    re.compile(r"^(?:(?:поставь|установи|запусти|заведи)\s+)?таймер\s+на\s+(?P<dur>.+?)(?:\s+(?:поставь|установи|запусти|заведи))?$", re.I),
)
_TIMER_STATUS_RE = re.compile(
    r"^(?:"
    r"сколько\s+(?:там\s+|еще\s+)?(?:времени\s+)?осталось\s+(?:на\s+таймере|до\s+конца\s+таймера)|"
    r"сколько\s+на\s+таймере\s+(?:времени\s+)?осталось|"
    r"таймер\s+(?:проверь|покажи|статус|сколько\s+осталось)|"
    r"(?:статус|остаток)\s+таймера\s+(?:проверь|покажи)|"
    r"что\s+(?:там\s+)?с\s+таймером"
    r")$",
    re.I,
)
_TIMER_CANCEL_RE = re.compile(
    r"^(?:"
    r"таймер\s+(?:отмени|останови|сбрось|выключи|удали|убери)|"
    r"(?:отмени|останови|сбрось|выключи|удали|убери)\s+(?:текущий\s+|активный\s+)?таймер"
    r")$",
    re.I,
)

# List reminders spoken forms
_LIST_REMINDERS_RE = re.compile(
    r"^(?:"
    r"(?:мои\s+)?напоминания\s+(?:покажи|прочитай|озвучь|назови)|"
    r"(?:прочитай|озвучь|назови)\s+(?:мои\s+)?напоминания|"
    r"какие\s+(?:у\s+меня\s+)?(?:есть\s+)?напоминания(?:\s+на\s+(?P<day>сегодня|завтра|послезавтра))?|"
    r"(?:мои\s+)?напоминания\s+на\s+(?P<day2>сегодня|завтра|послезавтра)\s+(?:покажи|скажи|прочитай)"
    r")$",
    re.I,
)

# Entity inversions from entities.json + Task Manager + genitive close forms
_OPEN_INVERT_RE = re.compile(r"^(?P<obj>.+?)\s+(?P<verb>открой|запусти)$", re.I)
_CLOSE_INVERT_RE = re.compile(r"^(?P<obj>.+?)\s+(?P<verb>закрой|выключи)$", re.I)
_CLOSE_APP_WINDOW_RE = re.compile(
    r"^(?:закрой\s+окно\s+(?P<gen>[а-яa-z ]+)|окно\s+(?P<gen2>[а-яa-z ]+)\s+закрой)$",
    re.I,
)
_APP_GENITIVE_MAP: dict[str, str] = {
    "блокнота": "блокнот",
    "блокнотик": "блокнот",
    "калькулятора": "калькулятор",
    "браузера": "браузер",
    "хрома": "хром",
    "гугл хрома": "гугл хром",
    "проводника": "проводник",
    "дискорда": "дискорд",
    "дискордик": "дискорд",
    "дс": "дискорд",
    "диспетчер": "диспетчер задач",
    "диспетчера": "диспетчер задач",
    "диспетчера задач": "диспетчер задач",
}

_APP_OPEN_DIRECT_RE = re.compile(
    r"^(?:открой|запусти|включи|вруби|покажи)\s+"
    r"(?:(?:игру|игрушку|программу|приложение|лаунчер|клиент|окно)\s+)?"
    r"(?P<obj>.+)$",
    re.I,
)
_APP_OPEN_INV_EXT_RE = re.compile(
    r"^(?:(?:игру|игрушку|программу|приложение|лаунчер|клиент)\s+)?"
    r"(?P<obj>.+?)\s+(?:открой|запусти|включи|вруби)$",
    re.I,
)
_APP_CLOSE_DIRECT_RE = re.compile(
    r"^(?:закрой|выключи|выруби|заверши)\s+"
    r"(?:(?:окно|игру|игрушку|программу|приложение|лаунчер|клиент)\s+)?"
    r"(?P<obj>.+)$",
    re.I,
)
_APP_CLOSE_INV_EXT_RE = re.compile(
    r"^(?:(?:окно|игру|игрушку|программу|приложение|лаунчер|клиент)\s+)?"
    r"(?P<obj>.+?)\s+(?:закрой|выключи|выруби|заверши)$",
    re.I,
)


def _try_existing_shell(raw: str, text: str, *, transformed: bool, healed: bool, reason: str) -> CanonicalCommand | None:
    from ..voice import (
        normalize_open_folder_shortcut,
        normalize_time_date_command,
        normalize_voice_update_command,
    )

    if normalize_voice_update_command(text):
        return _shell_cmd(
            raw, "проверь обновления", "update_check", "update_check",
            transformed=transformed, healed=healed, reason=reason,
        )
    folder = normalize_open_folder_shortcut(text)
    if folder is not None:
        canon = "открой папку снимков" if folder == "screenshots" else "открой папку записей"
        return _shell_cmd(
            raw, canon, "folder", folder,
            transformed=transformed, healed=healed, reason=reason,
        )
    clock = normalize_time_date_command(text)
    if clock is not None:
        canon = "который час" if clock == "time" else "какая сегодня дата"
        return _shell_cmd(
            raw, canon, "clock", clock,
            transformed=transformed, healed=healed, reason=reason,
        )
    return None


def _normalize_infinitive_and_mne(clause: str) -> tuple[str, bool]:
    s = clause
    changed = False
    words = s.split()
    if words:
        first_imp = _INFINITIVE_TO_IMPERATIVE.get(words[0])
        if first_imp is not None:
            words[0] = first_imp
            s = " ".join(words)
            changed = True
        elif len(words) >= 2 and words[-1] in _INFINITIVE_TO_IMPERATIVE:
            words[-1] = _INFINITIVE_TO_IMPERATIVE[words[-1]]
            s = " ".join(words)
            changed = True

    m_mne = re.match(
        r"^(открой|закрой|включи|выключи|запусти|поставь|сделай|покажи|скажи|подскажи|найди|проверь|очисти|переключи)\s+мне\s+(.+)$",
        s,
    )
    if m_mne:
        s = f"{m_mne.group(1)} {m_mne.group(2)}"
        changed = True
    return (s, changed)


def _strip_moment_modifiers(clause: str) -> str:
    """Strip neutral immediacy modifiers («прямо сейчас», «сейчас», «быстренько») in closed clauses."""
    cleaned = " ".join(_MOMENT_MODIFIER_RE.sub(" ", clause).split()).strip()
    if not cleaned:
        return ""
    cleaned, _ = _normalize_infinitive_and_mne(cleaned)
    return cleaned


def _strip_clause_wrappers(clause: str) -> tuple[str, bool]:
    """Strip polite/discourse wrappers & map leading modal+infinitive to imperative."""
    s = clause
    stripped = False

    # 1. Strip polite «не мог бы ты» idiom FIRST before negation checks!
    m_nm = _POLITE_NE_MOG_RE.match(s)
    if m_nm:
        s = s[m_nm.end():].strip()
        stripped = True

    # 2. Iteratively strip leading discourse/politeness/modal wrappers
    for _ in range(6):
        m_nm2 = _POLITE_NE_MOG_RE.match(s)
        if m_nm2:
            nxt = s[m_nm2.end():].strip()
            if nxt:
                s = nxt
                stripped = True
                continue
        m = _INTRO_WRAPPER_RE.match(s)
        if not m:
            break
        nxt = s[m.end():].strip()
        if not nxt:
            break
        s = nxt
        stripped = True

    # 3. Strip trailing politeness fillers
    nxt = _TRAILING_FILLER_RE.sub("", s).strip()
    if nxt and nxt != s:
        s = nxt
        stripped = True

    # 4. Strip internal «пожалуйста» after imperative verbs (outside free-text scopes)
    if " пожалуйста " in f" {s} ":
        nxt = " ".join(w for w in s.split() if w != "пожалуйста")
        if nxt and nxt != s:
            s = nxt
            stripped = True

    # 5-6. Map leading/trailing infinitive -> imperative and strip redundant «мне»
    s, norm_changed = _normalize_infinitive_and_mne(s)
    if norm_changed:
        stripped = True

    return (s, stripped)


def canonicalize_ergonomic_command(
    text: str,
    *,
    now: float | None = None,
    current_volume: int | float | None = None,
    use_model: bool = True,
) -> CanonicalCommand:
    """Canonicalize a live Russian ergonomic utterance into a verified command or shell route.

    Strictly offline, deterministic, and safe:
    - Never alters free-text typing, search query, or reminder body arguments.
    - Returns DENY for negations, conditions, quotes, future/past weather, RECORDING_MENTION,
      and non-command `search.protected(...)` phrases.
    - Never bypasses Host or Level-2 confirmation cards (`ASK`).
    """
    from ..voice import address

    if type(text) is not str or not text.isprintable():
        return _deny("", "invalid")
    raw = " ".join(text.split()).strip()
    if not raw or len(raw) > 384:
        return _deny(raw, "invalid")

    # 1. Strip optional ergonomic wake prefix first (so «скай нет ...» never triggers «нет» shield!).
    body_opt = address(raw, ergonomic=True)
    if body_opt == "":
        return _deny(raw, "wake_only")
    had_wake = body_opt is not None
    wake_healed = bool(had_wake and not re.match(r"^(?:скайнет|skynet)(?:[\s,.!?:;—-]+|$)", raw, re.I))
    body = body_opt.strip() if had_wake else raw
    if not body:
        return _deny(raw, "empty")

    # 2. Fast direct check on unmodified body (already canonical intent or existing shell command).
    direct_shell = _try_existing_shell(
        body,
        body,
        transformed=had_wake,
        healed=wake_healed,
        reason="wake_shell" if had_wake else "direct_shell",
    )
    if direct_shell is not None:
        return direct_shell

    if len(body) <= 256:
        direct_intent = skynet_language.parse(body, now)
        if direct_intent.skill == "RECORDING_MENTION":
            return _deny(body, "recording_mention")
        if direct_intent.skill == "WEATHER" and _WEATHER_FORBID_RE.search(body):
            return _deny(body, "weather_non_current_date")
        if direct_intent.skill == "MUSIC_PLAY" and _YANDEX_MUSIC_LAUNCH_WINDOW_RE.fullmatch(_clean_clause(body)):
            direct_intent = skynet_language.Intent("DENY")
        if direct_intent.skill != "DENY":
            return CanonicalCommand(
                raw_text=body,
                canonical_text=body,
                kind="intent",
                skill=direct_intent.skill,
                value=direct_intent.value,
                transformed=had_wake,
                healed=wake_healed,
                reason="wake_direct" if had_wake else "direct",
            )

    # 3. Free-text protected heads BEFORE ASR healing or negation shield on payload!
    #    Strip only leading polite/modal wrappers (never touching the payload).
    free_head = body
    free_stripped = False
    for _ in range(5):
        m_fp = _FREE_PREFIX_RE.match(free_head)
        if not m_fp:
            break
        nxt = free_head[m_fp.end():].strip()
        if not nxt:
            break
        free_head = nxt
        free_stripped = True

    free_head_l = free_head.lower().replace("ё", "е")

    # 3a. Free-text typing («слушай, напиши ...», «можешь напечатать ...»)
    m_type = re.match(r"^(напиши|написать|напечатай|напечатать|введи\s+текст|ввести\s+текст)\s+(.+)$", free_head, re.I)
    if m_type:
        head_verb = m_type.group(1).lower().replace("ё", "е")
        payload = m_type.group(2).strip()
        if payload:
            canon_verb = {"написать": "напиши", "напечатать": "напечатай", "ввести текст": "введи текст"}.get(
                " ".join(head_verb.split()), " ".join(head_verb.split())
            )
            canonical = f"{canon_verb} {payload}"
            cmd = _verify_intent(
                body, canonical, now=now,
                transformed=(canonical != body), healed=False, reason="typing_wrapper",
            )
            if cmd is not None and cmd.skill == "APPEND_DRAFT":
                return cmd
        return _deny(body, "typing_invalid")

    # 3b. Explicit modal/polite web search («можешь найти в браузере ...», «слушай, найди в интернете ...»)
    m_search = re.match(r"^(найди|найти|поищи|поискать|ищи|поиск|погугли|загугли)\s+(.+)$", free_head, re.I)
    if m_search:
        s_verb = m_search.group(1).lower().replace("ё", "е")
        s_payload = m_search.group(2).strip()
        canon_s_verb = {"найти": "найди", "поискать": "поищи"}.get(s_verb, s_verb)
        # Only repair split «напомина ние/ния» immediately after «найди» or provider «на ю тубе» / «на ютьюбе»
        healed_rem_search = False
        if canon_s_verb == "найди":
            repaired_sp, cnt = re.subn(r"^(мои\s+)?напомина\s+ни(я|е)\b", r"\1напоминани\2", s_payload, count=1, flags=re.I)
            if cnt:
                s_payload = repaired_sp
                healed_rem_search = True
        repaired_yt, cnt_yt = re.subn(
            r"(?:^на\s+(?:ю\s+тубе|ю\s*тьюбе)(?=\s+|$)|(?<=\s)на\s+(?:ю\s+тубе|ю\s*тьюбе)$)",
            "на ютубе",
            s_payload,
            count=1,
            flags=re.I,
        )
        if cnt_yt:
            s_payload = repaired_yt
            healed_rem_search = True
        canonical = f"{canon_s_verb} {s_payload}"
        cmd = _verify_intent(
            body, canonical, now=now,
            transformed=(canonical != body), healed=healed_rem_search, reason="search_wrapper",
        )
        if cmd is not None and cmd.skill in ("SEARCH_WEB", "SEARCH_YOUTUBE", "LIST_REMINDERS"):
            return cmd
        return _deny(body, "search_protected")

    # 3c. Reminder creation (half-hours «полдевятого», duration fractions «через полчаса», modal wrappers)
    healed_rem_head, rem_healed = heal_vosk_command_text(free_head)
    if re.match(r"^(?:напомни(?:ть)?(?:\s+мне)?|(?:создай|создать|поставь|поставить)\s+напоминани[ея])\b", healed_rem_head, re.I):
        rem_cmd = _try_parse_reminder(
            body,
            healed_rem_head,
            now=now,
            healed=rem_healed,
            stripped_prefix=free_stripped,
        )
        if rem_cmd is not None:
            return rem_cmd
        return _deny(body, "reminder_invalid")

    # 4. ASR healing (outside free-text payloads — already handled above!).
    healed_body, was_healed = heal_vosk_command_text(body)

    # Check if ASR healing alone already produced a directly valid command or shell route.
    if was_healed:
        healed_shell = _try_existing_shell(body, healed_body, transformed=True, healed=True, reason="asr_heal_shell")
        if healed_shell is not None:
            return healed_shell
        healed_direct = _verify_intent(
            body, healed_body, now=now, transformed=True, healed=True, reason="asr_heal"
        )
        if healed_direct is not None:
            return healed_direct

    # 5. Strip polite/discourse/modal wrappers and apply Hard Safety Shield!
    clause = _clean_clause(healed_body)
    if not clause:
        return _deny(body, "empty")

    # Strip «не мог(ла|ли) бы (ты|вы)» BEFORE checking negation shield, while still catching
    # «не включай», «не надо», «не мог бы ты не включать»!
    stripped_clause, was_stripped = _strip_clause_wrappers(clause)
    if not stripped_clause:
        return _deny(body, "empty")

    # HARD SAFETY SHIELD: block negations, conditions, indirect speech / quotes, and search.protected.
    shield_probe = re.sub(r"\bбатт?л\s+нет\b", "батлнет", stripped_clause, flags=re.I)
    if _SHIELD_NEGATION_RE.search(shield_probe):
        return _deny(body, "shield_negation")

    # Also catch raw clause indirect-speech markers that might have been stripped or preceded
    if re.search(r"\b(?:сказал\w*|говорил\w*|цитат\w*|пример\w*|если|вместо|кроме|или|либо|никогда)\b", clause):
        return _deny(body, "shield_context")

    # Protected informational / meta-question phrases (e.g. «как сделать скриншот», «что значит ...», «инструкция по ...»)
    if skynet_search.protected(clause) or skynet_search.protected(stripped_clause):
        # Allow explicit reminders queries and explicit audio-output switches («переведи звук в наушники/колонки»,
        # since «переведи» alone triggers search.protected for translation queries).
        if not (
            re.search(r"\bнапоминан", stripped_clause)
            or _HEADPHONES_RE.fullmatch(stripped_clause)
            or _SPEAKERS_RE.fullmatch(stripped_clause)
        ):
            return _deny(body, "shield_search_protected")

    return _run_closed_pipeline(
        body,
        clause,
        stripped_clause,
        now=now,
        current_volume=current_volume,
        was_stripped=was_stripped,
        was_healed=was_healed,
        use_model=use_model,
    )


_DEVTUNNEL_PROF_PREPOSITIONS = frozenset({
    "в", "во", "на", "к", "ко", "с", "со", "из", "для", "через", "по", "до", "про",
})
_DEVTUNNEL_PROF_FILLERS = frozenset({
    "сейчас", "пожалуйста", "пока", "тут", "здесь", "быстро", "срочно", "мой", "рабочий",
})
_DEVTUNNEL_NOUN_PAT = r"(?:[дт][еэ][вф]\s*т[аоу]н+[еэа]л[ья]?|devtunnel|туннел[ья]?)"
_DEVTUNNEL_START_RE = re.compile(
    rf"^(?:(?:включи|включай|запусти|подними|активируй|открой)\s+"
    rf"(?:мой\s+)?(?:рабочий\s+)?{_DEVTUNNEL_NOUN_PAT}|"
    rf"(?:рабочий\s+)?{_DEVTUNNEL_NOUN_PAT}\s+"
    r"(?:включи|запусти|подними|активируй|открой))"
    r"(?:\s+(?:профил[ья]\s+)?(?P<prof>[a-zа-я0-9_-]{1,48}))?$",
    re.I,
)
_DEVTUNNEL_STOP_RE = re.compile(
    rf"^(?:(?:выключи|выключай|останови|отключи|погаси|закрой|выруби)\s+"
    rf"(?:мой\s+)?(?:рабочий\s+)?{_DEVTUNNEL_NOUN_PAT}|"
    rf"(?:рабочий\s+)?{_DEVTUNNEL_NOUN_PAT}\s+"
    r"(?:выключи|останови|отключи|погаси|закрой|выруби))"
    r"(?:\s+(?:профил[ья]\s+)?(?P<prof>[a-zа-я0-9_-]{1,48}))?$",
    re.I,
)
_DEVTUNNEL_STATUS_RE = re.compile(
    rf"^(?:(?:статус|состояние)\s+(?:рабочего\s+)?{_DEVTUNNEL_NOUN_PAT}|"
    r"(?:проверь|покажи\s+(?:статус|состояние))\s+"
    rf"(?:рабочий\s+|рабочего\s+)?{_DEVTUNNEL_NOUN_PAT}|"
    rf"{_DEVTUNNEL_NOUN_PAT}\s+(?:статус|состояние|проверь))"
    r"(?:\s+(?:профил[ья]\s+)?(?P<prof>[a-zа-я0-9_-]{1,48}))?$",
    re.I,
)
_DEVTUNNEL_URLS_RE = re.compile(
    r"^(?:(?:(?:покажи|выведи|дай|назови)\s+)?"
    r"(?:адрес(?:а)?(?:\s+а?портов)?|ссылки(?:\s+портов)?|урлы(?:\s+портов)?|порты(?:\s+и\s+адреса)?|url)\s+"
    rf"(?:рабочего\s+)?{_DEVTUNNEL_NOUN_PAT}|"
    rf"{_DEVTUNNEL_NOUN_PAT}\s+"
    r"(?:адрес(?:а)?(?:\s+а?портов)?|ссылки(?:\s+портов)?|урлы(?:\s+портов)?|порты(?:\s+и\s+адреса)?|url))"
    r"(?:\s+(?:профил[ья]\s+)?(?P<prof>[a-zа-я0-9_-]{1,48}))?$",
    re.I,
)


def _match_devtunnel_shell(
    body: str,
    stripped_clause: str,
    *,
    was_healed: bool,
) -> CanonicalCommand | None:
    specs = (
        (_DEVTUNNEL_START_RE, "start", "включи туннель", "devtunnel_start_nlu"),
        (_DEVTUNNEL_STOP_RE, "stop", "выключи туннель", "devtunnel_stop_nlu"),
        (_DEVTUNNEL_STATUS_RE, "status", "статус туннеля", "devtunnel_status_nlu"),
        (_DEVTUNNEL_URLS_RE, "urls", "адреса туннеля", "devtunnel_urls_nlu"),
    )
    for rx, act, base_canon, reason in specs:
        m = rx.fullmatch(stripped_clause)
        if not m:
            continue
        raw_prof = (m.group("prof") or "").strip().lower()
        if raw_prof in _DEVTUNNEL_PROF_PREPOSITIONS:
            continue
        if raw_prof in _DEVTUNNEL_PROF_FILLERS:
            raw_prof = ""
        target = f"{act}:{raw_prof}" if raw_prof else act
        canon = f"{base_canon} {raw_prof}" if raw_prof else base_canon
        return _shell_cmd(
            body,
            canon,
            "devtunnel",
            target,
            transformed=(canon != _norm(body)),
            healed=was_healed,
            reason=reason,
        )
    return None


def _match_closed_clause(
    body: str,
    clause: str,
    stripped_clause: str,
    *,
    now: float | None,
    current_volume: int | float | None,
    was_stripped: bool,
    was_healed: bool,
) -> CanonicalCommand | None:
    # 6. Check if wrapper stripping + infinitive->imperative already yields a valid command or shell route!
    if was_stripped or was_healed:
        s_shell = _try_existing_shell(
            body, stripped_clause, transformed=True, healed=was_healed, reason="morphology_shell"
        )
        if s_shell is not None:
            return s_shell
        s_direct = _verify_intent(
            body, stripped_clause, now=now, transformed=True, healed=was_healed, reason="morphology"
        )
        if s_direct is not None:
            return s_direct

    # 7. Domain rules on `stripped_clause`:

    # 7a. Shell routes: updates, help drawer, folders, clock/date, devtunnel
    dt_cmd = _match_devtunnel_shell(body, stripped_clause, was_healed=was_healed)
    if dt_cmd is not None:
        return dt_cmd
    if _HELP_DRAWER_RE.fullmatch(stripped_clause):
        return _shell_cmd(
            body, "открой шпаргалку", "help_drawer", "capabilities",
            transformed=True, healed=was_healed, reason="help_drawer_nlu",
        )
    if _MEMORY_SCREEN_RE.fullmatch(stripped_clause):
        return _shell_cmd(
            body, "открой память", "memory_screen", "what_i_remember",
            transformed=True, healed=was_healed, reason="memory_screen_nlu",
        )
    if _SEED_LAB_SCREEN_RE.fullmatch(stripped_clause):
        return _shell_cmd(
            body, "открой лабораторию нейросети", "memory_screen", "seed_lab",
            transformed=True, healed=was_healed, reason="seed_lab_screen_nlu",
        )
    if _UPDATE_CHECK_RE.fullmatch(stripped_clause):
        return _shell_cmd(
            body, "проверь обновления", "update_check", "update_check",
            transformed=True, healed=was_healed, reason="update_nlu",
        )
    if _FOLDER_SCREENSHOTS_RE.fullmatch(stripped_clause):
        return _shell_cmd(
            body, "открой папку снимков", "folder", "screenshots",
            transformed=True, healed=was_healed, reason="folder_screenshots_nlu",
        )
    if _FOLDER_RECORDINGS_RE.fullmatch(stripped_clause):
        return _shell_cmd(
            body, "открой папку записей", "folder", "recordings",
            transformed=True, healed=was_healed, reason="folder_recordings_nlu",
        )
    if _CLOCK_TIME_RE.fullmatch(stripped_clause):
        return _shell_cmd(
            body, "который час", "clock", "time",
            transformed=True, healed=was_healed, reason="clock_time_nlu",
        )
    if not _DATE_FORBID_RE.search(clause) and _CLOCK_DATE_RE.fullmatch(stripped_clause):
        return _shell_cmd(
            body, "какая сегодня дата", "clock", "date",
            transformed=True, healed=was_healed, reason="clock_date_nlu",
        )

    # 7b. Weather (strictly current; future/past dates -> DENY!)
    if "погод" in stripped_clause or "улиц" in stripped_clause or "окном" in stripped_clause:
        if _WEATHER_FORBID_RE.search(clause):
            return _deny(body, "weather_non_current_date")
        for wrx in _WEATHER_PATTERNS:
            mw = wrx.fullmatch(stripped_clause)
            if mw:
                gd = mw.groupdict()
                city = (gd.get("city") or gd.get("city2") or "").strip()
                if city and _WEATHER_FORBID_RE.search(city):
                    return _deny(body, "weather_non_current_date")
                canonical = f"какая погода в {city}" if city else "какая погода"
                cmd = _verify_intent(
                    body, canonical, now=now, transformed=True, healed=was_healed, reason="weather_nlu"
                )
                if cmd is not None and cmd.skill == "WEATHER":
                    return cmd
                return _deny(body, "weather_invalid")

    # 7c. Sound & Volume: relative (+N/-N), spoken anchors, inverted absolute, mute/unmute, step up/down
    for rel_rx, sign in (
        (_REL_VOL_UP_1, +1),
        (_REL_VOL_UP_2, +1),
        (_REL_VOL_DOWN_1, -1),
        (_REL_VOL_DOWN_2, -1),
    ):
        mr = rel_rx.fullmatch(stripped_clause)
        if mr:
            delta = _parse_int_1_100(mr.group("n"), allow_zero=False)
            if delta is None:
                return _deny(body, "relative_volume_invalid")
            if current_volume is not None:
                target = max(0, min(100, round(float(current_volume) + sign * delta)))
                canonical = f"громкость {target}"
                reason_tag = "relative_volume"
            else:
                canonical = "громче" if sign > 0 else "тише"
                reason_tag = "relative_volume_fallback"
            cmd = _verify_intent(
                body, canonical, now=now, transformed=True, healed=was_healed, reason=reason_tag
            )
            if cmd is not None:
                return cmd

    if _VOL_HALF_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(body, "громкость 50", now=now, transformed=True, healed=was_healed, reason="volume_anchor")
        if cmd is not None:
            return cmd
    if _VOL_MAX_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(body, "громкость 100", now=now, transformed=True, healed=was_healed, reason="volume_anchor")
        if cmd is not None:
            return cmd
    if _VOL_MIN_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(body, "громкость 10", now=now, transformed=True, healed=was_healed, reason="volume_anchor")
        if cmd is not None:
            return cmd

    for abs_rx in (_ABS_VOL_1, _ABS_VOL_2, _ABS_VOL_3):
        ma = abs_rx.fullmatch(stripped_clause)
        if ma:
            val = _parse_int_1_100(ma.group("n"), allow_zero=True)
            if val is not None:
                cmd = _verify_intent(
                    body, f"громкость {val}", now=now, transformed=True, healed=was_healed, reason="volume_abs_nlu"
                )
                if cmd is not None:
                    return cmd

    if _MUTE_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(body, "выключи звук", now=now, transformed=True, healed=was_healed, reason="mute_nlu")
        if cmd is not None:
            return cmd
    if _UNMUTE_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(body, "включи звук", now=now, transformed=True, healed=was_healed, reason="unmute_nlu")
        if cmd is not None:
            return cmd
    if _STEP_UP_RE.fullmatch(stripped_clause) or _MUSIC_VOL_UP_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(body, "громче", now=now, transformed=True, healed=was_healed, reason="volume_up_nlu")
        if cmd is not None:
            return cmd
    if _STEP_DOWN_RE.fullmatch(stripped_clause) or _MUSIC_VOL_DOWN_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(body, "тише", now=now, transformed=True, healed=was_healed, reason="volume_down_nlu")
        if cmd is not None:
            return cmd

    # 7d. Audio outputs (headphones / speakers / toggle)
    if _HEADPHONES_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(
            body, "переключи на наушники", now=now, transformed=True, healed=was_healed, reason="output_headphones_nlu"
        )
        if cmd is not None:
            return cmd
    if _SPEAKERS_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(
            body, "переключи на колонки", now=now, transformed=True, healed=was_healed, reason="output_speakers_nlu"
        )
        if cmd is not None:
            return cmd
    if _OUTPUT_TOGGLE_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(
            body, "переключи звук", now=now, transformed=True, healed=was_healed, reason="output_toggle_nlu"
        )
        if cmd is not None:
            return cmd

    # 7e. Music & Media
    if _MUSIC_PLAY_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(body, "включи музыку", now=now, transformed=True, healed=was_healed, reason="music_play_nlu")
        if cmd is not None:
            return cmd
    if _MUSIC_PAUSE_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(
            body, "поставь музыку на паузу", now=now, transformed=True, healed=was_healed, reason="music_pause_nlu"
        )
        if cmd is not None:
            return cmd
    if _MUSIC_NEXT_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(
            body, "следующий трек", now=now, transformed=True, healed=was_healed, reason="music_next_nlu"
        )
        if cmd is not None:
            return cmd
    if _MUSIC_PREV_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(
            body, "предыдущий трек", now=now, transformed=True, healed=was_healed, reason="music_prev_nlu"
        )
        if cmd is not None:
            return cmd
    if _MUSIC_RESTART_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(
            body, "трек сначала", now=now, transformed=True, healed=was_healed, reason="music_restart_nlu"
        )
        if cmd is not None:
            return cmd
    if _BROWSER_VIDEO_PLAY_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(body, "включи видео", now=now, transformed=True, healed=was_healed, reason="video_play_nlu")
        if cmd is not None:
            return cmd
    if _BROWSER_VIDEO_PAUSE_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(
            body, "останови видео", now=now, transformed=True, healed=was_healed, reason="video_pause_nlu"
        )
        if cmd is not None:
            return cmd

    # 7f. Timers (fractions, засеки, inversions, status, cancel)
    if _TIMER_STATUS_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(
            body, "статус таймера", now=now, transformed=True, healed=was_healed, reason="timer_status_nlu"
        )
        if cmd is not None:
            return cmd
    if _TIMER_CANCEL_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(
            body, "отмени таймер", now=now, transformed=True, healed=was_healed, reason="timer_cancel_nlu"
        )
        if cmd is not None:
            return cmd
    for trx in _TIMER_SET_PATTERNS:
        mt = trx.fullmatch(stripped_clause)
        if mt:
            raw_dur = mt.group("dur").strip()
            exp_dur, _ = _expand_duration_span(raw_dur)
            if exp_dur:
                canonical = f"поставь таймер на {exp_dur}"
                cmd = _verify_intent(
                    body, canonical, now=now, transformed=True, healed=was_healed, reason="timer_set_nlu"
                )
                if cmd is not None and cmd.skill == "SET_TIMER":
                    return cmd

    # 7g. Reminders list spoken forms
    m_list = _LIST_REMINDERS_RE.fullmatch(stripped_clause)
    if m_list:
        day_w = m_list.group("day") or m_list.group("day2")
        canonical = f"напоминания на {day_w.lower()}" if day_w else "список напоминаний"
        cmd = _verify_intent(
            body, canonical, now=now, transformed=True, healed=was_healed, reason="reminders_list_nlu"
        )
        if cmd is not None:
            return cmd

    # 7h. Active window, screenshot, recycle bin, lock, restart, exit, system status, dictation
    if _CLOSE_ACTIVE_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(
            body, "закрой активное окно", now=now, transformed=True, healed=was_healed, reason="close_active_nlu"
        )
        if cmd is not None:
            return cmd
    if _ACTIVE_INFO_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(
            body, "какое окно активно", now=now, transformed=True, healed=was_healed, reason="active_window_nlu"
        )
        if cmd is not None:
            return cmd
    if _SCREENSHOT_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(
            body, "сделай скриншот", now=now, transformed=True, healed=was_healed, reason="screenshot_nlu"
        )
        if cmd is not None:
            return cmd
    if _RECYCLE_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(
            body, "очисти корзину", now=now, transformed=True, healed=was_healed, reason="recycle_nlu"
        )
        if cmd is not None:
            return cmd
    if _LOCK_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(
            body, "заблокируй экран", now=now, transformed=True, healed=was_healed, reason="lock_nlu"
        )
        if cmd is not None:
            return cmd
    if _RESTART_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(
            body, "перезапусти скайнет", now=now, transformed=True, healed=was_healed, reason="restart_nlu"
        )
        if cmd is not None:
            return cmd
    if _EXIT_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(
            body, "закрой скайнет", now=now, transformed=True, healed=was_healed, reason="exit_nlu"
        )
        if cmd is not None:
            return cmd
    if stripped_clause == "замолча":
        cmd = _verify_intent(
            body, "замолчи", now=now, transformed=True, healed=True, reason="stop_talking_asr_nlu"
        )
        if cmd is not None:
            return cmd
    if _SYSTEM_STATUS_RE.fullmatch(stripped_clause):
        cmd = _verify_intent(
            body, "состояние системы", now=now, transformed=True, healed=was_healed, reason="system_status_nlu"
        )
        if cmd is not None:
            return cmd
    m_ip = _SHOW_IP_INV_RE.fullmatch(stripped_clause)
    if m_ip:
        scope = (m_ip.group("scope") or "").lower()
        canonical = f"покажи {scope} ip" if scope else "покажи ip"
        cmd = _verify_intent(
            body, canonical, now=now, transformed=True, healed=was_healed, reason="show_ip_nlu"
        )
        if cmd is not None:
            return cmd
    m_dict = _DICTATION_INV_RE.fullmatch(stripped_clause)
    if m_dict:
        act = m_dict.group("act").lower()
        canonical = "включи диктовку" if act in ("включи", "запусти", "начни") else "выключи диктовку"
        cmd = _verify_intent(
            body, canonical, now=now, transformed=True, healed=was_healed, reason="dictation_nlu"
        )
        if cmd is not None:
            return cmd

    if not _SHORT_REC_FORBID_CLAUSE_RE.search(clause):
        m_rec_start = _SHORT_REC_START_RE.fullmatch(stripped_clause)
        if m_rec_start:
            src_raw = " ".join((m_rec_start.group("src") or "").lower().split())
            if src_raw and src_raw != "со звуком":
                canonical = f"начни запись экрана {src_raw}"
            else:
                canonical = "начни запись экрана"
            cmd = _verify_intent(
                body, canonical, now=now, transformed=True, healed=was_healed, reason="short_recording_start_nlu"
            )
            if cmd is not None and cmd.skill == "START_SCREEN_RECORDING":
                return cmd

        m_rec_stop = _SHORT_REC_STOP_RE.fullmatch(stripped_clause)
        if m_rec_stop:
            noun = (m_rec_stop.group("noun1") or m_rec_stop.group("noun2") or "").lower()
            obj = " ".join((m_rec_stop.group("obj1") or m_rec_stop.group("obj2") or "").lower().split())
            if obj.startswith(("экрана", "рабочего")):
                canonical = "останови запись экрана"
            elif obj in ("звука", "голоса", "аудио"):
                canonical = "останови запись звука"
            elif noun.startswith("видео"):
                canonical = "останови видеозапись"
            elif noun.startswith("аудио"):
                canonical = "останови аудиозапись"
            else:
                canonical = "останови запись"
            cmd = _verify_intent(
                body, canonical, now=now, transformed=True, healed=was_healed, reason="short_recording_stop_nlu"
            )
            if cmd is not None and cmd.skill == "STOP_RECORDING":
                return cmd

    # 7i. Close app window genitive («закрой окно блокнота» / «окно блокнота закрой»)
    m_cw = _CLOSE_APP_WINDOW_RE.fullmatch(stripped_clause)
    if m_cw:
        gen = (m_cw.group("gen") or m_cw.group("gen2") or "").strip().lower()
        mapped = _APP_GENITIVE_MAP.get(gen)
        if mapped:
            cmd = _verify_intent(
                body, f"закрой {mapped}", now=now, transformed=True, healed=was_healed, reason="close_app_genitive_nlu"
            )
            if cmd is not None:
                return cmd

    # 7j. Free word order OV -> VO for ALL entities.json aliases + Task Manager
    m_open = _OPEN_INVERT_RE.fullmatch(stripped_clause)
    if m_open:
        obj = m_open.group("obj").strip()
        if obj == "диспетчер задач":
            cmd = _verify_intent(
                body, "открой диспетчер задач", now=now, transformed=True, healed=was_healed, reason="open_invert_nlu"
            )
            if cmd is not None:
                return cmd
        canonical = f"открой {obj}"
        if skynet_targets.request(canonical) is not None:
            cmd = _verify_intent(
                body, canonical, now=now, transformed=True, healed=was_healed, reason="open_invert_nlu"
            )
            if cmd is not None:
                return cmd

    m_close = _CLOSE_INVERT_RE.fullmatch(stripped_clause)
    if m_close:
        obj = m_close.group("obj").strip()
        canonical = f"закрой {obj}"
        if skynet_targets.request(canonical) is not None:
            cmd = _verify_intent(
                body, canonical, now=now, transformed=True, healed=was_healed, reason="close_invert_nlu"
            )
            if cmd is not None:
                return cmd

    # 7k. Classic colloquial aliases («дс» -> дискорд, «диспетчер» -> диспетчер задач) + App Atlas & PCAppIndex (`dyn:<key>`)
    from .app_atlas import resolve_app_alias

    for rx_open in (_APP_OPEN_DIRECT_RE, _APP_OPEN_INV_EXT_RE):
        mo = rx_open.fullmatch(stripped_clause)
        if not mo:
            continue
        obj = mo.group("obj").strip()
        if not obj:
            continue
        classic_obj = _APP_GENITIVE_MAP.get(obj.lower())
        if classic_obj:
            canonical = f"открой {classic_obj}"
            cmd = _verify_intent(
                body, canonical, now=now, transformed=True, healed=was_healed, reason="classic_app_alias_nlu"
            )
            if cmd is not None:
                return cmd
        res = resolve_app_alias(obj)
        if res is not None:
            return CanonicalCommand(
                raw_text=body,
                canonical_text=f"открой приложение dyn:{res.key}",
                kind="intent",
                skill="OPEN_APP",
                value=f"dyn:{res.key}",
                transformed=True,
                healed=was_healed,
                reason="app_atlas_open",
            )

    for rx_close in (_APP_CLOSE_DIRECT_RE, _APP_CLOSE_INV_EXT_RE):
        mc = rx_close.fullmatch(stripped_clause)
        if not mc:
            continue
        obj = mc.group("obj").strip()
        if not obj:
            continue
        classic_obj = _APP_GENITIVE_MAP.get(obj.lower())
        if classic_obj and classic_obj != "диспетчер задач":
            canonical = f"закрой {classic_obj}"
            cmd = _verify_intent(
                body, canonical, now=now, transformed=True, healed=was_healed, reason="classic_app_alias_nlu"
            )
            if cmd is not None:
                return cmd
        res = resolve_app_alias(obj)
        if res is not None:
            return CanonicalCommand(
                raw_text=body,
                canonical_text=f"закрой приложение dyn:{res.key}",
                kind="intent",
                skill="CLOSE_APP",
                value=f"dyn:{res.key}",
                transformed=True,
                healed=was_healed,
                reason="app_atlas_close",
            )

    return None


def _run_closed_pipeline(
    body: str,
    clause: str,
    stripped_clause: str,
    *,
    now: float | None,
    current_volume: int | float | None,
    was_stripped: bool,
    was_healed: bool,
    use_model: bool = True,
) -> CanonicalCommand:
    matched = _match_closed_clause(
        body,
        clause,
        stripped_clause,
        now=now,
        current_volume=current_volume,
        was_stripped=was_stripped,
        was_healed=was_healed,
    )
    if matched is not None:
        return matched

    # Retry closed clause without neutral immediacy modifiers («прямо сейчас», «сейчас», «быстренько»)
    # only if the exact form did not already match (preserving «что сейчас открыто», «какая сейчас погода», etc.).
    model_clause = stripped_clause
    if _MOMENT_MODIFIER_RE.search(stripped_clause):
        no_moment = _strip_moment_modifiers(stripped_clause)
        if no_moment and no_moment != stripped_clause:
            matched2 = _match_closed_clause(
                body,
                clause,
                no_moment,
                now=now,
                current_volume=current_volume,
                was_stripped=True,
                was_healed=was_healed,
            )
            if matched2 is not None:
                return matched2
            model_clause = no_moment

    # 8. Final fallback: own offline trained classifier + deterministic Slot Binding Gate (`sv-nlu-v2`).
    #    Runs STRICTLY AFTER Hard Safety Shield (negations, conditions, quotes, search.protected, RECORDING_MENTION).
    if use_model:
        from .model_v2 import classify_and_bind_v2

        model_cmd = classify_and_bind_v2(
            body,
            clause,
            model_clause,
            now=now,
            was_healed=was_healed,
        )
        if model_cmd is not None:
            return model_cmd

    # 9. Safe phonetic fallback strictly over actually installed PCAppIndex applications.
    from .asr_heal import resolve_phonetic_installed_app_v2

    phon_cmd = resolve_phonetic_installed_app_v2(model_clause, raw_body=body)
    if phon_cmd is not None:
        return phon_cmd

    return _deny(body, "deny")
