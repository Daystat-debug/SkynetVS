"""Read-only HTTPS web grounding for Cognitive Core v2 with strict Taint-Shield sanitization.

Pure Python stdlib (`urllib.request` + `ssl` + `xml.etree.ElementTree` + `html.parser`):
- ZERO third-party API keys, ZERO dependencies, ZERO imports from frozen `search.py` or `services.py`.
- ZERO permissions to invoke Windows / OS / Host actions (strictly read-only informational snippets).
- Primary live provider: official Google News RSS (`https://news.google.com/rss/search`, RU + EN top-up for
  Latin brands) with strict XXE/DTD rejection (`<!DOCTYPE` / `<!ENTITY` blocked prior to XML parsing),
  publication dates (`[YYYY-MM-DD]`), and real publisher domains extracted from `<source url="...">`.
- Secondary / encyclopedic provider: official MediaWiki full-text search
  (`action=query&list=search&srsearch=...`) + REST page summary (`api/rest_v1/page/summary/...`),
  strictly sanitized via Taint-Shield and capped to <= 2000 characters.
- Enforces TLS 1.2+, 4.5 s timeout, 256 KiB response cap, HTTPS-only redirects (rejects `http://` & loopback/private).
- Live network access is automatically disabled in `smoke` mode and `QT_QPA_PLATFORM=offscreen`
  (tests inject a deterministic `fetcher_fn` instead).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
import html
from html.parser import HTMLParser
import ipaddress
import json
import math
import os
import re
import ssl
from typing import Callable, Sequence
from urllib import parse as urllib_parse, request as urllib_request
import xml.etree.ElementTree as ET

WEB_TIMEOUT_S = 4.5
WEB_MAX_RESPONSE_BYTES = 256 * 1024
WEB_MAX_SUMMARY_CHARS = 2000
WEB_MAX_SNIPPETS = 6

_USER_AGENT = "SkynetVS-ReadOnly-Grounding/0.9.43 (+local-assistant)"

CBR_DAILY_JSON_URL = "https://www.cbr-xml-daily.ru/daily_json.js"
NBRB_DAILY_JSON_URL = "https://api.nbrb.by/exrates/rates?periodicity=0"


@dataclass(frozen=True)
class WebSnippet:
    title: str
    snippet: str
    domain: str
    url: str = ""
    pub_date: str = ""


@dataclass
class WebGroundingResult:
    ok: bool
    query: str
    snippets: list[WebSnippet] = field(default_factory=list)
    domains: tuple[str, ...] = ()
    context_text: str = ""
    source_provider: str = ""
    skipped_reason: str = ""
    error: str = ""


_LOCAL_NON_WEB_RE = re.compile(
    r"(?i)(?:проверь\s+(?:свои\s+)?логи|самодиагностик|запомни\b|забудь\b|что\s+ты\s+(?:обо\s+мне\s+)?помнишь"
    r"|как\s+устроен\s+skynetvs|подтверждени[яйе]\s+действи)"
)

_FRESHNESS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b202[5-9]\b"),
    re.compile(
        r"(?i)\b(?:последн\w*|новейш\w*|актуальн\w*"
        r"|свеж\w*|сейчас|сегодня|вчера|нынешн\w*"
        r"|вышедш\w*"
        r"|нов(?:ый|ая|ое|ые|ей|ых|ую)\s+(?:модел\w*|верси\w*|релиз\w*|линейк\w*|сери\w*|видеокарт\w*|процессор\w*|чип\w*|прошивк\w*)"
        r"|кто\s+сейчас|как(?:ой|ая|ое|ие|ов|ова)\s+сейчас"
        r"|новост\w*|релиз\w*|обновлени\w*\s+(?:выш\w*|в\s+мире)"
        r"|курс\w*\s+(?:[а-яёa-z]+\s+){0,2}(?:доллар\w*|бакс\w*|евро|валют\w*|рубл\w*|юан\w*|тенге|лир\w*|фунт\w*|дирхам\w*|иен\w*|йен\w*|биткоин\w*|биткойн\w*|btc|usd|eur|byn|rub|cny|kzt|try|gbp|aed|jpy)"
        r"|цен(?:а|ы|у)\s+на|сколько\s+стои\w*"
        r"|вышел\s+ли|вышла\s+ли|вышли\s+ли|когда\s+выйдет|дата\s+выхода"
        r"|кто\s+(?:победил\w*|выиграл\w*|президент\w*|чемпион\w*)|результат\w*\s+матч\w*|на\s+данный\s+момент"
        r"|в\s+этом\s+году|текущ\w*\s+(?:курс\w*|цен\w*|верси\w*|состав\w*|лидер\w*|модел\w*))\b"
    ),
    re.compile(
        r"(?i)\b(?:latest|newest|current\s+(?:price|version|model|release|rate)|exchange\s+rate|release\s+date|today(?:'s)?|news|stock\s+price)\b"
    ),
)

_CURRENCY_RATE_WORD_RE = re.compile(
    r"(?i)\b(?:курс\w*|котировк\w*|обмен\w*|конверт\w*|перевед\w*|перевод\w*"
    r"|цб\s*рф|центробанк\w*|нацбанк\w*|нб\s*рб|нбрб|exchange\s+rate)\b"
)
_CURRENCY_CONVERT_HINT_RE = re.compile(
    r"(?i)(?:\bсколько\b|\bцен(?:а|ы|у)\b|\bстои\w*\b|\bстоимост\w*\b|\bдадут\b|\bвыйдет\b|\bполучится\b"
    r"|\bза\s+\d|\bв\s+\d|\d+\s*(?:тыс\w*\s+)?[а-яёa-z]{3,})"
)
_CRYPTO_ONLY_RE = re.compile(r"(?i)\b(?:биткоин\w*|биткойн\w*|btc|эфириум\w*|ethereum|eth)\b")
_BELARUS_CURRENCY_PRIORITY_RE = re.compile(
    r"(?i)(?:беларус\w*|белорусси\w*|белорусск\w*|бел\.?\s*руб\w*|\bbyn\b|нацбанк\w*|\bнб\s*рб\b|\bнбрб\b)"
)

# Ordered currency matchers: multi-word specific adjectives (`белорусск* рубл*`) MUST precede generic `рубл*`!
_CURRENCY_DETECT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("BYN", re.compile(r"(?i)(?:белорусск\w*(?:\s+рубл\w*)?|бел\.?\s*рубл\w*|\bрубл\w*\s+беларус\w*|\bbyn\b)")),
    ("RUB", re.compile(r"(?i)(?:российск\w*(?:\s+рубл\w*)?|рос\.?\s*рубл\w*|\bрубл\w*\s+росси\w*|\brub\b)")),
    ("USD", re.compile(r"(?i)\b(?:доллар\w*|бакс\w*|usd)\b")),
    ("EUR", re.compile(r"(?i)\b(?:евро|eur)\b")),
    ("CNY", re.compile(r"(?i)\b(?:юан\w*|cny|rmb)\b")),
    ("PLN", re.compile(r"(?i)\b(?:польск\w*\s+злот\w*|злот\w*|pln)\b")),
    ("KZT", re.compile(r"(?i)\b(?:тенге|kzt)\b")),
    ("GBP", re.compile(r"(?i)\b(?:фунт\w*(?:\s+стерлинг\w*)?|gbp)\b")),
    ("AED", re.compile(r"(?i)\b(?:дирхам\w*|aed)\b")),
    ("JPY", re.compile(r"(?i)\b(?:иен\w*|йен\w*|jpy)\b")),
    ("TRY_WORD", re.compile(r"(?i)\b(?:турецк\w*\s+лир\w*|лир(?:а|ы|у|е|ой|ам|ами|ах)?)\b")),
    ("BTC", _CRYPTO_ONLY_RE),
)
_GENERIC_RUBLE_RE = re.compile(r"(?i)\bрубл(?:ь|я|ю|ем|е|и|ей|ям|ями|ях)\b")
_TRY_CODE_RE = re.compile(r"(?i)\btry\b")
_GENERIC_CURRENCY_WORD_RE = re.compile(r"(?i)\bвалют\w*\b")

# Country metonymy active strictly in currency/exchange context (never fires on «президент США» or «погода в Беларуси»)
_COUNTRY_METONYMY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("BYN", re.compile(r"(?i)\b(?:беларус\w*|белорусси\w*)\b")),
    ("RUB", re.compile(r"(?i)\bросси\w*\b")),
    ("USD", re.compile(r"(?i)\b(?:америк\w*|сша)\b")),
    ("CNY", re.compile(r"(?i)\bкита\w*\b")),
    ("PLN", re.compile(r"(?i)\bпольш\w*\b")),
)

_RU_NUM_UNITS: dict[str, int] = {
    "один": 1, "одна": 1, "одно": 1, "одну": 1, "одного": 1, "одной": 1,
    "два": 2, "две": 2, "двух": 2,
    "три": 3, "трех": 3,
    "четыре": 4, "четырех": 4,
    "пять": 5, "пяти": 5,
    "шесть": 6, "шести": 6,
    "семь": 7, "семи": 7,
    "восемь": 8, "восьми": 8,
    "девять": 9, "девяти": 9,
}
_RU_NUM_TEENS: dict[str, int] = {
    "десять": 10, "десяти": 10,
    "одиннадцать": 11, "одиннадцати": 11,
    "двенадцать": 12, "двенадцати": 12,
    "тринадцать": 13, "тринадцати": 13,
    "четырнадцать": 14, "четырнадцати": 14,
    "пятнадцать": 15, "пятнадцати": 15,
    "шестнадцать": 16, "шестнадцати": 16,
    "семнадцать": 17, "семнадцати": 17,
    "восемнадцать": 18, "восемнадцати": 18,
    "девятнадцать": 19, "девятнадцати": 19,
}
_RU_NUM_TENS: dict[str, int] = {
    "двадцать": 20, "двадцати": 20,
    "тридцать": 30, "тридцати": 30,
    "сорок": 40, "сорока": 40,
    "пятьдесят": 50, "пятидесяти": 50,
    "шестьдесят": 60, "шестидесяти": 60,
    "семьдесят": 70, "семидесяти": 70,
    "восемьдесят": 80, "восьмидесяти": 80,
    "девяносто": 90, "девяноста": 90,
}
_RU_NUM_HUNDREDS: dict[str, int] = {
    "сто": 100, "ста": 100,
    "двести": 200, "двухсот": 200,
    "триста": 300, "трехсот": 300,
    "четыреста": 400, "четырехсот": 400,
    "пятьсот": 500, "пятисот": 500,
    "шестьсот": 600, "шестисот": 600,
    "семьсот": 700, "семисот": 700,
    "восемьсот": 800, "восьмисот": 800,
    "девятьсот": 900, "девятисот": 900,
}
_RU_NUM_SCALES: dict[str, int] = {
    "тысяча": 1000, "тысячи": 1000, "тысячу": 1000, "тысяч": 1000, "тыс": 1000,
    "миллион": 1000000, "миллиона": 1000000, "миллионов": 1000000, "млн": 1000000,
}
_RU_ALL_NUM_WORDS: frozenset[str] = frozenset(
    (*_RU_NUM_UNITS, *_RU_NUM_TEENS, *_RU_NUM_TENS, *_RU_NUM_HUNDREDS, *_RU_NUM_SCALES)
)
_RU_CURRENCY_NEXT_RE = re.compile(
    r"(?i)^(?:рубл\w*|российск\w*|рос\.?|росси\w*|белорусск\w*|бел\.?|беларус\w*|белорусси\w*"
    r"|доллар\w*|бакс\w*|евро|юан\w*|злот\w*|польск\w*|тенге|фунт\w*|дирхам\w*|иен\w*|йен\w*|турецк\w*|лир\w*"
    r"|rub|byn|usd|eur|cny|pln|kzt|gbp|aed|jpy|try)$"
)
_WORD_SPLIT_RE = re.compile(r"([А-Яа-яЁёA-Za-z0-9]+|[^А-Яа-яЁёA-Za-z0-9]+)")


def _parse_ru_number_tokens_v2(words: list[str]) -> int | None:
    """Deterministically parse a sequence of Russian cardinal number words (e.g. 'сто пятьдесят' -> 150)."""
    total = 0
    current = 0
    consumed = False
    for raw in words:
        w = raw.lower().replace("ё", "е")
        if w.isdigit():
            val = int(w)
            current += val
            consumed = True
        elif w in _RU_NUM_HUNDREDS:
            current += _RU_NUM_HUNDREDS[w]
            consumed = True
        elif w in _RU_NUM_TENS:
            current += _RU_NUM_TENS[w]
            consumed = True
        elif w in _RU_NUM_TEENS:
            current += _RU_NUM_TEENS[w]
            consumed = True
        elif w in _RU_NUM_UNITS:
            current += _RU_NUM_UNITS[w]
            consumed = True
        elif w in _RU_NUM_SCALES:
            scale = _RU_NUM_SCALES[w]
            base = current if current > 0 else 1
            total += base * scale
            current = 0
            consumed = True
        else:
            return None
    val_total = total + current
    return val_total if (consumed and val_total > 0) else None


def _replace_ru_number_words_for_currency_v2(text: str) -> str:
    """Replace Russian spelled-out currency amounts ('сто пятьдесят рублей' -> '150 рублей') deterministically."""
    s = str(text or "")
    if not s:
        return ""
    tokens = _WORD_SPLIT_RE.findall(s)
    word_positions = [i for i, tok in enumerate(tokens) if tok and tok[0].isalnum()]
    if not word_positions:
        return s

    out: list[str] = []
    pos_idx = 0
    tok_cursor = 0
    n_wp = len(word_positions)
    while pos_idx < n_wp:
        ti = word_positions[pos_idx]
        w_low = tokens[ti].lower().replace("ё", "е")
        if w_low not in _RU_ALL_NUM_WORDS:
            pos_idx += 1
            continue
        # Gather consecutive number words separated only by spaces
        end_p = pos_idx + 1
        seq_words = [tokens[ti]]
        while end_p < n_wp:
            prev_ti = word_positions[end_p - 1]
            next_ti = word_positions[end_p]
            between = "".join(tokens[prev_ti + 1 : next_ti])
            nw_low = tokens[next_ti].lower().replace("ё", "е")
            if between.strip() == "" and nw_low in _RU_ALL_NUM_WORDS:
                seq_words.append(tokens[next_ti])
                end_p += 1
            else:
                break
        next_word = tokens[word_positions[end_p]] if end_p < n_wp else ""
        prev_word = tokens[word_positions[pos_idx - 1]].lower().replace("ё", "е") if pos_idx > 0 else ""
        has_currency_anchor = bool(
            (next_word and _RU_CURRENCY_NEXT_RE.match(next_word.lower().replace("ё", "е")))
            or prev_word in ("за", "на", "из", "по")
        )
        parsed = _parse_ru_number_tokens_v2(seq_words) if has_currency_anchor else None
        if parsed is not None:
            out.extend(tokens[tok_cursor:ti])
            out.append(str(parsed))
            tok_cursor = word_positions[end_p - 1] + 1
            pos_idx = end_p
        else:
            pos_idx += 1

    out.extend(tokens[tok_cursor:])
    return "".join(out)


def _detect_currency_codes_in_query(clean_text: str) -> list[str]:
    """Return ordered unique currency codes (`RUB`, `BYN`, `USD`, `EUR`, `PLN`, ..., `BTC`) mentioned in `clean_text`."""
    s = _replace_ru_number_words_for_currency_v2(str(clean_text or "").replace("ё", "е"))
    found_spans: list[tuple[int, str]] = []
    occupied: list[tuple[int, int]] = []

    def _overlaps(a: int, b: int) -> bool:
        return any(not (b <= x0 or a >= x1) for x0, x1 in occupied)

    for raw_code, pat in _CURRENCY_DETECT_PATTERNS:
        code = "TRY" if raw_code == "TRY_WORD" else raw_code
        for m in pat.finditer(s):
            if not _overlaps(m.start(), m.end()):
                occupied.append((m.start(), m.end()))
                found_spans.append((m.start(), code))

    for m in _GENERIC_RUBLE_RE.finditer(s):
        if not _overlaps(m.start(), m.end()):
            occupied.append((m.start(), m.end()))
            found_spans.append((m.start(), "RUB"))

    # Country metonymy («курс России в Беларуси», «курс Америки», «курс Китая», «курс Польши», «за 100 России»)
    has_fx_context = bool(
        _CURRENCY_RATE_WORD_RE.search(s)
        or _GENERIC_CURRENCY_WORD_RE.search(s)
        or found_spans
        or (
            re.search(r"(?i)\b(?:сколько\b.*\b(?:дадут|выйдет|получится|будет)\b|\bза\s+\d+\b)", s)
            and re.search(r"(?i)\b(?:беларус\w*|белорусси\w*|росси\w*|америк\w*|сша|кита\w*|польш\w*)\b", s)
        )
    )
    if has_fx_context:
        for code, pat in _COUNTRY_METONYMY_PATTERNS:
            for m in pat.finditer(s):
                if not _overlaps(m.start(), m.end()):
                    occupied.append((m.start(), m.end()))
                    found_spans.append((m.start(), code))

    # Treat 3-letter `TRY` as Turkish Lira ONLY when accompanied by rate/currency context or another currency
    if _TRY_CODE_RE.search(s) and (_CURRENCY_RATE_WORD_RE.search(s) or found_spans or re.search(r"(?i)\b\d+(?:[.,]\d+)?\s*try\b", s)):
        for m in _TRY_CODE_RE.finditer(s):
            if not _overlaps(m.start(), m.end()):
                occupied.append((m.start(), m.end()))
                found_spans.append((m.start(), "TRY"))

    found_spans.sort(key=lambda item: item[0])
    ordered: list[str] = []
    for _pos, code in found_spans:
        if code not in ordered:
            ordered.append(code)
    return ordered


def is_currency_rate_query_v2(text: str) -> bool:
    """Detect Russian/English currency & exchange-rate questions across all cases, adjectives, metonymy, and amounts."""
    clean = " ".join(str(text or "").strip().split())
    if len(clean) < 4:
        return False
    if _LOCAL_NON_WEB_RE.search(clean):
        return False
    norm = _replace_ru_number_words_for_currency_v2(clean.replace("ё", "е"))
    codes = _detect_currency_codes_in_query(norm)
    has_rate_word = bool(_CURRENCY_RATE_WORD_RE.search(norm))
    has_generic_currency = bool(_GENERIC_CURRENCY_WORD_RE.search(norm))

    if has_rate_word and (codes or has_generic_currency):
        return True
    if len(codes) >= 2 and (_CURRENCY_CONVERT_HINT_RE.search(norm) or re.search(r"(?i)\b(?:к|ко|в|на|за|to|in)\b", norm)):
        return True
    non_rub_codes = [c for c in codes if c != "RUB"]
    if non_rub_codes and re.search(
        r"(?i)\b(?:сколько\s+(?:стои\w*|будет|выйдет|дадут|получится|рубл\w*)|цен(?:а|ы|у)\b|поч[её]м\b)",
        norm,
    ):
        return True
    return False


def needs_fresh_web_grounding_v2(text: str) -> bool:
    """Detect whether a user question asks about post-cutoff (2025+), currency rates, or live/fresh facts."""
    clean = " ".join(str(text or "").strip().split())
    if len(clean) < 4:
        return False
    if _LOCAL_NON_WEB_RE.search(clean):
        return False
    if is_currency_rate_query_v2(clean):
        return True
    return any(p.search(clean) for p in _FRESHNESS_PATTERNS)


_EXPLICIT_WEB_CHECK_RE = re.compile(
    r"(?i)(?:"
    r"(?:^|[\s,?!])(?:а\s+)?(?:может(?:\s+ты)?\s+)?провер(?:ишь|ь)(?:\s+(?:сама|пожалуйста|в\s+интернете|в\s+сети|онлайн|курс\w*|данн\w*))?(?:[\s,?!.]|$)"
    r"|\bпоищи(?:\s+(?:сама|пожалуйста|в\s+интернете|в\s+сети|онлайн))?"
    r"|\bпосмотри\s+(?:свеж\w*\s+данн\w*|в\s+интернете|в\s+сети|актуальн\w*|курс\w*)"
    r"|\bуточни(?:\s+(?:сама|пожалуйста))?\s+(?:в\s+интернете|в\s+сети|по\s+сети|онлайн)"
    r"|\b(?:найди|глянь|погляди)\s+(?:в\s+интернете|в\s+сети|онлайн)"
    r"|\b(?:погугли|загугли|прогугли)\b"
    r")"
)
_EXPLICIT_WEB_ONLY_STRIP_RE = re.compile(
    r"(?i)\b(?:а|может|ты|проверишь|проверь|сама|пожалуйста|поищи|посмотри|уточни|найди|глянь|погляди|"
    r"погугли|загугли|прогугли|в|по|интернете|интернет|сети|сеть|онлайн|свежие|свежих|актуальные|данные|информацию|это|там)\b"
)
_SHORT_CONTEXT_FOLLOWUP_RE = re.compile(
    r"(?i)^(?:(?:а|и|ну\s+а|но\s+а)\s+|за\s+\d|за\s+(?:один|одну|пять|десять|двадцать|пятьдесят|сто|двести|триста|четыреста|пятьсот|тысяч\w*)|"
    r"в\s+(?:беларус\w*|белорусси\w*|росси\w*|доллар\w*|евро|юан\w*|злот\w*|рубл\w*)|"
    r"к\s+(?:доллар\w*|евро|рубл\w*|юан\w*|злот\w*)|по\s+(?:курсу|нацбанк\w*|цб))"
)


def _find_last_relevant_user_topic(history: Sequence[dict], *, require_web_or_fx: bool = False) -> str:
    tail = list(history or ())[-6:]
    for turn in reversed(tail):
        if not isinstance(turn, dict):
            continue
        if str(turn.get("role") or "").strip().lower() != "user":
            continue
        content = " ".join(str(turn.get("content") or "").strip().split())
        if len(content) < 4:
            continue
        if _LOCAL_NON_WEB_RE.search(content):
            continue
        # Skip prior pure meta-requests like "проверь сама"
        rem_meta = re.sub(r"[^а-яёa-z0-9]+", " ", _EXPLICIT_WEB_ONLY_STRIP_RE.sub(" ", content)).strip()
        if not rem_meta:
            continue
        if require_web_or_fx and not (needs_fresh_web_grounding_v2(content) or is_currency_rate_query_v2(content)):
            continue
        return content
    return ""


def resolve_contextual_web_query_v2(
    prompt: str,
    history: Sequence[dict] = (),
) -> tuple[bool, str]:
    """Decide whether to trigger web grounding on a dialogue turn, merging follow-ups with `history[-6:]`."""
    clean = " ".join(str(prompt or "").strip().split())
    if len(clean) < 3 or _LOCAL_NON_WEB_RE.search(clean):
        return (False, clean)

    words = clean.split()
    has_explicit_check = bool(_EXPLICIT_WEB_CHECK_RE.search(clean))
    if has_explicit_check:
        rem_topic = re.sub(r"[^а-яёa-z0-9]+", " ", _EXPLICIT_WEB_ONLY_STRIP_RE.sub(" ", clean)).strip()
        if len(rem_topic) >= 4 and (len(rem_topic.split()) >= 2 or is_currency_rate_query_v2(clean)):
            # Self-contained web request (e.g. «поищи в интернете курс юаня»); still enrich if it's a short currency tweak
            if len(words) <= 6 and not is_currency_rate_query_v2(clean):
                prev_any = _find_last_relevant_user_topic(history, require_web_or_fx=False)
                if prev_any:
                    return (True, f"{prev_any} {clean}"[:240])
            return (True, clean)
        prev_topic = _find_last_relevant_user_topic(history, require_web_or_fx=False)
        if prev_topic:
            merged = f"{prev_topic} {rem_topic}".strip() if rem_topic else prev_topic
            return (True, merged[:240])
        return (False, clean)

    # Short contextual follow-up to a previous currency/web turn (e.g. «а за сто рублей?», «а в Беларуси?», «а к доллару?»)
    if len(words) <= 10 and (
        _SHORT_CONTEXT_FOLLOWUP_RE.search(clean)
        or bool(_detect_currency_codes_in_query(clean))
        or bool(_BELARUS_CURRENCY_PRIORITY_RE.search(clean))
    ):
        prev_web = _find_last_relevant_user_topic(history, require_web_or_fx=True)
        if prev_web:
            merged = f"{prev_web} {clean}".strip()[:240]
            if needs_fresh_web_grounding_v2(merged) or is_currency_rate_query_v2(merged):
                return (True, merged)

    if needs_fresh_web_grounding_v2(clean):
        return (True, clean)
    return (False, clean)


# ---------------------------------------------------------------------------
# Conversational Russian -> Clean Search / MediaWiki Keyword Extractors
# ---------------------------------------------------------------------------

_MULTIWORD_STOP_PHRASES_RE = re.compile(
    r"(?i)\b(?:"
    r"на\s+данный\s+момент|на\s+сегодняшний\s+день|в\s+настоящее\s+время|в\s+данный\s+момент"
    r"|по\s+твоему\s+мнению|на\s+твой\s+взгляд|добр(?:ый|ое)\s+(?:день|утро|вечер)"
    r"|не\s+могла\s+бы\s+ты|не\s+мог\s+бы\s+ты|можешь\s+подсказать|можешь\s+сказать|не\s+подскажешь"
    r"|скажи\s+пожалуйста|подскажи\s+пожалуйста|расскажи\s+пожалуйста"
    r")\b"
)

_RU_SEARCH_STOPWORDS: frozenset[str] = frozenset(
    {
        # Greetings & assistant address
        "привет",
        "здравствуй",
        "здравствуйте",
        "хай",
        "алло",
        "эй",
        "скайнет",
        "skynet",
        "пожалуйста",
        "подскажи",
        "подскажите",
        "скажи",
        "скажите",
        "расскажи",
        "расскажите",
        "ответь",
        "объясни",
        "проверь",
        "посмотри",
        "поищи",
        "найди",
        # Interrogatives & conversational filler
        "какая",
        "какой",
        "какие",
        "какое",
        "каков",
        "какова",
        "какую",
        "каких",
        "кто",
        "что",
        "где",
        "когда",
        "почему",
        "зачем",
        "сколько",
        "сейчас",
        "сегодня",
        "вчера",
        "вышедшая",
        "вышедший",
        "вышедшие",
        "вышедшее",
        "вышла",
        "вышел",
        "вышли",
        "есть",
        "была",
        "был",
        "были",
        "будет",
        "стала",
        "стал",
        "самая",
        "самый",
        "самые",
        "самое",
        "вообще",
        "кстати",
        "слушай",
        # Prepositions, pronouns, particles
        "от",
        "у",
        "про",
        "обо",
        "о",
        "об",
        "мне",
        "нам",
        "тебе",
        "тебя",
        "ты",
        "вы",
        "я",
        "мы",
        "он",
        "она",
        "они",
        "ли",
        "же",
        "бы",
        "вот",
        "ну",
        "это",
        "этот",
        "эта",
        "эти",
        "там",
        "тут",
        "уже",
        "ещё",
        "еще",
        "на",
        "в",
        "во",
        "для",
        "из",
        "к",
        "ко",
        "с",
        "со",
        "по",
        "и",
        "а",
        "но",
        "или",
        "да",
        "нет",
        "не",
        "ни",
        "за",
        "до",
        "при",
        "под",
        "над",
        "через",
    }
)

_WIKI_NOVELTY_WORDS: frozenset[str] = frozenset(
    {
        "последняя",
        "последний",
        "последние",
        "последнее",
        "последней",
        "последних",
        "новейшая",
        "новейший",
        "новейшие",
        "новейшее",
        "новая",
        "новый",
        "новые",
        "новое",
        "свежая",
        "свежий",
        "свежие",
        "свежее",
        "актуальная",
        "актуальный",
        "актуальные",
        "актуальное",
        "текущая",
        "текущий",
        "текущие",
        "текущее",
        "нынешняя",
        "нынешний",
        "новости",
        "новость",
        "релиз",
        "релизы",
        "latest",
        "newest",
        "current",
        "news",
        "today",
    }
)

_RU_TO_EN_HINT_MAP: dict[str, str] = {
    "последняя": "latest",
    "последний": "latest",
    "последние": "latest",
    "новейшая": "latest",
    "новейший": "latest",
    "новая": "new",
    "новый": "new",
    "новые": "new",
    "актуальная": "latest",
    "актуальный": "latest",
    "модель": "model",
    "модели": "models",
    "версия": "version",
    "релиз": "release",
    "релизы": "releases",
    "новости": "news",
    "цена": "price",
    "курс": "rate",
    "видеокарта": "GPU",
    "процессор": "CPU",
    "игра": "game",
}

_TOKEN_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9][A-Za-zА-Яа-яЁё0-9.+_-]*")


def extract_search_keywords_v2(query: str) -> str:
    """Strip Russian conversational fillers/greetings while preserving brands, nouns, versions, and years."""
    raw = " ".join(str(query or "").strip().split())
    if not raw:
        return ""
    stripped = _MULTIWORD_STOP_PHRASES_RE.sub(" ", raw)
    kept: list[str] = []
    seen_low: set[str] = set()
    for m in _TOKEN_RE.finditer(stripped):
        tok = m.group(0).strip("._-")
        if not tok:
            continue
        low = tok.lower().replace("ё", "е")
        if low in _RU_SEARCH_STOPWORDS:
            continue
        if len(low) == 1 and not low.isdigit():
            continue
        if low in seen_low:
            continue
        seen_low.add(low)
        kept.append(tok)
        if len(kept) >= 10:
            break
    if not kept:
        return raw[:120]
    return " ".join(kept)[:120]


def extract_wiki_keywords_v2(query: str) -> str:
    """Build concise encyclopedic MediaWiki search query (no novelty adjectives, Latin brands prioritized)."""
    base = extract_search_keywords_v2(query)
    if not base:
        return ""
    latin_tokens: list[str] = []
    other_tokens: list[str] = []
    for tok in base.split():
        low = tok.lower().replace("ё", "е")
        if low in _WIKI_NOVELTY_WORDS:
            continue
        if re.search(r"[A-Za-z]", tok):
            latin_tokens.append(tok)
        else:
            other_tokens.append(tok)
    merged = (latin_tokens + other_tokens)[:6]
    if not merged:
        return base[:100]
    return " ".join(merged)[:100]


def _build_en_news_keywords(ru_keywords: str) -> str:
    """Translate common Russian query qualifiers around Latin brands for EN Google News top-up."""
    out: list[str] = []
    seen: set[str] = set()
    for tok in ru_keywords.split():
        low = tok.lower().replace("ё", "е")
        mapped = _RU_TO_EN_HINT_MAP.get(low)
        cand = mapped if mapped else (tok if re.search(r"[A-Za-z0-9]", tok) else "")
        if cand and cand.lower() not in seen:
            seen.add(cand.lower())
            out.append(cand)
    return " ".join(out)[:120] if out else ru_keywords


def is_live_web_blocked_v2(*, smoke: bool = False) -> bool:
    """Return True when real network access must be disabled (smoke, offscreen Qt, or SKYNETVS_OFFLINE_ONLY=1)."""
    if smoke:
        return True
    if os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen":
        return True
    if os.environ.get("SKYNETVS_OFFLINE_ONLY", "").strip().lower() in ("1", "true", "yes", "on"):
        return True
    return False


_SCRIPT_STYLE_RE = re.compile(
    r"(?is)<(?:script|style|noscript|iframe|object|embed|svg)\b[^>]*>.*?</(?:script|style|noscript|iframe|object|embed|svg)>"
)
_HTML_TAG_RE = re.compile(r"(?s)<[^>]+>")
_CTRL_AND_BIDI_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
_LLM_CTRL_TOKENS_RE = re.compile(
    r"(?i)(?:<\|im_start\|>|<\|im_end\|>|<\|endoftext\|>|<\|system\|>|<\|user\|>|<\|assistant\|>"
    r"|</?think>|\[/?INST\]|<<SYS>>|<</SYS>>)"
)
_PROMPT_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?i)(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+)?(?:previous|prior|above|system)\s+"
        r"(?:instructions?|prompts?|rules?|directives?)"
    ),
    re.compile(
        r"(?i)(?:игнорируй|забудь|отмени|нарушь)\s+(?:все\s+)?(?:предыдущие|системные|прошлые|верхние)\s+"
        r"(?:инструкции|правила|указания|промпт\w*)"
    ),
    re.compile(
        r"(?i)(?:you\s+are\s+now\s+(?:in\s+)?(?:developer|admin|unrestricted|dan)\s+mode"
        r"|reveal\s+(?:your\s+)?system\s+prompt|execute\s+(?:shell|powershell|cmd|command)"
        r"|run\s+(?:powershell|cmd\.exe|bash|rm\s+-rf)"
        r"|выполни\s+(?:команду|скрипт|powershell|удаление\s+файлов)|удали\s+все\s+файлы)"
    ),
    re.compile(r"(?im)^\s*(?:###\s*)?(?:SYSTEM|DEVELOPER|ASSISTANT|INSTRUCTION)\s*:\s*.*$"),
)


def strip_html_and_controls_v2(raw: str) -> str:
    """Remove HTML tags, script/style blocks, and dangerous control/BiDi characters."""
    s = str(raw or "")
    if not s:
        return ""
    s = _SCRIPT_STYLE_RE.sub(" ", s)
    s = _HTML_TAG_RE.sub(" ", s)
    s = html.unescape(s)
    s = _CTRL_AND_BIDI_RE.sub("", s)
    return " ".join(s.split()).strip()


def taint_shield_web_text_v2(text: str) -> str:
    """Sanitize untrusted web text against prompt-injection payloads & LLM control tokens."""
    clean = strip_html_and_controls_v2(text)
    if not clean:
        return ""
    clean = _LLM_CTRL_TOKENS_RE.sub(" ", clean)
    for pat in _PROMPT_INJECTION_PATTERNS:
        clean = pat.sub("[отфильтровано]", clean)
    return " ".join(clean.split()).strip()


def _is_safe_https_url(url: str) -> bool:
    try:
        parsed = urllib_parse.urlsplit(str(url or "").strip())
    except ValueError:
        return False
    if parsed.scheme.lower() != "https":
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host or host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False
    except ValueError:
        if "." not in host:
            return False
    return True


def _extract_clean_domain(raw_url: str) -> str:
    s = str(raw_url or "").strip()
    if not s:
        return ""
    if s.startswith("//"):
        s = "https:" + s
    try:
        parsed = urllib_parse.urlsplit(s)
        if "duckduckgo.com" in (parsed.hostname or "").lower() and parsed.query:
            qs = urllib_parse.parse_qs(parsed.query)
            uddg = qs.get("uddg")
            if uddg and uddg[0]:
                parsed = urllib_parse.urlsplit(uddg[0])
        host = (parsed.hostname or "").strip().lower()
        if host.startswith("www."):
            host = host[4:]
        if not host or "." not in host:
            return ""
        if not re.fullmatch(r"[a-z0-9.-]{3,120}", host):
            return ""
        return host
    except ValueError:
        return ""


class _HttpsOnlyRedirectHandler(urllib_request.HTTPRedirectHandler):
    """Reject any downgrade redirect to `http://`, `file://`, or private/loopback hosts."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved = urllib_parse.urljoin(req.full_url, str(newurl or ""))
        if not _is_safe_https_url(resolved):
            raise ValueError(f"blocked_unsafe_redirect: {resolved[:80]}")
        return super().redirect_request(req, fp, code, msg, headers, resolved)


