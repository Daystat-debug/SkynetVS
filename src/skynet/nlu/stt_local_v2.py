"""Two-cascade all-weather local RU + EN neural STT client & command normalizer.

100% stdlib inside the main SkynetVS product (0 torch/numpy/onnxruntime in EXE).
Heavy neural inference runs in isolated headless sidecar processes (`ops/stt_daemon.py`
inside `D:\\SkynetVS-Lab\\desktop-b-runtime\\stt-engine-v1\\`):
- `whisper_gpu`: Whisper Large-v3-Turbo CTranslate2 FP16 + local Silero VAD (~115 ms warm,
  honest 0.0 MiB VRAM parking via clean process exit after 1200 s (20 min) idle or on `park`).
- `parakeet_cpu`: NVIDIA Parakeet TDT 0.6B V3 ONNX INT8 strictly on CPUExecutionProvider
  (~70-120 ms, 0.0 MiB VRAM always — used during fullscreen 3D games and on GPU-less laptops).
- Graceful zero-error degradation to built-in Cascade 1 (Vosk small) whenever `stt-engine-v1`
  is absent, cancelled, timed out, or set to `vosk_only`.
"""
from __future__ import annotations

import atexit
import base64
from collections import deque
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import queue
import re
import secrets
import subprocess
import sys
import threading
import time
import weakref

from .. import profile as skynet_profile
from .reply_variants_v2 import (
    classify_gaming_load_level_v2,
    detect_gaming_foreground,
    detect_running_game_process_v2,
)
from .tts_local_v2 import DEFAULT_STT_ENGINE, VALID_STT_ENGINES

STT_ENGINE_SCHEMA = "sv-stt-engine-v1"
DEFAULT_STT_RUNTIME_MANIFEST = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\stt-engine-v1\engine_manifest.json")

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
_DEFAULT_COLD_TIMEOUT_S = 3.2
_DEFAULT_WARM_TIMEOUT_S = 1.6
_CANCEL_POLL_S = 0.025

_BASE_HOTWORDS: tuple[str, ...] = (
    "Скайнет",
    "DevTunnel",
    "HTTPS",
    "GitHub",
    "main",
    "commit",
    "Windows",
)
_CORE_LATIN_APPS: tuple[str, ...] = (
    "Eclipse",
    "WebStorm",
    "Docker Desktop",
    "VS Code",
    "GitHub Desktop",
    "Steam",
    "Discord",
)
_DICTATION_CONTROL_HOTWORDS: tuple[str, ...] = (
    "заверши диктовку",
    "останови диктовку",
    "новая строка",
)
_LATIN_RE = re.compile(r"[A-Za-z]")


@dataclass(frozen=True)
class SttResult:
    text: str
    backend: str  # "whisper_gpu" | "parakeet_cpu"
    decode_ms: float
    audio_s: float
    wake_ms: float = 0.0
    cold_start: bool = False
    speech_prob: float | None = None
    speaker_emb: tuple[float, ...] | None = None
    speaker_ms: float = 0.0

    @property
    def backend_label(self) -> str:
        if self.backend == "whisper_gpu":
            return "Whisper Turbo GPU FP16"
        if self.backend == "parakeet_cpu":
            return "Parakeet V3 CPU INT8"
        return self.backend

    @property
    def short_backend_label(self) -> str:
        if self.backend == "whisper_gpu":
            return "Whisper GPU"
        if self.backend == "parakeet_cpu":
            return "Parakeet CPU"
        if self.backend == "vosk":
            return "Vosk"
        return self.backend


# ---------------------------------------------------------------------------
# Manifest discovery (env -> models_root pointer -> permanent Lab runtime)
# ---------------------------------------------------------------------------

def discover_stt_engine_manifest() -> Path | None:
    """Locate `stt-engine-v1/engine_manifest.json` without any network access."""
    env_dir = os.environ.get("SKYNETVS_STT_ENGINE_DIR")
    if env_dir:
        p = Path(env_dir)
        cand = p if p.is_file() else (p / "engine_manifest.json")
        if cand.is_file():
            return cand

    model_roots: list[Path] = []
    if skynet_profile.INSTALLED_MODELS_ROOT is not None:
        model_roots.append(Path(skynet_profile.INSTALLED_MODELS_ROOT))
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        model_roots.append(Path(local_appdata) / "SkynetVS-Models" / "lab")
    for mr in model_roots:
        ptr = mr / "stt-engine-v1.json"
        if ptr.is_file():
            try:
                doc = json.loads(ptr.read_text(encoding="utf-8"))
                man = Path(str(doc.get("manifest") or ""))
                if man.is_file():
                    return man
            except Exception:
                pass

    if DEFAULT_STT_RUNTIME_MANIFEST.is_file():
        return DEFAULT_STT_RUNTIME_MANIFEST
    return None


# ---------------------------------------------------------------------------
# Dynamic hotwords generator (cached 60 s, 0 disk I/O on hot path, <= 320 chars)
# ---------------------------------------------------------------------------

_HOTWORDS_CACHE_LOCK = threading.Lock()
_HOTWORDS_CACHE: dict[tuple[str, int, int], tuple[float, str]] = {}


def _clean_hotword_token(raw: str) -> str:
    s = " ".join(str(raw or "").replace(",", " ").split()).strip(" .\"'«»()[]{}")
    if not s or len(s) < 2 or len(s) > 36:
        return ""
    return s


def build_dynamic_hotwords_v2(
    profile_path: Path | None = None,
    *,
    max_chars: int = 320,
    cache_ttl_s: float = 60.0,
    dictation: bool = False,
) -> str:
    """Build compact contextual hotwords (<= 320 chars) from base IT terms, PCAppIndex, and DevTunnel profiles."""
    limit = max(64, int(max_chars))
    prof_key = str(Path(profile_path).resolve(strict=False)) if profile_path is not None else ""
    dict_flag = bool(dictation)

    snap_count = 0
    installed_latin: list[str] = []
    try:
        from .app_atlas import get_app_index

        idx = get_app_index()
        snap = idx.snapshot()
        if snap is not None and snap.apps:
            snap_count = len(snap.apps)
            prioritized: list[str] = []
            others: list[str] = []
            core_low = {c.lower() for c in _CORE_LATIN_APPS}
            for app in snap.apps.values():
                cand = _clean_hotword_token(getattr(app, "display_name", "") or "")
                if not cand or not _LATIN_RE.search(cand):
                    continue
                if cand.lower() in core_low:
                    prioritized.append(cand)
                else:
                    others.append(cand)
            prioritized.sort(key=str.lower)
            others.sort(key=str.lower)
            installed_latin = prioritized + others
    except Exception:
        snap_count = 0

    cache_key = (prof_key, snap_count, limit, dict_flag)
    now = time.monotonic()
    with _HOTWORDS_CACHE_LOCK:
        hit = _HOTWORDS_CACHE.get(cache_key)
        if hit is not None and (now - hit[0]) < max(1.0, float(cache_ttl_s)):
            return hit[1]

    tunnel_names: list[str] = []
    if profile_path is not None:
        try:
            from .devtunnel_v2 import load_profiles as load_devtunnel_profiles

            profiles = load_devtunnel_profiles(Path(profile_path))
            for tp in profiles:
                name = _clean_hotword_token(getattr(tp, "name", "") or "")
                if name:
                    tunnel_names.append(name)
        except Exception:
            pass

    ordered: list[str] = []
    seen: set[str] = set()

    def _add(term: str) -> None:
        clean = _clean_hotword_token(term)
        if not clean:
            return
        low = clean.lower()
        if low in seen:
            return
        seen.add(low)
        ordered.append(clean)

    if dict_flag:
        for t in _DICTATION_CONTROL_HOTWORDS:
            _add(t)
    for t in _BASE_HOTWORDS:
        _add(t)
    for t in tunnel_names:
        _add(t)
    for t in installed_latin:
        _add(t)
    for t in _CORE_LATIN_APPS:
        _add(t)

    out_parts: list[str] = []
    cur_len = 0
    for term in ordered:
        add_len = len(term) + (2 if out_parts else 0)
        if cur_len + add_len > limit:
            continue
        out_parts.append(term)
        cur_len += add_len
    result = ", ".join(out_parts)

    with _HOTWORDS_CACHE_LOCK:
        if len(_HOTWORDS_CACHE) > 16:
            _HOTWORDS_CACHE.clear()
        _HOTWORDS_CACHE[cache_key] = (now, result)
    return result


# ---------------------------------------------------------------------------
# Cascade 2 wake-word anchor & command-route text normalizer
# ---------------------------------------------------------------------------

_PHONETIC_WAKE_FIRST_RE = re.compile(
    r"^(?:"
    r"(?:с\s+)?с\s*кай\s*[а-яёі]{1,5}|"
    r"скан[её][рктд]|"
    r"скан[а-яё]{1,4}|"
    r"скон[её][тдк]|"
    r"с\s+кон[еёя][кхт]|"
    r"сай\s*н[еэи][тдк]|"
    r"пускай\s+нет|"
    r"(?:с\s+)?skyn[a-z]{1,4}"
    r")(?P<sep>[\s,.!?:;…—–-]+(?P<rest>.+)|[\s,.!?:;…—–-]*)$",
    re.I,
)
_WAKE_STUTTER_LEAD_RE = re.compile(r"^с\s+(?:скай|с\s*кай|skyn)", re.I)


def anchor_wake_prefix_v2(neural_text: str, *, vosk_verified_wake: bool = False) -> str:
    """Preserve or repair the leading wake-word token after Cascade 1 (Vosk) verified address."""
    from ..voice import address, is_ergonomic_shell_command, normalize_voice_decision

    s = " ".join(str(neural_text or "").split()).strip()
    if not s:
        return ""
    addr_rest = address(s, ergonomic=True)
    if addr_rest is not None:
        if _WAKE_STUTTER_LEAD_RE.match(s):
            return f"Скайнет, {addr_rest}" if addr_rest else "Скайнет"
        return s
    m = _PHONETIC_WAKE_FIRST_RE.fullmatch(s)
    if m:
        rest = (m.group("rest") or "").strip()
        if rest:
            return f"Скайнет, {rest}"
        return "Скайнет"
    if vosk_verified_wake:
        cand = normalize_stt_command_text_v2(s) or s
        if cand:
            if normalize_voice_decision(cand) is not None or is_ergonomic_shell_command(cand):
                return f"Скайнет, {s}"
            from .chains_v2 import split_ergonomic_chain_v2
            from .morphology import canonicalize_ergonomic_command

            if split_ergonomic_chain_v2(cand).is_chain:
                return f"Скайнет, {s}"
            if canonicalize_ergonomic_command(cand).ok:
                return f"Скайнет, {s}"
    return s


_CORRECTION_SPLICE_RE = re.compile(
    r"^(?P<head>нет|лучше|тогда|давай\s+лучше)[.!?;:—–-]+\s+(?P<rest>.+)$",
    re.I,
)
_PERCENT_COMPACT_RE = re.compile(r"(\d+)\s*%")
_HALF_DURATION_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b1[.,]5\s+час(?:а|ов)?\b", re.I), "полтора часа"),
    (re.compile(r"\b0[.,]5\s+час(?:а|ов)?\b", re.I), "полчаса"),
    (re.compile(r"\b1[.,]5\s+минут(?:ы)?\b", re.I), "полторы минуты"),
    (re.compile(r"\b0[.,]5\s+минут(?:ы)?\b", re.I), "полминуты"),
)
_QUOTES_RE = re.compile(r"[\"«»„“]")
_EDGE_SINGLE_QUOTE_RE = re.compile(r"(?:(?<=\s)|^)'|'(?=(?:\s|$|[.,!?;:]))")
_LEAD_ACTION_PUNCT_RE = re.compile(
    r"^(?P<verb>"
    r"открой|откройте|запусти|запустите|включи|включите|выключи|выключите|отключи|"
    r"закрой|закройте|поставь|поставьте|установи|выставь|покажи|покажите|проверь|проверьте|"
    r"выполни|выполните|начни|останови|переключи|сделай|добавь|прибавь|убавь|уменьши|увеличь|"
    r"подними|снизь|понизь|обнови|очисти|заблокируй|перезапусти|отмени|сбрось|заглуши|верни|"
    r"активируй|погаси|подними"
    r")[.,;]+\s+",
    re.I,
)
_TUNNEL_OR_SCENARIO_COMMA_RE = re.compile(
    r"\b(?P<kw>devtunnel|[дт][еэ][вф]\s*т[аоу]н+[еэа]л[ья]?|туннел[ья]|сценарий|макрос)[.,]+\s+",
    re.I,
)
_FIRST_CYR_WORD_RE = re.compile(r"^([А-ЯЁ])([а-яё]*\b)")


