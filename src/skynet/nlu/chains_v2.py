"""Smart Command Queue 2.0: NLU v2 multi-command chain splitter with Partial Chain Honesty.

Features:
- Every candidate segment is validated through `canonicalize_ergonomic_command` (supporting
  conversational Russian, OV->VO inversions, fractions, relative volume, and ASR healing).
- Protects internal conjunction «и» inside free-text typing, search queries, and reminders.
- Supports punctuationless Vosk chains after complete closed commands.
- Partial Chain Honesty: on explicit strong connectors (`затем`, `потом`, `и затем`, `и потом`,
  `а потом`, `а затем`, `после этого`, `после чего`, `а также`, `дальше`, `далее`, `;`) with
  2..5 segments where >=1 segment is recognized and >=1 segment is DENY:
    * records per-segment recognition status;
    * stops before any focus-dependent step (`APPEND_DRAFT`, `PRESS_ENTER`, `PRESS_TAB`,
      `PRESS_BACKSPACE`, `DICTATION_MODE_ON`, `CLOSE_ACTIVE_WINDOW`) that appears AFTER an
      unrecognized segment, preventing typing or closing the wrong window;
    * allows independent remaining steps to execute while explicitly reporting skipped segments.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .. import targets as skynet_targets
from .morphology import CanonicalCommand, canonicalize_ergonomic_command


_CHAIN_MAX_STEPS = 5

_STRONG_CHAIN_SEP_RE = re.compile(
    r"(?:\s*;\s*|(?:,\s*|\s+)(?:(?:а|и)\s+(?:потом|затем|после\s+этого|после\s+чего|дальше|далее|наконец)|"
    r"а\s+также|после\s+этого|после\s+чего|затем|потом|дальше|далее|наконец)(?:,\s*|\s+))",
    re.I,
)
_AND_CHAIN_SEP_RE = re.compile(r"(?:,\s*|\s+)и\s+", re.I)
_SPACE_CHAIN_SEP_RE = re.compile(r"(?:,\s*|\s+)")

_INCOMPLETE_IF_EMPTY_SKILLS = frozenset({
    "OPEN_APP",
    "CLOSE_APP",
    "OPEN_FOLDER",
    "OPEN_URL",
    "OPEN_SETTINGS",
    "SET_VOLUME",
    "ASK_PROVIDER",
})

_FOCUS_DEPENDENT_SKILLS = frozenset({
    "APPEND_DRAFT",
    "PRESS_ENTER",
    "PRESS_TAB",
    "PRESS_BACKSPACE",
    "DICTATION_MODE_ON",
    "CLOSE_ACTIVE_WINDOW",
})

# Dynamic entity first-words for OV->VO inverted chain boundaries
_ENTITY_FIRST_WORDS: frozenset[str] = frozenset(
    name.split(" ", 1)[0]
    for name in skynet_targets.NAMES.keys()
    if name
)

_CHAIN_V2_HEADS: frozenset[str] = frozenset({
    # Core imperative & query heads
    "открой", "запусти", "закрой", "включи", "включай", "выключи", "отключи",
    "покажи", "найди", "поищи", "ищи", "поиск", "погугли", "загугли",
    "напиши", "напечатай", "введи", "поставь", "установи", "выставь", "заведи",
    "сделай", "увеличь", "добавь", "прибавь", "подними", "уменьши", "убавь",
    "понизь", "снизь", "верни", "восстанови", "разблокируй", "заглуши", "убери",
    "переключи", "переведи", "выведи", "перейди", "смени",
    "продолжи", "возобнови", "воспроизведи", "играй", "останови", "остановись",
    "приостанови", "тормозни", "пропусти", "скипни", "повтори", "вруби", "выруби",
    "начни", "начинай", "закончи", "заверши", "прекрати", "выйди",
    "нажми", "вставь", "сотри", "удали", "стереть", "отмени", "сними", "сбрось",
    "напомни", "создай", "проверь", "проверить", "обнови", "обновись",
    "сохрани", "запиши", "записывай", "заблокируй", "очисти", "почисти", "освободи", "выкинь",
    "перезапусти", "перезапустись", "перезагрузи", "перезагрузись",
    "скажи", "скажите", "расскажи", "подскажи", "подскажите", "назови", "определи",
    "засеки", "заскринь", "сфоткай",
    "привет", "здравствуй", "добрый", "алло", "ты",
    "громче", "погромче", "тише", "потише", "чуть", "немного", "громкость", "звук", "звука",
    "пауза", "музыку", "музон", "песню", "трек", "видео", "ролик",
    "следующий", "следующая", "следующее", "предыдущий", "предыдущая", "предыдущее",
    "прошлый", "прошлая", "прошлое", "назад", "с", "на", "без", "в", "во",
    "таймер", "статус", "состояние", "диагностика", "отчет",
    "список", "мои", "напоминания", "погода", "погоду", "какая", "какое", "какой",
    "какие", "что", "сколько", "который", "текущее", "сегодняшняя", "сегодня", "есть",
    "время", "число", "дата", "где",
    "мой", "ip", "айпи", "ай", "скрин", "скриншот", "снимок", "активное", "текущее", "это", "окно",
    "режим", "диктовку", "новая", "перенос", "ввод", "enter", "энтер", "таб", "tab",
    "стоп", "хватит", "замолчи", "ютуб", "youtube", "сейчас", "корзину", "экран", "компьютер", "комп",
    "диспетчер", "папку", "наушники", "колонки", "динамики", "обновления", "помощника", "скайнет",
    # Polite / discourse / modal starters
    "а", "слушай", "послушай", "будь", "будьте", "пожалуйста",
    "можешь", "можете", "можно", "нужно", "надо", "хочу", "прошу", "давай", "давайте",
    "ну-ка", "давай-ка", "не", "наконец",
    # Infinitives & ASR split heads
    "открыть", "закрыть", "включить", "выключить", "запустить", "остановить",
    "поставить", "установить", "сделать", "найти", "поискать", "очистить", "напомнить",
    "перезапустить", "перезагрузить", "заблокировать", "переключить", "показать", "обновить",
    "блок", "громко", "гром", "калькуля", "провод", "напомина", "ю", "ютьюб",
}) | _ENTITY_FIRST_WORDS


@dataclass(frozen=True)
class ChainSegmentResult:
    index: int
    raw_text: str
    command: CanonicalCommand
    recognized: bool
    blocked_after_unknown: bool = False


@dataclass(frozen=True)
class ChainParseResult:
    raw_text: str
    segments: tuple[ChainSegmentResult, ...]
    executable_steps: tuple[CanonicalCommand, ...]
    skipped_segments: tuple[str, ...]
    stopped_before_focus_step: bool = False
    is_chain: bool = False
    is_partial: bool = False
    total_segments: int = 0
    reason: str = ""


def _starts_with_v2_head(text: str) -> bool:
    norm = " ".join(text.lower().replace("ё", "е").strip(" .,!?;:—-«»\"'„“").split())
    norm = re.sub(r"^пожалуйста[, ]+", "", norm)
    if not norm:
        return False
    first = norm.split(" ", 1)[0].strip(" .,!?;:—-«»\"'„“")
    return first in _CHAIN_V2_HEADS


def _classify_step_v2(
    seg: str,
    *,
    now: float | None = None,
    current_volume: int | float | None = None,
) -> tuple[CanonicalCommand, bool, bool]:
    """Return (CanonicalCommand, is_free_text_arg, is_complete_closed)."""
    clean = seg.strip().rstrip(",;").strip()
    cmd = canonicalize_ergonomic_command(clean, now=now, current_volume=current_volume)
    if not cmd.ok:
        return (cmd, False, False)
    if cmd.kind == "shell":
        return (cmd, False, True)
    if cmd.skill in ("APPEND_DRAFT", "SEARCH_WEB", "SEARCH_YOUTUBE", "CREATE_REMINDER"):
        return (cmd, True, False)
    if cmd.skill in ("LIST_REMINDERS", "CANCEL_REMINDER") and bool(getattr(cmd.value, "phrase", "")):
        return (cmd, True, False)
    complete = True
    if cmd.skill == "ASK_PROVIDER":
        complete = False
    elif cmd.skill in _INCOMPLETE_IF_EMPTY_SKILLS and not cmd.value:
        complete = False
    elif cmd.skill == "SET_TIMER":
        from ..kernel.language import parse as kparse
        complete = bool(cmd.value and kparse(str(cmd.value)).act == "set")
    return (cmd, False, complete)


def _solve_full_chain(
    cleaned: str,
    *,
    now: float | None,
    current_volume: int | float | None,
    max_steps: int,
) -> list[tuple[str, CanonicalCommand]] | None:
    strong_spans: list[tuple[int, int, int]] = [
        (m.start(), m.end(), 2) for m in _STRONG_CHAIN_SEP_RE.finditer(cleaned)
    ]
    weak_spans: list[tuple[int, int, int]] = []
    for m in _AND_CHAIN_SEP_RE.finditer(cleaned):
        ms, me = m.start(), m.end()
        if any(not (me <= ss or ms >= se) for ss, se, _ in strong_spans):
            continue
        weak_spans.append((ms, me, 1))
    explicit_spans = sorted(strong_spans + weak_spans, key=lambda item: item[0])

    space_spans: list[tuple[int, int, int]] = []
    for m in _SPACE_CHAIN_SEP_RE.finditer(cleaned):
        ms, me = m.start(), m.end()
        if ms <= 0 or me >= len(cleaned):
            continue
        if any(not (me <= ss or ms >= se) for ss, se, _ in explicit_spans):
            continue
        if _starts_with_v2_head(cleaned[me:]):
            space_spans.append((ms, me, 0))

    candidates = sorted(explicit_spans + space_spans[:36], key=lambda item: item[0])
    if not candidates:
        return None

    step_cache: dict[str, tuple[CanonicalCommand, bool, bool]] = {}

    def classify(segment: str) -> tuple[CanonicalCommand, bool, bool]:
        res = step_cache.get(segment)
        if res is None:
            res = _classify_step_v2(segment, now=now, current_volume=current_volume)
            step_cache[segment] = res
        return res

    memo: dict[tuple[int, int], list[tuple[str, CanonicalCommand]] | None] = {}
    hard_cap = max(max_steps + 2, 8)

    def solve(pos: int, depth: int) -> list[tuple[str, CanonicalCommand]] | None:
        key = (pos, depth)
        if key in memo:
            return memo[key]
        rem = cleaned[pos:].strip().rstrip(",;").strip()
        if not rem:
            memo[key] = None
            return None
        rem_cmd, _, _ = classify(rem)
        rem_ok = rem_cmd.ok
        best: list[tuple[str, CanonicalCommand]] | None = None
        if depth < hard_cap:
            for sep_start, sep_end, sep_kind in candidates:
                if sep_start <= pos:
                    continue
                if sep_kind == 0 and rem_ok:
                    continue
                left = cleaned[pos:sep_start].strip().rstrip(",;").strip()
                if not left:
                    continue
                right_raw = cleaned[sep_end:].strip()
                if not right_raw or not _starts_with_v2_head(right_raw):
                    continue
                left_cmd, left_free, left_complete = classify(left)
                if not left_cmd.ok:
                    continue
                if sep_kind == 1 and left_free:
                    continue
                if sep_kind == 0 and (left_free or not left_complete):
                    continue
                tail = solve(sep_end, depth + 1)
                if tail is not None:
                    cand = [(left, left_cmd), *tail]
                    if best is None or len(cand) > len(best):
                        best = cand
        if best is not None:
            memo[key] = best
            return best
        memo[key] = [(rem, rem_cmd)] if rem_ok else None
        return memo[key]

    return solve(0, 0)


def split_ergonomic_chain_v2(
    text: str,
    *,
    now: float | None = None,
    current_volume: int | float | None = None,
    max_steps: int = _CHAIN_MAX_STEPS,
) -> ChainParseResult:
    """Split an ergonomic Russian multi-command utterance using NLU v2 + Partial Chain Honesty."""
    from ..voice import address

    if type(text) is not str or not text.isprintable():
        return ChainParseResult("", (), (), (), reason="invalid")
    raw = " ".join(text.split()).strip()
    if not raw or len(raw) > 512:
        return ChainParseResult(raw, (), (), (), reason="invalid")

    body = address(raw, ergonomic=True)
    if body == "":
        return ChainParseResult(raw, (), (), (), reason="wake_only")
    cleaned = body.strip() if body is not None else raw
    if not cleaned:
        return ChainParseResult(raw, (), (), (), reason="empty")

    # 1. Try full 100%-recognized chain split (2..max_steps).
    full = _solve_full_chain(cleaned, now=now, current_volume=current_volume, max_steps=max_steps)
    if full is not None and 2 <= len(full) <= max_steps:
        segments = tuple(
            ChainSegmentResult(index=i, raw_text=seg_raw, command=cmd, recognized=True)
            for i, (seg_raw, cmd) in enumerate(full, 1)
        )
        return ChainParseResult(
            raw_text=cleaned,
            segments=segments,
            executable_steps=tuple(cmd for _, cmd in full),
            skipped_segments=(),
            stopped_before_focus_step=False,
            is_chain=True,
            is_partial=False,
            total_segments=len(segments),
            reason="full_chain",
        )
    if full is not None and len(full) > max_steps:
        return ChainParseResult(
            raw_text=cleaned,
            segments=(),
            executable_steps=(),
            skipped_segments=(),
            is_chain=False,
            is_partial=False,
            total_segments=0,
            reason="exceeds_max_steps",
        )

    # 2. Partial Chain Honesty: explicit strong connectors with 2..max_steps segments,
    #    where at least 1 segment is recognized and >=1 segment is DENY.
    strong_matches = list(_STRONG_CHAIN_SEP_RE.finditer(cleaned))
    if not strong_matches:
        return ChainParseResult(cleaned, (), (), (), is_chain=False, reason="single_or_unsplit")

    raw_parts: list[str] = []
    cursor = 0
    for m in strong_matches:
        raw_parts.append(cleaned[cursor:m.start()].strip().rstrip(",;").strip())
        cursor = m.end()
    raw_parts.append(cleaned[cursor:].strip().rstrip(",;").strip())

    if not (2 <= len(raw_parts) <= max_steps) or any(not p for p in raw_parts):
        return ChainParseResult(cleaned, (), (), (), is_chain=False, reason="strong_parts_out_of_range")

    expanded_items: list[tuple[str, CanonicalCommand]] = []
    for part in raw_parts:
        cmd = canonicalize_ergonomic_command(part, now=now, current_volume=current_volume)
        if cmd.ok:
            expanded_items.append((part, cmd))
        else:
            # Allow a valid sub-chain inside one strong-separated segment (e.g. "открой блокнот и напиши тест")
            sub = _solve_full_chain(part, now=now, current_volume=current_volume, max_steps=max_steps)
            if sub is not None and len(sub) >= 2 and len(expanded_items) + len(sub) <= max_steps:
                expanded_items.extend(sub)
            else:
                expanded_items.append((part, cmd))

    if not (2 <= len(expanded_items) <= max_steps):
        return ChainParseResult(cleaned, (), (), (), is_chain=False, reason="expanded_out_of_range")

    valid_count = sum(1 for _, c in expanded_items if c.ok)
    denied_count = len(expanded_items) - valid_count
    if valid_count == 0:
        return ChainParseResult(cleaned, (), (), (), is_chain=False, reason="all_segments_denied")

    # Apply focus-dependent safety stop when an unrecognized segment precedes a focus step.
    segments_list: list[ChainSegmentResult] = []
    exec_list: list[CanonicalCommand] = []
    skipped_list: list[str] = []
    seen_unknown = False
    stopped_focus = False

    for idx, (seg_raw, cmd) in enumerate(expanded_items, 1):
        if stopped_focus:
            if not cmd.ok:
                skipped_list.append(seg_raw)
                segments_list.append(ChainSegmentResult(idx, seg_raw, cmd, recognized=False, blocked_after_unknown=True))
            else:
                segments_list.append(ChainSegmentResult(idx, seg_raw, cmd, recognized=True, blocked_after_unknown=True))
            continue

        if not cmd.ok:
            seen_unknown = True
            skipped_list.append(seg_raw)
            segments_list.append(ChainSegmentResult(idx, seg_raw, cmd, recognized=False))
            continue

        if seen_unknown and cmd.kind == "intent" and cmd.skill in _FOCUS_DEPENDENT_SKILLS:
            stopped_focus = True
            segments_list.append(ChainSegmentResult(idx, seg_raw, cmd, recognized=True, blocked_after_unknown=True))
            continue

        exec_list.append(cmd)
        segments_list.append(ChainSegmentResult(idx, seg_raw, cmd, recognized=True))

    return ChainParseResult(
        raw_text=cleaned,
        segments=tuple(segments_list),
        executable_steps=tuple(exec_list),
        skipped_segments=tuple(skipped_list),
        stopped_before_focus_step=stopped_focus,
        is_chain=True,
        is_partial=(denied_count > 0 or stopped_focus),
        total_segments=len(segments_list),
        reason="partial_chain_focus_stop" if stopped_focus else ("partial_chain" if denied_count > 0 else "full_chain"),
    )