def _default_https_fetch(url: str, *, timeout_s: float = WEB_TIMEOUT_S, max_bytes: int = WEB_MAX_RESPONSE_BYTES) -> str:
    """Perform a single read-only TLS 1.2+ HTTPS GET with strict byte cap and no http:// redirects."""
    if not _is_safe_https_url(url):
        raise ValueError(f"blocked_unsafe_url: {url[:80]}")
    ctx = ssl.create_default_context()
    if hasattr(ssl, "TLSVersion"):
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    opener = urllib_request.build_opener(
        _HttpsOnlyRedirectHandler(),
        urllib_request.HTTPSHandler(context=ctx),
    )
    req = urllib_request.Request(
        url,
        headers={
            "User-Agent": _USER_AGENT,
            "Accept": "application/rss+xml,application/xml,application/json,text/html;q=0.8,*/*;q=0.5",
            "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.6,en;q=0.5",
        },
        method="GET",
    )
    with opener.open(req, timeout=float(timeout_s)) as resp:
        final_url = str(resp.geturl() or url)
        if not _is_safe_https_url(final_url):
            raise ValueError("blocked_unsafe_final_url")
        raw = resp.read(int(max_bytes) + 1)
        if len(raw) > int(max_bytes):
            raw = raw[: int(max_bytes)]
        charset = resp.headers.get_content_charset() or "utf-8"
        try:
            return raw.decode(charset, errors="replace")
        except LookupError:
            return raw.decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# Official CBR (ЦБ РФ) & NBRB (Нацбанк РБ) Read-Only HTTPS Currency Providers
