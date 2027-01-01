"""Deterministic Russian text normalizer for local neural TTS (ESpeech-Skynet v2_3).

Screen text in UI remains compact; this module transforms ONLY the string sent to TTS:
- Masks IPv4/IPv6 addresses and SHOW_IP replies before synthesis (never speaks raw IP).
- Expands temperatures (+10 °C / -5°C / 0 °С), percentages (65%), units (ГБ, МБ, ГГц, мс, Гц).
- Expands times (14:30 -> четырнадцать тридцать, 09:05 -> девять ноль пять) and dates.
- Converts integers 0..9999 and decimals to spoken Russian words.
- Maps English application/brand names to Russian phonetics and transliterates any residual Latin.
- Restores the letter 'ё' in key Russian system words.
"""
from __future__ import annotations

import ipaddress
import re

from .app_atlas import transliterate_to_ru

_IPV4_RE = re.compile(
    r"(?<!\d)(?<!\d\.)"
    r"(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}"
    r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
    r"(?!\d)(?!\.\d)"
)
_IPV6_TOKEN_RE = re.compile(r"[^\s,;()\[\]<>\"'«»]+")
_HEX_CHARS = frozenset("0123456789abcdefABCDEF")
_MASKED_IP_SPOKEN = "Ай пи адрес показан на экране."

_UNITS_M = (
    "ноль", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять",
    "десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать", "пятнадцать",
    "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать",
)
_UNITS_F = (
    "ноль", "одна", "две", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять",
    "десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать", "пятнадцать",
    "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать",
)
_TENS = (
    "", "", "двадцать", "тридцать", "сорок", "пятьдесят",
    "шестьдесят", "семьдесят", "восемьдесят", "девяносто",
)
_HUNDREDS = (
    "", "сто", "двести", "триста", "четыреста", "пятьсот",
    "шестьсот", "семьсот", "восемьсот", "девятьсот",
)

_MONTHS_GEN = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)
_DAYS_ORD_NEUT = (
    "", "первое", "второе", "третье", "четвёртое", "пятое", "шестое", "седьмое", "восьмое", "девятое",
    "десятое", "одиннадцатое", "двенадцатое", "тринадцатое", "четырнадцатое", "пятнадцатое",
    "шестнадцатое", "семнадцатое", "восемнадцатое", "девятнадцатое", "двадцатое",
    "двадцать первое", "двадцать второе", "двадцать третье", "двадцать четвёртое", "двадцать пятое",
    "двадцать шестое", "двадцать седьмое", "двадцать восьмое", "двадцать девятое",
    "тридцатое", "тридцать первое",
)

# Multi-word & single-word English brand/app phonetic lexicon (longest first).
_BRAND_LEXICON: tuple[tuple[str, str], ...] = (
    ("visual studio code", "Ви Эс Код"),
    ("league of legends", "Лига Легенд"),
    ("counter-strike 2", "Контр-Страйк два"),
    ("counter-strike", "Контр-Страйк"),
    ("microsoft edge", "Майкрософт Эдж"),
    ("google chrome", "Гугл Хром"),
    ("eclipse ide", "Эклипс"),
    ("obs studio", "О Би Эс Студио"),
    ("battle.net", "Батл Нет"),
    ("epic games", "Эпик Геймс"),
    ("riot client", "Райот Клиент"),
    ("windows terminal", "Виндоус Терминал"),
    ("docker desktop", "Докер Десктоп"),
    ("vs code", "Ви Эс Код"),
    ("wi-fi", "Вай Фай"),
    ("skynetvs", "Скайнет"),
    ("skynet", "Скайнет"),
    ("eclipse", "Эклипс"),
    ("steam", "Стим"),
    ("discord", "Дискорд"),
    ("telegram", "Телеграм"),
    ("spotify", "Спотифай"),
    ("youtube", "Ютуб"),
    ("google", "Гугл"),
    ("chrome", "Хром"),
    ("firefox", "Файрфокс"),
    ("opera", "Опера"),
    ("brave", "Брейв"),
    ("edge", "Эдж"),
    ("windows", "Виндоус"),
    ("powershell", "Пауэршелл"),
    ("pycharm", "Пайчарм"),
    ("webstorm", "Вебшторм"),
    ("docker", "Докер"),
    ("devtunnels", "Девтуннель"),
    ("devtunnel", "Девтуннель"),
    ("antigravity", "Антигравити"),
    ("cursor", "Курсор"),
    ("obsidian", "Обсидиан"),
    ("blender", "Блендер"),
    ("word", "Ворд"),
    ("excel", "Эксель"),
    ("powerpoint", "Пауэрпоинт"),
    ("paint", "Пейнт"),
    ("dota", "Дота"),
    ("valorant", "Валорант"),
    ("github", "Гитхаб"),
    ("gmail", "Джимейл"),
    ("chatgpt", "Чат Джи Пи Ти"),
    ("openai", "Опен Эй Ай"),
    ("bluetooth", "Блютуз"),
    ("enter", "Энтер"),
    ("backspace", "Бэкспейс"),
    ("tab", "Таб"),
    ("vlc", "Ви Эл Си"),
    ("obs", "О Би Эс"),
    ("json", "Джейсон"),
    ("nlu", "Эн Эл Ю"),
    ("vosk", "Воск"),
    ("tts", "Ти Ти Эс"),
    ("vram", "Ви Рэм"),
    ("ram", "Рэм"),
    ("cpu", "Си Пи Ю"),
    ("gpu", "Джи Пи Ю"),
    ("fp16", "Эф Пи шестнадцать"),
    ("core", "Кор"),
    ("lab", "Лаб"),
    ("ui", "Ю Ай"),
    ("ip", "Ай Пи"),
    ("ipv4", "Ай Пи версии четыре"),
    ("ipv6", "Ай Пи версии шесть"),
)

