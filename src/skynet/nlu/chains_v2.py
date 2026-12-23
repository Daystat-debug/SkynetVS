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
from .morphology import (
    CanonicalCommand,
    _SHIELD_NEGATION_RE,
    _strip_clause_wrappers,
    canonicalize_ergonomic_command,
)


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
    "а", "ну", "и", "так", "быстренько", "прямо",
    "слушай", "послушай", "будь", "будьте", "пожалуйста",
    "можешь", "можете", "можно", "нужно", "надо", "хочу", "прошу", "давай", "давайте",
    "ну-ка", "давай-ка", "не", "наконец",
    # Infinitives & ASR split heads
    "открыть", "закрыть", "включить", "выключить", "запустить", "остановить",
    "поставить", "установить", "сделать", "найти", "поискать", "очистить", "напомнить",
    "перезапустить", "перезагрузить", "заблокировать", "переключить", "показать", "обновить",
    "активируй", "активировать", "погаси", "погасить", "поднять",
    "туннель", "туннеля", "девтуннель", "девтуннеля", "devtunnel",
    "адреса", "порты", "ссылки",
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


_ATLAS_FIRST_WORDS_CACHE: frozenset[str] | None = None


def _atlas_first_words() -> frozenset[str]:
    global _ATLAS_FIRST_WORDS_CACHE
    if _ATLAS_FIRST_WORDS_CACHE is None:
        from .app_atlas import get_atlas_entries

        words: set[str] = set()
        for ent in get_atlas_entries():
            for a in ent.aliases:
                first = a.split(" ", 1)[0]
                if len(first) >= 2:
                    words.add(first)
        _ATLAS_FIRST_WORDS_CACHE = frozenset(words)
    return _ATLAS_FIRST_WORDS_CACHE


def _starts_with_v2_head(text: str) -> bool:
    norm = " ".join(text.lower().replace("ё", "е").strip(" .,!?;:—-«»\"'„“").split())
    norm = re.sub(r"^пожалуйста[, ]+", "", norm)
    if not norm:
        return False
    first = norm.split(" ", 1)[0].strip(" .,!?;:—-«»\"'„“")
    return first in _CHAIN_V2_HEADS or first in _atlas_first_words()


def _classify_step_v2(
    seg: str,
    *,
    now: float | None = None,
    current_volume: int | float | None = None,
    use_model: bool = True,
) -> tuple[CanonicalCommand, bool, bool]:
    """Return (CanonicalCommand, is_free_text_arg, is_complete_closed)."""
    clean = seg.strip().rstrip(",;").strip()
    cmd = canonicalize_ergonomic_command(clean, now=now, current_volume=current_volume, use_model=use_model)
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

    step_cache: dict[tuple[str, bool], tuple[CanonicalCommand, bool, bool]] = {}

    def classify(segment: str, *, use_model: bool) -> tuple[CanonicalCommand, bool, bool]:
        ck = (segment, use_model)
        res = step_cache.get(ck)
        if res is None:
            res = _classify_step_v2(segment, now=now, current_volume=current_volume, use_model=use_model)
            step_cache[ck] = res
        return res

    def _run_solver(
        cands: list[tuple[int, int, int]],
        *,
        use_model: bool,
    ) -> list[tuple[str, CanonicalCommand]] | None:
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
            has_inner_strong = any(pos < ss and se < len(cleaned) for ss, se, _ in strong_spans)
            if has_inner_strong and not re.match(
                r"^(?:напиши|напечатай|введи|найди|поищи|погугли|загугли|напомни)\b", rem, re.I
            ):
                rem_cmd = None
                rem_ok = False
            else:
                rem_cmd, _, _ = classify(rem, use_model=use_model)
                rem_ok = rem_cmd.ok
            best: list[tuple[str, CanonicalCommand]] | None = None
            if depth < hard_cap:
                for sep_start, sep_end, sep_kind in cands:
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
                    left_cmd, left_free, left_complete = classify(left, use_model=use_model)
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
            memo[key] = [(rem, rem_cmd)] if (rem_ok and rem_cmd is not None) else None
            return memo[key]

        return solve(0, 0)

    # Pass 1 (rules only, ultra-fast & prevents classifier from swallowing 2 adjacent commands)
    if strong_spans:
        fast = _run_solver(explicit_spans, use_model=False)
        if fast is not None and len(fast) >= 2:
            return fast
    exact = _run_solver(candidates, use_model=False)
    if exact is not None and len(exact) >= 2:
        return exact

    # Pass 2 (allow sv-nlu-v2 classifier for paraphrased steps in chains)
    if explicit_spans:
        model_exp = _run_solver(explicit_spans, use_model=True)
        if model_exp is not None and len(model_exp) >= 2:
            return model_exp
    return _run_solver(candidates, use_model=True)


