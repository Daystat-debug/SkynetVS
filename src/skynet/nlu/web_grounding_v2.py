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
import os
import re
import ssl
from typing import Callable
from urllib import parse as urllib_parse, request as urllib_request
import xml.etree.ElementTree as ET

WEB_TIMEOUT_S = 4.5
WEB_MAX_RESPONSE_BYTES = 256 * 1024
WEB_MAX_SUMMARY_CHARS = 2000
WEB_MAX_SNIPPETS = 6

_USER_AGENT = "SkynetVS-ReadOnly-Grounding/0.9.40 (+local-assistant)"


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
        r"(?i)\b(?:последн(?:ий|яя|ее|ие|ей|их|ую|юю)|новейш(?:ий|ая|ее|ие|ей|их)|актуальн(?:ый|ая|ое|ые|а|о|ы)"
        r"|свеж(?:ий|ая|ее|ие|их|ую)|сейчас|сегодня|вчера|нынешн(?:ий|яя|ее|ие)"
        r"|вышедш(?:ий|ая|ее|ие|их|ей|ую)"
        r"|нов(?:ый|ая|ое|ые|ей|ых|ую)\s+(?:модел\w*|верси\w*|релиз\w*|линейк\w*|сери\w*|видеокарт\w*|процессор\w*|чип\w*|прошивк\w*)"
        r"|кто\s+сейчас|как(?:ой|ая|ое|ие)\s+сейчас"
        r"|новост(?:ь|и|ей)|релиз(?:а|ы|ов)?|обновлени(?:е|я|й)\s+(?:выш|в\s+мире)"
        r"|курс\s+(?:доллар|евро|валют|рубл|биткоин|btc|usd|eur)|цена\s+на|сколько\s+стоит"
        r"|вышел\s+ли|вышла\s+ли|вышли\s+ли|когда\s+выйдет|дата\s+выхода"
        r"|кто\s+(?:победил|выиграл|президент|чемпион)|результат\s+матча|на\s+данный\s+момент"
        r"|в\s+этом\s+году|текущ(?:ий|ая|ее|ие)\s+(?:курс|цен|верси|состав|лидер|модел))\b"
    ),
    re.compile(
        r"(?i)\b(?:latest|newest|current\s+(?:price|version|model|release)|release\s+date|today(?:'s)?|news|stock\s+price)\b"
    ),
)


def needs_fresh_web_grounding_v2(text: str) -> bool:
    """Detect whether a user question asks about post-cutoff (2025+) or live/fresh facts."""
    clean = " ".join(str(text or "").strip().split())
    if len(clean) < 4:
        return False
    if _LOCAL_NON_WEB_RE.search(clean):
        return False
    return any(p.search(clean) for p in _FRESHNESS_PATTERNS)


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