_BRAND_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(rf"(?<![A-Za-zА-Яа-яЁё0-9]){re.escape(src)}(?![A-Za-zА-Яа-яЁё0-9])", re.I), dst)
    for src, dst in _BRAND_LEXICON
)

# Unambiguous 'ё' restoration map for Russian system vocabulary.
_YO_EXACT_WORDS: dict[str, str] = {
    "завершен": "завершён",
    "завершенных": "завершённых",
    "завершенные": "завершённые",
    "завершенная": "завершённая",
    "включен": "включён",
    "отключен": "отключён",
    "переключен": "переключён",
    "приглушен": "приглушён",
    "удален": "удалён",
    "отменен": "отменён",
    "сохранен": "сохранён",
    "подтвержден": "подтверждён",
    "обновлен": "обновлён",
    "разрешен": "разрешён",
    "запрещен": "запрещён",
    "свернуто": "свёрнуто",
    "свернут": "свёрнут",
    "развернут": "развёрнут",
    "развернуто": "развёрнуто",
    "истек": "истёк",
    "отчет": "отчёт",
    "отчета": "отчёта",
    "отчете": "отчёте",
    "отчеты": "отчёты",
    "счетчик": "счётчик",
    "еще": "ещё",
    "прием": "приём",
    "приема": "приёма",
    "надежно": "надёжно",
    "идет": "идёт",
    "ждем": "ждём",
    "найдет": "найдёт",
    "подойдет": "подойдёт",
    "проверим": "проверим",
    "четко": "чётко",
    "зеленый": "зелёный",
}
_YO_WORD_RE = re.compile(r"\b(" + "|".join(re.escape(k) for k in _YO_EXACT_WORDS) + r")\b", re.I)

# Context-safe 'все' -> 'всё' (keeps plural 'Все команды выполнены' intact).
_VSE_TO_VSYO_RE = re.compile(
    r"\b(все)(?=\s+(?:готово|сделано|выполнено|чисто|в\s+порядке|хорошо|работает|"
    r"закрыто|открыто|отменено|остановлено|сохранено|удалено|верно|точно|ок)\b|(?:\s*[.!?]?\s*$))",
    re.I,
)