_DIST_APP_VERB_RE = re.compile(
    r"^(?P<verb>открой|откройте|открыть|запусти|запустите|запустить|"
    r"включи|включите|включить|закрой|закройте|закрыть)"
    r"(?:[\s,]+(?:мне|пожалуйста|сейчас|прямо\s+сейчас|быстренько))*"
    r"[\s,]+(?P<rest>.+)$",
    re.I,
)
_DIST_FREE_TEXT_HEAD_RE = re.compile(
    r"^(?:найди|найти|поищи|поискать|ищи|поиск|погугли|загугли|"
    r"напиши|написать|напечатай|напечатать|введи|ввести|напомни|напомнить)\b",
    re.I,
)
_DIST_TRAILING_FILLER_RE = re.compile(
    r"(?:[\s,!—–-]+(?:пожалуйста|сейчас|прямо\s+сейчас|быстренько))+$",
    re.I,
)
_DIST_APP_MAX_ITEMS = 4


def _try_distributed_app_chain_v2(
    cleaned: str,
    *,
    now: float | None,
    current_volume: int | float | None,
) -> list[tuple[str, CanonicalCommand]] | None:
    """Expand «открой/запусти/включи/закрой <App1>[, <App2>...] и <AppN>» (2..4 apps) safely."""
    raw_low = " ".join(cleaned.lower().replace("ё", "е").split()).strip(" .!?…;:")
    if not raw_low or _DIST_FREE_TEXT_HEAD_RE.match(raw_low):
        return None
    shield_probe = re.sub(r"\bбатт?л\s+нет\b", "батлнет", raw_low, flags=re.I)
    if _SHIELD_NEGATION_RE.search(shield_probe):
        return None

    # Strip polite/modal wrappers (preserving commas inside enumeration)
    stripped, _ = _strip_clause_wrappers(raw_low)
    candidate = stripped or raw_low
    if _DIST_FREE_TEXT_HEAD_RE.match(candidate):
        return None

    m = _DIST_APP_VERB_RE.fullmatch(candidate)
    if not m:
        return None
    verb_raw = m.group("verb").lower()
    is_close = verb_raw.startswith("закрой") or verb_raw.startswith("закрыт")
    canon_verb = "закрой" if is_close else "открой"
    expected_skill = "CLOSE_APP" if is_close else "OPEN_APP"

    rest = _DIST_TRAILING_FILLER_RE.sub("", m.group("rest").strip()).strip(" .!?…;:,")
    if not rest or not re.search(r"(?:,\s*|\s+)и\s+|,\s+", rest, flags=re.I):
        return None

    # Guard 1: Never split if the whole phrase already resolves as a single app (e.g. app name containing «и»).
    from .app_atlas import resolve_app_alias

    whole_classic = skynet_targets.request(f"{canon_verb} {rest}")
    if whole_classic is not None and whole_classic.skill == expected_skill:
        return None
    if resolve_app_alias(rest) is not None:
        return None
    whole_canon = canonicalize_ergonomic_command(
        f"{canon_verb} {rest}",
        now=now,
        current_volume=current_volume,
        use_model=False,
    )
    if whole_canon.ok and whole_canon.kind == "intent" and whole_canon.skill == expected_skill:
        return None

    # Split into 2..4 app items via explicit «и» and comma enumerations.
    and_parts = [p.strip(" ,;.") for p in re.split(r"(?:,\s*|\s+)и\s+", rest, flags=re.I)]
    if any(not p for p in and_parts):
        return None
    items: list[str] = []
    for part in and_parts:
        sub_parts = [sp.strip(" ,;.") for sp in re.split(r",\s*", part)]
        if any(not sp for sp in sub_parts):
            return None
        items.extend(sub_parts)
    if not (2 <= len(items) <= _DIST_APP_MAX_ITEMS):
        return None

    # Guard 3: EVERY item must unambiguously resolve to a known app (classic targets or App Atlas).
    from .asr_heal import heal_vosk_command_text

    expanded: list[tuple[str, CanonicalCommand]] = []
    for app_item in items:
        healed_seg, _ = heal_vosk_command_text(f"{canon_verb} {app_item}")
        healed_item = healed_seg.split(" ", 1)[1].strip() if " " in healed_seg else app_item
        classic_req = skynet_targets.request(f"открой {healed_item}")
        is_classic_app = classic_req is not None and classic_req.skill == "OPEN_APP"
        is_atlas_app = resolve_app_alias(healed_item) is not None
        if not (is_classic_app or is_atlas_app):
            return None
        seg_text = f"{canon_verb} {healed_item}"
        step_cmd = canonicalize_ergonomic_command(
            seg_text,
            now=now,
            current_volume=current_volume,
            use_model=False,
        )
        if not (step_cmd.ok and step_cmd.kind == "intent" and step_cmd.skill == expected_skill):
            return None
        expanded.append((seg_text, step_cmd))

    return expanded if len(expanded) >= 2 else None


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

    # 1b. Distributed single open/close verb across 2..4 known apps («запусти WebStorm и Docker Desktop»).
    dist_apps = _try_distributed_app_chain_v2(cleaned, now=now, current_volume=current_volume)
    if dist_apps is not None and 2 <= len(dist_apps) <= max_steps:
        segments = tuple(
            ChainSegmentResult(index=i, raw_text=seg_raw, command=cmd, recognized=True)
            for i, (seg_raw, cmd) in enumerate(dist_apps, 1)
        )
        return ChainParseResult(
            raw_text=cleaned,
            segments=segments,
            executable_steps=tuple(cmd for _, cmd in dist_apps),
            skipped_segments=(),
            stopped_before_focus_step=False,
            is_chain=True,
            is_partial=False,
            total_segments=len(segments),
            reason="distributed_app_chain",
        )

    # 2. Partial Chain Honesty
    # Guard against conditional / alternative / indirect-speech markers outside free-text commands.
    _partial_forbid_re = re.compile(
        r"\b(?:если|вместо|или|либо|кроме|чтобы|сказал\w*|говорил\w*|цитат\w*|пример\w*)\b",
        re.I,
    )
    _free_text_skills = frozenset({"APPEND_DRAFT", "SEARCH_WEB", "SEARCH_YOUTUBE", "CREATE_REMINDER"})

    def _has_forbidden_partial_marker(items: list[tuple[str, CanonicalCommand]]) -> bool:
        for seg_raw, cmd in items:
            if cmd.ok and cmd.kind == "intent" and cmd.skill in _free_text_skills:
                continue
            if _partial_forbid_re.search(seg_raw):
                return True
        return False

    def _finalize_partial_chain(
        expanded_items: list[tuple[str, CanonicalCommand]],
        *,
        min_valid: int,
    ) -> ChainParseResult | None:
        if not (2 <= len(expanded_items) <= max_steps):
            return None
        if _has_forbidden_partial_marker(expanded_items):
            return None
        valid_count = sum(1 for _, c in expanded_items if c.ok)
        denied_count = len(expanded_items) - valid_count
        if valid_count < min_valid or denied_count == 0:
            return None

        segments_list: list[ChainSegmentResult] = []
        exec_list: list[CanonicalCommand] = []
        skipped_list: list[str] = []
        seen_unknown = False
        stopped_focus = False

        for idx, (seg_raw, cmd) in enumerate(expanded_items, 1):
            if stopped_focus:
                if not cmd.ok:
                    skipped_list.append(seg_raw)
                    segments_list.append(
                        ChainSegmentResult(idx, seg_raw, cmd, recognized=False, blocked_after_unknown=True)
                    )
                else:
                    segments_list.append(
                        ChainSegmentResult(idx, seg_raw, cmd, recognized=True, blocked_after_unknown=True)
                    )
                continue

            if not cmd.ok:
                seen_unknown = True
                skipped_list.append(seg_raw)
                segments_list.append(ChainSegmentResult(idx, seg_raw, cmd, recognized=False))
                continue

            if seen_unknown and cmd.kind == "intent" and cmd.skill in _FOCUS_DEPENDENT_SKILLS:
                stopped_focus = True
                segments_list.append(
                    ChainSegmentResult(idx, seg_raw, cmd, recognized=True, blocked_after_unknown=True)
                )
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
            reason="partial_chain_focus_stop" if stopped_focus else "partial_chain",
        )

    # 2a. Explicit strong connectors (`затем`, `потом`, `;`, ...) with 2..max_steps segments (>=1 valid).
    strong_matches = list(_STRONG_CHAIN_SEP_RE.finditer(cleaned))
    if strong_matches:
        raw_parts: list[str] = []
        cursor = 0
        for m in strong_matches:
            raw_parts.append(cleaned[cursor:m.start()].strip().rstrip(",;").strip())
            cursor = m.end()
        raw_parts.append(cleaned[cursor:].strip().rstrip(",;").strip())

        if 2 <= len(raw_parts) <= max_steps and not any(not p for p in raw_parts):
            expanded_items: list[tuple[str, CanonicalCommand]] = []
            for part in raw_parts:
                cmd = canonicalize_ergonomic_command(part, now=now, current_volume=current_volume)
                if cmd.ok:
                    expanded_items.append((part, cmd))
                else:
                    sub = _solve_full_chain(part, now=now, current_volume=current_volume, max_steps=max_steps)
                    if sub is not None and len(sub) >= 2 and len(expanded_items) + len(sub) <= max_steps:
                        expanded_items.extend(sub)
                    else:
                        expanded_items.append((part, cmd))
            res_strong = _finalize_partial_chain(expanded_items, min_valid=1)
            if res_strong is not None:
                return res_strong

    # 2b. Connector-assisted Partial Chain Honesty when «затем» was omitted or misheard by Vosk
    #     (e.g. «который час зачем улетают утки и какое число» -> 2 of 3).
    #     Strict safeguards: requires explicit connector («и» / «, и» / strong) AND valid_count >= 2!
    if _partial_forbid_re.search(cleaned):
        return ChainParseResult(cleaned, (), (), (), is_chain=False, reason="partial_forbidden_marker")

    explicit_seps: list[tuple[int, int]] = [(m.start(), m.end()) for m in strong_matches]
    for m in _AND_CHAIN_SEP_RE.finditer(cleaned):
        ms, me = m.start(), m.end()
        if any(not (me <= ss or ms >= se) for ss, se in explicit_seps):
            continue
        explicit_seps.append((ms, me))
    explicit_seps.sort(key=lambda item: item[0])

    if not explicit_seps:
        return ChainParseResult(cleaned, (), (), (), is_chain=False, reason="single_or_unsplit")

    chunks: list[str] = []
    cursor = 0
    for ss, se in explicit_seps:
        chunks.append(cleaned[cursor:ss].strip().rstrip(",;").strip())
        cursor = se
    chunks.append(cleaned[cursor:].strip().rstrip(",;").strip())

    if len(chunks) < 2 or any(not c for c in chunks):
        return ChainParseResult(cleaned, (), (), (), is_chain=False, reason="connector_chunks_invalid")

    _chunk_block_split_re = re.compile(
        r"\b(?:не|нет|ни|нельзя|никогда|отмена|отменить|передумал\w*|"
        r"завтра|послезавтра|вчера|позавчера|недел\w*|выходн\w*|месяц\w*)\b",
        re.I,
    )
    _tail_arg_head_re = re.compile(
        r"^(?:в|во|на|через|до|после|утром|днем|вечером|ночью|сегодня|завтра|вчера|процентов|процента)\b",
        re.I,
    )

    def _split_chunk_closed_and_unknown(chunk: str) -> list[tuple[str, CanonicalCommand]]:
        cmd, _, _ = _classify_step_v2(chunk, now=now, current_volume=current_volume)
        if cmd.ok:
            return [(chunk, cmd)]
        sub = _solve_full_chain(chunk, now=now, current_volume=current_volume, max_steps=max_steps)
        if sub is not None and len(sub) >= 2:
            return sub
        if _chunk_block_split_re.search(chunk):
            return [(chunk, cmd)]

        spaces = [(m.start(), m.end()) for m in _SPACE_CHAIN_SEP_RE.finditer(chunk) if 0 < m.start() < len(chunk)]
        if not spaces:
            return [(chunk, cmd)]

        # Left pattern: [complete closed command] + [unrecognized span]
        best_left: list[tuple[str, CanonicalCommand]] | None = None
        for sp_s, sp_e in reversed(spaces):
            left = chunk[:sp_s].strip().rstrip(",;").strip()
            tail = chunk[sp_e:].strip().rstrip(",;").strip()
            if not left or not tail:
                continue
            if _tail_arg_head_re.match(tail):
                continue
            l_cmd, l_free, l_closed = _classify_step_v2(left, now=now, current_volume=current_volume)
            if l_cmd.ok and not l_free and l_closed:
                t_cmd = canonicalize_ergonomic_command(tail, now=now, current_volume=current_volume)
                if not t_cmd.ok:
                    best_left = [(left, l_cmd), (tail, t_cmd)]
                    break
        if best_left is not None:
            return best_left

        # Right symmetric pattern: [unrecognized span] + [complete closed command]
        for sp_s, sp_e in spaces:
            head = chunk[:sp_s].strip().rstrip(",;").strip()
            right = chunk[sp_e:].strip().rstrip(",;").strip()
            if not head or not right or not _starts_with_v2_head(right):
                continue
            r_cmd, r_free, r_closed = _classify_step_v2(right, now=now, current_volume=current_volume)
            if r_cmd.ok and not r_free and r_closed:
                h_cmd = canonicalize_ergonomic_command(head, now=now, current_volume=current_volume)
                if not h_cmd.ok:
                    return [(head, h_cmd), (right, r_cmd)]

        return [(chunk, cmd)]

    weak_expanded: list[tuple[str, CanonicalCommand]] = []
    for chunk in chunks:
        weak_expanded.extend(_split_chunk_closed_and_unknown(chunk))

    res_weak = _finalize_partial_chain(weak_expanded, min_valid=2)
    if res_weak is not None:
        return res_weak

    return ChainParseResult(cleaned, (), (), (), is_chain=False, reason="single_or_unsplit")