def _lowercase_spliced_lead(rest: str) -> str:
    """Lowercase a sentence-initial Russian capital created only by a broken period (preserve Latin/acronyms)."""
    m = _FIRST_CYR_WORD_RE.match(rest)
    if not m:
        return rest
    # Preserve multi-letter all-caps acronyms (e.g. «ПК»), lowercase normal capitalized word («На» -> «на»).
    first_tok = rest.split(" ", 1)[0]
    if len(first_tok) > 1 and first_tok.isupper():
        return rest
    return m.group(1).lower() + rest[1:]


def normalize_stt_command_text_v2(text: str) -> str:
    """Normalize punctuation/symbols from neural STT for command/context NLU while preserving Latin & hyphens."""
    if type(text) is not str:
        return ""
    s = " ".join(text.split()).strip()
    if not s:
        return ""

    # 1. Remove quotation marks around profile / app names («статус туннеля "Аламан".»).
    s = _QUOTES_RE.sub("", s)
    s = _EDGE_SINGLE_QUOTE_RE.sub("", s)
    s = " ".join(s.split()).strip()

    # 2. Splice period/exclamation-broken 60s dialogue context corrections:
    #    «Нет. На 10 минут.» -> «нет, на 10 минут», «Лучше! На 40 процентов.» -> «лучше, на 40 процентов».
    m_corr = _CORRECTION_SPLICE_RE.fullmatch(s)
    if m_corr:
        head = " ".join(m_corr.group("head").lower().split())
        rest = _lowercase_spliced_lead(m_corr.group("rest").strip())
        s = f"{head}, {rest}"

    # 3. Expand compact percentages and half-hour/minute decimals.
    s = _PERCENT_COMPACT_RE.sub(r"\1 процентов", s)
    for rx, repl in _HALF_DURATION_RULES:
        s = rx.sub(repl, s)

    # 4. Strip trailing sentence punctuation.
    s = s.rstrip(" .!?…;:,")

    # 5. Strip superfluous comma/period right after command action verbs and DevTunnel/scenario keywords.
    s = _LEAD_ACTION_PUNCT_RE.sub(lambda m: m.group("verb") + " ", s)
    s = _TUNNEL_OR_SCENARIO_COMMA_RE.sub(lambda m: m.group("kw") + " ", s)

    return " ".join(s.split()).strip()


_DICTATION_LITERAL_LEAD_RE = re.compile(r"^буквально(?:\s|[,:;—–-]|$)", re.I)
_DICTATION_STOP_VERB_RE = re.compile(
    r"^(?:заверши(?:ть)?|останови(?:ть)?|выключи(?:ть)?|прекрати(?:ть)?|закончи(?:ть)?|"
    r"отключи(?:ть)?|закрой|закрыть|поверши(?:ть)?|соверши(?:ть)?)\s+"
    r"(?:режим\s+)?(?:диктовк[уи]|диктовка|голосовой\s+ввод|ввод\s+текста(?:\s+голосом)?|печать(?:\s+голосом)?)$",
    re.I,
)
_DICTATION_STOP_PHRASE_RE = re.compile(
    r"^(?:конец\s+диктовки|стоп\s+диктовк[ауи]|хватит\s+диктовать|"
    r"выйд[иь]\s+из\s+(?:режима\s+)?диктовки|выйти\s+из\s+(?:режима\s+)?диктовки)$",
    re.I,
)


_DICTATION_SOFT_NEWLINE_RE = re.compile(
    r"^(?:новая\s+строка|перенос\s+строки|с\s+новой\s+строки|переведи\s+на\s+новую\s+строку)$"
)
_DICTATION_SOFT_PARAGRAPH_RE = re.compile(
    r"^(?:новый\s+абзац|с\s+нового\s+абзаца)$"
)
_DICTATION_HARD_ENTER_RE = re.compile(
    r"^(?:энтер|enter|ввод|нажми\s+энтер|нажми\s+enter|нажми\s+клавишу\s+энтер)$"
)
_DICTATION_SEND_DEM_RE = r"(?:эт[ои]|этот|текущ(?:ее|ие|ий)|мо(?:е|и|й|я)|наш(?:е|и|его)?)"
_DICTATION_SEND_OBJ_RE = r"(?:сообщени[ея]|письм[оа]|текст(?:ы)?)"
_DICTATION_SEND_MESSAGE_RE = re.compile(
    rf"^(?:"
    rf"(?:отправь|отправить)(?:\s+пожалуйста)?(?:\s+(?:{_DICTATION_SEND_DEM_RE}\s+)?{_DICTATION_SEND_OBJ_RE})?(?:\s+пожалуйста)?|"
    rf"нажми\s+отправить(?:\s+пожалуйста)?(?:\s+(?:{_DICTATION_SEND_DEM_RE}\s+)?{_DICTATION_SEND_OBJ_RE})?(?:\s+пожалуйста)?"
    rf")$"
)
_DICTATION_ERASE_CHAR_RE = re.compile(
    r"^(?:"
    r"удали(?:ть)?|сотри|стереть|"
    r"(?:удали(?:ть)?|сотри|стереть)\s+(?:последний\s+)?символ"
    r")$"
)
_DICTATION_ERASE_WORD_RE = re.compile(
    r"^(?:удали(?:ть)?|сотри|стереть)\s+(?:последнее\s+)?слово$"
)
_DICTATION_ERASE_PHRASE_RE = re.compile(
    r"^(?:удали(?:ть)?|сотри|стереть)\s+(?:последн(?:юю|ее|ие)\s+)?(?:фраз[уы]|предложени[ея]|строк[уи]|строчк[уи])$"
)


def _strip_dictation_control_bare(raw_text: str, *, strip_wake: bool = True) -> str:
    if type(raw_text) is not str:
        return ""
    raw = " ".join(raw_text.split()).strip()
    if not raw or _DICTATION_LITERAL_LEAD_RE.match(raw):
        return ""
    if strip_wake:
        try:
            from ..voice import address

            body = address(raw, ergonomic=True)
            if body:
                raw = body.strip()
        except Exception:
            pass
        if _DICTATION_LITERAL_LEAD_RE.match(raw):
            return ""
    bare = raw.strip(" .,:;!?…—–-«»\"'„“").lower().replace("ё", "е")
    bare = re.sub(r"[,;:—–-]+\s*", " ", bare)
    return " ".join(bare.split()).strip()


def classify_dictation_enter_mode_v2(spoken_text: str, *, had_wake_prefix: bool = False) -> str:
    """Classify a dictation newline/enter voice command as soft_newline, soft_paragraph, hard_send_enter, or hard_enter."""
    bare = _strip_dictation_control_bare(spoken_text, strip_wake=True)
    if not bare:
        return "hard_enter"
    if had_wake_prefix and not bare.startswith(("не ", "нет ")) and _DICTATION_SEND_MESSAGE_RE.fullmatch(bare):
        return "hard_send_enter"
    if _DICTATION_SOFT_PARAGRAPH_RE.fullmatch(bare):
        return "soft_paragraph"
    if _DICTATION_SOFT_NEWLINE_RE.fullmatch(bare):
        return "soft_newline"
    if _DICTATION_HARD_ENTER_RE.fullmatch(bare):
        return "hard_enter"
    return "hard_enter"


def classify_dictation_erase_mode_v2(raw_text: str) -> str:
    """Classify a dictation backspace/erase voice command as 'char', 'word', or 'phrase'."""
    bare = _strip_dictation_control_bare(raw_text, strip_wake=True)
    if not bare:
        return "char"
    if _DICTATION_ERASE_PHRASE_RE.fullmatch(bare):
        return "phrase"
    if _DICTATION_ERASE_WORD_RE.fullmatch(bare):
        return "word"
    return "char"


def normalize_dictation_control_v2(text: str, *, had_wake_prefix: bool = False) -> str | None:
    """Recognize standalone dictation control utterances in active free dictation (0 bytes in language.py).

    Preserves the sacred literal escape prefix (`буквально ...`) and never triggers inside
    multi-word dictated sentences (`fullmatch` only). Send-message Enter requires explicit wake prefix.
    """
    if type(text) is not str:
        return None
    raw = " ".join(text.split()).strip()
    if not raw:
        return None
    if _DICTATION_LITERAL_LEAD_RE.match(raw):
        return None
    bare = raw.strip(" .,:;!?…—–-«»\"'„“").lower().replace("ё", "е")
    bare = re.sub(r"[,;:—–-]+\s*", " ", bare)
    bare = " ".join(bare.split()).strip()
    if not bare:
        return None
    if _DICTATION_STOP_VERB_RE.fullmatch(bare) or _DICTATION_STOP_PHRASE_RE.fullmatch(bare):
        return "заверши диктовку"
    if _DICTATION_SOFT_NEWLINE_RE.fullmatch(bare) or _DICTATION_SOFT_PARAGRAPH_RE.fullmatch(bare):
        return "новая строка"
    if (
        _DICTATION_ERASE_CHAR_RE.fullmatch(bare)
        or _DICTATION_ERASE_WORD_RE.fullmatch(bare)
        or _DICTATION_ERASE_PHRASE_RE.fullmatch(bare)
    ):
        return "удали символ"
    if had_wake_prefix:
        wake_bare = _strip_dictation_control_bare(raw, strip_wake=True)
        if wake_bare and not wake_bare.startswith(("не ", "нет ")) and _DICTATION_SEND_MESSAGE_RE.fullmatch(wake_bare):
            return "новая строка"
    return None


# ---------------------------------------------------------------------------
# Whisper Russian Subtitle Hallucination Filter & Pure-Stdlib NeuralVadSegmenter
# ---------------------------------------------------------------------------

_WHISPER_HALLUCINATION_EXACT_RE = re.compile(
    r"^(?:"
    r"продолжение\s+следует|"
    r"субтитры\s+(?:сделал|создавал|подготовил|делал\w*|добавил\w*)(?:\s+[\w.-]+){0,6}|"
    r"субтитры\s+(?:предоставил\w*|подогнал\w*|перевел\w*|переводил\w*|алексе\w+)(?:\s+[\w.-]+){0,6}|"
    r"редактор\s+субтитров(?:\s+[\w.-]+){0,6}|"
    r"спасибо\s+за\s+просмотр|"
    r"спасибо\s+за\s+(?:субтитры|перевод|внимание)(?:\s+[\w.-]+){0,6}|"
    r"(?:перевод\s+и\s+озвучка|озвучил\w*\s+для)(?:\s+[\w.-]+){0,6}|"
    r"подписывайтесь\s+на\s+канал|"
    r"ставьте\s+лайки"
    r")$",
    re.I,
)
_HALLUCINATION_PUNCT_RE = re.compile(r"[.,!?;:…—–\-«»\"'„“()\[\]]+")
_HALLUCINATION_WORD_RE = re.compile(r"[а-яёa-z0-9]+", re.I)
_HALLUCINATION_LETTER_RE = re.compile(r"[а-яёa-z]", re.I)


def filter_whisper_hallucination_v2(text: str, *, duration_s: float | None = None) -> str:
    """Drop known Russian Whisper subtitle hallucinations and physically impossible bursts on ultra-short audio."""
    if type(text) is not str:
        return ""
    raw = " ".join(text.split()).strip()
    if not raw:
        return ""
    norm = _HALLUCINATION_PUNCT_RE.sub(" ", raw).lower().replace("ё", "е")
    norm = " ".join(norm.split()).strip()
    if not norm:
        return ""
    if _WHISPER_HALLUCINATION_EXACT_RE.fullmatch(norm):
        return ""
    if duration_s is not None:
        try:
            dur = float(duration_s)
        except (TypeError, ValueError):
            dur = 0.0
        if 0.0 < dur <= 0.30:
            words = _HALLUCINATION_WORD_RE.findall(norm)
            letters = _HALLUCINATION_LETTER_RE.findall(norm)
            if dur <= 0.25:
                if len(words) >= 4 or len(letters) >= 28:
                    return ""
            else:
                if len(words) >= 5 or len(letters) >= 32:
                    return ""
    return raw