# Numeric / unit regexes
_TEMP_RE = re.compile(
    r"(?<!\d)(?P<sign>[+\-−])?\s*(?P<num>\d{1,3}(?:[.,]\d)?)\s*°\s*[CСсc](?![A-Za-zА-Яа-яЁё])"
)
_PERCENT_RE = re.compile(r"(?<!\d)(?P<sign>[+\-−])?(?P<num>\d{1,4}(?:[.,]\d{1,2})?)\s*%")
_UNIT_RE = re.compile(
    r"(?<!\d)(?P<num>\d{1,6}(?:[.,]\d{1,2})?)\s*"
    r"(?P<unit>ГБ|ГиБ|Гб|GB|МБ|МиБ|Мб|MB|КБ|КиБ|Кб|KB|ТБ|ТиБ|Тб|TB|"
    r"ГГц|GHz|МГц|MHz|кГц|kHz|Гц|Hz|мс|ms|км/ч|м/с)(?![A-Za-zА-Яа-яЁё])"
)
_DATE_RE = re.compile(r"(?<!\d)(?P<d>[0-3]?\d)\.(?P<m>[01]?\d)\.(?P<y>20\d{2})(?!\d)")
_TIME_RE = re.compile(r"(?<!\d)(?P<h>[01]?\d|2[0-3]):(?P<m>[0-5]\d)(?::(?P<s>[0-5]\d))?(?!\d)")
_SEMVER_RE = re.compile(
    r"(?<![A-Za-zА-Яа-яЁё0-9.,])(?:[vV](?=\d))?(?P<ver>\d{1,4}(?:\.\d{1,4}){2,3})(?![A-Za-zА-Яа-яЁё0-9]|\.\d)"
)
_SIGNED_DECIMAL_RE = re.compile(r"(?<![A-Za-zА-Яа-яЁё0-9])(?P<sign>[+\-−])?(?P<int>\d{1,4})[.,](?P<frac>\d{1,2})(?![0-9.])")
_SIGNED_INT_RE = re.compile(r"(?<![A-Za-zА-Яа-яЁё0-9])(?P<sign>[+\-−])?(?P<num>\d{1,4})(?![A-Za-zА-Яа-яЁё0-9])")
_PAREN_SINGLE_NUM_RE = re.compile(r"\(\s*([+\-−]?\d+(?:[.,]\d+)?)\s*\)")
_LATIN_RE = re.compile(r"[A-Za-z]+")


def _contains_ipv6(text: str) -> bool:
    if ":" not in text:
        return False
    for match in _IPV6_TOKEN_RE.finditer(text):
        tok = match.group(0)
        if tok.count(":") < 2:
            continue
        if "::" in tok or tok.count(":") >= 7:
            head, sep, tail = tok.partition(":")
            if sep and head and not all(c in _HEX_CHARS for c in head):
                tok = tail
        tok = tok.split("%", 1)[0].rstrip(".!?")
        if tok.endswith(":") and not tok.endswith("::"):
            tok = tok[:-1]
        if not tok or not any(c in _HEX_CHARS for c in tok):
            continue
        try:
            ipaddress.IPv6Address(tok)
            return True
        except ValueError:
            pass
    return False


def has_ip_address(text: str) -> bool:
    if not text:
        return False
    return bool(_IPV4_RE.search(text) or _contains_ipv6(text))


def _plural_ru(n: int, form1: str, form2: str, form5: str) -> str:
    v = abs(int(n))
    m100 = v % 100
    m10 = v % 10
    if 11 <= m100 <= 14:
        return form5
    if m10 == 1:
        return form1
    if 2 <= m10 <= 4:
        return form2
    return form5


def number_to_words_ru(n: int, *, feminine: bool = False) -> str:
    """Convert an integer 0..999999 into nominative Russian words."""
    val = int(n)
    if val < 0:
        return "минус " + number_to_words_ru(-val, feminine=feminine)
    if val == 0:
        return "ноль"
    if val > 999999:
        return " ".join(_UNITS_M[int(ch)] for ch in str(val))

    parts: list[str] = []
    thousands = val // 1000
    rem = val % 1000
    if thousands:
        parts.append(number_to_words_ru(thousands, feminine=True))
        parts.append(_plural_ru(thousands, "тысяча", "тысячи", "тысяч"))

    hundreds = rem // 100
    rem = rem % 100
    if hundreds:
        parts.append(_HUNDREDS[hundreds])

    if rem >= 20:
        tens = rem // 10
        ones = rem % 10
        parts.append(_TENS[tens])
        if ones:
            parts.append((_UNITS_F if feminine else _UNITS_M)[ones])
    elif rem > 0:
        parts.append((_UNITS_F if feminine else _UNITS_M)[rem])

    return " ".join(parts)


def _decimal_to_words_ru(raw_num: str, *, feminine: bool = False) -> tuple[str, bool, int]:
    """Return `(spoken_words, is_decimal, int_val_for_agreement)`."""
    norm = raw_num.replace(",", ".")
    if "." in norm:
        left, right = norm.split(".", 1)
        left_i = int(left)
        right_clean = right.rstrip("0")
        if not right_clean:
            return (number_to_words_ru(left_i, feminine=feminine), False, left_i)
        right_i = int(right_clean)
        if right_clean.startswith("0") and len(right_clean) == 2:
            frac_words = "ноль " + number_to_words_ru(right_i, feminine=False)
        else:
            frac_words = number_to_words_ru(right_i, feminine=False)
        return (f"{number_to_words_ru(left_i, feminine=feminine)} и {frac_words}", True, left_i)
    val = int(norm)
    return (number_to_words_ru(val, feminine=feminine), False, val)


