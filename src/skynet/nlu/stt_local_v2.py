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
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import queue
import re
import secrets
import subprocess
import threading
import time

from .. import profile as skynet_profile
from .reply_variants_v2 import detect_gaming_foreground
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


def normalize_dictation_control_v2(text: str) -> str | None:
    """Recognize standalone stop-dictation control utterances in active free dictation (0 bytes in language.py).

    Preserves the sacred literal escape prefix (`буквально ...`) and never triggers inside
    multi-word dictated sentences (`fullmatch` only).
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
    return None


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
        idle_exit_sec: float = 1200.0,
    ) -> None:
        if backend not in ("whisper_gpu", "parakeet_cpu"):
            raise ValueError(f"invalid_stt_backend: {backend}")
        self.backend = backend
        self._explicit_manifest = Path(manifest_path) if manifest_path is not None else None
        self._idle_exit_sec = float(idle_exit_sec)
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
        if man_path is None or not man_path.is_file():
            return None
        try:
            doc = json.loads(man_path.read_text(encoding="utf-8"))
            if not isinstance(doc, dict):
                return None
            py_exe = Path(str(doc.get("python_exe") or ""))
            daemon_py = Path(str(doc.get("daemon_script") or ""))
            if not py_exe.is_file() or not daemon_py.is_file():
                return None
            if self.backend == "whisper_gpu":
                mdir = Path(str(doc.get("whisper_model_dir") or ""))
                if not mdir.is_dir() or not (mdir / "model.bin").is_file():
                    return None
            else:
                mdir = Path(str(doc.get("parakeet_model_dir") or ""))
                if not mdir.is_dir() or not (mdir / "encoder-model.int8.onnx").is_file():
                    return None
            return (py_exe, daemon_py, man_path, doc)
        except Exception:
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
                    if evt == "ready" and msg.get("pid"):
                        try:
                            with self._lock:
                                self._worker_pid = int(msg["pid"])
                        except (TypeError, ValueError):
                            pass
                    self._ready_event.set()
                    continue
                if req_id:
                    with self._waiters_lock:
                        q = self._waiters.get(req_id)
                    if q is not None:
                        q.put(msg)
        except Exception:
            pass
        finally:
            self._ready_event.set()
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
                cmd = [
                    str(py_exe),
                    "-I",
                    "-B",
                    str(daemon_py),
                    "--backend",
                    self.backend,
                    "--manifest",
                    str(man_path),
                    "--parent-pid",
                    str(os.getpid()),
                    "--idle-exit-sec",
                    str(self._idle_exit_sec),
                ]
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
                    return SttResult(
                        text=str(msg.get("text") or "").strip(),
                        backend=str(msg.get("backend") or self.backend),
                        decode_ms=float(msg.get("decode_ms") or 0.0),
                        audio_s=float(msg.get("audio_s") or (len(pcm_bytes) / 32000.0)),
                        wake_ms=wake_ms,
                        cold_start=cold_start,
                    )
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

class LocalNeuralSttEngine:
    """Coordinated all-weather local neural STT engine used as Cascade 2 behind Vosk."""

    def __init__(
        self,
        *,
        mode: str = DEFAULT_STT_ENGINE,
        profile_path: Path | None = None,
        manifest_path: Path | None = None,
        whisper_idle_exit_sec: float = 1200.0,
        parakeet_idle_exit_sec: float = 300.0,
    ) -> None:
        self._lock = threading.Lock()
        norm_mode = str(mode or DEFAULT_STT_ENGINE).strip().lower()
        self._mode = norm_mode if norm_mode in VALID_STT_ENGINES else DEFAULT_STT_ENGINE
        self._profile_path = Path(profile_path) if profile_path is not None else None
        self._manifest_path = Path(manifest_path) if manifest_path is not None else None
        self._whisper = SttDaemonProcess(
            "whisper_gpu",
            manifest_path=self._manifest_path,
            idle_exit_sec=whisper_idle_exit_sec,
        )
        self._parakeet = SttDaemonProcess(
            "parakeet_cpu",
            manifest_path=self._manifest_path,
            idle_exit_sec=parakeet_idle_exit_sec,
        )
        self._cuda_unavailable = False
        self._prewarming = False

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
        is_gaming = detect_gaming_foreground() if gaming_active is None else bool(gaming_active)
        if is_gaming or not self._whisper.available():
            return False
        with self._lock:
            if self._prewarming or self._whisper.is_ready():
                return False
            self._prewarming = True

        def _worker() -> None:
            try:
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

    def close(self) -> None:
        self._whisper.close()
        self._parakeet.close()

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
        gaming_active: bool | None = None,
        timeout_s: float | None = None,
    ) -> SttResult | None:
        return self.transcribe_pcm16(
            pcm_bytes,
            cancel=cancel,
            hotwords=hotwords,
            gaming_active=gaming_active,
            timeout_s=timeout_s,
            dictation=True,
        )

    def transcribe_pcm16(
        self,
        pcm_bytes: bytes,
        *,
        cancel=None,
        hotwords: str | None = None,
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

        hw = build_dynamic_hotwords_v2(prof, dictation=dictation) if hotwords is None else str(hotwords)

        if mode == "parakeet_cpu":
            if self._whisper.is_running():
                self._whisper.park()
            if not self._parakeet.available():
                return None
            return self._parakeet.transcribe_pcm16(
                pcm_bytes,
                cancel=cancel,
                hotwords=hw,
                timeout_s=timeout_s,
            )

        if mode == "whisper_gpu":
            if self._parakeet.is_running():
                self._parakeet.park()
            if cuda_bad or not self._whisper.available():
                return None
            res = self._whisper.transcribe_pcm16(
                pcm_bytes,
                cancel=cancel,
                hotwords=hw,
                beam_size=2,
                language="ru",
                vad_filter=True,
                timeout_s=timeout_s,
            )
            if res is None and self._cuda_error_from_worker():
                with self._lock:
                    self._cuda_unavailable = True
            return res

        # Default: auto_hybrid -> Parakeet CPU during fullscreen games (0.0 MiB VRAM),
        # Whisper GPU FP16 outside games (with automatic Parakeet fallback on GPU-less PCs).
        is_gaming = detect_gaming_foreground() if gaming_active is None else bool(gaming_active)
        if is_gaming:
            if self._whisper.is_running():
                self._whisper.park()
            if not self._parakeet.available():
                return None
            return self._parakeet.transcribe_pcm16(
                pcm_bytes,
                cancel=cancel,
                hotwords=hw,
                timeout_s=timeout_s,
            )

        if not cuda_bad and self._whisper.available():
            res = self._whisper.transcribe_pcm16(
                pcm_bytes,
                cancel=cancel,
                hotwords=hw,
                beam_size=2,
                language="ru",
                vad_filter=True,
                timeout_s=timeout_s,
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
                    return self._parakeet.transcribe_pcm16(
                        pcm_bytes,
                        cancel=cancel,
                        hotwords=hw,
                        timeout_s=timeout_s,
                    )
            return None

        if self._parakeet.available():
            return self._parakeet.transcribe_pcm16(
                pcm_bytes,
                cancel=cancel,
                hotwords=hw,
                timeout_s=timeout_s,
            )
        return None