_SIGN_MASK_800 = int.from_bytes(b"\x80" * 800, "little")
_PAIR_MASK_799 = int.from_bytes(b"\x80" * 799, "little")
_VAD_IMPULSE_CREST_THR = 6.8
_VAD_IMPULSE_ZCR_THR = 0.40


def _analyze_pcm16_block_v2(block: bytes) -> tuple[float, float, float]:
    """Pure stdlib PCM16 block analysis (< 0.05 ms for 800 int16 samples): returns (db_fs, crest, zcr)."""
    even_len = len(block) & ~1
    if even_len < 4:
        return (-60.0, 0.0, 0.0)
    samples = memoryview(block)[:even_len].cast("h")
    n = len(samples)
    if n < 2:
        return (-60.0, 0.0, 0.0)
    sq_sum = math.sumprod(samples, samples)
    if sq_sum <= 0:
        return (-60.0, 0.0, 0.0)
    rms = math.sqrt(sq_sum / n)
    rms_norm = rms / 32768.0
    if rms_norm <= 1e-3:
        db_fs = -60.0
    else:
        db_fs = min(0.0, max(-60.0, 20.0 * math.log10(rms_norm)))
    lo = min(samples)
    hi = max(samples)
    peak = hi if hi >= -lo else -lo
    crest = float(peak) / max(rms, 1.0)
    hi_bytes = block[1:even_len:2]
    if n == 800:
        signs = int.from_bytes(hi_bytes, "little") & _SIGN_MASK_800
        zc = ((signs ^ (signs >> 8)) & _PAIR_MASK_799).bit_count()
    else:
        sign_mask = int.from_bytes(b"\x80" * n, "little")
        pair_mask = int.from_bytes(b"\x80" * (n - 1), "little")
        signs = int.from_bytes(hi_bytes, "little") & sign_mask
        zc = ((signs ^ (signs >> 8)) & pair_mask).bit_count()
    zcr = float(zc) / float(n - 1)
    return (db_fs, crest, zcr)


@dataclass(frozen=True)
class VadSegment:
    pcm: bytes
    duration_s: float
    voiced_blocks: int
    end_silence_blocks: int
    end_silence_ms: float
    reason: str  # "silence" | "soft_split" | "max_seconds" | "stream_end"
    span_s: float = 0.0