def _sign_prefix(sign: str | None, int_val: int, is_dec: bool) -> str:
    if not sign:
        return ""
    if int_val == 0 and not is_dec:
        return ""
    if sign == "+":
        return "плюс "
    return "минус "


def _replace_temp(m: re.Match[str]) -> str:
    sign = m.group("sign")
    raw_num = m.group("num")
    words, is_dec, int_val = _decimal_to_words_ru(raw_num, feminine=False)
    prefix = _sign_prefix(sign, int_val, is_dec)
    unit = "градуса" if is_dec else _plural_ru(int_val, "градус", "градуса", "градусов")
    return f"{prefix}{words} {unit} Цельсия"


def _replace_percent(m: re.Match[str]) -> str:
    sign = m.group("sign")
    raw_num = m.group("num")
    words, is_dec, int_val = _decimal_to_words_ru(raw_num, feminine=False)
    prefix = _sign_prefix(sign, int_val, is_dec)
    unit = "процента" if is_dec else _plural_ru(int_val, "процент", "процента", "процентов")
    return f"{prefix}{words} {unit}"


_UNIT_FORMS: dict[str, tuple[str, str, str, bool]] = {
    "гб": ("гигабайт", "гигабайта", "гигабайт", False),
    "гиб": ("гигабайт", "гигабайта", "гигабайт", False),
    "gb": ("гигабайт", "гигабайта", "гигабайт", False),
    "мб": ("мегабайт", "мегабайта", "мегабайт", False),
    "миб": ("мегабайт", "мегабайта", "мегабайт", False),
    "mb": ("мегабайт", "мегабайта", "мегабайт", False),
    "кб": ("килобайт", "килобайта", "килобайт", False),
    "киб": ("килобайт", "килобайта", "килобайт", False),
    "kb": ("килобайт", "килобайта", "килобайт", False),
    "тб": ("терабайт", "терабайта", "терабайт", False),
    "тиб": ("терабайт", "терабайта", "терабайт", False),
    "tb": ("терабайт", "терабайта", "терабайт", False),
    "ггц": ("гигагерц", "гигагерца", "гигагерц", False),
    "ghz": ("гигагерц", "гигагерца", "гигагерц", False),
    "мгц": ("мегагерц", "мегагерца", "мегагерц", False),
    "mhz": ("мегагерц", "мегагерца", "мегагерц", False),
    "кгц": ("килогерц", "килогерца", "килогерц", False),
    "khz": ("килогерц", "килогерца", "килогерц", False),
    "гц": ("герц", "герца", "герц", False),
    "hz": ("герц", "герца", "герц", False),
    "мс": ("миллисекунда", "миллисекунды", "миллисекунд", True),
    "ms": ("миллисекунда", "миллисекунды", "миллисекунд", True),
    "км/ч": ("километр в час", "километра в час", "километров в час", False),
    "м/с": ("метр в секунду", "метра в секунду", "метров в секунду", False),
}


def _replace_unit(m: re.Match[str]) -> str:
    raw_num = m.group("num")
    u_key = m.group("unit").lower()
    f1, f2, f5, fem = _UNIT_FORMS[u_key]
    words, is_dec, int_val = _decimal_to_words_ru(raw_num, feminine=fem)
    unit_word = f2 if is_dec else _plural_ru(int_val, f1, f2, f5)
    return f"{words} {unit_word}"


def _replace_date(m: re.Match[str]) -> str:
    d = int(m.group("d"))
    mo = int(m.group("m"))
    y = int(m.group("y"))
    if not (1 <= d <= 31 and 1 <= mo <= 12):
        return m.group(0)
    day_w = _DAYS_ORD_NEUT[d]
    month_w = _MONTHS_GEN[mo - 1]
    year_w = number_to_words_ru(y)
    return f"{day_w} {month_w} {year_w}"