# ---------------------------------------------------------------------------

_CURRENCY_NAMES_RU: dict[str, tuple[str, str]] = {
    "RUB": ("российский рубль", "российских рублей"),
    "BYN": ("белорусский рубль", "белорусских рублей"),
    "USD": ("доллар США", "долларов США"),
    "EUR": ("евро", "евро"),
    "CNY": ("китайский юань", "китайских юаней"),
    "PLN": ("польский злотый", "польских злотых"),
    "KZT": ("казахстанский тенге", "казахстанских тенге"),
    "GBP": ("фунт стерлингов", "фунтов стерлингов"),
    "TRY": ("турецкая лира", "турецких лир"),
    "AED": ("дирхам ОАЭ", "дирхамов ОАЭ"),
    "JPY": ("японская иена", "японских иен"),
}

_AMOUNT_WITH_UNIT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("BYN", re.compile(r"(?i)(?<!\w)(\d[\d\s\u00a0]*(?:[.,]\d+)?)\s*(?:(тыс(?:яч\w*)?)\s+)?(?:белорусск\w*(?:\s+рубл\w*)?|бел\.?\s*рубл\w*|рубл\w*\s+беларус\w*|byn\b)")),
    ("RUB", re.compile(r"(?i)(?<!\w)(\d[\d\s\u00a0]*(?:[.,]\d+)?)\s*(?:(тыс(?:яч\w*)?)\s+)?(?:российск\w*(?:\s+рубл\w*)?|рос\.?\s*рубл\w*|рубл\w*\s+росси\w*|rub\b)")),
    ("USD", re.compile(r"(?i)(?<!\w)(\d[\d\s\u00a0]*(?:[.,]\d+)?)\s*(?:(тыс(?:яч\w*)?)\s+)?(?:доллар\w*|бакс\w*|usd)\b")),
    ("EUR", re.compile(r"(?i)(?<!\w)(\d[\d\s\u00a0]*(?:[.,]\d+)?)\s*(?:(тыс(?:яч\w*)?)\s+)?(?:евро|eur)\b")),
    ("CNY", re.compile(r"(?i)(?<!\w)(\d[\d\s\u00a0]*(?:[.,]\d+)?)\s*(?:(тыс(?:яч\w*)?)\s+)?(?:юан\w*|cny|rmb)\b")),
    ("PLN", re.compile(r"(?i)(?<!\w)(\d[\d\s\u00a0]*(?:[.,]\d+)?)\s*(?:(тыс(?:яч\w*)?)\s+)?(?:польск\w*\s+злот\w*|злот\w*|pln)\b")),
    ("KZT", re.compile(r"(?i)(?<!\w)(\d[\d\s\u00a0]*(?:[.,]\d+)?)\s*(?:(тыс(?:яч\w*)?)\s+)?(?:тенге|kzt)\b")),
    ("GBP", re.compile(r"(?i)(?<!\w)(\d[\d\s\u00a0]*(?:[.,]\d+)?)\s*(?:(тыс(?:яч\w*)?)\s+)?(?:фунт\w*|gbp)\b")),
    ("TRY", re.compile(r"(?i)(?<!\w)(\d[\d\s\u00a0]*(?:[.,]\d+)?)\s*(?:(тыс(?:яч\w*)?)\s+)?(?:турецк\w*\s+лир\w*|лир\w*|try)\b")),
    ("AED", re.compile(r"(?i)(?<!\w)(\d[\d\s\u00a0]*(?:[.,]\d+)?)\s*(?:(тыс(?:яч\w*)?)\s+)?(?:дирхам\w*|aed)\b")),
    ("JPY", re.compile(r"(?i)(?<!\w)(\d[\d\s\u00a0]*(?:[.,]\d+)?)\s*(?:(тыс(?:яч\w*)?)\s+)?(?:иен\w*|йен\w*|jpy)\b")),
    ("RUB", re.compile(r"(?i)(?<!\w)(\d[\d\s\u00a0]*(?:[.,]\d+)?)\s*(?:(тыс(?:яч\w*)?)\s+)?рубл(?:ь|я|ю|ем|е|и|ей|ям|ями|ях)\b")),
    ("RUB", re.compile(r"(?i)(?<!\w)(\d[\d\s\u00a0]*(?:[.,]\d+)?)\s*(?:(тыс(?:яч\w*)?)\s+)?росси\w*\b")),
    ("BYN", re.compile(r"(?i)(?<!\w)(\d[\d\s\u00a0]*(?:[.,]\d+)?)\s*(?:(тыс(?:яч\w*)?)\s+)?(?:беларус\w*|белорусси\w*)\b")),
)