class NeuralVadSegmenter:
    """Pure-stdlib adaptive energy + crest/ZCR impulse-rejecting speech segmenter for Zero-Vosk STT."""

    def __init__(
        self,
        mode: str = "addressed",
        *,
        max_seconds: float | None = None,
        sample_rate: int = 16000,
        pre_roll_blocks: int | None = None,
    ) -> None:
        if mode not in ("addressed", "command_window", "dictation"):
            raise ValueError(f"invalid_vad_mode: {mode}")
        self.mode = mode
        self.sample_rate = max(8000, int(sample_rate))
        eff_pre_roll = (9 if mode == "dictation" else 7) if pre_roll_blocks is None else int(pre_roll_blocks)
        self.pre_roll: deque[bytes] = deque(maxlen=max(1, eff_pre_roll))
        self.buffer = bytearray()
        self.noise_db: float = -50.0
        self.voiced_blocks: int = 0
        self.active_blocks: int = 0
        self.trailing_silence_blocks: int = 0
        self.impulse_drops: int = 0
        self.last_db: float = -60.0
        self.last_crest: float = 0.0
        self.last_zcr: float = 0.0
        self._impulse_blocks: int = 0
        self._prewarm_armed: bool = False
        self._prewarm_fired: bool = False
        self._block_s: float = 0.05

        if mode == "addressed":
            self.min_voiced_blocks = 4
            self.end_silence_blocks = 11
            self.max_utterance_s = float(max_seconds) if max_seconds is not None else 14.0
            self.soft_split_s: float | None = None
            self.soft_split_silence_blocks = 4
            self._prewarm_voiced_blocks = 3
        elif mode == "command_window":
            self.min_voiced_blocks = 3
            self.end_silence_blocks = 10
            self.max_utterance_s = float(max_seconds) if max_seconds is not None else 9.0
            self.soft_split_s = None
            self.soft_split_silence_blocks = 4
            self._prewarm_voiced_blocks = 0
        else:
            self.min_voiced_blocks = 3
            self.end_silence_blocks = 14
            self.max_utterance_s = float(max_seconds) if max_seconds is not None else 18.0
            self.soft_split_s = 13.0
            self.soft_split_silence_blocks = 4
            self._prewarm_voiced_blocks = 0

    def reset_utterance(self) -> None:
        self.buffer.clear()
        self.voiced_blocks = 0
        self.active_blocks = 0
        self.trailing_silence_blocks = 0
        self._impulse_blocks = 0
        self._prewarm_armed = False
        self._prewarm_fired = False

    def consume_prewarm_trigger(self) -> bool:
        if self._prewarm_armed and not self._prewarm_fired:
            self._prewarm_armed = False
            self._prewarm_fired = True
            return True
        return False

    def _emit_segment(self, reason: str) -> VadSegment:
        pcm = bytes(self.buffer)
        voiced_n = self.voiced_blocks
        sil_n = self.trailing_silence_blocks
        dur_s = round(max(0.05, voiced_n * self._block_s), 3)
        span_blocks = max(voiced_n, self.active_blocks - sil_n)
        span_s = round(max(dur_s, span_blocks * self._block_s), 3)
        end_sil_ms = round(sil_n * self._block_s * 1000.0, 2)
        self.reset_utterance()
        return VadSegment(
            pcm=pcm,
            duration_s=dur_s,
            voiced_blocks=voiced_n,
            end_silence_blocks=sil_n,
            end_silence_ms=end_sil_ms,
            reason=reason,
            span_s=span_s,
        )

    def flush(self) -> VadSegment | None:
        if self.voiced_blocks >= self.min_voiced_blocks and self.buffer:
            return self._emit_segment("stream_end")
        self.reset_utterance()
        return None

    def feed(self, block: bytes) -> VadSegment | None:
        if not block:
            return None
        even_len = len(block) & ~1
        if even_len >= 4:
            self._block_s = (even_len // 2) / float(self.sample_rate)
        db, crest, zcr = _analyze_pcm16_block_v2(block)
        self.last_db = db
        self.last_crest = crest
        self.last_zcr = zcr

        onset_thr = min(-26.0, self.noise_db + 7.5)
        hold_thr = min(-31.5, self.noise_db + 3.5)
        speech_thr = hold_thr if self.voiced_blocks >= 2 else onset_thr
        if db > speech_thr:
            is_impulse = (crest > _VAD_IMPULSE_CREST_THR) or (zcr > _VAD_IMPULSE_ZCR_THR)
            if self.voiced_blocks == 0:
                self.buffer.clear()
                for pre_blk in self.pre_roll:
                    self.buffer.extend(pre_blk)
                self._prewarm_armed = False
                self._prewarm_fired = False
            self.buffer.extend(block)
            self.pre_roll.append(block)
            self.voiced_blocks += 1
            self.active_blocks += 1
            self.trailing_silence_blocks = 0
            if not is_impulse:
                self._impulse_blocks = 0
            elif self.voiced_blocks <= 2:
                self._impulse_blocks += 1
            if (
                self._prewarm_voiced_blocks > 0
                and not self._prewarm_fired
                and self.voiced_blocks >= self._prewarm_voiced_blocks
            ):
                self._prewarm_armed = True
            active_s = self.active_blocks * self._block_s
            if active_s >= self.max_utterance_s:
                if self.mode == "addressed":
                    self.reset_utterance()
                    return None
                if self.voiced_blocks >= self.min_voiced_blocks:
                    return self._emit_segment("max_seconds")
                self.reset_utterance()
            return None

        # Silent / noise-floor block (freeze noise_db while utterance is active so quiet syllables never raise floor)
        if self.voiced_blocks == 0:
            self.noise_db = max(-56.0, min(-34.0, 0.88 * self.noise_db + 0.12 * db))
            self.pre_roll.append(block)
            return None

        self.buffer.extend(block)
        self.pre_roll.append(block)
        self.active_blocks += 1
        self.trailing_silence_blocks += 1

        # Reject 1-2 block impulse bursts (mouse clicks / keystrokes) only after >= 200 ms silence,
        # preserving Russian sibilant + plosive closures («С-т-оп», «От-крой», «С-к-айнет»).
        if self.voiced_blocks <= 2 and self._impulse_blocks > 0:
            if self.trailing_silence_blocks >= 4:
                self.impulse_drops += 1
                self.reset_utterance()
            return None

        if self.voiced_blocks < self.min_voiced_blocks:
            if self.trailing_silence_blocks >= 4:
                self.reset_utterance()
            return None

        active_s = self.active_blocks * self._block_s
        if (
            self.soft_split_s is not None
            and active_s >= self.soft_split_s
            and self.trailing_silence_blocks >= self.soft_split_silence_blocks
        ):
            return self._emit_segment("soft_split")
        if self.trailing_silence_blocks >= self.end_silence_blocks:
            return self._emit_segment("silence")
        if active_s >= self.max_utterance_s:
            if self.mode == "addressed":
                self.reset_utterance()
                return None
            return self._emit_segment("max_seconds")
        return None


# ---------------------------------------------------------------------------
# Streaming Dictation 3.0 Stabilizer & Smart LCP Diff Patch (pure stdlib)
# ---------------------------------------------------------------------------

_DICTATION_CONTROL_PREFIXES: tuple[str, ...] = (
    "заверш",
    "поверш",
    "останов",
    "выключи дикт",
    "выключить дикт",
    "выйди из",
    "выйти из",
    "конец дикт",
    "стоп дикт",
    "хватит дикт",
    "хватит печат",
    "закрой дикт",
    "отключи дикт",
    "новая строк",
    "новый абзац",
    "перенос строк",
    "с новой строк",
    "с нового абзац",
    "переведи на нов",
    "нажми энтер",
    "нажми enter",
    "нажми клавиш",
    "табуляц",
    "удали симв",
    "удалить симв",
    "скайнет",
    "с скайнет",
)
_DICTATION_ERASE_VERBS: frozenset[str] = frozenset({"удали", "удалить", "сотри", "стереть"})
_DICTATION_ERASE_OBJ_PREFIXES: tuple[str, ...] = (
    "симв",
    "слов",
    "фраз",
    "предлож",
    "строк",
    "строч",
    "последн",
)
_TRAILING_ELLIPSIS_RE = re.compile(r"(?:\.{2,}|…)+$")


def is_dictation_control_prefix_v2(text: str) -> bool:
    """Return True when a live dictation hypothesis is a stop/control command or its incomplete prefix."""
    if type(text) is not str:
        return False
    raw = " ".join(text.split()).strip()
    if not raw:
        return False
    if _DICTATION_LITERAL_LEAD_RE.match(raw):
        return False
    if normalize_dictation_control_v2(raw) is not None:
        return True
    from ..voice import address

    wake_body = address(raw, ergonomic=True)
    if wake_body is not None:
        if not wake_body:
            return True
        if _DICTATION_LITERAL_LEAD_RE.match(wake_body):
            return False
        wake_bare = wake_body.strip(" .,:;!?…—–-«»\"'„“").lower().replace("ё", "е")
        wake_bare = re.sub(r"[.!?,;:—–-]+\s*", " ", wake_bare)
        wake_bare = " ".join(wake_bare.split()).strip()
        wake_words = wake_bare.split()
        if 1 <= len(wake_words) <= 7:
            return True
        if normalize_dictation_control_v2(raw, had_wake_prefix=True) is not None:
            return True
    bare = raw.strip(" .,:;!?…—–-«»\"'„“").lower().replace("ё", "е")
    bare = re.sub(r"[,;:—–-]+\s*", " ", bare)
    bare = " ".join(bare.split()).strip()
    if not bare:
        return False
    if bare in ("скайнет", "skynet", "с скайнет", "скай нет"):
        return True
    from ..language import dictated

    if dictated(bare).skill != "APPEND_DRAFT":
        return True
    words = bare.split()
    if 2 <= len(words) <= 4 and words[0] in _DICTATION_ERASE_VERBS:
        return words[1].startswith(_DICTATION_ERASE_OBJ_PREFIXES)
    if 1 <= len(words) <= 4 and (
        bare.startswith(_DICTATION_CONTROL_PREFIXES)
        or bare in ("с новой", "с нового", "переведи на", "переведи на новую")
    ):
        return True
    return False


def _clean_streaming_slice_v2(
    raw_text: str,
    *,
    strip_ellipsis: bool,
    duration_s: float | None = None,
) -> str:
    from ..voice import _sanitize_dictation_text_v2

    filtered = filter_whisper_hallucination_v2(raw_text, duration_s=duration_s)
    if not filtered:
        return ""
    s = _TRAILING_ELLIPSIS_RE.sub("", filtered.strip()).strip() if strip_ellipsis else filtered.strip()
    if not s:
        return ""
    return _sanitize_dictation_text_v2(s, max_chars=256)


def _word_key_no_dot_v2(tok: str) -> str:
    return tok.rstrip(".").lower()


def stabilize_streaming_dictation_v2(
    raw_text: str,
    prev_raw_text: str,
    *,
    trailing_silence_blocks: int,
    is_final: bool,
    duration_s: float | None = None,
) -> str:
    """Stabilize intermediate Whisper streaming dictation hypotheses while letting punctuation updates flow."""
    clean = _clean_streaming_slice_v2(raw_text, strip_ellipsis=not is_final, duration_s=duration_s)
    if not clean:
        return ""
    if is_final:
        return clean
    if is_dictation_control_prefix_v2(clean):
        return ""
    tokens = clean.split()
    if not tokens:
        return ""
    last_confirmed = int(trailing_silence_blocks) >= 3
    if not last_confirmed and prev_raw_text:
        prev_clean = _clean_streaming_slice_v2(prev_raw_text, strip_ellipsis=True)
        prev_tokens = prev_clean.split() if prev_clean else []
        idx = len(tokens) - 1
        if idx < len(prev_tokens) and _word_key_no_dot_v2(prev_tokens[idx]) == _word_key_no_dot_v2(tokens[idx]):
            last_confirmed = True
    if last_confirmed:
        return clean
    if len(tokens) <= 1:
        return ""
    out = " ".join(tokens[:-1]).strip()
    if not out or is_dictation_control_prefix_v2(out):
        return ""
    return out


def compute_lcp_patch_v2(committed: str, desired: str) -> tuple[int, str]:
    """Compute minimal (erase_chars, append_tail) patch via LCP without splitting UTF-16 surrogate pairs."""
    c = str(committed or "")
    d = str(desired or "")
    limit = min(len(c), len(d))
    k = 0
    while k < limit and c[k] == d[k]:
        k += 1
    if k > 0 and k < len(c) and 0xD800 <= ord(c[k - 1]) <= 0xDBFF and 0xDC00 <= ord(c[k]) <= 0xDFFF:
        k -= 1
    elif k > 0 and k < len(d) and 0xD800 <= ord(d[k - 1]) <= 0xDBFF and 0xDC00 <= ord(d[k]) <= 0xDFFF:
        k -= 1
    erase_chars = len(c) - k
    append_tail = d[k:]
    return (erase_chars, append_tail)


# ---------------------------------------------------------------------------
# Midstream Wake-Word Audio & RMS Slicer (`Pre-Wake Audio & RMS Slice`, ergo only)
# ---------------------------------------------------------------------------

_MIDSTREAM_WAKE_SINGLE_RE = re.compile(
    r"^(?:скай ?н[еэиі][тдк]|skynet|skynit|скон[еэ][тдк]|сай ?н[еэ]т)$",
    re.I,
)
_MIDSTREAM_WAKE_PAIR_RE = re.compile(
    r"^(?:с\s+(?:кай ?н[еэиі][тдк]|скай ?н[еэиі][тдк]|skynet|skynit|кон[её]к)|"
    r"скай\s+н[еэиі][тдк]|сай\s+н[еэ]т)$",
    re.I,
)
_PARTIAL_WAKE_TOKEN_RE = re.compile(
    r"(?:^|[\s,.!?:;…—–-])(?:скай ?н[еэиі][тдк]|skynet|skynit|с\s+кай ?н[еэиі][тдк]|скай\s+н[еэиі][тдк])(?:$|[\s,.!?:;…—–-])",
    re.I,
)
_MIDSTREAM_INDIRECT_PRE_WORDS = frozenset({
    "про",
    "о",
    "об",
    "обо",
    "чтобы",
    "чтоб",
    "как",
    "когда",
    "если",
    "будто",
    "слово",
    "имя",
    "помощник",
    "помощника",
    "программа",
    "приложение",
    "у",
    "без",
    "для",
    "от",
    "за",
    "не",
    "ни",
    "пусть",
    "пускай",
    "почему",
    "зачем",
})
_MIDSTREAM_MAX_WAKE_INDEX = 14
_MIDSTREAM_PRE_CUT_SEC = 0.280
_MIDSTREAM_QUIET_DROP_DB = 7.0


@dataclass(frozen=True)
class MidstreamWakeSlice:
    wake_index: int
    wake_end_index: int
    wake_start_s: float
    cut_start_s: float
    cut_byte_offset: int
    pre_dbfs: float
    cmd_dbfs: float
    pcm_slice: bytes
    command_tail_text: str


def has_midstream_wake_candidate_v2(text: str) -> bool:
    """Fast check whether partial/final text contains a wake token (for Wake Pre-Warm and early endpointing)."""
    if type(text) is not str:
        return False
    s = " ".join(text.split()).strip()
    if not s:
        return False
    return bool(_PARTIAL_WAKE_TOKEN_RE.search(s))


def _norm_word_token(raw: str) -> str:
    return str(raw or "").strip(" .,:;!?…—–-«»\"'„“").lower().replace("ё", "е")


def _pcm16_rms_dbfs(pcm_bytes: bytes) -> float:
    """Pure stdlib PCM16 RMS level in dBFS (-90.0 .. 0.0) without truncating quiet background contrasts."""
    even_len = len(pcm_bytes) & ~1
    if even_len < 2:
        return -90.0
    samples = memoryview(pcm_bytes)[:even_len].cast("h")
    n = len(samples)
    if n == 0:
        return -90.0
    sq_sum = 0
    for s in samples:
        sq_sum += s * s
    if sq_sum <= 0:
        return -90.0
    rms = math.sqrt(sq_sum / n) / 32768.0
    if rms <= 1e-9:
        return -90.0
    return max(-90.0, min(0.0, 20.0 * math.log10(rms)))


def extract_midstream_wake_slice_v2(
    words: list[dict],
    pcm_bytes: bytes,
    *,
    sample_rate: int = 16000,
    tail_silence_s: float | None = None,
) -> MidstreamWakeSlice | None:
    """Extract a near-field «Скайнет, <command>» slice after background conversation (ergonomic mode ONLY).

    Guards:
      1. Indirect speech / 3rd-person shield on 1-2 words immediately before the wake token.
      2. Near-field RMS contrast check (rejects distant/TV wake if cmd_dbfs < pre_dbfs - 7.0 dB)
         and physical PCM16 slice 280 ms before `wake_start` aligned to 2-byte sample boundaries.
    """
    if not words or not isinstance(words, (list, tuple)) or len(words) < 3:
        return None
    even_len = len(pcm_bytes) & ~1
    if even_len < 320 or int(sample_rate) <= 0:
        return None

    sr = int(sample_rate)
    audio_dur_s = (even_len // 2) / float(sr)
    try:
        first_start = float(words[0]["start"])
        last_end = float(words[-1]["end"])
    except (KeyError, TypeError, ValueError):
        return None
    if last_end <= first_start:
        return None

    max_k = min(_MIDSTREAM_MAX_WAKE_INDEX, len(words) - 2)
    for k in range(1, max_k + 1):
        w_cur = _norm_word_token(words[k].get("word") if isinstance(words[k], dict) else "")
        if not w_cur:
            continue
        span = 0
        if k + 2 < len(words):
            w_next = _norm_word_token(words[k + 1].get("word") if isinstance(words[k + 1], dict) else "")
            if w_next and _MIDSTREAM_WAKE_PAIR_RE.fullmatch(f"{w_cur} {w_next}"):
                span = 2
        if span == 0 and _MIDSTREAM_WAKE_SINGLE_RE.fullmatch(w_cur):
            span = 1
        if span == 0:
            continue

        # Must have at least one command word AFTER the wake token(s) (never trigger bare WAKE midstream).
        cmd_start_idx = k + span
        if cmd_start_idx >= len(words):
            continue

        # Guard 1: Indirect speech / 3rd-person shield on 1-2 words directly preceding position k.
        pre_slice = words[max(0, k - 2) : k]
        blocked = False
        for item in pre_slice:
            pre_tok = _norm_word_token(item.get("word") if isinstance(item, dict) else "")
            if pre_tok in _MIDSTREAM_INDIRECT_PRE_WORDS:
                blocked = True
                break
        if blocked:
            continue

        try:
            wake_start = float(words[k]["start"])
        except (KeyError, TypeError, ValueError):
            continue

        # Map Vosk word timestamps into `pcm_bytes` (aligned to buffer end for long streaming rings).
        if tail_silence_s is None and 0.0 <= first_start <= wake_start <= last_end <= (audio_dur_s + 0.05):
            first_in_buf_s = max(0.0, min(audio_dur_s, first_start))
            wake_in_buf_s = max(0.0, min(audio_dur_s, wake_start))
            end_in_buf_s = max(wake_in_buf_s, min(audio_dur_s, last_end))
        else:
            utt_span = max(0.0, last_end - first_start)
            tail_s = (
                max(0.0, float(tail_silence_s))
                if tail_silence_s is not None
                else min(0.40, max(0.0, audio_dur_s - utt_span))
            )
            end_in_buf_s = max(0.0, min(audio_dur_s, audio_dur_s - tail_s))
            wake_in_buf_s = max(0.0, end_in_buf_s - max(0.0, last_end - wake_start))
            first_in_buf_s = max(0.0, end_in_buf_s - utt_span)

        pre_start_byte = (int(round(first_in_buf_s * sr)) * 2) & ~1
        wake_byte = (int(round(wake_in_buf_s * sr)) * 2) & ~1
        end_byte = (int(round(end_in_buf_s * sr)) * 2) & ~1
        wake_byte = max(0, min(even_len, wake_byte))
        end_byte = max(wake_byte, min(even_len, end_byte))
        if pre_start_byte >= wake_byte:
            pre_start_byte = 0

        # Guard 2: Near-field RMS contrast check (reject quiet/distant TV mentions over loud room foreground).
        pre_pcm = pcm_bytes[pre_start_byte:wake_byte]
        cmd_pcm = pcm_bytes[wake_byte:end_byte]
        if len(cmd_pcm) < 320:
            cmd_pcm = pcm_bytes[wake_byte:even_len]
        pre_dbfs = _pcm16_rms_dbfs(pre_pcm) if len(pre_pcm) >= 320 else -90.0
        cmd_dbfs = _pcm16_rms_dbfs(cmd_pcm) if len(cmd_pcm) >= 320 else -90.0
        if len(pre_pcm) >= 320 and len(cmd_pcm) >= 320 and cmd_dbfs < (pre_dbfs - _MIDSTREAM_QUIET_DROP_DB):
            continue

        # Physical PCM16 slice starting 280 ms before wake_start, on an even 2-byte sample boundary.
        cut_start_s = max(0.0, wake_in_buf_s - _MIDSTREAM_PRE_CUT_SEC)
        cut_byte_offset = (int(round(cut_start_s * sr)) * 2) & ~1
        cut_byte_offset = max(0, min(even_len, cut_byte_offset))
        pcm_slice = pcm_bytes[cut_byte_offset:even_len]
        if len(pcm_slice) < 320:
            continue

        tail_tokens = [
            str(item.get("word") or "").strip()
            for item in words[cmd_start_idx:]
            if isinstance(item, dict) and str(item.get("word") or "").strip()
        ]
        cmd_tail = " ".join(tail_tokens).strip()
        if not cmd_tail:
            continue

        return MidstreamWakeSlice(
            wake_index=k,
            wake_end_index=cmd_start_idx,
            wake_start_s=wake_start,
            cut_start_s=cut_start_s,
            cut_byte_offset=cut_byte_offset,
            pre_dbfs=round(pre_dbfs, 2),
            cmd_dbfs=round(cmd_dbfs, 2),
            pcm_slice=pcm_slice,
            command_tail_text=cmd_tail,
        )
    return None


def is_valid_midstream_command_v2(
    tail_text: str,
    *,
    profile_path: Path | None = None,
    now: int | None = None,
) -> bool:
    """Guard 3: Strictly verify that a midstream post-wake tail is a real 2nd-person command (never 3rd-person chatter)."""
    if type(tail_text) is not str:
        return False
    clean = normalize_stt_command_text_v2(tail_text) or " ".join(tail_text.split()).strip()
    if not clean:
        return False
    from ..language import interpret_request
    from ..search import protected
    from ..voice import is_ergonomic_shell_command
    from .app_atlas import parse_ergonomic_app_command
    from .chains_v2 import split_ergonomic_chain_v2
    from .morphology import canonicalize_ergonomic_command

    if protected(clean):
        return False
    if is_ergonomic_shell_command(clean):
        return True
    if profile_path is not None:
        try:
            from .scenarios_v2 import load_scenarios_v2, match_personal_scenario_v2

            scenarios = load_scenarios_v2(Path(profile_path))
            if scenarios and match_personal_scenario_v2(clean, scenarios) is not None:
                return True
        except Exception:
            pass
    if split_ergonomic_chain_v2(clean, now=now).is_chain:
        return True
    if canonicalize_ergonomic_command(clean, now=now).ok:
        return True
    if interpret_request(clean, now).skill != "DENY":
        return True
    if parse_ergonomic_app_command(clean) is not None:
        return True
    return False


_DIRECT_SKYNET_LEAD_RE = re.compile(
    r"^(?:(?:с\s+)?с\s*кай|сай\s*н[еэи]|(?:с\s+)?skyn)",
    re.I,
)
_NEURAL_MIDSTREAM_MAX_WAKE_INDEX = 18


def _voiced_rms_split_dbfs_v2(segment_pcm: bytes, ratio: float, *, block_bytes: int = 1600) -> tuple[float, float] | None:
    """Compute (pre_voiced_dbfs, cmd_voiced_dbfs) across voiced 50 ms blocks split proportionally by `ratio`."""
    even_len = len(segment_pcm) & ~1
    if even_len < block_bytes * 2:
        return None
    blocks_all: list[tuple[bytes, float]] = []
    max_db = -90.0
    for i in range(0, even_len - block_bytes + 1, block_bytes):
        blk = segment_pcm[i : i + block_bytes]
        db = _pcm16_rms_dbfs(blk)
        blocks_all.append((blk, db))
        if db > max_db:
            max_db = db
    if len(blocks_all) < 2 or max_db <= -65.0:
        return None
    voiced_thr = max(-52.0, max_db - 24.0)
    voiced = [blk for blk, db in blocks_all if db >= voiced_thr]
    if len(voiced) < 2:
        voiced = [blk for blk, _db in blocks_all]
    clamped = max(0.15, min(0.85, float(ratio)))
    split_idx = max(1, min(len(voiced) - 1, int(round(len(voiced) * clamped))))
    pre_dbfs = _pcm16_rms_dbfs(b"".join(voiced[:split_idx]))
    cmd_dbfs = _pcm16_rms_dbfs(b"".join(voiced[split_idx:]))
    return (pre_dbfs, cmd_dbfs)


def resolve_neural_addressed_transcript_v2(
    text: str,
    segment_pcm: bytes = b"",
    *,
    profile_path: Path | None = None,
    sample_rate: int = 16000,
    duration_s: float | None = None,
) -> tuple[str, str]:
    """Resolve direct or midstream «Скайнет» address from neural STT text without Vosk.

    Returns:
      - `("direct", final_addressed_text)`
      - `("midstream", f"Скайнет, {tail}")` (all 3 shields passed: indirect speech, -7 dB RMS contrast, 2nd-person command)
      - `("rejected_midstream", "")`
      - `("no_wake", "")`
    """
    _ = sample_rate
    clean_text = filter_whisper_hallucination_v2(text, duration_s=duration_s)
    if not clean_text:
        return ("no_wake", "")

    from ..voice import address

    # Case A: Direct address at phrase start (exact or phonetic wake prefix, incl. bare «Скайнет» -> WAKE)
    addr_rest = address(clean_text, ergonomic=True)
    if addr_rest is not None:
        if not addr_rest:
            return ("direct", "Скайнет")
        if re.match(r"^скайнет(?:[\s,.!?:;…—–-]|$)", clean_text, re.I):
            return ("direct", clean_text)
        return ("direct", f"Скайнет, {addr_rest}")

    anchored = anchor_wake_prefix_v2(clean_text, vosk_verified_wake=False)
    if anchored != clean_text and address(anchored, ergonomic=True) is not None:
        rest = address(anchored, ergonomic=True) or ""
        if _DIRECT_SKYNET_LEAD_RE.match(clean_text) or (
            rest and is_valid_midstream_command_v2(rest, profile_path=profile_path)
        ):
            return ("direct", anchored)

    # Case B: Midstream wake at word positions 1..18 with all 3 shields
    raw_tokens = clean_text.split()
    saw_rejected_midstream = False
    if len(raw_tokens) >= 3:
        max_k = min(_NEURAL_MIDSTREAM_MAX_WAKE_INDEX, len(raw_tokens) - 2)
        for k in range(1, max_k + 1):
            w_cur = _norm_word_token(raw_tokens[k])
            if not w_cur:
                continue
            span = 0
            if k + 2 < len(raw_tokens):
                w_next = _norm_word_token(raw_tokens[k + 1])
                if w_next and _MIDSTREAM_WAKE_PAIR_RE.fullmatch(f"{w_cur} {w_next}"):
                    span = 2
            if span == 0 and _MIDSTREAM_WAKE_SINGLE_RE.fullmatch(w_cur):
                span = 1
            if span == 0:
                continue
            cmd_start_idx = k + span
            if cmd_start_idx >= len(raw_tokens):
                continue

            # Shield 1: Indirect speech / 3rd-person words immediately before wake (1-2 tokens)
            pre_tokens = raw_tokens[max(0, k - 2) : k]
            if any(_norm_word_token(tok) in _MIDSTREAM_INDIRECT_PRE_WORDS for tok in pre_tokens):
                saw_rejected_midstream = True
                continue

            # Shield 2: Near-field RMS contrast across voiced frames of segment_pcm
            if segment_pcm:
                pre_w = sum(len(_norm_word_token(t)) + 1 for t in raw_tokens[:k])
                tot_w = sum(len(_norm_word_token(t)) + 1 for t in raw_tokens)
                ratio = pre_w / float(max(tot_w, 1))
                rms_pair = _voiced_rms_split_dbfs_v2(segment_pcm, ratio)
                if rms_pair is not None:
                    pre_voiced_dbfs, cmd_voiced_dbfs = rms_pair
                    if cmd_voiced_dbfs < (pre_voiced_dbfs - _MIDSTREAM_QUIET_DROP_DB):
                        saw_rejected_midstream = True
                        continue

            # Shield 3: Valid 2nd-person command / chain / scenario
            tail = " ".join(raw_tokens[cmd_start_idx:]).lstrip(" ,.;:!?…—–-").strip()
            if not tail or not is_valid_midstream_command_v2(tail, profile_path=profile_path):
                saw_rejected_midstream = True
                continue
            return ("midstream", f"Скайнет, {tail}")

    if saw_rejected_midstream:
        return ("rejected_midstream", "")
    return ("no_wake", "")


# ---------------------------------------------------------------------------
# Headless Sidecar Subprocess Supervisor (`ops/stt_daemon.py`)
# ---------------------------------------------------------------------------

class SttDaemonProcess:
    """Thread-safe supervisor for a single headless `stt_daemon.py` worker process."""

    def __init__(
        self,
        backend: str,
        *,
        manifest_path: Path | None = None,
        assets_root: Path | None = None,
        idle_exit_sec: float = 1200.0,
    ) -> None:
        if backend not in ("whisper_gpu", "parakeet_cpu", "speaker_only"):
            raise ValueError(f"invalid_stt_backend: {backend}")
        self.backend = backend
        self._explicit_manifest = Path(manifest_path) if manifest_path is not None else None
        self._assets_root = Path(assets_root) if assets_root is not None else None
        self._idle_exit_sec = max(0.0, float(idle_exit_sec))
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._reader_thread: threading.Thread | None = None
        self._ready_event = threading.Event()
        self._ready_info: dict = {}
        self._waiters_lock = threading.Lock()
        self._waiters: dict[str, queue.Queue] = {}
        self._closed = False
        self._last_pid: int = 0
        self._worker_pid: int = 0
        self._hosted_by_engine_exe: bool = False
        atexit.register(self._atexit_close)

    def _atexit_close(self) -> None:
        try:
            self.close(timeout_s=2.0)
        except Exception:
            pass

    @property
    def last_pid(self) -> int:
        with self._lock:
            return self._worker_pid or self._last_pid

    @property
    def worker_pid(self) -> int:
        with self._lock:
            return self._worker_pid or self._last_pid

    @property
    def hosted_by_engine_exe(self) -> bool:
        with self._lock:
            return bool(self._hosted_by_engine_exe)

    @property
    def live_pids(self) -> tuple[int, ...]:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                return ()
            out: list[int] = []
            for cand in (int(self._proc.pid), int(self._worker_pid)):
                if cand > 0 and cand not in out:
                    out.append(cand)
            return tuple(out)

    @property
    def vram_mib(self) -> float:
        with self._lock:
            if self.backend != "whisper_gpu":
                return 0.0
            if self._proc is None or self._proc.poll() is not None:
                return 0.0
            last_v = getattr(self, "_last_vram_mib", None)
            if isinstance(last_v, (int, float)) and last_v > 0.0:
                return round(float(last_v), 1)
            raw = self._ready_info.get("vram_mib")
            if isinstance(raw, (int, float)) and raw >= 0.0:
                return round(float(raw), 1)
            return 0.0

    @property
    def last_ready_info(self) -> dict:
        with self._lock:
            return dict(self._ready_info)

    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def is_ready(self) -> bool:
        with self._lock:
            return (
                self._proc is not None
                and self._proc.poll() is None
                and self._ready_event.is_set()
                and self._ready_info.get("event") == "ready"
            )

    def _resolve_launch_spec(self) -> tuple[Path, Path, Path, dict] | None:
        man_path = self._explicit_manifest or discover_stt_engine_manifest()
        if man_path is not None and man_path.is_file():
            try:
                doc = json.loads(man_path.read_text(encoding="utf-8"))
                if isinstance(doc, dict):
                    py_exe = Path(str(doc.get("python_exe") or ""))
                    daemon_py = Path(str(doc.get("daemon_script") or ""))
                    if py_exe.is_file() and daemon_py.is_file():
                        if self.backend == "whisper_gpu":
                            mdir = Path(str(doc.get("whisper_model_dir") or ""))
                            if not mdir.is_dir() or not (mdir / "model.bin").is_file():
                                return None
                        elif self.backend == "parakeet_cpu":
                            mdir = Path(str(doc.get("parakeet_model_dir") or ""))
                            if not mdir.is_dir() or not (mdir / "encoder-model.int8.onnx").is_file():
                                return None
                        return (py_exe, daemon_py, man_path, doc)
            except Exception:
                pass
        if self.backend == "speaker_only" and not getattr(sys, "frozen", False):
            repo_root = Path(__file__).resolve().parents[3]
            local_daemon = repo_root / "ops" / "stt_daemon.py"
            local_py = Path(sys.executable)
            local_reg = repo_root / "models" / "registry" / "speaker-id-v1.json"
            if local_py.is_file() and local_daemon.is_file() and local_reg.is_file():
                return (local_py, local_daemon, local_reg, {})
        return None

    def available(self) -> bool:
        return self._resolve_launch_spec() is not None

    def _reader_loop(self, proc: subprocess.Popen) -> None:
        assert proc.stdout is not None
        try:
            for raw_line in proc.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(msg, dict):
                    continue
                evt = str(msg.get("event") or "")
                req_id = str(msg.get("id") or "")
                if evt in ("ready", "fatal"):
                    self._ready_info = msg
                    if evt == "ready":
                        with self._lock:
                            if msg.get("pid"):
                                try:
                                    self._worker_pid = int(msg["pid"])
                                except (TypeError, ValueError):
                                    pass
                            v = msg.get("vram_mib")
                            if isinstance(v, (int, float)) and v >= 0.0:
                                self._last_vram_mib = round(float(v), 1)
                    self._ready_event.set()
                    continue
                if evt in ("result", "pong", "status", "speaker_embedding") and isinstance(
                    msg.get("vram_mib"), (int, float)
                ):
                    with self._lock:
                        self._last_vram_mib = round(max(0.0, float(msg["vram_mib"])), 1)
                elif evt == "parked":
                    with self._lock:
                        self._last_vram_mib = 0.0
                if req_id:
                    with self._waiters_lock:
                        q = self._waiters.get(req_id)
                    if q is not None:
                        q.put(msg)
        except Exception:
            pass
        finally:
            self._ready_event.set()
            with self._lock:
                if self._proc is proc:
                    self._last_vram_mib = 0.0
            with self._waiters_lock:
                for q in self._waiters.values():
                    q.put({"event": "eof"})

    @staticmethod
    def _terminate_worker_pid(worker_pid: int, stub_pid: int) -> None:
        if worker_pid <= 0 or worker_pid == stub_pid:
            return
        try:
            import psutil

            p = psutil.Process(worker_pid)
            if p.is_running():
                p.terminate()
                try:
                    p.wait(timeout=1.5)
                except psutil.TimeoutExpired:
                    p.kill()
        except Exception:
            pass

    @staticmethod
    def _shutdown_proc(
        proc: subprocess.Popen | None,
        *,
        cmd: str = "shutdown",
        timeout_s: float = 2.0,
        worker_pid: int = 0,
    ) -> None:
        if proc is None:
            return
        try:
            if proc.poll() is None and proc.stdin is not None:
                try:
                    proc.stdin.write(json.dumps({"cmd": cmd, "id": cmd}) + "\n")
                    proc.stdin.flush()
                except OSError:
                    pass
                try:
                    proc.stdin.close()
                except OSError:
                    pass
                try:
                    proc.wait(timeout=timeout_s)
                except subprocess.TimeoutExpired:
                    SttDaemonProcess._terminate_worker_pid(worker_pid, proc.pid)
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=1.5)
            elif proc.stdin is not None:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
        finally:
            if proc.stdout is not None:
                try:
                    proc.stdout.close()
                except OSError:
                    pass

    def _stop_process(self, *, cmd: str = "shutdown", timeout_s: float = 2.0) -> None:
        with self._lock:
            proc = self._proc
            wpid = self._worker_pid
            self._proc = None
        self._shutdown_proc(proc, cmd=cmd, timeout_s=timeout_s, worker_pid=wpid)

    def _wait_ready_cancellable(self, *, deadline: float, cancel=None) -> bool:
        while True:
            if cancel is not None and cancel.is_set():
                return False
            if self._ready_event.is_set():
                return self._ready_info.get("event") == "ready"
            rem = deadline - time.monotonic()
            if rem <= 0.0:
                return False
            self._ready_event.wait(timeout=min(_CANCEL_POLL_S, rem))

    def ensure_started(self, *, deadline: float, cancel=None) -> tuple[bool, bool]:
        """Ensure process is running and ready before `deadline`.

        Returns `(ok, was_cold_start)`.
        """
        if cancel is not None and cancel.is_set():
            return (False, False)
        stale_proc: subprocess.Popen | None = None
        with self._lock:
            if self._closed:
                return (False, False)
            if self._proc is not None:
                if (
                    self._proc.poll() is None
                    and self._ready_event.is_set()
                    and self._ready_info.get("event") == "ready"
                ):
                    return (True, False)
                if self._proc.poll() is None and not self._ready_event.is_set():
                    pass  # Still starting from an earlier call; wait below.
                else:
                    stale_proc = self._proc
                    self._proc = None
        if stale_proc is not None:
            self._shutdown_proc(stale_proc, cmd="shutdown", timeout_s=1.0)

        need_spawn = False
        with self._lock:
            if self._closed:
                return (False, False)
            if self._proc is not None and self._proc.poll() is None:
                if self._ready_event.is_set():
                    return (self._ready_info.get("event") == "ready", False)
            else:
                spec = self._resolve_launch_spec()
                if spec is None:
                    return (False, True)
                py_exe, daemon_py, man_path, _doc = spec
                self._ready_event.clear()
                self._ready_info = {}
                from .vram_governor_v2 import build_engine_launch_cmd

                daemon_args = [
                    "--backend",
                    self.backend,
                    "--manifest",
                    str(man_path),
                    "--parent-pid",
                    str(os.getpid()),
                    "--idle-exit-sec",
                    str(self._idle_exit_sec),
                ]
                cmd, hosted = build_engine_launch_cmd(
                    py_exe,
                    daemon_py,
                    daemon_args,
                    role="stt",
                    assets_root=self._assets_root,
                )
                self._hosted_by_engine_exe = bool(hosted)
                env = dict(os.environ)
                env["PYTHONIOENCODING"] = "utf-8"
                env["HF_HUB_OFFLINE"] = "1"
                env["TRANSFORMERS_OFFLINE"] = "1"
                env["ORT_DISABLE_TELEMETRY"] = "1"
                try:
                    proc = subprocess.Popen(
                        cmd,
                        cwd=str(daemon_py.parent),
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        bufsize=1,
                        env=env,
                        creationflags=_CREATE_NO_WINDOW,
                    )
                except OSError:
                    return (False, True)
                self._proc = proc
                self._last_pid = int(proc.pid)
                self._worker_pid = 0
                need_spawn = True
                t = threading.Thread(
                    target=self._reader_loop,
                    args=(proc,),
                    name=f"skynet-stt-{self.backend}",
                    daemon=True,
                )
                self._reader_thread = t
                t.start()

        ok = self._wait_ready_cancellable(deadline=deadline, cancel=cancel)
        if not ok:
            if self._ready_event.is_set() and self._ready_info.get("event") == "fatal":
                self._stop_process(cmd="shutdown", timeout_s=1.0)
            return (False, need_spawn)
        return (True, need_spawn)

    def _send_line(self, payload: dict) -> bool:
        line = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
        with self._lock:
            proc = self._proc
            if proc is None or proc.poll() is not None or proc.stdin is None:
                return False
            try:
                proc.stdin.write(line)
                proc.stdin.flush()
                return True
            except OSError:
                return False

    def transcribe_pcm16(
        self,
        pcm_bytes: bytes,
        *,
        cancel=None,
        hotwords: str = "",
        initial_prompt: str = "",
        dictation: bool = False,
        beam_size: int = 2,
        language: str = "ru",
        vad_filter: bool = True,
        timeout_s: float | None = None,
    ) -> SttResult | None:
        if not pcm_bytes or len(pcm_bytes) < 320:
            return None
        if cancel is not None and cancel.is_set():
            return None

        was_ready = self.is_ready()
        was_running = self.is_running()
        budget = float(timeout_s) if timeout_s is not None else (
            _DEFAULT_WARM_TIMEOUT_S if was_running else _DEFAULT_COLD_TIMEOUT_S
        )
        deadline = time.monotonic() + max(0.3, budget)

        t_wake0 = time.perf_counter()
        ok, was_cold = self.ensure_started(deadline=deadline, cancel=cancel)
        wake_ms = 0.0 if was_ready else round(max(0.0, (time.perf_counter() - t_wake0) * 1000.0), 2)
        cold_start = bool((not was_ready) and (was_cold or wake_ms >= 1.0))
        if not ok or (cancel is not None and cancel.is_set()):
            return None

        req_id = f"stt-{secrets.token_hex(6)}"
        q: queue.Queue = queue.Queue()
        with self._waiters_lock:
            self._waiters[req_id] = q
        try:
            payload = {
                "cmd": "transcribe",
                "id": req_id,
                "pcm_b64": base64.b64encode(pcm_bytes).decode("ascii"),
                "hotwords": hotwords,
                "initial_prompt": str(initial_prompt or ""),
                "dictation": bool(dictation),
                "beam_size": int(beam_size),
                "language": str(language or "ru"),
                "vad_filter": bool(vad_filter),
            }
            if not self._send_line(payload):
                return None

            while True:
                if cancel is not None and cancel.is_set():
                    return None
                rem = deadline - time.monotonic()
                if rem <= 0.0:
                    return None
                try:
                    msg = q.get(timeout=min(_CANCEL_POLL_S, rem))
                except queue.Empty:
                    continue
                evt = str(msg.get("event") or "")
                if evt == "result":
                    raw_res_text = str(msg.get("text") or "").strip()
                    clean_res_text = filter_whisper_hallucination_v2(raw_res_text)
                    raw_prob = msg.get("speech_prob")
                    prob_val = float(raw_prob) if isinstance(raw_prob, (int, float)) else None
                    raw_emb = msg.get("speaker_emb")
                    emb_tuple: tuple[float, ...] | None = None
                    if isinstance(raw_emb, (list, tuple)) and len(raw_emb) >= 16:
                        try:
                            emb_tuple = tuple(float(v) for v in raw_emb)
                        except (TypeError, ValueError):
                            emb_tuple = None
                    raw_spk_ms = msg.get("speaker_ms")
                    spk_ms_val = float(raw_spk_ms) if isinstance(raw_spk_ms, (int, float)) else 0.0
                    return SttResult(
                        text=clean_res_text,
                        backend=str(msg.get("backend") or self.backend),
                        decode_ms=float(msg.get("decode_ms") or 0.0),
                        audio_s=float(msg.get("audio_s") or (len(pcm_bytes) / 32000.0)),
                        wake_ms=wake_ms,
                        cold_start=cold_start,
                        speech_prob=prob_val,
                        speaker_emb=emb_tuple,
                        speaker_ms=spk_ms_val,
                    )
                if evt in ("error", "eof", "fatal"):
                    return None
        finally:
            with self._waiters_lock:
                self._waiters.pop(req_id, None)

    def extract_speaker_embedding_pcm16(
        self,
        pcm_bytes: bytes,
        *,
        cancel=None,
        min_voiced_s: float = 0.35,
        timeout_s: float | None = None,
    ) -> dict | None:
        if not pcm_bytes or len(pcm_bytes) < 640:
            return None
        if cancel is not None and cancel.is_set():
            return None

        was_running = self.is_running()
        budget = (
            float(timeout_s)
            if timeout_s is not None
            else (_DEFAULT_WARM_TIMEOUT_S if was_running else _DEFAULT_COLD_TIMEOUT_S)
        )
        deadline = time.monotonic() + max(0.4, budget)
        ok, _was_cold = self.ensure_started(deadline=deadline, cancel=cancel)
        if not ok or (cancel is not None and cancel.is_set()):
            return None

        req_id = f"spk-{secrets.token_hex(6)}"
        q: queue.Queue = queue.Queue()
        with self._waiters_lock:
            self._waiters[req_id] = q
        try:
            payload = {
                "cmd": "extract_speaker_embedding",
                "id": req_id,
                "pcm_b64": base64.b64encode(pcm_bytes).decode("ascii"),
                "min_voiced_s": float(min_voiced_s),
            }
            if not self._send_line(payload):
                return None
            while True:
                if cancel is not None and cancel.is_set():
                    return None
                rem = deadline - time.monotonic()
                if rem <= 0.0:
                    return None
                try:
                    msg = q.get(timeout=min(_CANCEL_POLL_S, rem))
                except queue.Empty:
                    continue
                evt = str(msg.get("event") or "")
                if evt == "speaker_embedding":
                    raw_emb = msg.get("speaker_emb")
                    emb_tuple: tuple[float, ...] | None = None
                    if isinstance(raw_emb, (list, tuple)) and len(raw_emb) >= 16:
                        try:
                            emb_tuple = tuple(float(v) for v in raw_emb)
                        except (TypeError, ValueError):
                            emb_tuple = None
                    return {
                        "speaker_emb": emb_tuple,
                        "voiced_s": float(msg.get("voiced_s") or 0.0),
                        "speaker_ms": float(msg.get("speaker_ms") or 0.0),
                        "vram_mib": float(msg.get("vram_mib") or 0.0),
                        "backend": str(msg.get("backend") or self.backend),
                    }
                if evt in ("error", "eof", "fatal"):
                    return None
        finally:
            with self._waiters_lock:
                self._waiters.pop(req_id, None)

    def park(self, timeout_s: float = 3.0) -> bool:
        """Cleanly exit the sidecar process (guaranteeing 0.0 MiB VRAM) while allowing future respawn."""
        with self._lock:
            proc = self._proc
            wpid = self._worker_pid
            self._proc = None
        if proc is None:
            return True
        self._shutdown_proc(proc, cmd="park", timeout_s=timeout_s, worker_pid=wpid)
        return proc.poll() is not None

    def set_idle_park_sec(self, sec: int | float, *, timeout_s: float = 5.0) -> dict | None:
        val = max(0.0, float(sec))
        with self._lock:
            self._idle_exit_sec = val
            running = self._proc is not None and self._proc.poll() is None
        if not running:
            return {"event": "idle_updated", "idle_sec": val, "running": False}
        req_id = f"idle-{secrets.token_hex(6)}"
        if not self._ready_event.is_set():
            self._send_line({"cmd": "set_idle_sec", "id": req_id, "idle_sec": val})
            return {"event": "idle_updated", "idle_sec": val, "queued_during_boot": True}
        q: queue.Queue = queue.Queue()
        with self._waiters_lock:
            self._waiters[req_id] = q
        try:
            if not self._send_line({"cmd": "set_idle_sec", "id": req_id, "idle_sec": val}):
                return None
            try:
                msg = q.get(timeout=timeout_s)
            except queue.Empty:
                return None
            return msg if isinstance(msg, dict) and msg.get("event") != "eof" else None
        finally:
            with self._waiters_lock:
                self._waiters.pop(req_id, None)

    def close(self, timeout_s: float = 3.0) -> None:
        with self._lock:
            self._closed = True
            proc = self._proc
            wpid = self._worker_pid
            self._proc = None
        self._shutdown_proc(proc, cmd="shutdown", timeout_s=timeout_s, worker_pid=wpid)


# ---------------------------------------------------------------------------
# All-Weather Router: Auto-Hybrid (Whisper GPU <-> Parakeet CPU) / Manual / Vosk
# ---------------------------------------------------------------------------

_ACTIVE_STT_LOCK = threading.Lock()
_ACTIVE_STT_ENGINES: "weakref.WeakSet[LocalNeuralSttEngine]" = weakref.WeakSet()

_DICTATION_PROPER_NOUNS_RU: frozenset[str] = frozenset(
    {
        "Сергей",
        "Сергея",
        "Сергею",
        "Сергеем",
        "Скайнет",
        "Яндекс",
        "Москва",
        "Россия",
        "Пушкин",
        "Аламан",
    }
)


_DICTATION_CTX_LOCK = threading.Lock()
_DICTATION_CTX_TAIL = ""
_DICTATION_PROMPT_ANCHOR_RU = (
    "Привет, Сергей! Проверяю живую диктовку. "
    "Точки, запятые и вопросы расставляются точно."
)

_DICTATION_CONJUNCTION_PHRASES_RU: tuple[str, ...] = (
    "при всем этом",
    "в то время как",
    "для того чтобы",
    "после того как",
    "перед тем как",
    "вместо того чтобы",
    "с тем чтобы",
    "в том числе",
    "при этом",
    "потому что",
    "так как",
    "оттого что",
    "то есть",
    "а также",
    "да и",
    "несмотря на",
)

_DICTATION_CONJUNCTION_WORDS_RU: frozenset[str] = frozenset(
    {
        "а",
        "но",
        "зато",
        "однако",
        "причем",
        "притом",
        "что",
        "чтобы",
        "чтоб",
        "который",
        "которая",
        "которое",
        "которые",
        "которого",
        "которой",
        "которых",
        "которым",
        "которую",
        "которыми",
        "чьи",
        "чей",
        "чья",
        "чье",
        "где",
        "куда",
        "откуда",
        "когда",
        "пока",
        "если",
        "хотя",
        "хоть",
        "пускай",
        "словно",
        "будто",
        "чем",
        "нежели",
        "или",
        "либо",
        "то",
        "ведь",
        "поскольку",
        "ибо",
    }
)


def set_dictation_context_tail_v2(text: str) -> None:
    """Store the trailing confirmed text of the active dictation session (thread-safe)."""
    global _DICTATION_CTX_TAIL
    cleaned = " ".join(str(text or "").split()).strip()
    if len(cleaned) > 160:
        cleaned = cleaned[-160:]
    with _DICTATION_CTX_LOCK:
        _DICTATION_CTX_TAIL = cleaned


def get_dictation_context_tail_v2() -> str:
    """Return the trailing confirmed text of the active dictation session."""
    with _DICTATION_CTX_LOCK:
        return _DICTATION_CTX_TAIL


def clear_dictation_context_tail_v2() -> None:
    """Clear the stored dictation context tail."""
    global _DICTATION_CTX_TAIL
    with _DICTATION_CTX_LOCK:
        _DICTATION_CTX_TAIL = ""


def build_dictation_initial_prompt_v2(session_tail: str = "", *, max_chars: int = 240) -> str:
    """Build a punctuated Russian Whisper initial_prompt combining an anchor and session tail."""
    limit = max(40, int(max_chars))
    anchor = _DICTATION_PROMPT_ANCHOR_RU
    tail = " ".join(str(session_tail or "").split()).strip()
    if not tail:
        return anchor[:limit]
    if len(anchor) + 1 >= limit:
        return anchor[:limit]
    budget = min(140, limit - len(anchor) - 1)
    if len(tail) > budget:
        slice_tail = tail[-budget:]
        sp = slice_tail.find(" ")
        if 0 <= sp < len(slice_tail) - 1:
            slice_tail = slice_tail[sp + 1 :]
        tail = slice_tail.strip()
    if not tail:
        return anchor[:limit]
    return f"{anchor} {tail}"[:limit]


def ensure_sentence_capital_ru_v2(text: str) -> str:
    """Capitalize the first lowercase Russian letter while leaving Latin identifiers untouched."""
    if not text:
        return text
    idx = 0
    while idx < len(text) and text[idx].isspace():
        idx += 1
    if idx >= len(text):
        return text
    first = text[idx]
    if "а" <= first <= "я" or first == "ё":
        return text[:idx] + first.upper() + text[idx + 1 :]
    return text


def _starts_with_russian_conjunction_v2(body: str) -> bool:
    norm = " ".join(body.lower().replace("ё", "е").split()).strip()
    if not norm:
        return False
    for phrase in _DICTATION_CONJUNCTION_PHRASES_RU:
        if norm == phrase or norm.startswith(phrase + " ") or (
            len(norm) > len(phrase) and norm.startswith(phrase) and norm[len(phrase)] in ",;:—–-.!?…"
        ):
            return True
    first_word = norm.split(" ", 1)[0].strip(".,;:!?…—–-«»\"'„“()[]{}")
    return first_word in _DICTATION_CONJUNCTION_WORDS_RU


def resolve_dictation_junction_v2(prev_tail: str, raw_body: str) -> tuple[str, str]:
    """Resolve spacing, punctuation, and Russian capitalization between consecutive dictation phrases."""
    body = " ".join(str(raw_body or "").split()).strip()
    if not body:
        return ("", "")
    if not prev_tail or not str(prev_tail).strip():
        return ("", body)
    tail = str(prev_tail).rstrip()
    if not tail:
        return ("", body)
    last_ch = tail[-1]
    if last_ch in ("(", "[", "{", "«", "„"):
        return ("", body)
    if last_ch in (",", ";", ":", "—", "–"):
        return (" ", adjust_dictation_continuation_case_v2(body, continues_clause=True))
    stripped_closers = tail.rstrip("»\"'”’)]}")
    if stripped_closers and stripped_closers[-1] in (".", "!", "?", "…"):
        return (" ", ensure_sentence_capital_ru_v2(body))
    if _starts_with_russian_conjunction_v2(body):
        return (", ", adjust_dictation_continuation_case_v2(body, continues_clause=True))
    first_ch = body[0]
    if "а" <= first_ch <= "я" or first_ch == "ё" or "a" <= first_ch <= "z":
        return (" ", body)
    return (". ", ensure_sentence_capital_ru_v2(body))


def adjust_dictation_continuation_case_v2(text: str, *, continues_clause: bool = False) -> str:
    """Lowercase the first letter of an ordinary Russian word when continuing after `,`, `;`, `:`, `—`.

    Preserves Latin identifiers (`WebStorm`, `Docker`), acronyms with >=2 uppercase letters
    (`ПК`, `АПИ`, `США`), and proper nouns from `_DICTATION_PROPER_NOUNS_RU`.
    """
    if not continues_clause or not text:
        return text
    idx = 0
    while idx < len(text) and text[idx].isspace():
        idx += 1
    if idx >= len(text):
        return text
    first = text[idx]
    if not ("А" <= first <= "Я" or first == "Ё"):
        return text
    end = idx + 1
    while end < len(text) and text[end].isalpha():
        end += 1
    word = text[idx:end]
    if not word:
        return text
    # Preserve acronyms with >=2 uppercase letters (e.g. ПК, АПИ, США)
    if sum(1 for ch in word if ch.isupper()) >= 2:
        return text
    if word in _DICTATION_PROPER_NOUNS_RU:
        return text
    return text[:idx] + first.lower() + text[idx + 1 :]


def get_active_stt_telemetry_v2() -> dict:
    """Return live telemetry of already-instantiated LocalNeuralSttEngine objects (never spawns daemon)."""
    with _ACTIVE_STT_LOCK:
        engines = list(_ACTIVE_STT_ENGINES)
    whisper_pid = 0
    parakeet_pid = 0
    whisper_running = False
    parakeet_running = False
    hosted_by_engine_exe = False
    vram_mib = 0.0
    mode = DEFAULT_STT_ENGINE
    pids: list[int] = []
    for eng in reversed(engines):
        mode = eng.mode
        w = eng.whisper_worker
        p = eng.parakeet_worker
        if w.is_running():
            whisper_running = True
            whisper_pid = w.worker_pid
            vram_mib = w.vram_mib
            if w.hosted_by_engine_exe:
                hosted_by_engine_exe = True
            for cand in w.live_pids:
                if cand > 0 and cand not in pids:
                    pids.append(cand)
        if p.is_running():
            parakeet_running = True
            parakeet_pid = p.worker_pid
            if p.hosted_by_engine_exe:
                hosted_by_engine_exe = True
            for cand in p.live_pids:
                if cand > 0 and cand not in pids:
                    pids.append(cand)
        s = getattr(eng, "speaker_worker", None)
        if s is not None and s.is_running():
            if s.hosted_by_engine_exe:
                hosted_by_engine_exe = True
            for cand in s.live_pids:
                if cand > 0 and cand not in pids:
                    pids.append(cand)
        if whisper_running or parakeet_running:
            break
    if whisper_running:
        state = "warm"
    elif parakeet_running:
        state = "cpu"
    else:
        state = "parked"
    return {
        "mode": mode,
        "state": state,
        "whisper_pid": int(whisper_pid),
        "parakeet_pid": int(parakeet_pid),
        "pids": pids,
        "vram_mib": round(float(vram_mib), 1),
        "whisper_running": bool(whisper_running),
        "parakeet_running": bool(parakeet_running),
        "hosted_by_engine_exe": bool(hosted_by_engine_exe),
    }


class LocalNeuralSttEngine:
    """Coordinated all-weather local neural STT engine used as Cascade 2 behind Vosk."""

    def __init__(
        self,
        *,
        mode: str = DEFAULT_STT_ENGINE,
        profile_path: Path | None = None,
        manifest_path: Path | None = None,
        assets_root: Path | None = None,
        before_gpu_wake_cb=None,
        whisper_idle_exit_sec: float = 1200.0,
        parakeet_idle_exit_sec: float = 300.0,
    ) -> None:
        self._lock = threading.Lock()
        norm_mode = str(mode or DEFAULT_STT_ENGINE).strip().lower()
        self._mode = norm_mode if norm_mode in VALID_STT_ENGINES else DEFAULT_STT_ENGINE
        self._profile_path = Path(profile_path) if profile_path is not None else None
        self._manifest_path = Path(manifest_path) if manifest_path is not None else None
        self._assets_root = Path(assets_root) if assets_root is not None else None
        self._before_gpu_wake_cb = before_gpu_wake_cb if callable(before_gpu_wake_cb) else None
        self._whisper = SttDaemonProcess(
            "whisper_gpu",
            manifest_path=self._manifest_path,
            assets_root=self._assets_root,
            idle_exit_sec=whisper_idle_exit_sec,
        )
        self._parakeet = SttDaemonProcess(
            "parakeet_cpu",
            manifest_path=self._manifest_path,
            assets_root=self._assets_root,
            idle_exit_sec=parakeet_idle_exit_sec,
        )
        self._speaker = SttDaemonProcess(
            "speaker_only",
            manifest_path=self._manifest_path,
            assets_root=self._assets_root,
            idle_exit_sec=120.0,
        )
        self._last_speaker_extract_info: dict = {}
        self._cuda_unavailable = False
        self._prewarming = False
        with _ACTIVE_STT_LOCK:
            _ACTIVE_STT_ENGINES.add(self)

    @property
    def mode(self) -> str:
        with self._lock:
            return self._mode

    @property
    def whisper_worker(self) -> SttDaemonProcess:
        return self._whisper

    @property
    def parakeet_worker(self) -> SttDaemonProcess:
        return self._parakeet

    @property
    def speaker_worker(self) -> SttDaemonProcess:
        return self._speaker

    @property
    def last_speaker_extract_info(self) -> dict:
        return dict(self._last_speaker_extract_info)

    def set_mode(self, mode: str, *, profile_path: Path | None = None) -> None:
        norm = str(mode or DEFAULT_STT_ENGINE).strip().lower()
        if norm not in VALID_STT_ENGINES:
            norm = DEFAULT_STT_ENGINE
        park_whisper = False
        park_parakeet = False
        with self._lock:
            self._mode = norm
            if profile_path is not None:
                self._profile_path = Path(profile_path)
            if norm == "vosk_only":
                park_whisper = True
                park_parakeet = True
            elif norm == "parakeet_cpu":
                park_whisper = True
            elif norm == "whisper_gpu":
                park_parakeet = True
        if park_whisper:
            self._whisper.park()
        if park_parakeet:
            self._parakeet.park()

    def available(self) -> bool:
        m = self.mode
        if m == "vosk_only":
            return False
        if m == "whisper_gpu":
            return self._whisper.available()
        if m == "parakeet_cpu":
            return self._parakeet.available()
        return self._whisper.available() or self._parakeet.available()

    def is_active(self) -> bool:
        return self.mode != "vosk_only" and self.available()

    def is_gpu_active(self) -> bool:
        return self._whisper.is_running()

    def _notify_before_gpu_wake(self) -> None:
        cb = self._before_gpu_wake_cb
        if cb is None or self._whisper.is_running():
            return
        try:
            cb()
        except Exception:
            pass

    def prewarm_async(
        self,
        *,
        gaming_active: bool | None = None,
        timeout_s: float = 15.0,
    ) -> bool:
        """Non-blocking, idempotent background pre-warm of `whisper_gpu` when no fullscreen game is active."""
        with self._lock:
            mode = self._mode
            cuda_bad = self._cuda_unavailable
            if mode not in ("auto_hybrid", "whisper_gpu") or cuda_bad:
                return False
            if self._prewarming or self._whisper.is_ready():
                return False
        raw_game = (
            bool(detect_gaming_foreground() or detect_running_game_process_v2())
            if gaming_active is None
            else bool(gaming_active)
        )
        is_gaming = classify_gaming_load_level_v2(game_active=raw_game) != "none"
        if is_gaming or not self._whisper.available():
            return False
        with self._lock:
            if self._prewarming or self._whisper.is_ready():
                return False
            self._prewarming = True

        def _worker() -> None:
            try:
                if not self._whisper.is_running():
                    self._notify_before_gpu_wake()
                ok, _cold = self._whisper.ensure_started(deadline=time.monotonic() + max(2.0, float(timeout_s)))
                if not ok and self._cuda_error_from_worker():
                    with self._lock:
                        self._cuda_unavailable = True
            except Exception:
                pass
            finally:
                with self._lock:
                    self._prewarming = False

        t = threading.Thread(target=_worker, name="skynet-stt-prewarm", daemon=True)
        t.start()
        return True

    def park(self, *, only_gpu: bool = False) -> None:
        self._whisper.park()
        if not only_gpu:
            self._parakeet.park()
            self._speaker.park()

    def set_idle_park_sec(self, sec: int | float) -> dict | None:
        return self._whisper.set_idle_park_sec(sec)

    def close(self) -> None:
        self._whisper.close()
        self._parakeet.close()
        self._speaker.close()

    def extract_speaker_embedding_pcm16(
        self,
        pcm_bytes: bytes,
        *,
        cancel=None,
        min_voiced_s: float = 0.35,
        timeout_s: float = 6.0,
    ) -> tuple[float, ...] | None:
        """Extract 192-dim L2-normalized voice embedding strictly on CPU (`0.0 MiB VRAM`).

        Never wakes `whisper_gpu` (`~1.6 GiB VRAM`): uses warm `parakeet_cpu` if already ready,
        otherwise uses the lightweight `speaker_only` CPU ONNX worker (`0.0 MiB VRAM` even in games).
        """
        if not pcm_bytes or len(pcm_bytes) < 640:
            self._last_speaker_extract_info = {}
            return None
        worker = self._parakeet if self._parakeet.is_ready() else self._speaker
        res = worker.extract_speaker_embedding_pcm16(
            pcm_bytes,
            cancel=cancel,
            min_voiced_s=min_voiced_s,
            timeout_s=timeout_s,
        )
        if not isinstance(res, dict):
            self._last_speaker_extract_info = {}
            return None
        self._last_speaker_extract_info = dict(res)
        emb = res.get("speaker_emb")
        return emb if isinstance(emb, tuple) else None

    def _cuda_error_from_worker(self) -> bool:
        info = self._whisper.last_ready_info
        if info.get("event") != "fatal":
            return False
        err = str(info.get("error") or "").lower()
        return any(tok in err for tok in ("cuda", "cudnn", "cublas", "gpu", "driver", "device"))

    def transcribe_dictation_pcm16(
        self,
        pcm_bytes: bytes,
        *,
        cancel=None,
        hotwords: str | None = None,
        initial_prompt: str | None = None,
        beam_size: int = 2,
        gaming_active: bool | None = None,
        timeout_s: float | None = None,
    ) -> SttResult | None:
        return self.transcribe_pcm16(
            pcm_bytes,
            cancel=cancel,
            hotwords=hotwords,
            initial_prompt=initial_prompt,
            beam_size=beam_size,
            gaming_active=gaming_active,
            timeout_s=timeout_s,
            dictation=True,
        )

    @staticmethod
    def _filter_result(res: SttResult | None) -> SttResult | None:
        if res is None or not res.text:
            return res
        cleaned = filter_whisper_hallucination_v2(res.text)
        if cleaned == res.text:
            return res
        return SttResult(
            text=cleaned,
            backend=res.backend,
            decode_ms=res.decode_ms,
            audio_s=res.audio_s,
            wake_ms=res.wake_ms,
            cold_start=res.cold_start,
            speech_prob=res.speech_prob,
            speaker_emb=res.speaker_emb,
            speaker_ms=res.speaker_ms,
        )

    def transcribe_pcm16(
        self,
        pcm_bytes: bytes,
        *,
        cancel=None,
        hotwords: str | None = None,
        initial_prompt: str | None = None,
        beam_size: int = 2,
        gaming_active: bool | None = None,
        timeout_s: float | None = None,
        dictation: bool = False,
    ) -> SttResult | None:
        if not pcm_bytes or len(pcm_bytes) < 320:
            return None
        if cancel is not None and cancel.is_set():
            return None

        with self._lock:
            mode = self._mode
            prof = self._profile_path
            cuda_bad = self._cuda_unavailable

        if mode == "vosk_only":
            return None

        bs = max(1, min(5, int(beam_size)))
        hw = build_dynamic_hotwords_v2(prof, dictation=dictation) if hotwords is None else str(hotwords)
        prompt = (
            build_dictation_initial_prompt_v2(get_dictation_context_tail_v2())
            if (dictation and initial_prompt is None)
            else str(initial_prompt or "")
        )

        if mode == "parakeet_cpu":
            if self._whisper.is_running():
                self._whisper.park()
            if not self._parakeet.available():
                return None
            return self._filter_result(
                self._parakeet.transcribe_pcm16(
                    pcm_bytes,
                    cancel=cancel,
                    hotwords=hw,
                    initial_prompt=prompt,
                    dictation=dictation,
                    beam_size=bs,
                    timeout_s=timeout_s,
                )
            )

        if mode == "whisper_gpu":
            if self._parakeet.is_running():
                self._parakeet.park()
            if cuda_bad or not self._whisper.available():
                return None
            if not self._whisper.is_running():
                self._notify_before_gpu_wake()
            res = self._filter_result(
                self._whisper.transcribe_pcm16(
                    pcm_bytes,
                    cancel=cancel,
                    hotwords=hw,
                    initial_prompt=prompt,
                    dictation=dictation,
                    beam_size=bs,
                    language="ru",
                    vad_filter=True,
                    timeout_s=timeout_s,
                )
            )
            if res is None and self._cuda_error_from_worker():
                with self._lock:
                    self._cuda_unavailable = True
            return res

        # Default: auto_hybrid -> Parakeet CPU during any 3D game (light_3d or heavy_3d, 0.0 MiB VRAM),
        # Whisper GPU FP16 outside games (incl. 2D launchers like LeagueClientUx.exe, with Parakeet fallback on GPU-less PCs).
        raw_game = (
            bool(detect_gaming_foreground() or detect_running_game_process_v2())
            if gaming_active is None
            else bool(gaming_active)
        )
        is_gaming = classify_gaming_load_level_v2(game_active=raw_game) != "none"
        if is_gaming:
            if self._whisper.is_running():
                self._whisper.park()
            if not self._parakeet.available():
                return None
            return self._filter_result(
                self._parakeet.transcribe_pcm16(
                    pcm_bytes,
                    cancel=cancel,
                    hotwords=hw,
                    initial_prompt=prompt,
                    dictation=dictation,
                    beam_size=bs,
                    timeout_s=timeout_s,
                )
            )

        if not cuda_bad and self._whisper.available():
            if not self._whisper.is_running():
                self._notify_before_gpu_wake()
            res = self._filter_result(
                self._whisper.transcribe_pcm16(
                    pcm_bytes,
                    cancel=cancel,
                    hotwords=hw,
                    initial_prompt=prompt,
                    dictation=dictation,
                    beam_size=bs,
                    language="ru",
                    vad_filter=True,
                    timeout_s=timeout_s,
                )
            )
            if res is not None:
                return res
            if cancel is not None and cancel.is_set():
                return None
            if self._cuda_error_from_worker():
                with self._lock:
                    self._cuda_unavailable = True
                # Seamless fallback to Parakeet CPU on laptops without NVIDIA GPU.
                if self._parakeet.available():
                    return self._filter_result(
                        self._parakeet.transcribe_pcm16(
                            pcm_bytes,
                            cancel=cancel,
                            hotwords=hw,
                            initial_prompt=prompt,
                            dictation=dictation,
                            beam_size=bs,
                            timeout_s=timeout_s,
                        )
                    )
            return None

        if self._parakeet.available():
            return self._filter_result(
                self._parakeet.transcribe_pcm16(
                    pcm_bytes,
                    cancel=cancel,
                    hotwords=hw,
                    initial_prompt=prompt,
                    dictation=dictation,
                    beam_size=bs,
                    timeout_s=timeout_s,
                )
            )
        return None


LocalNeuralSttEngineV2 = LocalNeuralSttEngine