def _replace_time(m: re.Match[str]) -> str:
    h = int(m.group("h"))
    mi = int(m.group("m"))
    s_raw = m.group("s")
    h_w = number_to_words_ru(h)
    if mi == 0:
        m_w = "ноль ноль"
    elif mi < 10:
        m_w = "ноль " + number_to_words_ru(mi)
    else:
        m_w = number_to_words_ru(mi)
    if s_raw is not None:
        sec = int(s_raw)
        if sec == 0:
            return f"{h_w} {m_w}"
        s_w = ("ноль " + number_to_words_ru(sec)) if sec < 10 else number_to_words_ru(sec)
        return f"{h_w} {m_w} {s_w}"
    return f"{h_w} {m_w}"


def _replace_semver(m: re.Match[str]) -> str:
    parts = m.group("ver").split(".")
    return " ".join(number_to_words_ru(int(seg), feminine=False) for seg in parts)


def _replace_signed_decimal(m: re.Match[str]) -> str:
    sign = m.group("sign")
    raw = f"{m.group('int')}.{m.group('frac')}"
    words, is_dec, int_val = _decimal_to_words_ru(raw, feminine=False)
    prefix = _sign_prefix(sign, int_val, is_dec)
    return f"{prefix}{words}"


def _replace_signed_int(m: re.Match[str]) -> str:
    sign = m.group("sign")
    val = int(m.group("num"))
    words = number_to_words_ru(val, feminine=False)
    prefix = _sign_prefix(sign, val, False)
    return f"{prefix}{words}"


def _restore_yo(text: str) -> str:
    def _sub(match: re.Match[str]) -> str:
        word = match.group(0)
        repl = _YO_EXACT_WORDS.get(word.lower(), word)
        if word.isupper():
            return repl.upper()
        if word[0].isupper():
            return repl[0].upper() + repl[1:]
        return repl

    out = _YO_WORD_RE.sub(_sub, text)

    def _sub_vse(match: re.Match[str]) -> str:
        word = match.group(1)
        if word.isupper():
            return "ВСЁ"
        if word[0].isupper():
            return "Всё"
        return "всё"

    return _VSE_TO_VSYO_RE.sub(_sub_vse, out)


def normalize_for_tts_ru(text: str, *, skill: str | None = None) -> str:
    """Normalize arbitrary Russian/mixed desktop text into clean spoken Russian for local neural TTS."""
    raw = str(text or "").strip()
    if not raw:
        return ""

    # 1. Strict IP protection (never speak or leak IPv4/IPv6 digits).
    if skill == "SHOW_IP" or has_ip_address(raw):
        return _MASKED_IP_SPOKEN

    out = raw
    # Replace decorative bullets / arrows with natural pauses
    out = out.replace("→", ", ").replace("·", ", ").replace("—", " — ").replace("–", " — ")
    # Unwrap parentheses around standalone numbers `(5)` -> ` 5 ` so ESpeech never inserts stray connecting vowels
    out = _PAREN_SINGLE_NUM_RE.sub(r" \1 ", out)

    # 2. Temperatures (+10 °C, -5°C, 0 °С)
    out = _TEMP_RE.sub(_replace_temp, out)

    # 3. Percentages (65%)
    out = _PERCENT_RE.sub(_replace_percent, out)

    # 4. Dates & Times BEFORE semantic versions / generic units / numbers
    out = _DATE_RE.sub(_replace_date, out)
    out = _TIME_RE.sub(_replace_time, out)

    # 4b. Semantic versions (X.Y.Z / X.Y.Z.W) AFTER IP guard & dates, BEFORE decimals/ints
    out = _SEMVER_RE.sub(_replace_semver, out)

    # 5. Physical / computing units (ГБ, МБ, ГГц, мс, Гц, м/с, км/ч)
    out = _UNIT_RE.sub(_replace_unit, out)

    # 6. Brand & application Russian phonetics (multi-word first)
    for pat, repl in _BRAND_PATTERNS:
        out = pat.sub(repl, out)

    # 7. Remaining decimals and integers (0..9999)
    out = _SIGNED_DECIMAL_RE.sub(_replace_signed_decimal, out)
    out = _SIGNED_INT_RE.sub(_replace_signed_int, out)

    # 8. Transliterate any residual ASCII Latin tokens (guaranteed 0 Latin letters)
    if _LATIN_RE.search(out):
        out = transliterate_to_ru(out)

    # 9. Restore 'ё' in system words
    out = _restore_yo(out)

    # 10. Normalize whitespace & stray punctuation spacing
    out = re.sub(r"\s+([,.:;!?])", r"\1", out)
    out = " ".join(out.split()).strip()
    return out
