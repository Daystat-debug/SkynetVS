"""Phonetic and lexical anti-noise healing for small Russian Vosk (ergonomic only).

Never modifies free-text dictation/typing payloads, web search queries, or reminder bodies.
"""
from __future__ import annotations

from difflib import SequenceMatcher
import re
from typing import TYPE_CHECKING

from .. import search as skynet_search

if TYPE_CHECKING:
    from .morphology import CanonicalCommand


_WAKE_HEAL_RE = re.compile(
    r"^(?:с\s+кай\s*н[еэ]т|скай\s+н[еэ]т|сай\s*н[еэ]т|скайнэт)(?=$|[\s,.!?:;—-])",
    re.I,
)
_WAKE_SPLIT_RE = re.compile(
    r"^(?P<wake>(?:с\s*кай\s*н[еэ]т|скай\s*н[еэ]т|сай\s*н[еэ]т|skynet)(?:[\s,.!?:;—-]+|$))(?P<body>.*)$",
    re.I,
)

# Leading discourse wrappers that can appear BEFORE a free-text command head.
_FREE_LEAD_RE = re.compile(
    r"^(?:"
    r"(?:(?:а\s+)?(?:слушай|послушай|ну-?ка|давай-?ка|а\s+ну|пожалуйста|будь\s+добр(?:а)?|будьте\s+добры|"
    r"(?:а\s+)?не\s+мог(?:ла|ли)?\s+бы(?:\s+(?:ты|вы))?|"
    r"(?:а\s+)?можешь(?:\s+ли)?(?:\s+ты)?|можете(?:\s+ли)?(?:\s+вы)?|"
    r"можно|нужно|надо|хочу|прошу|давай|давайте|а|ну)[\s,!—–-]+)"
    r"){0,5}",
    re.I,
)

# Free-text heads whose payloads MUST NEVER be altered by ASR healing.
_TYPING_HEAD_RE = re.compile(
    r"^(?:буквально|напиши|написать|напечатай|напечатать|введи\s+текст|ввести\s+текст)(?:\s+|$)",
    re.I,
)
_SEARCH_HEAD_RE = re.compile(
    r"^(?:найди|найти|поищи|поискать|ищи|поиск|погугли|загугли)(?:\s+|$)",
    re.I,
)
_REMINDER_CREATE_HEAD_RE = re.compile(
    r"^(?:напомни(?:ть)?(?:\s+мне)?|(?:создай|создать|поставь|поставить)\s+напомина\s*ни[ея])(?:\s+|$)",
    re.I,
)
_SEARCH_REMINDER_PREFIX_RE = re.compile(
    r"^(?P<head>найди\s+(?:мои\s+)?)напомина\s+ни(?P<end>я|е)\b",
    re.I,
)
_REMINDER_SPLIT_PREFIX_RE = re.compile(
    r"^(?P<head>(?:создай|создать|поставь|поставить)\s+)напомина\s+ни(?P<end>е|я)\b",
    re.I,
)

# Static command-domain ASR split/mishearing repairs (applied ONLY outside free-text bodies).
_STATIC_HEAL_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bблок\s+нот\b", re.I), "блокнот"),
    (re.compile(r"\bблок\s+нота\b", re.I), "блокнота"),
    (re.compile(r"\bгромко\s+ст[ь]?\b", re.I), "громкость"),
    (re.compile(r"\bгром\s+кость\b", re.I), "громкость"),
    (re.compile(r"\bгром\s+кости\b", re.I), "громкости"),
    (re.compile(r"\bкалькуля\s+тор\b", re.I), "калькулятор"),
    (re.compile(r"\bпровод\s+ник\b", re.I), "проводник"),
    (re.compile(r"\bдиспетчер\s+зада\s+ч\b", re.I), "диспетчер задач"),
    (re.compile(r"\bскрин\s+шот(а|у|ы|ов|ами)?\b", re.I), r"скриншот\1"),
    (re.compile(r"\bнапомина\s+ни(я|е|й|ем|ях)\b", re.I), r"напоминани\1"),
    (re.compile(r"\bю\s+туб(е|а|у)?\b", re.I), r"ютуб\1"),
    (re.compile(r"\bю\s*тьюб(е|а|у)?\b", re.I), r"ютуб\1"),
    (re.compile(r"\bай\s+пи\b", re.I), "ip"),
    (re.compile(r"\b(?:с\s+кай\s*н[еэ]т|скай\s+н[еэ]т|сай\s*н[еэ]т|скайнэт)\b", re.I), "скайнет"),
)

# Music-context repairs: «яндекс музык[ауеи]» / «музон» -> «музыку» strictly in music commands.
_MUSIC_CONTEXT_RE = re.compile(
    r"\b(?:включи\w*|запусти\w*|открой|открыть|постав\w*|вруби\w*|продолж\w*|возобнов\w*|"
    r"играй\w*|останов\w*|приостанов\w*|выключи\w*|отключи\w*|тормозн\w*|прекрат\w*|"
    r"пауз[ауе]|сначала|заново|перезапуст\w*)\b",
    re.I,
)
_MUSIC_FORBID_RE = re.compile(
    r"\b(?:сайт\w*|найди|найти|поищи|поискать|ищи|поиск|напиши|напечатай|введи|напомни\w*|"
    r"не|нет|ни|если|вместо|кроме|цитат\w*|пример\w*|сказа\w*|говори\w*)\b",
    re.I,
)
_MUSIC_ALIAS_RE = re.compile(r"\b(?:яндекс\s+музык[ауеи]|музон(?:чик)?)\b", re.I)

