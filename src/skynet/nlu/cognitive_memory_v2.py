"""Owner-consented semantic long-term memory store (`runtime-<profile>/cognitive_memory.sqlite3`, R42 clean).

Design invariants:
- Strictly stored in `runtime-<profile>/cognitive_memory.sqlite3` (`0` files or subdirectories inside `foundation-*`).
- Protected against symlinks, junctions, and reparse points (`_check_safe_runtime_file`).
- Strictly opt-in by explicit owner command (voice/chat «запомни …» / «что ты помнишь» / «забудь …») or manual UI edit:
  ZERO silent scraping of ordinary chat turns.
- Mandatory DLP secret filter rejecting passwords, API keys (`sk-…`, `ghp_…`, `Bearer …`), private keys,
  and bank card numbers with a clear Russian explanation.
- Limit: <= 256 active facts; prompt injection selection: top-K <= 10 relevant + fresh facts, <= 1000 chars.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import sqlite3
from typing import Sequence

from .. import profile as skynet_profile

MEMORY_DB_FILENAME = "cognitive_memory.sqlite3"
MAX_MEMORY_FACTS = 256
MAX_FACT_CHARS = 280
DEFAULT_TOP_K = 10
DEFAULT_MAX_CONTEXT_CHARS = 1000

VALID_MEMORY_SOURCES: frozenset[str] = frozenset({"voice", "chat", "manual"})
SOURCE_LABELS_RU: dict[str, str] = {
    "voice": "Голос",
    "chat": "Чат",
    "manual": "Вручную",
}


@dataclass(frozen=True)
class MemoryFact:
    id: int
    fact_text: str
    category: str
    source: str
    origin_quote: str
    created_utc: str
    updated_utc: str


@dataclass(frozen=True)
class MemoryCommand:
    action: str  # "remember" | "list" | "forget"
    payload: str
    raw_text: str


# ---------------------------------------------------------------------------
# R42 & Reparse-Point Safety Guard
# ---------------------------------------------------------------------------

def memory_db_path(profile_path: Path) -> Path:
    prof = Path(profile_path).resolve(strict=False)
    return skynet_profile.runtime_dir(prof) / MEMORY_DB_FILENAME


def _check_safe_runtime_file(profile_path: Path, target_path: Path) -> None:
    prof = Path(profile_path).resolve(strict=False)
    rt = skynet_profile.runtime_dir(prof)
    tgt = Path(target_path)
    if tgt.parent != rt:
        raise ValueError("unsafe_runtime_file_path")
    for part in (*reversed(rt.parents), rt, tgt):
        if os.path.lexists(part):
            if part.is_symlink():
                raise ValueError("symlink_runtime_file_path")
            is_junc = getattr(part, "is_junction", None)
            if callable(is_junc) and is_junc():
                raise ValueError("junction_runtime_file_path")
            st = os.lstat(part)
            if getattr(st, "st_file_attributes", 0) & 0x400:
                raise ValueError("reparse_runtime_file_path")
    for suffix in ("-wal", "-shm", "-journal"):
        side = tgt.with_name(tgt.name + suffix)
        if os.path.lexists(side):
            if side.is_symlink() or (getattr(os.lstat(side), "st_file_attributes", 0) & 0x400):
                raise ValueError("reparse_runtime_sidecar_path")


# ---------------------------------------------------------------------------
# Mandatory Secret DLP Filter
# ---------------------------------------------------------------------------

_DLP_REASON_RU = (
    "Из соображений безопасности я не сохраняю пароли, API-ключи, токены, "
    "приватные ключи и номера банковских карт в долговременной памяти."
)

_SECRET_TOKEN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)\bsk-(?:proj-|ant-|live-|test-)?[a-z0-9_-]{12,}\b"),
    re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_-]{16,})\b"),
    re.compile(r"\b(?:AIza[0-9A-Za-z_-]{20,}|AKIA[0-9A-Z]{16}|xox[baprs]-[0-9A-Za-z-]{10,}|ya29\.[0-9A-Za-z._-]{16,})\b"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]{10,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}(?:\.[A-Za-z0-9_-]+)?\b"),
    re.compile(r"(?i)-----\s*BEGIN\s+[A-Z0-9 ]*PRIVATE\s+KEY\s*-----"),
    re.compile(r"(?i)\b(?:ssh-rsa|ssh-ed25519|ecdsa-sha2-nistp256)\s+AAAA[0-9A-Za-z+/=]{16,}"),
    re.compile(
        r"(?i)(?:\b(?:мой\s+)?(?:парол[ьяею]|password|passwd|pwd|pin[- ]?код|пин[- ]?код|"
        r"секретн(?:ый|ое|ую)\s+(?:ключ|слово|токен|фраз\w*)|api[_ -]?key|api[- ]?ключ|"
        r"access[_ -]?token|secret[_ -]?key|токен\s+доступа|сид[- ]?фраз\w*|seed[- ]?phrase|"
        r"cvv|cvc)\b(?:\s+(?:от|для|к|из)\s+\S+){0,2}\s*(?:[:=\-—]|это|—)?\s*\S+)"
    ),
)

_CARD_CANDIDATE_RE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_CARD_CONTEXT_RE = re.compile(r"(?i)\b(?:карт[аыуеой]|card|visa|mastercard|мир|сбер|тинькофф|т-банк|альфа)\b")


def _passes_luhn(digits: str) -> bool:
    if not (13 <= len(digits) <= 19) or not digits.isdigit():
        return False
    total = 0
    rev = digits[::-1]
    for i, ch in enumerate(rev):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return (total % 10) == 0


def check_memory_secret_dlp_v2(text: str) -> str | None:
    """Return Russian refusal reason if text contains secrets/passwords/API keys/cards, else None."""
    s = str(text or "").strip()
    if not s:
        return None
    for pat in _SECRET_TOKEN_PATTERNS:
        if pat.search(s):
            return _DLP_REASON_RU
    has_card_ctx = bool(_CARD_CONTEXT_RE.search(s))
    for m in _CARD_CANDIDATE_RE.finditer(s):
        digits = re.sub(r"[^0-9]", "", m.group(0))
        if len(digits) == 16:
            return _DLP_REASON_RU
        if 13 <= len(digits) <= 19 and (_passes_luhn(digits) or has_card_ctx):
            return _DLP_REASON_RU
    return None


# ---------------------------------------------------------------------------
# Explicit Owner Consent Voice/Chat Memory Command Parser
# ---------------------------------------------------------------------------

_WAKE_PREFIX_RE = re.compile(r"(?i)^\s*(?:эй\s*,?\s*)?(?:скайнет|skynet)(?:\s*vs)?[\s,.:;!?—–-]+")
_TEACHING_CONFLICT_RE = re.compile(
    r"(?i)(?:фраз[уы]\s+.+\s+(?:как|значит|означает|это)\b|\b(?:значит|означает)\s+(?:открой|закрой|включи|выключи|поставь|запусти))"
)

_REMEMBER_CMD_RE = re.compile(
    r"(?i)^\s*(?:пожалуйста[\s,]+)?(?:запомни|сохрани\s+в\s+памят[ьи])"
    r"(?:[\s,]+(?:пожалуйста|обо\s+мне|про\s+меня|факт|нов(?:ый|ую)\s+(?:факт|запись)|что|то\s*,?\s*что))*[\s,.:;—–-]*(.+?)\s*$"
)

_LIST_CMD_RE = re.compile(
    r"(?i)^\s*(?:"
    r"что\s+ты\s+(?:обо\s+мне\s+|про\s+меня\s+)?помнишь"
    r"|что\s+ты\s+знаешь\s+(?:обо\s+мне|про\s+меня)"
    r"|какие\s+факты\s+ты\s+(?:обо\s+мне\s+|про\s+меня\s+)?помнишь"
    r"|что\s+(?:у\s+тебя\s+)?в\s+(?:твоей\s+|долговременной\s+)?памяти"
    r"|список\s+(?:фактов\s+в\s+памяти|памяти)"
    r")[\s?!.]*$"
)

_OPEN_MEMORY_UI_RE = re.compile(
    r"(?i)^\s*(?:пожалуйста[\s,]+)?(?:открой|покажи|раскрой|перейди\s+в)\s+"
    r"(?:(?:раздел|экран|вкладку)\s+)?(?:"
    r"(?:мою\s+|свою\s+|твою\s+|долговременную\s+)?память(?:\s+ядра)?"
    r"|что\s+ты\s+(?:обо\s+мне\s+|про\s+меня\s+)?помнишь"
    r"|что\s+я\s+помню"
    r")[\s?!.]*$"
)

_OPEN_SEED_LAB_UI_RE = re.compile(
    r"(?i)^\s*(?:пожалуйста[\s,]+)?(?:открой|покажи|раскрой|перейди\s+в)\s+"
    r"(?:(?:раздел|экран|вкладку)\s+)?(?:"
    r"(?:свою\s+|твою\s+|нашу\s+)?лаборатори[юи](?:\s+(?:нейросет[ией]|своей\s+сети|skynet[\s-]*seed|скайнет[\s-]*сид))?"
    r"|(?:свой\s+|твой\s+|наш\s+)?дневник\s+взросления(?:\s+(?:нейросети|сети|skynet[\s-]*seed|скайнет[\s-]*сид))?"
    r"|(?:свою\s+|твою\s+|собственную\s+)?(?:нейросеть|сеть)(?:\s+(?:skynet[\s-]*seed|скайнет[\s-]*сид))?"
    r"|skynet[\s-]*seed(?:\s+v0\.1)?"
    r"|скайнет[\s-]*сид"
    r")[\s?!.]*$"
)


def is_open_memory_screen_command_v2(text: str) -> bool:
    """Return True if user asks to open the «Что я помню» UI screen."""
    raw = " ".join(str(text or "").strip().split())
    if len(raw) < 6:
        return False
    body = _WAKE_PREFIX_RE.sub("", raw).strip()
    if not body:
        return False
    return bool(_OPEN_MEMORY_UI_RE.match(body))


def is_open_seed_lab_screen_command_v2(text: str) -> bool:
    """Return True if user asks to open the «Своя сеть · Skynet-Seed» Laboratory & Growth Diary tab."""
    raw = " ".join(str(text or "").strip().split())
    if len(raw) < 6:
        return False
    body = _WAKE_PREFIX_RE.sub("", raw).strip()
    if not body:
        return False
    return bool(_OPEN_SEED_LAB_UI_RE.match(body))

_FORGET_CMD_RE = re.compile(
    r"(?i)^\s*(?:пожалуйста[\s,]+)?(?:забудь|удали\s+из\s+памяти|сотри\s+из\s+памяти)"
    r"(?:[\s,]+(?:пожалуйста|факт|запись|информацию))?"
    r"(?:[\s,]+(?:обо\s+мне|про\s+меня|про|об|о|что))?"
    r"[\s,.:;—–-]*(.+?)\s*$"
)


def parse_memory_command_v2(text: str) -> MemoryCommand | None:
    """Parse explicit owner memory commands («запомни …», «что ты помнишь», «забудь …»).

    Strictly ignores ordinary chat questions and teaching phrases («запомни фразу X как Y»).
    """
    raw = " ".join(str(text or "").strip().split())
    if len(raw) < 5:
        return None
    body = _WAKE_PREFIX_RE.sub("", raw).strip()
    if not body:
        return None
    if _TEACHING_CONFLICT_RE.search(body):
        return None

    if _LIST_CMD_RE.match(body):
        return MemoryCommand(action="list", payload="", raw_text=raw)

    m_rem = _REMEMBER_CMD_RE.match(body)
    if m_rem:
        payload = m_rem.group(1).strip(" .,:;—–-«»\"'")
        # Strip redundant leading "что " if repeated
        payload = re.sub(r"(?i)^(?:что|обо\s+мне|про\s+меня|факт)[\s,:—–-]+", "", payload).strip()
        if len(payload) >= 2:
            return MemoryCommand(action="remember", payload=payload, raw_text=raw)

    m_fgt = _FORGET_CMD_RE.match(body)
    if m_fgt:
        payload = m_fgt.group(1).strip(" .,:;?!—–-«»\"'")
        low_p = payload.lower().replace("ё", "е")
        if low_p in ("", "все", "всю память", "это", "об этом"):
            return MemoryCommand(action="forget", payload="", raw_text=raw)
        return MemoryCommand(action="forget", payload=payload, raw_text=raw)

    return None


def _classify_fact_category(text: str) -> str:
    low = str(text or "").lower().replace("ё", "е")
    if any(w in low for w in ("зовут", "живу", "город", "лет", "день рожден", "монитор", "видеокарт", "процессор", "пк", "компьютер")):
        return "profile"
    if any(w in low for w in ("люблю", "нравит", "предпочита", "не ем", "кофе", "чай", "музык", "игр", "eve", "привыч")):
        return "preference"
    if any(w in low for w in ("работа", "проект", "python", "c++", "код", "програм", "разраб", "сервер", "задач")):
        return "work"
    return "general"


def _tokenize_ru_en(text: str) -> set[str]:
    norm = str(text or "").lower().replace("ё", "е")
    words = re.findall(r"[a-zа-я0-9]{3,}", norm)
    stems: set[str] = set()
    for w in words:
        stems.add(w)
        if len(w) >= 6:
            stems.add(w[:5])
        elif len(w) == 5:
            stems.add(w[:4])
    return stems


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def format_fact_date_local_ru(utc_iso: str) -> str:
    """Format stored UTC ISO timestamp into compact local Russian date/time (`28.12.2026 22:15`)."""
    raw = str(utc_iso or "").strip()
    if not raw:
        return ""
    try:
        dt = datetime.strptime(raw, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone()
        return dt.strftime("%d.%m.%Y %H:%M")
    except ValueError:
        return raw[:16].replace("T", " ")


# ---------------------------------------------------------------------------
# SQLite Long-Term Memory Store (`runtime-<profile>/cognitive_memory.sqlite3`)
# ---------------------------------------------------------------------------

class CognitiveMemoryStoreV2:
    """R42-clean SQLite store for owner-consented semantic facts."""

    def __init__(self, profile_path: Path | str, *, max_facts: int = MAX_MEMORY_FACTS) -> None:
        self.profile_path = Path(profile_path).resolve(strict=False)
        self.db_path = memory_db_path(self.profile_path)
        self.max_facts = max(1, int(max_facts))

    def _connect(self, *, create: bool = True) -> sqlite3.Connection | None:
        if not create and not self.db_path.is_file():
            return None
        _check_safe_runtime_file(self.profile_path, self.db_path)
        if create:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            _check_safe_runtime_file(self.profile_path, self.db_path)
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS facts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fact_text TEXT NOT NULL,
                category TEXT NOT NULL,
                source TEXT NOT NULL,
                origin_quote TEXT NOT NULL,
                created_utc TEXT NOT NULL,
                updated_utc TEXT NOT NULL
            )
            """
        )
        return conn

    @staticmethod
    def _row_to_fact(row: Sequence) -> MemoryFact:
        return MemoryFact(
            id=int(row[0]),
            fact_text=str(row[1]),
            category=str(row[2]),
            source=str(row[3]),
            origin_quote=str(row[4]),
            created_utc=str(row[5]),
            updated_utc=str(row[6]),
        )

    def count_facts(self) -> int:
        if not self.db_path.is_file():
            return 0
        conn = self._connect(create=False)
        if conn is None:
            return 0
        try:
            row = conn.execute("SELECT COUNT(*) FROM facts").fetchone()
            return int(row[0]) if row else 0
        finally:
            conn.close()

    def list_facts(self, query: str = "") -> list[MemoryFact]:
        if not self.db_path.is_file():
            return []
        conn = self._connect(create=False)
        if conn is None:
            return []
        try:
            rows = conn.execute(
                "SELECT id, fact_text, category, source, origin_quote, created_utc, updated_utc "
                "FROM facts ORDER BY updated_utc DESC, id DESC"
            ).fetchall()
        finally:
            conn.close()
        facts = [self._row_to_fact(r) for r in rows]
        q_norm = " ".join(str(query or "").lower().replace("ё", "е").split()).strip()
        if not q_norm:
            return facts
        return [
            f
            for f in facts
            if q_norm in f.fact_text.lower().replace("ё", "е")
            or q_norm in SOURCE_LABELS_RU.get(f.source, f.source).lower().replace("ё", "е")
            or q_norm in f.category.lower()
        ]

    def add_fact(
        self,
        fact_text: str,
        *,
        source: str = "manual",
        origin_quote: str = "",
        category: str = "",
    ) -> tuple[MemoryFact | None, str]:
        clean = " ".join(str(fact_text or "").strip().split())
        if len(clean) < 2:
            return (None, "Введите непустой факт (минимум 2 символа).")
        if len(clean) > MAX_FACT_CHARS:
            return (None, f"Факт слишком длинный (максимум {MAX_FACT_CHARS} символов).")
        dlp_err = check_memory_secret_dlp_v2(clean) or check_memory_secret_dlp_v2(origin_quote)
        if dlp_err:
            return (None, dlp_err)

        src = str(source or "manual").strip().lower()
        if src not in VALID_MEMORY_SOURCES:
            src = "manual"
        cat = str(category or _classify_fact_category(clean)).strip().lower() or "general"
        quote = " ".join(str(origin_quote or clean).strip().split())[:MAX_FACT_CHARS]
        now_iso = _utc_now_iso()

        conn = self._connect(create=True)
        assert conn is not None
        try:
            # Deduplicate exact normalized matches
            norm_new = clean.lower().replace("ё", "е")
            existing = conn.execute(
                "SELECT id, fact_text, category, source, origin_quote, created_utc, updated_utc FROM facts"
            ).fetchall()
            for r in existing:
                if str(r[1]).lower().replace("ё", "е") == norm_new:
                    with conn:
                        conn.execute(
                            "UPDATE facts SET updated_utc=? WHERE id=?",
                            (now_iso, int(r[0])),
                        )
                    updated = conn.execute(
                        "SELECT id, fact_text, category, source, origin_quote, created_utc, updated_utc "
                        "FROM facts WHERE id=?",
                        (int(r[0]),),
                    ).fetchone()
                    return (self._row_to_fact(updated), "")

            if len(existing) >= self.max_facts:
                return (
                    None,
                    f"Достигнут лимит памяти ({self.max_facts} фактов). Удалите лишние записи в разделе «Память».",
                )

            with conn:
                cur = conn.execute(
                    "INSERT INTO facts(fact_text, category, source, origin_quote, created_utc, updated_utc) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (clean, cat, src, quote, now_iso, now_iso),
                )
                fid = int(cur.lastrowid)
            row = conn.execute(
                "SELECT id, fact_text, category, source, origin_quote, created_utc, updated_utc "
                "FROM facts WHERE id=?",
                (fid,),
            ).fetchone()
            return (self._row_to_fact(row), "")
        finally:
            conn.close()

    def update_fact(self, fact_id: int, new_text: str) -> tuple[MemoryFact | None, str]:
        clean = " ".join(str(new_text or "").strip().split())
        if len(clean) < 2:
            return (None, "Введите непустой факт (минимум 2 символа).")
        if len(clean) > MAX_FACT_CHARS:
            return (None, f"Факт слишком длинный (максимум {MAX_FACT_CHARS} символов).")
        dlp_err = check_memory_secret_dlp_v2(clean)
        if dlp_err:
            return (None, dlp_err)
        conn = self._connect(create=False)
        if conn is None:
            return (None, "Факт не найден.")
        try:
            now_iso = _utc_now_iso()
            cat = _classify_fact_category(clean)
            with conn:
                cur = conn.execute(
                    "UPDATE facts SET fact_text=?, category=?, updated_utc=? WHERE id=?",
                    (clean, cat, now_iso, int(fact_id)),
                )
                if cur.rowcount == 0:
                    return (None, "Факт не найден.")
            row = conn.execute(
                "SELECT id, fact_text, category, source, origin_quote, created_utc, updated_utc "
                "FROM facts WHERE id=?",
                (int(fact_id),),
            ).fetchone()
            return (self._row_to_fact(row) if row else None, "")
        finally:
            conn.close()

    def delete_fact(self, fact_id: int) -> MemoryFact | None:
        conn = self._connect(create=False)
        if conn is None:
            return None
        try:
            row = conn.execute(
                "SELECT id, fact_text, category, source, origin_quote, created_utc, updated_utc "
                "FROM facts WHERE id=?",
                (int(fact_id),),
            ).fetchone()
            if row is None:
                return None
            fact = self._row_to_fact(row)
            with conn:
                conn.execute("DELETE FROM facts WHERE id=?", (int(fact_id),))
            return fact
        finally:
            conn.close()

    def restore_fact(self, fact: MemoryFact) -> tuple[MemoryFact | None, str]:
        dlp_err = check_memory_secret_dlp_v2(fact.fact_text)
        if dlp_err:
            return (None, dlp_err)
        conn = self._connect(create=True)
        assert conn is not None
        try:
            cnt = int(conn.execute("SELECT COUNT(*) FROM facts").fetchone()[0])
            if cnt >= self.max_facts:
                return (None, f"Достигнут лимит памяти ({self.max_facts} фактов).")
            exists_id = conn.execute("SELECT 1 FROM facts WHERE id=?", (int(fact.id),)).fetchone()
            with conn:
                if exists_id is None and fact.id > 0:
                    conn.execute(
                        "INSERT INTO facts(id, fact_text, category, source, origin_quote, created_utc, updated_utc) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (
                            int(fact.id),
                            fact.fact_text,
                            fact.category,
                            fact.source,
                            fact.origin_quote,
                            fact.created_utc,
                            fact.updated_utc,
                        ),
                    )
                    fid = int(fact.id)
                else:
                    cur = conn.execute(
                        "INSERT INTO facts(fact_text, category, source, origin_quote, created_utc, updated_utc) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (
                            fact.fact_text,
                            fact.category,
                            fact.source,
                            fact.origin_quote,
                            fact.created_utc,
                            fact.updated_utc,
                        ),
                    )
                    fid = int(cur.lastrowid)
            row = conn.execute(
                "SELECT id, fact_text, category, source, origin_quote, created_utc, updated_utc "
                "FROM facts WHERE id=?",
                (fid,),
            ).fetchone()
            return (self._row_to_fact(row) if row else None, "")
        finally:
            conn.close()

    def forget_matching(self, query: str) -> MemoryFact | None:
        clean_q = " ".join(str(query or "").lower().replace("ё", "е").split()).strip()
        if not clean_q:
            return None
        facts = self.list_facts()
        if not facts:
            return None
        q_tokens = _tokenize_ru_en(clean_q)
        best: MemoryFact | None = None
        best_score = 0
        for f in facts:
            f_low = f.fact_text.lower().replace("ё", "е")
            score = 0
            if clean_q in f_low:
                score += 100 + len(clean_q)
            if q_tokens:
                f_tokens = _tokenize_ru_en(f_low)
                overlap = len(q_tokens & f_tokens)
                score += overlap * 10
            if score > best_score:
                best_score = score
                best = f
        if best is None or best_score <= 0:
            return None
        return self.delete_fact(best.id)

    def retrieve_relevant(
        self,
        prompt: str,
        *,
        top_k: int = DEFAULT_TOP_K,
    ) -> list[MemoryFact]:
        """Rank facts by token overlap with `prompt` + recency boost (strictly <= top_k <= 10)."""
        facts = self.list_facts()
        if not facts:
            return []
        k = max(1, min(int(top_k), DEFAULT_TOP_K))
        p_tokens = _tokenize_ru_en(prompt)
        scored: list[tuple[int, int, MemoryFact]] = []
        total = len(facts)
        for idx, f in enumerate(facts):
            f_tokens = _tokenize_ru_en(f.fact_text)
            overlap = len(p_tokens & f_tokens) if p_tokens else 0
            # Recency rank: newest item gets highest tie-breaker
            recency_rank = total - idx
            scored.append((overlap, recency_rank, f))
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [item[2] for item in scored[:k]]

    def build_memory_prompt_context(
        self,
        prompt: str,
        *,
        top_k: int = DEFAULT_TOP_K,
        max_chars: int = DEFAULT_MAX_CONTEXT_CHARS,
    ) -> str:
        """Format up to `top_k` (<= 10) relevant + recent facts strictly within `<= 1000` characters."""
        selected = self.retrieve_relevant(prompt, top_k=top_k)
        if not selected:
            return ""
        limit = max(100, min(int(max_chars), DEFAULT_MAX_CONTEXT_CHARS))
        lines: list[str] = []
        used = 0
        for f in selected:
            line = f"- {f.fact_text}"
            sep = 1 if lines else 0
            if used + sep + len(line) > limit:
                rem = limit - used - sep - 1
                if rem >= 24:
                    lines.append(line[:rem].rstrip() + "…")
                break
            lines.append(line)
            used += sep + len(line)
        return "\n".join(lines)[:limit]


def format_memory_list_reply_ru(facts: Sequence[MemoryFact], *, concise_voice: bool = False) -> str:
    """Format owner's remembered facts cleanly in natural Russian."""
    if not facts:
        return "В моей памяти пока нет сохранённых фактов. Вы можете сказать: «Скайнет, запомни…»."
    total = len(facts)
    if concise_voice:
        shown = list(facts[:5])
        items = "; ".join(f.fact_text.rstrip(".") for f in shown)
        if total > len(shown):
            return f"Я помню {total} фактов. Последние из них: {items}. Полный список открывается кнопкой «Память» в диалоге."
        return f"Вот что я помню: {items}."
    lines = [f"В моей памяти {total} сохранённых фактов:"]
    for idx, f in enumerate(facts[:20], 1):
        src_lbl = SOURCE_LABELS_RU.get(f.source, f.source)
        lines.append(f"{idx}. {f.fact_text} ({src_lbl})")
    if total > 20:
        lines.append(f"… и ещё {total - 20}. Все записи можно просмотреть и отредактировать в разделе «Память».")
    return "\n".join(lines)