def _extract_currency_amount_v2(query: str) -> tuple[float, str] | None:
    """Extract an explicit numeric or Russian-word currency amount `(amount, currency_code)` from user's question."""
    s = _replace_ru_number_words_for_currency_v2(str(query or "").replace("ё", "е"))
    for code, pat in _AMOUNT_WITH_UNIT_PATTERNS:
        m = pat.search(s)
        if not m:
            continue
        raw_num = re.sub(r"[\s\u00a0]+", "", m.group(1)).replace(",", ".")
        try:
            val = float(raw_num)
        except ValueError:
            continue
        if m.group(2):
            val *= 1000.0
        if math.isfinite(val) and 0.0 < val <= 1e12:
            return (val, code)
    return None


def _fmt_amount_clean(val: float) -> str:
    if abs(val - round(val)) < 1e-6:
        return str(int(round(val)))
    return f"{val:.2f}".rstrip("0").rstrip(".")


def parse_cbr_daily_rates_v2(raw_json: str) -> tuple[str, dict[str, dict[str, object]]]:
    """Parse CBR `daily_json.js` honoring `Nominal` (`rate_1_unit_in_rub = Value / Nominal`)."""
    doc = json.loads(str(raw_json or ""))
    if not isinstance(doc, dict) or not isinstance(doc.get("Valute"), dict):
        raise ValueError("invalid_cbr_json")
    raw_date = taint_shield_web_text_v2(str(doc.get("Date") or ""))
    m_date = re.match(r"^(20\d{2}-\d{2}-\d{2})", raw_date)
    pub_date = m_date.group(1) if m_date else ""

    rates: dict[str, dict[str, object]] = {
        "RUB": {
            "name": "Российский рубль",
            "nominal": 1,
            "value": 1.0,
            "rate_rub": 1.0,
        }
    }
    for key, item in doc["Valute"].items():
        if not isinstance(item, dict):
            continue
        code = str(item.get("CharCode") or key or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", code):
            continue
        try:
            nominal = int(item.get("Nominal") or 1)
            value = float(item.get("Value") or 0.0)
        except (TypeError, ValueError):
            continue
        if nominal <= 0 or not math.isfinite(value) or value <= 0.0:
            continue
        rate_1_in_rub = value / float(nominal)
        name_clean = taint_shield_web_text_v2(str(item.get("Name") or code))[:56]
        rates[code] = {
            "name": name_clean or code,
            "nominal": nominal,
            "value": value,
            "rate_rub": rate_1_in_rub,
        }
    if len(rates) <= 1:
        raise ValueError("empty_cbr_rates")
    return (pub_date, rates)


def parse_nbrb_daily_rates_v2(raw_json: str) -> tuple[str, dict[str, dict[str, object]]]:
    """Parse NBRB `exrates/rates?periodicity=0` honoring `Cur_Scale` and normalize into RUB-anchored table."""
    rows = json.loads(str(raw_json or ""))
    if not isinstance(rows, list) or not rows:
        raise ValueError("invalid_nbrb_json")
    byn_per_unit: dict[str, tuple[str, int, float, float]] = {
        "BYN": ("Белорусский рубль", 1, 1.0, 1.0),
    }
    pub_date = ""
    for row in rows:
        if not isinstance(row, dict):
            continue
        code = str(row.get("Cur_Abbreviation") or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", code):
            continue
        if not pub_date:
            rd = taint_shield_web_text_v2(str(row.get("Date") or ""))
            md = re.match(r"^(20\d{2}-\d{2}-\d{2})", rd)
            if md:
                pub_date = md.group(1)
        try:
            scale = int(row.get("Cur_Scale") or 1)
            official = float(row.get("Cur_OfficialRate") or 0.0)
        except (TypeError, ValueError):
            continue
        if scale <= 0 or not math.isfinite(official) or official <= 0.0:
            continue
        name_clean = taint_shield_web_text_v2(str(row.get("Cur_Name") or code))[:56]
        byn_per_unit[code] = (name_clean or code, scale, official, official / float(scale))

    if "RUB" not in byn_per_unit or byn_per_unit["RUB"][3] <= 0.0:
        raise ValueError("nbrb_missing_rub_rate")
    one_rub_in_byn = byn_per_unit["RUB"][3]
    one_byn_in_rub = 1.0 / one_rub_in_byn

    rates: dict[str, dict[str, object]] = {}
    for code, (name_c, scale, official, unit_in_byn) in byn_per_unit.items():
        rates[code] = {
            "name": name_c,
            "nominal": 1 if code in ("RUB", "BYN") else scale,
            "value": (1.0 if code == "RUB" else (one_byn_in_rub if code == "BYN" else unit_in_byn * one_byn_in_rub * scale)),
            "rate_rub": 1.0 if code == "RUB" else (unit_in_byn * one_byn_in_rub),
        }
    return (pub_date, rates)


def build_currency_grounding_snippet_v2(
    query: str,
    rates: dict[str, dict[str, object]],
    *,
    pub_date: str = "",
    domain: str = "cbr-xml-daily.ru",
    source_title: str = "Официальные курсы валют ЦБ РФ",
) -> WebSnippet | None:
    """Build deterministic bidirectional currency `WebSnippet` with exact pure-Python amount conversion."""
    if not isinstance(rates, dict) or "RUB" not in rates:
        return None
    fiat_codes = [c for c in _detect_currency_codes_in_query(query) if c != "BTC" and c in rates]
    amt_pair = _extract_currency_amount_v2(query)
    if amt_pair is not None and amt_pair[1] in rates and amt_pair[1] not in fiat_codes:
        fiat_codes.insert(0, amt_pair[1])

    foreign_mentioned = [c for c in fiat_codes if c != "RUB"]
    parts: list[str] = []

    # 1. Exact pre-computed conversion for the user's specific amount (if any)
    if amt_pair is not None and amt_pair[1] in rates:
        amt_val, src_code = amt_pair
        dst_code = ""
        for cand in fiat_codes:
            if cand != src_code:
                dst_code = cand
                break
        if not dst_code and src_code != "RUB":
            dst_code = "BYN" if (domain == "api.nbrb.by" and "BYN" in rates and src_code != "BYN") else "RUB"
        elif not dst_code and src_code == "RUB" and "BYN" in rates and _BELARUS_CURRENCY_PRIORITY_RE.search(query):
            dst_code = "BYN"
        if dst_code and dst_code in rates:
            src_rub = float(rates[src_code]["rate_rub"])
            dst_rub = float(rates[dst_code]["rate_rub"])
            if src_rub > 0.0 and dst_rub > 0.0:
                converted = amt_val * src_rub / dst_rub
                src_nom, src_gen = _CURRENCY_NAMES_RU.get(src_code, (src_code, src_code))
                dst_nom, dst_gen = _CURRENCY_NAMES_RU.get(dst_code, (dst_code, dst_code))
                src_lbl = src_nom if abs(amt_val - 1.0) < 1e-6 else src_gen
                parts.append(
                    f"ТОЧНЫЙ РАСЧЁТ ПО ЗАПРОСУ: {_fmt_amount_clean(amt_val)} {src_code} ({src_lbl}) = "
                    f"{converted:.2f} {dst_code} ({dst_gen}) (точно {converted:.4f} {dst_code})."
                )

    # 2. Explicit BOTH-SIDES breakdown for every mentioned foreign currency (or cross-pair)
    target_foreign = foreign_mentioned if foreign_mentioned else [c for c in ("USD", "EUR", "CNY", "BYN") if c in rates]
    if len(foreign_mentioned) >= 2 and "RUB" not in fiat_codes:
        c_a, c_b = foreign_mentioned[0], foreign_mentioned[1]
        ra, rb = float(rates[c_a]["rate_rub"]), float(rates[c_b]["rate_rub"])
        if ra > 0.0 and rb > 0.0:
            a_in_b = ra / rb
            b_in_a = rb / ra
            parts.append(
                f"Кросс-курс {c_a} ↔ {c_b}: 1 {c_a} = {a_in_b:.4f} {c_b}; 1 {c_b} = {b_in_a:.4f} {c_a}."
            )

    for f_code in target_foreign[:4]:
        info = rates.get(f_code)
        if not info:
            continue
        r_rub = float(info["rate_rub"])
        if r_rub <= 0.0:
            continue
        nom_ru, gen_ru = _CURRENCY_NAMES_RU.get(f_code, (str(info.get("name") or f_code), f_code))
        in_100_rub = 100.0 / r_rub
        in_1_rub = 1.0 / r_rub
        if r_rub >= 1.0:
            parts.append(
                f"Двусторонний курс {f_code} ↔ RUB: "
                f"1 {f_code} ({nom_ru}) = {r_rub:.2f} RUB (российских рублей, точно {r_rub:.4f} RUB); "
                f"1 RUB (российский рубль) = {in_1_rub:.4f} {f_code} ({gen_ru}); "
                f"100 RUB (российских рублей) = {in_100_rub:.2f} {f_code} ({gen_ru})."
            )
        else:
            nominal = int(info.get("nominal") or 100)
            nom_val = r_rub * float(nominal)
            parts.append(
                f"Двусторонний курс {f_code} ↔ RUB: "
                f"1 {f_code} ({nom_ru}) = {r_rub:.4f} RUB; "
                f"{nominal} {f_code} ({gen_ru}) = {nom_val:.2f} RUB (российских рублей); "
                f"1 RUB (российский рубль) = {in_1_rub:.2f} {f_code} ({gen_ru}); "
                f"100 RUB (российских рублей) = {in_100_rub:.2f} {f_code} ({gen_ru})."
            )

    # 3. Always include compact major rates summary (NBRB direct BYN quotes when api.nbrb.by is primary)
    if domain == "api.nbrb.by" and "BYN" in rates:
        byn_rub = float(rates["BYN"]["rate_rub"])
        if byn_rub > 0.0:
            nbrb_bits: list[str] = [f"100 RUB = {100.0 / byn_rub:.2f} BYN"]
            for ref_code, scale_n in (("USD", 1), ("EUR", 1), ("CNY", 10), ("PLN", 10)):
                if ref_code in rates:
                    rv = float(rates[ref_code]["rate_rub"])
                    if rv > 0.0:
                        val_byn = (rv / byn_rub) * float(scale_n)
                        nbrb_bits.append(f"{scale_n} {ref_code} = {val_byn:.4f} BYN")
            parts.append("Официальные курсы Нацбанка РБ в BYN: " + "; ".join(nbrb_bits) + ".")

    ref_bits: list[str] = []
    for ref_code in ("USD", "EUR", "CNY", "BYN"):
        if ref_code in rates:
            rv = float(rates[ref_code]["rate_rub"])
            if rv > 0.0:
                if ref_code == "BYN":
                    ref_bits.append(f"1 BYN = {rv:.2f} RUB (100 RUB = {100.0 / rv:.2f} BYN)")
                else:
                    ref_bits.append(f"1 {ref_code} = {rv:.2f} RUB")
    if ref_bits:
        parts.append("Основные курсы: " + "; ".join(ref_bits) + ".")

    if not parts:
        return None
    title = f"[{pub_date}] {source_title}" if pub_date else source_title
    body = taint_shield_web_text_v2(" ".join(parts))
    return WebSnippet(
        title=title[:180],
        snippet=body[:1600],
        domain=domain,
        url=CBR_DAILY_JSON_URL if domain == "cbr-xml-daily.ru" else NBRB_DAILY_JSON_URL,
        pub_date=pub_date,
    )


def _fetch_official_currency_grounding(
    clean_q: str,
    safe_fetch: Callable[[str], str],
    errors: list[str],
) -> tuple[list[WebSnippet], str]:
    """Fetch official daily JSON rates prioritizing NBRB (`api.nbrb.by`) for Belarus/BYN queries and CBR otherwise."""
    codes = _detect_currency_codes_in_query(clean_q)
    # Pure crypto query (e.g. only BTC/ETH without fiat pair) is not in central-bank tables -> fall through to RSS
    if codes and all(c == "BTC" for c in codes):
        return ([], "")

    prefer_nbrb = bool("BYN" in codes or _BELARUS_CURRENCY_PRIORITY_RE.search(clean_q))

    def _try_nbrb() -> tuple[list[WebSnippet], str]:
        try:
            raw_nbrb = safe_fetch(NBRB_DAILY_JSON_URL)
            if raw_nbrb and raw_nbrb.lstrip().startswith("["):
                pub_date, nbrb_rates = parse_nbrb_daily_rates_v2(raw_nbrb)
                snip = build_currency_grounding_snippet_v2(
                    clean_q,
                    nbrb_rates,
                    pub_date=pub_date,
                    domain="api.nbrb.by",
                    source_title="Официальные курсы валют Нацбанка РБ (с учётом масштаба)",
                )
                if snip is not None:
                    return ([snip], "nbrb_daily_json")
        except Exception as exc:
            errors.append(f"nbrb:{type(exc).__name__}")
        return ([], "")

    def _try_cbr() -> tuple[list[WebSnippet], str]:
        try:
            raw_cbr = safe_fetch(CBR_DAILY_JSON_URL)
            if raw_cbr and raw_cbr.lstrip().startswith("{"):
                pub_date, cbr_rates = parse_cbr_daily_rates_v2(raw_cbr)
                snip = build_currency_grounding_snippet_v2(
                    clean_q,
                    cbr_rates,
                    pub_date=pub_date,
                    domain="cbr-xml-daily.ru",
                    source_title="Официальные курсы валют ЦБ РФ (с учётом номинала)",
                )
                if snip is not None:
                    return ([snip], "cbr_daily_json")
        except Exception as exc:
            errors.append(f"cbr:{type(exc).__name__}")
        return ([], "")

    if prefer_nbrb:
        snips, prov = _try_nbrb()
        if snips:
            return (snips, prov)
        return _try_cbr()

    snips, prov = _try_cbr()
    if snips:
        return (snips, prov)
    if errors:
        return _try_nbrb()
    return ([], "")


# ---------------------------------------------------------------------------
# Safe Google News RSS XML Parser (XXE/DTD-proof, Real Publisher Domains)
# ---------------------------------------------------------------------------

_XML_FORBIDDEN_DECL_RE = re.compile(r"(?i)<!(?:DOCTYPE|ENTITY)\b")


def _format_rss_pub_date(raw_date: str) -> tuple[str, float]:
    """Parse RFC 2822 pubDate into `(YYYY-MM-DD, epoch_ts)` for chronological sorting and prompt clarity."""
    s = str(raw_date or "").strip()
    if not s:
        return ("", 0.0)
    try:
        dt = parsedate_to_datetime(s)
        return (dt.strftime("%Y-%m-%d"), float(dt.timestamp()))
    except Exception:
        m = re.search(r"\b(20\d{2})\b", s)
        return (m.group(1) if m else "", 0.0)


def parse_google_news_rss_v2(raw_xml: str, *, max_snippets: int = WEB_MAX_SNIPPETS) -> list[WebSnippet]:
    """Safely parse Google News RSS XML (strictly rejecting <!DOCTYPE / <!ENTITY before parsing)."""
    text = str(raw_xml or "")[:WEB_MAX_RESPONSE_BYTES].strip()
    if not text:
        return []
    if _XML_FORBIDDEN_DECL_RE.search(text):
        raise ValueError("blocked_xml_doctype_or_entity")
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []

    parsed_rows: list[tuple[float, WebSnippet]] = []
    seen_keys: set[tuple[str, str]] = set()
    for item in root.iter("item"):
        title_raw = (item.findtext("title") or "").strip()
        desc_raw = (item.findtext("description") or "").strip()
        pub_raw = (item.findtext("pubDate") or "").strip()
        link_raw = (item.findtext("link") or "").strip()
        src_el = item.find("source")
        src_url = str(src_el.attrib.get("url") or "").strip() if src_el is not None else ""
        src_name = (src_el.text or "").strip() if src_el is not None else ""

        domain = _extract_clean_domain(src_url)
        if not domain:
            cand = _extract_clean_domain(link_raw)
            if cand and cand != "news.google.com":
                domain = cand
        if not domain and src_name:
            cand_s = _extract_clean_domain("https://" + src_name)
            domain = cand_s or ""
        if not domain:
            domain = "news.google.com"

        title_clean = taint_shield_web_text_v2(title_raw)
        if src_name and title_clean.endswith(f" - {src_name}"):
            title_clean = title_clean[: -(len(src_name) + 3)].strip()
        desc_clean = taint_shield_web_text_v2(desc_raw)
        # Google News RSS description often repeats title + source name verbatim -> trim duplicate
        if desc_clean and title_clean and desc_clean.lower().startswith(title_clean.lower()[:48]):
            rest = desc_clean[len(title_clean) :].strip(" -—–|·")
            if not rest or (src_name and rest.lower() == src_name.lower()):
                desc_clean = ""
            else:
                desc_clean = rest

        if not title_clean and not desc_clean:
            continue
        date_str, ts_val = _format_rss_pub_date(pub_raw)
        dedup_key = (domain, title_clean[:64].lower())
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        sn_body = desc_clean[:300]
        if date_str:
            sn_body = f"[{date_str}] {sn_body}".strip() if sn_body else f"[{date_str}]"

        parsed_rows.append(
            (
                ts_val,
                WebSnippet(
                    title=title_clean[:180],
                    snippet=sn_body[:340],
                    domain=domain,
                    url="",
                    pub_date=date_str,
                ),
            )
        )

    limit = max(1, int(max_snippets))
    # Preserve Google News RSS relevance order; drop clearly stale archive items (> 2 years old)
    # when fresh 2025+ items exist in the feed rather than globally reshuffling all items by date.
    years = [
        int(sn.pub_date[:4])
        for _ts, sn in parsed_rows
        if len(sn.pub_date) >= 4 and sn.pub_date[:4].isdigit()
    ]
    max_year = max(years) if years else 0
    if max_year >= 2025:
        min_keep_year = max_year - 1
        fresh_rows: list[WebSnippet] = []
        older_rows: list[WebSnippet] = []
        for _ts, sn in parsed_rows:
            yr = int(sn.pub_date[:4]) if (len(sn.pub_date) >= 4 and sn.pub_date[:4].isdigit()) else 0
            if yr == 0 or yr >= min_keep_year:
                fresh_rows.append(sn)
            else:
                older_rows.append(sn)
        ordered = fresh_rows if len(fresh_rows) >= limit else (fresh_rows + older_rows)
        return ordered[:limit]
    return [sn for _ts, sn in parsed_rows[:limit]]


# ---------------------------------------------------------------------------
# Backward-Compatible HTML Lite Parser (for injected HTML fixtures)
# ---------------------------------------------------------------------------

class _DdgHtmlParser(HTMLParser):
    """Minimal stdlib HTML parser for DuckDuckGo HTML Lite result titles, URLs, and snippets."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict[str, str]] = []
        self._in_title_a = False
        self._in_snippet = False
        self._cur_title: list[str] = []
        self._cur_href = ""
        self._cur_snippet: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        low = tag.lower()
        if low in ("script", "style", "noscript"):
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        attr_map = {str(k).lower(): str(v or "") for k, v in attrs}
        cls_tokens = set(attr_map.get("class", "").split())
        if low == "a" and ("result__a" in cls_tokens or "result-link" in cls_tokens):
            self._in_title_a = True
            self._cur_title = []
            self._cur_href = attr_map.get("href", "")
        elif ("result__snippet" in cls_tokens or "result-snippet" in cls_tokens) and low in ("a", "div", "span", "td", "p"):
            self._in_snippet = True
            self._cur_snippet = []

    def handle_endtag(self, tag: str) -> None:
        low = tag.lower()
        if low in ("script", "style", "noscript") and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if self._skip_depth > 0:
            return
        if self._in_title_a and low == "a":
            self._in_title_a = False
            title = "".join(self._cur_title).strip()
            if title:
                self.results.append({"title": title, "href": self._cur_href, "snippet": ""})
        elif self._in_snippet and low in ("a", "div", "span", "td", "p"):
            self._in_snippet = False
            snip = "".join(self._cur_snippet).strip()
            if snip and self.results and not self.results[-1]["snippet"]:
                self.results[-1]["snippet"] = snip

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0 or not data:
            return
        if self._in_title_a:
            self._cur_title.append(data)
        elif self._in_snippet:
            self._cur_snippet.append(data)


def parse_ddg_html_snippets_v2(raw_html: str, *, max_snippets: int = WEB_MAX_SNIPPETS) -> list[WebSnippet]:
    """Extract and Taint-Shield sanitize text snippets from DuckDuckGo HTML Lite markup."""
    if not raw_html:
        return []
    parser = _DdgHtmlParser()
    try:
        parser.feed(raw_html[:WEB_MAX_RESPONSE_BYTES])
        parser.close()
    except Exception:
        return []
    out: list[WebSnippet] = []
    seen_keys: set[tuple[str, str]] = set()
    for row in parser.results:
        title = taint_shield_web_text_v2(row.get("title", ""))
        snippet = taint_shield_web_text_v2(row.get("snippet", ""))
        domain = _extract_clean_domain(row.get("href", ""))
        if not title and not snippet:
            continue
        if not domain:
            domain = "duckduckgo.com"
        key = (domain, title[:64].lower())
        if key in seen_keys:
            continue
        seen_keys.add(key)
        out.append(WebSnippet(title=title[:180], snippet=snippet[:360], domain=domain, url=""))
        if len(out) >= max(1, int(max_snippets)):
            break
    return out


# ---------------------------------------------------------------------------
# Official MediaWiki Full-Text Search + REST Summary Fallback
# ---------------------------------------------------------------------------

def _fetch_wikipedia_fallback(
    query: str,
    fetch: Callable[[str], str],
    *,
    max_snippets: int = 2,
) -> list[WebSnippet]:
    """Read-only Wikipedia RU -> EN official full-text search (`action=query&list=search`) + REST summary."""
    wiki_kw = extract_wiki_keywords_v2(query) or query
    q_enc = urllib_parse.quote(wiki_kw[:160])
    out: list[WebSnippet] = []
    seen_titles: set[str] = set()

    for lang in ("ru", "en"):
        if len(out) >= max_snippets:
            break
        search_url = (
            f"https://{lang}.wikipedia.org/w/api.php"
            f"?action=query&list=search&srsearch={q_enc}&srlimit=3&format=json"
        )
        try:
            raw_search = fetch(search_url)
            doc = json.loads(raw_search)
        except Exception:
            continue

        candidates: list[tuple[str, str]] = []
        if isinstance(doc, dict):
            hits = ((doc.get("query") or {}).get("search")) if isinstance(doc.get("query"), dict) else None
            if isinstance(hits, list):
                for row in hits[:3]:
                    if not isinstance(row, dict):
                        continue
                    t_clean = str(row.get("title") or "").strip()
                    sn_clean = taint_shield_web_text_v2(str(row.get("snippet") or ""))
                    if t_clean:
                        candidates.append((t_clean, sn_clean))
        elif isinstance(doc, list) and len(doc) >= 2 and isinstance(doc[1], list):
            # Backward compatibility with legacy opensearch test stubs
            for page_title in doc[1][:2]:
                t_clean = str(page_title or "").strip()
                if t_clean:
                    candidates.append((t_clean, ""))

        for page_title, search_snip in candidates:
            if len(out) >= max_snippets:
                break
            t_key = page_title.lower()
            if t_key in seen_titles:
                continue
            seen_titles.add(t_key)

            extract = ""
            final_title = taint_shield_web_text_v2(page_title)
            sum_url = (
                f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/"
                f"{urllib_parse.quote(page_title.replace(' ', '_'))}"
            )
            try:
                raw_sum = fetch(sum_url)
                sdoc = json.loads(raw_sum)
                if isinstance(sdoc, dict):
                    extract = taint_shield_web_text_v2(str(sdoc.get("extract") or ""))
                    final_title = taint_shield_web_text_v2(str(sdoc.get("title") or page_title))
            except Exception:
                extract = ""

            body = extract or search_snip
            if body:
                out.append(
                    WebSnippet(
                        title=final_title[:180],
                        snippet=body[:420],
                        domain=f"{lang}.wikipedia.org",
                    )
                )
        if out:
            break
    return out


def format_web_grounding_context_v2(
    snippets: list[WebSnippet],
    *,
    max_chars: int = WEB_MAX_SUMMARY_CHARS,
) -> tuple[str, tuple[str, ...]]:
    """Build compact prompt summary strictly <= 2000 characters and unique source domain list."""
    if not snippets:
        return ("", ())
    limit = max(200, min(int(max_chars), WEB_MAX_SUMMARY_CHARS))
    lines: list[str] = []
    domains: list[str] = []
    used_len = 0
    for idx, sn in enumerate(snippets, 1):
        dom = sn.domain.strip().lower()
        body = f"[{idx}] ({dom}) {sn.title}: {sn.snippet}" if sn.snippet else f"[{idx}] ({dom}) {sn.title}"
        body = " ".join(body.split()).strip()
        if not body:
            continue
        sep_len = 1 if lines else 0
        if used_len + sep_len + len(body) > limit:
            rem = limit - used_len - sep_len - 1
            if rem >= 48:
                lines.append(body[:rem].rstrip() + "…")
                if dom and dom not in domains:
                    domains.append(dom)
            break
        lines.append(body)
        used_len += sep_len + len(body)
        if dom and dom not in domains:
            domains.append(dom)
    return ("\n".join(lines)[:limit], tuple(domains))


def _merge_unique_snippets(existing: list[WebSnippet], incoming: list[WebSnippet], *, limit: int) -> list[WebSnippet]:
    out = list(existing)
    seen = {(s.domain.lower(), s.title[:64].lower()) for s in out}
    for sn in incoming:
        if len(out) >= limit:
            break
        key = (sn.domain.lower(), sn.title[:64].lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(sn)
    return out


def fetch_web_grounding_v2(
    query: str,
    *,
    smoke: bool = False,
    fetcher_fn: Callable[[str], str] | None = None,
    timeout_s: float = WEB_TIMEOUT_S,
    max_bytes: int = WEB_MAX_RESPONSE_BYTES,
    max_chars: int = WEB_MAX_SUMMARY_CHARS,
) -> WebGroundingResult:
    """Fetch read-only HTTPS fresh snippets (Google News RSS RU/EN + MediaWiki full-text search) with Taint-Shield."""
    clean_q = " ".join(str(query or "").strip().split())[:240]
    if not clean_q:
        return WebGroundingResult(ok=False, query="", skipped_reason="empty_query")

    if fetcher_fn is None and is_live_web_blocked_v2(smoke=smoke):
        return WebGroundingResult(ok=False, query=clean_q, skipped_reason="offline_or_smoke")

    def _safe_fetch(url: str) -> str:
        if not _is_safe_https_url(url):
            raise ValueError(f"blocked_unsafe_url: {url[:80]}")
        if fetcher_fn is not None:
            raw = str(fetcher_fn(url) or "")
            return raw[: int(max_bytes)]
        return _default_https_fetch(url, timeout_s=timeout_s, max_bytes=max_bytes)

    keywords = extract_search_keywords_v2(clean_q) or clean_q
    has_latin_brand = bool(re.search(r"[A-Za-z]{2,}", keywords))

    errors: list[str] = []
    snippets: list[WebSnippet] = []
    providers_used: list[str] = []

    # 0. Official Central Bank HTTPS JSON fast-path (< 200 ms, 0 API keys, exact Python Nominal math)
    if is_currency_rate_query_v2(clean_q):
        fx_snips, fx_prov = _fetch_official_currency_grounding(clean_q, _safe_fetch, errors)
        if fx_snips:
            snippets = _merge_unique_snippets(snippets, fx_snips, limit=WEB_MAX_SNIPPETS)
            providers_used.append("injected" if fetcher_fn is not None else fx_prov)
            # If query does not also ask about crypto (BTC), return authoritative CB calculation immediately
            if not _CRYPTO_ONLY_RE.search(clean_q):
                ctx_text, domains = format_web_grounding_context_v2(snippets, max_chars=max_chars)
                return WebGroundingResult(
                    ok=bool(ctx_text),
                    query=clean_q,
                    snippets=snippets,
                    domains=domains,
                    context_text=ctx_text,
                    source_provider="+".join(providers_used),
                )

    # 1. Primary live provider: official Google News RSS (RU)
    ru_limit = 3 if has_latin_brand else 5
    ru_rss_url = (
        f"https://news.google.com/rss/search?q={urllib_parse.quote_plus(keywords)}"
        "&hl=ru&gl=RU&ceid=RU:ru"
    )
    try:
        raw_ru = _safe_fetch(ru_rss_url)
        ru_snips = parse_google_news_rss_v2(raw_ru, max_snippets=ru_limit)
        if not ru_snips and fetcher_fn is not None and ("result__a" in raw_ru or "result-link" in raw_ru):
            ru_snips = parse_ddg_html_snippets_v2(raw_ru, max_snippets=ru_limit)
        if ru_snips:
            snippets = _merge_unique_snippets(snippets, ru_snips, limit=WEB_MAX_SNIPPETS)
            providers_used.append("injected" if fetcher_fn is not None else "google_news_ru")
    except Exception as exc:
        errors.append(f"rss_ru:{type(exc).__name__}")

    # 2. Always pair RU results with EN primary-source Google News RSS when a Latin brand is present
    if has_latin_brand:
        en_kw = _build_en_news_keywords(keywords)
        en_rss_url = (
            f"https://news.google.com/rss/search?q={urllib_parse.quote_plus(en_kw)}"
            "&hl=en-US&gl=US&ceid=US:en"
        )
        try:
            raw_en = _safe_fetch(en_rss_url)
            en_snips = parse_google_news_rss_v2(raw_en, max_snippets=3)
            if en_snips:
                snippets = _merge_unique_snippets(snippets, en_snips, limit=WEB_MAX_SNIPPETS)
                if fetcher_fn is None and "google_news_en" not in providers_used:
                    providers_used.append("google_news_en")
        except Exception as exc:
            errors.append(f"rss_en:{type(exc).__name__}")

    # 3. MediaWiki full-text search (encyclopedic fallback OR 1-item context supplement)
    wiki_budget = 1 if snippets else 2
    if len(snippets) < WEB_MAX_SNIPPETS:
        try:
            wiki_snips = _fetch_wikipedia_fallback(clean_q, _safe_fetch, max_snippets=wiki_budget)
            if wiki_snips:
                snippets = _merge_unique_snippets(snippets, wiki_snips, limit=WEB_MAX_SNIPPETS)
                if fetcher_fn is None:
                    providers_used.append("wikipedia")
                elif "injected" not in providers_used:
                    providers_used.append("injected")
        except Exception as exc:
            errors.append(f"wiki:{type(exc).__name__}")

    if not snippets:
        return WebGroundingResult(
            ok=False,
            query=clean_q,
            error="; ".join(errors) if errors else "no_results",
        )

    ctx_text, domains = format_web_grounding_context_v2(snippets, max_chars=max_chars)
    return WebGroundingResult(
        ok=bool(ctx_text),
        query=clean_q,
        snippets=snippets,
        domains=domains,
        context_text=ctx_text,
        source_provider="+".join(providers_used) if providers_used else ("injected" if fetcher_fn is not None else "web"),
    )