# Safety shield for Readings.alternatives healing.
_ALT_BLOCKED_RE = re.compile(
    r"\b(?:не|нет|ни|отмен\w*|стоп|если|вместо|кроме|цитат\w*|пример\w*|"
    r"сказа\w*|говори\w*|нельзя|передумал\w*|либо|или)\b",
    re.I,
)
_ALT_MIN_SIMILARITY = 0.78

# Polarity / opposite-action pairs that must NEVER cross-heal from a typo.
_POLARITY_GROUPS: tuple[tuple[re.Pattern[str], re.Pattern[str]], ...] = (
    (re.compile(r"\bоткр\w*\b", re.I), re.compile(r"\bзакр\w*\b", re.I)),
    (re.compile(r"\bвкл\w*\b", re.I), re.compile(r"\b(?:выкл|откл)\w*\b", re.I)),
    (re.compile(r"\b(?:громч|погромч|прибав|увелич|добав|подним)\w*\b", re.I),
     re.compile(r"\b(?:тиш|потиш|убав|уменьш|сниз|пониз)\w*\b", re.I)),
    (re.compile(r"\bследующ\w*\b", re.I), re.compile(r"\b(?:предыдущ|прошл)\w*\b", re.I)),
    (re.compile(r"\bнаушник\w*\b", re.I), re.compile(r"\b(?:колонк|динамик)\w*\b", re.I)),
    (re.compile(r"\b(?:внешн|публичн|наружн)\w*\b", re.I),
     re.compile(r"\b(?:локальн|внутренн)\w*\b", re.I)),
)

# Skills that should never be auto-accepted via fuzzy Vosk alternatives.
_ALT_EXCLUDED_SKILLS = frozenset({
    "APPEND_DRAFT",
    "ASK_PROVIDER",
    "RECORDING_MENTION",
    "START_SCREEN_RECORDING",
    "START_AUDIO_RECORDING",
})


def _norm_compare(text: str) -> str:
    return " ".join(text.lower().replace("ё", "е").strip(" .,!?;:—-«»\"'„“").split())


def _polarity_conflict(first_norm: str, alt_norm: str) -> bool:
    for left_re, right_re in _POLARITY_GROUPS:
        f_left, f_right = bool(left_re.search(first_norm)), bool(right_re.search(first_norm))
        a_left, a_right = bool(left_re.search(alt_norm)), bool(right_re.search(alt_norm))
        if (f_left and a_right and not a_left) or (f_right and a_left and not a_right):
            return True
    return False


def heal_vosk_command_text(text: str) -> tuple[str, bool]:
    """Repair common small-Vosk splits and mishearings outside free-text arguments.

    Returns (repaired_text, was_modified).
    """
    if type(text) is not str or not text.strip():
        return (text, False)

    original = " ".join(text.split()).strip()
    if not original:
        return (original, False)

    # Separate optional leading wake word first so wake healing never touches payloads.
    wake_prefix = ""
    body = original
    healed = False

    m_wake = _WAKE_SPLIT_RE.match(original)
    if m_wake:
        raw_wake = m_wake.group("wake")
        body = m_wake.group("body").strip()
        new_wake = _WAKE_HEAL_RE.sub("скайнет", raw_wake, count=1)
        if new_wake.lower() != raw_wake.lower():
            healed = True
        wake_prefix = new_wake
        if not body:
            return (wake_prefix.strip(), healed)

    # Detect free-text scopes (after optional polite intro).
    m_lead = _FREE_LEAD_RE.match(body)
    lead_end = m_lead.end() if m_lead else 0
    lead_part = body[:lead_end]
    rest = body[lead_end:]

    if _TYPING_HEAD_RE.match(rest):
        # Strictly protect dictation/typing payload!
        rebuilt = (wake_prefix + body).strip() if wake_prefix else body
        return (rebuilt, healed)

    if _SEARCH_HEAD_RE.match(rest):
        # Protect web search query; only repair split «напомина ния/ние» right after «найди».
        repaired_rest, count = _SEARCH_REMINDER_PREFIX_RE.subn(r"\g<head>напоминани\g<end>", rest, count=1)
        if count:
            healed = True
        rebuilt = (wake_prefix + lead_part + repaired_rest).strip()
        return (rebuilt, healed)

    if _REMINDER_CREATE_HEAD_RE.match(rest):
        # Protect reminder body; only repair split «напомина ние» in the leading command head.
        repaired_rest, count = _REMINDER_SPLIT_PREFIX_RE.subn(r"\g<head>напоминани\g<end>", rest, count=1)
        if count:
            healed = True
        rebuilt = (wake_prefix + lead_part + repaired_rest).strip()
        return (rebuilt, healed)

    # Command clause outside free-text scopes: apply static repairs.
    repaired = body
    for rx, repl in _STATIC_HEAL_RULES:
        nxt = rx.sub(repl, repaired)
        if nxt != repaired:
            healed = True
            repaired = nxt

    # Music-context repairs («яндекс музык[ауеи]» / «музон» -> «музыку»).
    if _MUSIC_CONTEXT_RE.search(repaired) and not _MUSIC_FORBID_RE.search(repaired):
        # Preserve already-canonical "пауза в яндекс музыке" cleanly.
        if not re.search(r"\bв\s+яндекс\s+музыке\b", repaired, re.I):
            nxt = _MUSIC_ALIAS_RE.sub("музыку", repaired)
            if nxt != repaired:
                healed = True
                repaired = nxt

    repaired = " ".join(repaired.split()).strip()
    rebuilt = (wake_prefix + repaired).strip() if wake_prefix else repaired
    return (rebuilt, healed)


def resolve_vosk_readings_v2(
    first: str,
    alternatives: tuple[str, ...] | list[str],
    *,
    addressed: bool = False,
    now: float | None = None,
    current_volume: int | float | None = None,
) -> "CanonicalCommand | None":
    """Resolve ergonomic small-Vosk Readings.alternatives into one unambiguous CanonicalCommand.

    Criteria:
    1. `first` itself yields DENY after `canonicalize_ergonomic_command` and has no shield blockers.
    2. Qualifying alternatives (up to 8):
       (a) contain no negation/cancel/condition/quote words and fail `search.protected(...)`;
       (b) have `SequenceMatcher >= 0.78` similarity to `first` (with no polarity flip);
       (c) after `canonicalize_ergonomic_command`, converge to ONE single unambiguous meaning
           `(kind, skill, route_or_value)`.
    3. Level-2 dangerous actions (`CLOSE_APP`, `CLOSE_ACTIVE_WINDOW`, `LOCK_SCREEN`,
       `EMPTY_RECYCLE_BIN`, `RESTART_SKYNETVS`, `EXIT_SKYNETVS`) are permitted as canonical
       proposals because Host ALWAYS enforces the mandatory Level-2 `ASK` card before execution.
    """
    from dataclasses import replace as dc_replace
    from ..voice import address
    from .morphology import canonicalize_ergonomic_command

    if type(first) is not str or not first.strip() or not first.isprintable():
        return None
    if not isinstance(alternatives, (tuple, list)) or not (1 <= len(alternatives) <= 8):
        return None

    first_raw = " ".join(first.split()).strip()
    if addressed:
        f_pref = address(first_raw, ergonomic=True)
        if f_pref == "":
            return None
        first_body = f_pref if f_pref is not None else first_raw
    else:
        first_body = first_raw

    first_norm = _norm_compare(first_body)
    if not first_norm or len(first_norm) > 160:
        return None
    if _ALT_BLOCKED_RE.search(first_norm) or skynet_search.protected(first_norm):
        return None

    # Only heal when `first` itself fails canonicalization.
    first_cmd = canonicalize_ergonomic_command(first_body, now=now, current_volume=current_volume)
    if first_cmd.ok:
        return None

    # Collect unambiguous meaning candidates across qualifying alternatives.
    meanings: dict[tuple[str, str, object], tuple[float, CanonicalCommand]] = {}
    for alt in alternatives:
        if type(alt) is not str or not (1 <= len(alt) <= 256) or not alt.isprintable():
            continue
        alt_raw = " ".join(alt.split()).strip()
        if not alt_raw:
            continue
        alt_pref = address(alt_raw, ergonomic=True)
        if addressed:
            if alt_pref is None or alt_pref == "":
                continue
            alt_body = alt_pref
        else:
            if alt_pref is not None:
                continue
            alt_body = alt_raw

        alt_norm = _norm_compare(alt_body)
        if not alt_norm or len(alt_norm) > 160:
            continue

        ratio = SequenceMatcher(None, first_norm, alt_norm, autojunk=False).ratio()
        if ratio < _ALT_MIN_SIMILARITY:
            continue

        # If a close alternative introduces explicit negation/cancellation, abort conservatively.
        if _ALT_BLOCKED_RE.search(alt_norm):
            return None
        if skynet_search.protected(alt_norm):
            continue
        if _polarity_conflict(first_norm, alt_norm):
            continue

        cand = canonicalize_ergonomic_command(alt_body, now=now, current_volume=current_volume)
        if not cand.ok:
            continue
        if cand.kind == "intent" and cand.skill in _ALT_EXCLUDED_SKILLS:
            continue

        key = cand.route_key
        prev = meanings.get(key)
        if prev is None or ratio > prev[0]:
            meanings[key] = (ratio, cand)

    if len(meanings) != 1:
        return None

    (_ratio, winner), = meanings.values()
    return dc_replace(
        winner,
        raw_text=first_body,
        transformed=True,
        healed=True,
        reason="vosk_alternatives",
    )
