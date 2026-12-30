"""100% local Russian female neural TTS runtime (ESpeech-Skynet v2_3 + skynet-voice-v1 bank).

Zero cloud Edge TTS calls, zero male Ruslan fallback:
1. Pre-baked offline voice bank `skynet-voice-v1` (< 2 ms latency, 0 MiB VRAM, works on laptops).
2. Sibling disk + RAM LRU PCM cache inside `tts-cache-<profile>` (R42 compliant, outside `foundation-*`).
3. Streaming headless sidecar daemon `espeech_daemon.py` (FP16, nfe=24, sentence-level streaming,
   instant cancel, 20 s idle auto-park to 0.0 MiB VRAM, immediate game-mode park).
4. Female Windows fallback (`irina`) ONLY when daemon is unavailable for an out-of-bank phrase.
"""
from __future__ import annotations

import atexit
import base64
from collections import OrderedDict
from contextlib import contextmanager
from datetime import datetime
import hashlib
import io
import json
import os
from pathlib import Path
import queue
import re
import secrets
import subprocess
import sys
import threading
import time
from typing import Iterator
import wave
import weakref

from .. import profile as skynet_profile
from .reply_variants_v2 import (
    VALID_REPLY_PACES,
    classify_gaming_load_level_v2,
    detect_gaming_foreground,
    detect_running_game_process_v2,
)
from .tts_norm_ru import has_ip_address, normalize_for_tts_ru

VOICE_PREFS_SCHEMA = "sv-voice-prefs-v1"
VOICE_PREFS_FILENAME = "voice_prefs.json"
VALID_ENGINES: tuple[str, ...] = ("skynet_local", "svetlana_cloud")
DEFAULT_ENGINE = "skynet_local"
VALID_ACOUSTICS: tuple[str, ...] = ("mainframe_hall", "dry_cinema")
DEFAULT_ACOUSTICS = "mainframe_hall"
DEFAULT_REPLY_PACE = "auto"
VALID_VOICE_REGISTERS: tuple[str, ...] = ("auto", "day", "gaming", "night")
DEFAULT_VOICE_REGISTER = "auto"
NIGHT_REGISTER_GAIN_MULTIPLIER = 0.78
EXPERIMENTAL_VOICE_REGISTER_LOCKED: bool = True
VOICE_REGISTER_LOCKED_TOOLTIP_RU = "Временно отключено · находится в доработке"
VALID_STT_ENGINES: tuple[str, ...] = ("auto_hybrid", "whisper_gpu", "parakeet_cpu", "vosk_only")
DEFAULT_STT_ENGINE = "auto_hybrid"
VALID_LLM_MODES: tuple[str, ...] = ("auto_hybrid", "moe_35b", "gpu_8b", "cpu_eco", "off")
DEFAULT_LLM_MODE = "auto_hybrid"
VALID_LLM_CTX_SIZES: tuple[int, ...] = (4096, 16384, 32768)
DEFAULT_LLM_CTX_SIZE = 4096
VALID_GPU_IDLE_PARK_SECS: tuple[int, ...] = (30, 60, 300, 600, 1200, 0)
DEFAULT_GPU_IDLE_PARK_SEC = 1200
DEFAULT_LIVE_STREAMING_DICTATION = True
DEFAULT_DIALOGUE_FOLLOWUP_WINDOW = True
DIALOGUE_FOLLOWUP_SECONDS = 8
VALID_ORB_STYLES: tuple[str, ...] = ("salvation_ruby", "synaptic_emerald", "classic_mist")
DEFAULT_ORB_STYLE = "salvation_ruby"
DEFAULT_ORB_VOICE_WAVE = True
DEFAULT_STAGE_NEURAL_BG = True
DEFAULT_SHOW_STAGE_HUD = True
DEFAULT_ECO_BATTERY_MODE = True
DEFAULT_VOICE_PREFS: dict[str, object] = {
    "engine": DEFAULT_ENGINE,
    "acoustics": DEFAULT_ACOUSTICS,
    "reply_pace": DEFAULT_REPLY_PACE,
    "voice_register": DEFAULT_VOICE_REGISTER,
    "stt_engine": DEFAULT_STT_ENGINE,
    "llm_mode": DEFAULT_LLM_MODE,
    "llm_ctx_size": DEFAULT_LLM_CTX_SIZE,
    "gpu_idle_park_sec": DEFAULT_GPU_IDLE_PARK_SEC,
    "live_streaming_dictation": DEFAULT_LIVE_STREAMING_DICTATION,
    "dialogue_followup_window": DEFAULT_DIALOGUE_FOLLOWUP_WINDOW,
    "orb_style": DEFAULT_ORB_STYLE,
    "orb_voice_wave": DEFAULT_ORB_VOICE_WAVE,
    "stage_neural_bg": DEFAULT_STAGE_NEURAL_BG,
    "show_stage_hud": DEFAULT_SHOW_STAGE_HUD,
    "eco_battery_mode": DEFAULT_ECO_BATTERY_MODE,
}


def is_voice_register_locked_v2() -> bool:
    return bool(EXPERIMENTAL_VOICE_REGISTER_LOCKED)


@contextmanager
def unlock_experimental_voice_register_for_tests():
    """Temporarily unlock voice_register runtime behavior in unit tests while keeping default locked."""
    global EXPERIMENTAL_VOICE_REGISTER_LOCKED
    prev = EXPERIMENTAL_VOICE_REGISTER_LOCKED
    EXPERIMENTAL_VOICE_REGISTER_LOCKED = False
    try:
        yield
    finally:
        EXPERIMENTAL_VOICE_REGISTER_LOCKED = prev


def resolve_effective_voice_register_v2(
    mode: str = DEFAULT_VOICE_REGISTER,
    *,
    game_active: bool = False,
    local_dt: datetime | None = None,
) -> str:
    """Resolve effective contextual voice register (`day` / `gaming` / `night`).

    - Explicit `"day"` / `"gaming"` / `"night"` -> returned as-is.
    - `"auto"` -> `"gaming"` when a 3D game is active; else `"night"` during 23:00–07:00; else `"day"`.
    """
    norm = str(mode or DEFAULT_VOICE_REGISTER).strip().lower()
    if norm in ("day", "gaming", "night"):
        return norm
    if bool(game_active):
        return "gaming"
    dt = local_dt if isinstance(local_dt, datetime) else datetime.now()
    if dt.hour >= 23 or dt.hour < 7:
        return "night"
    return "day"


def compute_effective_tts_gain_v2(base_gain: int | float, effective_register: str) -> int:
    """Compute playback gain without mutating user-configured `options['gain']`."""
    g = max(0, min(100, int(round(float(base_gain)))))
    if g <= 0:
        return 0
    if str(effective_register or "day").strip().lower() == "night":
        return max(1, min(100, int(round(float(g) * NIGHT_REGISTER_GAIN_MULTIPLIER))))
    return g

DEFAULT_RUNTIME_MANIFEST = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\voice-engine-v23\engine_manifest.json")
UNIVERSAL_UPDATE_ANNOUNCE_PHRASE = "Доступно новое обновление Скайнет. Запустить обновление?"

_PCM_CACHE_MAX_LEN = 220
_PCM_RAM_MAX_ENTRIES = 96
_PCM_RAM_MAX_BYTES = 24 * 1024 * 1024
_PCM_DISK_MAX_FILES = 400
_PCM_DISK_MAX_BYTES = 48 * 1024 * 1024
_PCM_MAX_WAV_BYTES = 8 * 1024 * 1024
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


# ---------------------------------------------------------------------------
# Voice preferences stored in runtime-<profile>/voice_prefs.json (R42 clean)
# ---------------------------------------------------------------------------

def voice_prefs_path(profile_path: Path) -> Path:
    return skynet_profile.runtime_dir(Path(profile_path)) / VOICE_PREFS_FILENAME


def _check_safe_runtime_file(profile_path: Path, target_path: Path) -> None:
    prof = Path(profile_path).resolve(strict=False)
    rt = skynet_profile.runtime_dir(prof)
    tgt = Path(target_path)
    if tgt.parent != rt:
        raise ValueError("unsafe_voice_prefs_path")
    for part in (*reversed(rt.parents), rt, tgt):
        if os.path.lexists(part):
            st = os.lstat(part)
            if getattr(st, "st_file_attributes", 0) & 1024:
                raise ValueError("reparse_voice_prefs_path")


def load_voice_prefs(profile_path: Path | None) -> dict[str, object]:
    defaults: dict[str, object] = dict(DEFAULT_VOICE_PREFS)
    if profile_path is None:
        return defaults
    try:
        path = voice_prefs_path(Path(profile_path))
        if not path.is_file():
            return defaults
        _check_safe_runtime_file(Path(profile_path), path)
        doc = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            return defaults
        eng = str(doc.get("engine") or DEFAULT_ENGINE).strip().lower()
        ac = str(doc.get("acoustics") or DEFAULT_ACOUSTICS).strip().lower()
        rp = str(doc.get("reply_pace") or DEFAULT_REPLY_PACE).strip().lower()
        vr = str(doc.get("voice_register") or DEFAULT_VOICE_REGISTER).strip().lower()
        stt = str(doc.get("stt_engine") or DEFAULT_STT_ENGINE).strip().lower()
        llm = str(doc.get("llm_mode") or DEFAULT_LLM_MODE).strip().lower()
        raw_ctx = doc.get("llm_ctx_size", DEFAULT_LLM_CTX_SIZE)
        llm_ctx = (
            raw_ctx
            if (type(raw_ctx) is int and raw_ctx in VALID_LLM_CTX_SIZES)
            else DEFAULT_LLM_CTX_SIZE
        )
        raw_idle = doc.get("gpu_idle_park_sec", DEFAULT_GPU_IDLE_PARK_SEC)
        gpu_idle = (
            raw_idle
            if (type(raw_idle) is int and raw_idle in VALID_GPU_IDLE_PARK_SECS)
            else DEFAULT_GPU_IDLE_PARK_SEC
        )
        raw_live = doc.get("live_streaming_dictation", DEFAULT_LIVE_STREAMING_DICTATION)
        live_dict = raw_live if type(raw_live) is bool else DEFAULT_LIVE_STREAMING_DICTATION
        raw_df = doc.get("dialogue_followup_window", DEFAULT_DIALOGUE_FOLLOWUP_WINDOW)
        dialogue_followup = raw_df if type(raw_df) is bool else DEFAULT_DIALOGUE_FOLLOWUP_WINDOW
        orb_st = str(doc.get("orb_style") or DEFAULT_ORB_STYLE).strip().lower()
        raw_wave = doc.get("orb_voice_wave", DEFAULT_ORB_VOICE_WAVE)
        orb_wave = raw_wave if type(raw_wave) is bool else DEFAULT_ORB_VOICE_WAVE
        raw_nbg = doc.get("stage_neural_bg", DEFAULT_STAGE_NEURAL_BG)
        neural_bg = raw_nbg if type(raw_nbg) is bool else DEFAULT_STAGE_NEURAL_BG
        raw_hud = doc.get("show_stage_hud", DEFAULT_SHOW_STAGE_HUD)
        show_hud = raw_hud if type(raw_hud) is bool else DEFAULT_SHOW_STAGE_HUD
        raw_eco = doc.get("eco_battery_mode", DEFAULT_ECO_BATTERY_MODE)
        eco_bat = raw_eco if type(raw_eco) is bool else DEFAULT_ECO_BATTERY_MODE
        return {
            "engine": eng if eng in VALID_ENGINES else DEFAULT_ENGINE,
            "acoustics": ac if ac in VALID_ACOUSTICS else DEFAULT_ACOUSTICS,
            "reply_pace": rp if rp in VALID_REPLY_PACES else DEFAULT_REPLY_PACE,
            "voice_register": vr if vr in VALID_VOICE_REGISTERS else DEFAULT_VOICE_REGISTER,
            "stt_engine": stt if stt in VALID_STT_ENGINES else DEFAULT_STT_ENGINE,
            "llm_mode": llm if llm in VALID_LLM_MODES else DEFAULT_LLM_MODE,
            "llm_ctx_size": llm_ctx,
            "gpu_idle_park_sec": gpu_idle,
            "live_streaming_dictation": live_dict,
            "dialogue_followup_window": dialogue_followup,
            "orb_style": orb_st if orb_st in VALID_ORB_STYLES else DEFAULT_ORB_STYLE,
            "orb_voice_wave": orb_wave,
            "stage_neural_bg": neural_bg,
            "show_stage_hud": show_hud,
            "eco_battery_mode": eco_bat,
        }
    except Exception:
        return defaults


def save_voice_prefs(
    profile_path: Path,
    *,
    engine: str = DEFAULT_ENGINE,
    acoustics: str = DEFAULT_ACOUSTICS,
    reply_pace: str = DEFAULT_REPLY_PACE,
    voice_register: str | None = None,
    stt_engine: str | None = None,
    llm_mode: str | None = None,
    llm_ctx_size: int | None = None,
    gpu_idle_park_sec: int | None = None,
    live_streaming_dictation: bool | None = None,
    dialogue_followup_window: bool | None = None,
    orb_style: str | None = None,
    orb_voice_wave: bool | None = None,
    stage_neural_bg: bool | None = None,
    show_stage_hud: bool | None = None,
    eco_battery_mode: bool | None = None,
) -> Path:
    eng = str(engine or DEFAULT_ENGINE).strip().lower()
    ac = str(acoustics or DEFAULT_ACOUSTICS).strip().lower()
    rp = str(reply_pace or DEFAULT_REPLY_PACE).strip().lower()
    if eng not in VALID_ENGINES:
        eng = DEFAULT_ENGINE
    if ac not in VALID_ACOUSTICS:
        ac = DEFAULT_ACOUSTICS
    if rp not in VALID_REPLY_PACES:
        rp = DEFAULT_REPLY_PACE

    prof = Path(profile_path)
    need_existing = any(
        v is None
        for v in (
            voice_register,
            stt_engine,
            llm_mode,
            llm_ctx_size,
            gpu_idle_park_sec,
            live_streaming_dictation,
            dialogue_followup_window,
            orb_style,
            orb_voice_wave,
            stage_neural_bg,
            show_stage_hud,
            eco_battery_mode,
        )
    )
    existing = load_voice_prefs(prof) if need_existing else None
    if voice_register is None:
        vr = str(existing.get("voice_register") or DEFAULT_VOICE_REGISTER) if existing is not None else DEFAULT_VOICE_REGISTER
    else:
        vr = str(voice_register or DEFAULT_VOICE_REGISTER).strip().lower()
        if vr not in VALID_VOICE_REGISTERS:
            vr = DEFAULT_VOICE_REGISTER
    if stt_engine is None:
        stt = str(existing["stt_engine"]) if existing is not None else DEFAULT_STT_ENGINE
    else:
        stt = str(stt_engine or DEFAULT_STT_ENGINE).strip().lower()
        if stt not in VALID_STT_ENGINES:
            stt = DEFAULT_STT_ENGINE
    if llm_mode is None:
        llm = str(existing.get("llm_mode") or DEFAULT_LLM_MODE) if existing is not None else DEFAULT_LLM_MODE
    else:
        llm = str(llm_mode or DEFAULT_LLM_MODE).strip().lower()
        if llm not in VALID_LLM_MODES:
            llm = DEFAULT_LLM_MODE
    if llm_ctx_size is None:
        raw_ex_ctx = existing.get("llm_ctx_size") if existing is not None else DEFAULT_LLM_CTX_SIZE
        llm_ctx = (
            raw_ex_ctx
            if (type(raw_ex_ctx) is int and raw_ex_ctx in VALID_LLM_CTX_SIZES)
            else DEFAULT_LLM_CTX_SIZE
        )
    else:
        llm_ctx = (
            llm_ctx_size
            if (type(llm_ctx_size) is int and llm_ctx_size in VALID_LLM_CTX_SIZES)
            else DEFAULT_LLM_CTX_SIZE
        )
    if gpu_idle_park_sec is None:
        raw_ex_idle = existing.get("gpu_idle_park_sec") if existing is not None else DEFAULT_GPU_IDLE_PARK_SEC
        gpu_idle = (
            raw_ex_idle
            if (type(raw_ex_idle) is int and raw_ex_idle in VALID_GPU_IDLE_PARK_SECS)
            else DEFAULT_GPU_IDLE_PARK_SEC
        )
    else:
        gpu_idle = (
            gpu_idle_park_sec
            if (type(gpu_idle_park_sec) is int and gpu_idle_park_sec in VALID_GPU_IDLE_PARK_SECS)
            else DEFAULT_GPU_IDLE_PARK_SEC
        )
    if live_streaming_dictation is None:
        live_dict = bool(existing["live_streaming_dictation"]) if existing is not None else DEFAULT_LIVE_STREAMING_DICTATION
    else:
        live_dict = bool(live_streaming_dictation)
    if dialogue_followup_window is None:
        dialogue_followup = (
            bool(existing.get("dialogue_followup_window", DEFAULT_DIALOGUE_FOLLOWUP_WINDOW))
            if existing is not None
            else DEFAULT_DIALOGUE_FOLLOWUP_WINDOW
        )
    else:
        dialogue_followup = bool(dialogue_followup_window)
    if orb_style is None:
        orb_st = str(existing["orb_style"]) if existing is not None else DEFAULT_ORB_STYLE
    else:
        orb_st = str(orb_style or DEFAULT_ORB_STYLE).strip().lower()
        if orb_st not in VALID_ORB_STYLES:
            orb_st = DEFAULT_ORB_STYLE
    if orb_voice_wave is None:
        orb_wave = bool(existing["orb_voice_wave"]) if existing is not None else DEFAULT_ORB_VOICE_WAVE
    else:
        orb_wave = bool(orb_voice_wave)
    if stage_neural_bg is None:
        neural_bg = bool(existing["stage_neural_bg"]) if existing is not None else DEFAULT_STAGE_NEURAL_BG
    else:
        neural_bg = bool(stage_neural_bg)
    if show_stage_hud is None:
        show_hud = bool(existing["show_stage_hud"]) if existing is not None else DEFAULT_SHOW_STAGE_HUD
    else:
        show_hud = bool(show_stage_hud)
    if eco_battery_mode is None:
        eco_bat = bool(existing["eco_battery_mode"]) if existing is not None else DEFAULT_ECO_BATTERY_MODE
    else:
        eco_bat = bool(eco_battery_mode)

    path = voice_prefs_path(prof)
    _check_safe_runtime_file(prof, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _check_safe_runtime_file(prof, path)

    payload = {
        "schema": VOICE_PREFS_SCHEMA,
        "engine": eng,
        "acoustics": ac,
        "reply_pace": rp,
        "voice_register": vr,
        "stt_engine": stt,
        "llm_mode": llm,
        "llm_ctx_size": llm_ctx,
        "gpu_idle_park_sec": gpu_idle,
        "live_streaming_dictation": live_dict,
        "dialogue_followup_window": dialogue_followup,
        "orb_style": orb_st,
        "orb_voice_wave": orb_wave,
        "stage_neural_bg": neural_bg,
        "show_stage_hud": show_hud,
        "eco_battery_mode": eco_bat,
    }
    raw = (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    tmp = path.parent / f".{VOICE_PREFS_FILENAME}.{secrets.token_hex(4)}.tmp"
    try:
        with tmp.open("wb") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return path


# ---------------------------------------------------------------------------
# Lookup Key + Pre-baked Offline Voice Bank (`skynet-voice-v1`)
# ---------------------------------------------------------------------------

def voice_lookup_key(normalized_text: str) -> str:
    s = str(normalized_text or "").strip().lower()
    s = re.sub(r"[^а-яёa-z0-9\s\-]+", " ", s)
    return " ".join(s.split())


def discover_voice_bank_dir(assets_root: Path | None = None) -> Path | None:
    """Locate `skynet-voice-v1` directory in packaged assets, stand assets, or repo models store."""
    candidates: list[Path] = []
    env_dir = os.environ.get("SKYNETVS_VOICE_BANK_DIR")
    if env_dir:
        candidates.append(Path(env_dir))
    if assets_root is not None:
        ar = Path(assets_root)
        candidates.append(ar / "vendor" / "skynet-voice-v1")
        candidates.append(ar.parent / "assets" / "vendor" / "skynet-voice-v1")
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets" / "vendor" / "skynet-voice-v1")
    # Dev checkout models/vendor/skynet-voice-v1
    try:
        repo_root = Path(__file__).resolve().parents[3]
        candidates.append(repo_root / "models" / "vendor" / "skynet-voice-v1")
    except IndexError:
        pass
    for cand in candidates:
        try:
            if cand.is_dir() and (cand / "voice_bank.json").is_file() and (cand / "voice_bank_hall.bin").is_file():
                return cand
        except OSError:
            continue
    return None


class VoiceBankV1:
    """Read-only zero-VRAM instant (< 2 ms) pre-baked PCM16 24 kHz voice bank."""

    def __init__(self, bank_dir: Path | None = None, *, assets_root: Path | None = None) -> None:
        self._explicit_dir = Path(bank_dir) if bank_dir is not None else None
        self._assets_root = Path(assets_root) if assets_root is not None else None
        self._lock = threading.Lock()
        self._loaded = False
        self._dir: Path | None = None
        self._meta: dict = {}
        self._entries: dict[str, dict] = {}
        self._sample_rate: int = 24000
        self._hall_path: Path | None = None
        self._dry_path: Path | None = None

    def _ensure_loaded(self) -> bool:
        if self._loaded:
            return self._dir is not None
        with self._lock:
            if self._loaded:
                return self._dir is not None
            self._loaded = True
            found = self._explicit_dir or discover_voice_bank_dir(self._assets_root)
            if found is None or not (found / "voice_bank.json").is_file():
                return False
            try:
                doc = json.loads((found / "voice_bank.json").read_text(encoding="utf-8"))
                if not isinstance(doc, dict) or doc.get("schema") != "sv-voice-bank-v1":
                    return False
                entries = doc.get("entries")
                if not isinstance(entries, dict):
                    return False
                hall_p = found / str((doc.get("files") or {}).get("mainframe_hall") or "voice_bank_hall.bin")
                dry_p = found / str((doc.get("files") or {}).get("dry_cinema") or "voice_bank_dry.bin")
                if not hall_p.is_file():
                    return False
                self._dir = found
                self._meta = doc
                self._entries = entries
                self._sample_rate = int(doc.get("sample_rate") or 24000)
                self._hall_path = hall_p
                self._dry_path = dry_p if dry_p.is_file() else None
                return True
            except Exception:
                self._dir = None
                return False

    @property
    def available(self) -> bool:
        return self._ensure_loaded()

    @property
    def bank_dir(self) -> Path | None:
        self._ensure_loaded()
        return self._dir

    @property
    def phrase_count(self) -> int:
        if not self._ensure_loaded():
            return 0
        return len(self._entries)

    @property
    def sample_rate(self) -> int:
        self._ensure_loaded()
        return self._sample_rate

    def has(self, normalized_text: str) -> bool:
        if not self._ensure_loaded():
            return False
        key = voice_lookup_key(normalized_text)
        return bool(key and key in self._entries)

    def lookup(self, normalized_text: str, *, acoustics: str = DEFAULT_ACOUSTICS) -> tuple[bytes, int] | None:
        if not self._ensure_loaded():
            return None
        key = voice_lookup_key(normalized_text)
        if not key:
            return None
        row = self._entries.get(key)
        if not isinstance(row, dict):
            return None
        use_dry = (str(acoustics or "").strip().lower() == "dry_cinema") and (self._dry_path is not None)
        if use_dry and "dry_offset" in row and "dry_bytes" in row:
            bin_path = self._dry_path
            off = int(row["dry_offset"])
            size = int(row["dry_bytes"])
        else:
            bin_path = self._hall_path
            off = int(row.get("hall_offset") or 0)
            size = int(row.get("hall_bytes") or 0)
        if bin_path is None or size < 2 or off < 0:
            return None
        try:
            with bin_path.open("rb") as fh:
                fh.seek(off)
                pcm = fh.read(size)
            if len(pcm) != size:
                return None
            return (pcm, self._sample_rate)
        except OSError:
            return None

    def verify_integrity(self) -> bool:
        if not self._ensure_loaded() or self._dir is None:
            return False
        expected = self._meta.get("files_sha256")
        if not isinstance(expected, dict) or not expected:
            return False
        for fname, exp_sha in expected.items():
            fpath = self._dir / fname
            if not fpath.is_file():
                return False
            with fpath.open("rb") as fh:
                actual = hashlib.file_digest(fh, "sha256").hexdigest()
            if actual != exp_sha:
                return False
        return True


# ---------------------------------------------------------------------------
# Sibling Disk + RAM LRU Cache for Dynamic ESpeech Utterances (`.wav` 24 kHz)
# ---------------------------------------------------------------------------

def _pcm16_to_wav(pcm: bytes, sample_rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm[: len(pcm) & ~1])
    return buf.getvalue()


def _wav_to_pcm16(wav_bytes: bytes) -> tuple[bytes, int] | None:
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            if wf.getnchannels() != 1 or wf.getsampwidth() != 2 or wf.getcomptype() != "NONE":
                return None
            rate = int(wf.getframerate())
            if not (8000 <= rate <= 48000):
                return None
            frames = wf.readframes(wf.getnframes())
            if len(frames) < 2:
                return None
            return (frames, rate)
    except Exception:
        return None


def local_pcm_cache_key(normalized_text: str, *, acoustics: str, speed: int) -> str:
    payload = f"pcm-v23c|{acoustics}|{int(speed)}|{normalized_text}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class LocalPcmCache:
    """Two-tier RAM + sibling disk LRU cache storing 24 kHz mono PCM16 WAV in tts-cache-<profile>."""

    def __init__(
        self,
        *,
        ram_max_entries: int = _PCM_RAM_MAX_ENTRIES,
        ram_max_bytes: int = _PCM_RAM_MAX_BYTES,
        disk_max_files: int = _PCM_DISK_MAX_FILES,
        disk_max_bytes: int = _PCM_DISK_MAX_BYTES,
    ) -> None:
        self._lock = threading.Lock()
        self._ram: OrderedDict[str, tuple[bytes, int]] = OrderedDict()
        self._ram_bytes = 0
        self._ram_max_entries = max(1, int(ram_max_entries))
        self._ram_max_bytes = max(8192, int(ram_max_bytes))
        self._disk_max_files = max(1, int(disk_max_files))
        self._disk_max_bytes = max(16384, int(disk_max_bytes))

    def _ram_put_locked(self, key: str, pcm: bytes, rate: int) -> None:
        old = self._ram.pop(key, None)
        if old is not None:
            self._ram_bytes -= len(old[0])
        if len(pcm) > self._ram_max_bytes:
            return
        self._ram[key] = (pcm, int(rate))
        self._ram_bytes += len(pcm)
        while len(self._ram) > self._ram_max_entries or self._ram_bytes > self._ram_max_bytes:
            _, evicted = self._ram.popitem(last=False)
            self._ram_bytes -= len(evicted[0])

    def get(self, key: str, disk_dir: Path | None = None) -> tuple[bytes, int] | None:
        with self._lock:
            hit = self._ram.get(key)
            if hit is not None:
                self._ram.move_to_end(key)
                return hit
        if disk_dir is None:
            return None
        path = Path(disk_dir) / f"es23-{key}.wav"
        try:
            if not path.is_file():
                return None
            sz = path.stat().st_size
            if not (46 <= sz <= _PCM_MAX_WAV_BYTES):
                return None
            raw = path.read_bytes()
            parsed = _wav_to_pcm16(raw)
            if parsed is None:
                return None
            try:
                os.utime(path, None)
            except OSError:
                pass
        except OSError:
            return None
        with self._lock:
            self._ram_put_locked(key, parsed[0], parsed[1])
        return parsed

    def put(self, key: str, pcm: bytes, rate: int, disk_dir: Path | None = None) -> None:
        if not pcm or len(pcm) < 2 or len(pcm) > _PCM_MAX_WAV_BYTES:
            return
        with self._lock:
            self._ram_put_locked(key, pcm, rate)
        if disk_dir is None:
            return
        folder = Path(disk_dir)
        tmp: Path | None = None
        try:
            folder.mkdir(parents=True, exist_ok=True)
            wav_blob = _pcm16_to_wav(pcm, rate)
            final = folder / f"es23-{key}.wav"
            tmp = folder / f".es23-{key}.{secrets.token_hex(4)}.tmp"
            with tmp.open("wb") as fh:
                fh.write(wav_blob)
                fh.flush()
            os.replace(tmp, final)
            tmp = None
            self._prune_disk(folder)
        except OSError:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    def _prune_disk(self, folder: Path) -> None:
        try:
            items: list[tuple[float, int, Path]] = []
            total = 0
            for entry in folder.iterdir():
                if not entry.is_file() or not (entry.name.startswith("es23-") and entry.suffix == ".wav"):
                    continue
                try:
                    st = entry.stat()
                except OSError:
                    continue
                items.append((st.st_mtime, st.st_size, entry))
                total += st.st_size
            if len(items) <= self._disk_max_files and total <= self._disk_max_bytes:
                return
            items.sort(key=lambda row: row[0])
            count = len(items)
            for _, size, path in items:
                if count <= self._disk_max_files and total <= self._disk_max_bytes:
                    break
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    continue
                count -= 1
                total -= size
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Voice Engine Manifest Discovery & Headless Sidecar Daemon Client
# ---------------------------------------------------------------------------

def discover_voice_engine_manifest() -> Path | None:
    """Discover ESpeech-Skynet v2_3 manifest along the mandatory priority chain:
    1) SKYNETVS_VOICE_ENGINE_DIR -> <dir>/engine_manifest.json (or direct file)
    2) <models_root>/voice-engine-v23.json pointer -> manifest path
    3) D:\\SkynetVS-Lab\\desktop-b-runtime\\voice-engine-v23\\engine_manifest.json
    """
    env_dir = os.environ.get("SKYNETVS_VOICE_ENGINE_DIR")
    if env_dir:
        p = Path(env_dir)
        cand = p if p.is_file() else (p / "engine_manifest.json")
        if cand.is_file():
            return cand

    # 2) <models_root>/voice-engine-v23.json
    model_roots: list[Path] = []
    if skynet_profile.INSTALLED_MODELS_ROOT is not None:
        model_roots.append(Path(skynet_profile.INSTALLED_MODELS_ROOT))
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        model_roots.append(Path(local_appdata) / "SkynetVS-Models" / "lab")
    for mr in model_roots:
        ptr = mr / "voice-engine-v23.json"
        if ptr.is_file():
            try:
                doc = json.loads(ptr.read_text(encoding="utf-8"))
                man = Path(str(doc.get("manifest") or ""))
                if man.is_file():
                    return man
            except Exception:
                pass

    # 3) Default permanent Lab runtime contour
    if DEFAULT_RUNTIME_MANIFEST.is_file():
        return DEFAULT_RUNTIME_MANIFEST
    return None


class ESpeechDaemonClient:
    """Thread-safe client supervising one headless `espeech_daemon.py` subprocess."""

    def __init__(
        self,
        *,
        manifest_path: Path | None = None,
        assets_root: Path | None = None,
        idle_park_sec: float = 1200.0,
        startup_timeout_s: float = 30.0,
    ) -> None:
        self._explicit_manifest = Path(manifest_path) if manifest_path is not None else None
        self._assets_root = Path(assets_root) if assets_root is not None else None
        self._idle_park_sec = max(0.0, float(idle_park_sec))
        self._startup_timeout_s = max(5.0, float(startup_timeout_s))
        self._lock = threading.Lock()
        self._start_lock = threading.Lock()
        self._active_synths: int = 0
        self._proc: subprocess.Popen | None = None
        self._reader_thread: threading.Thread | None = None
        self._ready_event = threading.Event()
        self._ready_info: dict = {}
        self._is_parked: bool = False
        self._worker_pid: int = 0
        self._hosted_by_engine_exe: bool = False
        self._last_vram_stats: dict = {}
        self._last_wake_ms: float = 0.0
        self._last_was_waking: bool = False
        self._last_launch_args: list[str] = []
        self._waiters_lock = threading.Lock()
        self._waiters: dict[str, queue.Queue] = {}
        self._closed = False
        atexit.register(self._atexit_close)

    def _atexit_close(self) -> None:
        try:
            self.close(timeout_s=2.0)
        except Exception:
            pass

    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def is_ready(self) -> bool:
        with self._lock:
            return bool(
                self._proc is not None
                and self._proc.poll() is None
                and self._ready_event.is_set()
                and self._ready_info.get("event") == "ready"
            )

    @property
    def is_parked(self) -> bool:
        with self._lock:
            return bool(self._is_parked)

    @property
    def is_synthesizing(self) -> bool:
        with self._lock:
            return self._active_synths > 0

    @property
    def hosted_by_engine_exe(self) -> bool:
        with self._lock:
            return bool(self._hosted_by_engine_exe)

    @property
    def pid(self) -> int:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return int(self._worker_pid or self._proc.pid)
            return 0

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

    def current_vram_mib(self) -> float:
        with self._lock:
            running = self._proc is not None and self._proc.poll() is None
            if not running or self._is_parked:
                return 0.0
            last_v = getattr(self, "_last_vram_mib", None)
            if isinstance(last_v, (int, float)) and last_v > 0.0:
                return round(float(last_v), 1)
            stats = self._last_vram_stats if isinstance(self._last_vram_stats, dict) else {}
            proc_m = stats.get("process_vram_mib")
            if isinstance(proc_m, (int, float)) and proc_m > 0.0:
                return round(float(proc_m), 1)
            alloc_b = stats.get("allocated_bytes")
            resv_b = stats.get("reserved_bytes")
            max_b = max(
                float(alloc_b) if isinstance(alloc_b, (int, float)) else 0.0,
                float(resv_b) if isinstance(resv_b, (int, float)) else 0.0,
            )
            if max_b > 0.0:
                return round(max_b / (1024.0 * 1024.0), 1)
            alloc_m = stats.get("allocated_mib")
            resv_m = stats.get("reserved_mib")
            max_m = max(
                float(alloc_m) if isinstance(alloc_m, (int, float)) else 0.0,
                float(resv_m) if isinstance(resv_m, (int, float)) else 0.0,
            )
            if max_m > 0.0:
                return round(max_m, 1)
            return 0.0

    @property
    def last_wake_ms(self) -> float:
        with self._lock:
            return float(self._last_wake_ms)

    @property
    def last_was_waking(self) -> bool:
        with self._lock:
            return bool(self._last_was_waking)

    @property
    def last_ready_info(self) -> dict:
        with self._lock:
            return dict(self._ready_info)

    def is_gpu_active(self) -> bool:
        with self._lock:
            running = self._proc is not None and self._proc.poll() is None
            if (
                not running
                or self._is_parked
                or not self._ready_event.is_set()
                or self._ready_info.get("event") != "ready"
            ):
                return False
            dev = str(self._ready_info.get("device") or "")
            return dev != "cpu"

    def _resolve_launch_spec(self) -> tuple[Path, Path, Path] | None:
        man_path = self._explicit_manifest or discover_voice_engine_manifest()
        if man_path is None or not man_path.is_file():
            return None
        try:
            doc = json.loads(man_path.read_text(encoding="utf-8"))
            py_exe = Path(str(doc.get("python_exe") or ""))
            daemon_py = Path(str(doc.get("daemon_script") or ""))
            if not py_exe.is_file() or not daemon_py.is_file():
                return None
            return (py_exe, daemon_py, man_path)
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
                    is_current = False
                    with self._lock:
                        if self._proc is proc:
                            is_current = True
                            self._ready_info = msg
                            if evt == "ready":
                                self._is_parked = bool(msg.get("parked", False))
                                raw_pid = msg.get("pid")
                                if isinstance(raw_pid, int) and raw_pid > 0:
                                    self._worker_pid = int(raw_pid)
                                vram = msg.get("vram")
                                if isinstance(vram, dict):
                                    self._last_vram_stats = dict(vram)
                                raw_vm = msg.get("vram_mib")
                                if isinstance(raw_vm, (int, float)) and raw_vm >= 0.0:
                                    self._last_vram_mib = round(float(raw_vm), 1)
                                elif self._is_parked:
                                    self._last_vram_mib = 0.0
                    if is_current:
                        self._ready_event.set()
                    continue
                if evt == "auto_parked":
                    with self._lock:
                        self._is_parked = True
                        self._last_vram_mib = 0.0
                        vram = msg.get("vram")
                        if isinstance(vram, dict):
                            self._last_vram_stats = dict(vram)
                        else:
                            self._last_vram_stats = {"allocated_bytes": 0, "reserved_bytes": 0}
                    continue
                if evt in ("parked", "woke", "done", "pong", "status", "bg_warmed"):
                    with self._lock:
                        if evt in ("pong", "status"):
                            raw_pid = msg.get("pid")
                            if isinstance(raw_pid, int) and raw_pid > 0:
                                self._worker_pid = int(raw_pid)
                        if "parked" in msg:
                            self._is_parked = bool(msg.get("parked", False))
                        vram = msg.get("vram")
                        if isinstance(vram, dict):
                            self._last_vram_stats = dict(vram)
                        raw_vm = msg.get("vram_mib")
                        if evt == "parked" or self._is_parked:
                            self._last_vram_mib = 0.0
                        elif isinstance(raw_vm, (int, float)) and raw_vm >= 0.0:
                            self._last_vram_mib = round(float(raw_vm), 1)
                elif evt == "chunk":
                    with self._lock:
                        self._is_parked = False
                if req_id:
                    with self._waiters_lock:
                        q = self._waiters.get(req_id)
                    if q is not None:
                        q.put(msg)
        except Exception:
            pass
        finally:
            is_current = False
            with self._lock:
                if self._proc is proc:
                    self._worker_pid = 0
                    self._last_vram_mib = 0.0
                    is_current = True
            if is_current:
                self._ready_event.set()
            with self._waiters_lock:
                for q in self._waiters.values():
                    q.put({"event": "eof"})

    @staticmethod
    def _shutdown_proc(proc: subprocess.Popen | None, timeout_s: float = 2.0) -> None:
        if proc is None:
            return
        try:
            if proc.poll() is None and proc.stdin is not None:
                try:
                    proc.stdin.write(json.dumps({"cmd": "shutdown", "id": "bye"}) + "\n")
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
                    proc.terminate()
                    try:
                        proc.wait(timeout=2.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=2.0)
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

    def _stop_process(self, timeout_s: float = 2.0) -> None:
        """Stop and clear the current child process WITHOUT setting `_closed = True`."""
        with self._lock:
            proc = self._proc
            self._proc = None
            self._worker_pid = 0
        self._shutdown_proc(proc, timeout_s=timeout_s)

    def ensure_started(
        self,
        *,
        defer_warmup: bool = False,
        bg_warmup: bool = False,
        start_parked: bool = False,
    ) -> bool:
        with self._lock:
            if self._closed:
                return False
            if (
                self._proc is not None
                and self._proc.poll() is None
                and self._ready_event.is_set()
                and self._ready_info.get("event") == "ready"
            ):
                return True

        with self._start_lock:
            stale_proc: subprocess.Popen | None = None
            wait_existing = False
            with self._lock:
                if self._closed:
                    return False
                if self._proc is not None:
                    if self._proc.poll() is None:
                        if self._ready_event.is_set():
                            if self._ready_info.get("event") == "ready":
                                return True
                            stale_proc = self._proc
                            self._proc = None
                            self._worker_pid = 0
                        else:
                            # Daemon is already cold-loading in another thread: coalesce and wait, never kill.
                            wait_existing = True
                    else:
                        stale_proc = self._proc
                        self._proc = None
                        self._worker_pid = 0

            if wait_existing:
                if not self._ready_event.wait(timeout=self._startup_timeout_s):
                    self._stop_process(timeout_s=2.0)
                    return False
                with self._lock:
                    ok_existing = (
                        not self._closed
                        and self._proc is not None
                        and self._proc.poll() is None
                        and self._ready_info.get("event") == "ready"
                    )
                if not ok_existing:
                    self._stop_process(timeout_s=2.0)
                    return False
                return True

            if stale_proc is not None:
                self._shutdown_proc(stale_proc, timeout_s=2.0)

            with self._lock:
                if self._closed:
                    return False
                if (
                    self._proc is not None
                    and self._proc.poll() is None
                    and self._ready_event.is_set()
                    and self._ready_info.get("event") == "ready"
                ):
                    return True
                spec = self._resolve_launch_spec()
                if spec is None:
                    return False
                py_exe, daemon_py, man_path = spec
                self._ready_event.clear()
                self._ready_info = {}
                from .vram_governor_v2 import build_engine_launch_cmd

                daemon_args = [
                    "--manifest",
                    str(man_path),
                    "--parent-pid",
                    str(os.getpid()),
                    "--idle-park-sec",
                    str(self._idle_park_sec),
                ]
                if start_parked:
                    daemon_args.append("--start-parked")
                elif defer_warmup:
                    daemon_args.append("--defer-warmup")
                elif bg_warmup:
                    daemon_args.append("--bg-warmup")
                self._last_launch_args = list(daemon_args)
                cmd, hosted = build_engine_launch_cmd(
                    py_exe,
                    daemon_py,
                    daemon_args,
                    role="tts",
                    assets_root=self._assets_root,
                )
                self._hosted_by_engine_exe = bool(hosted)
                env = dict(os.environ)
                env["PYTHONIOENCODING"] = "utf-8"
                env["HF_HUB_OFFLINE"] = "1"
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
                    return False
                self._proc = proc
                t = threading.Thread(target=self._reader_loop, args=(proc,), name="skynet-espeech-reader", daemon=True)
                self._reader_thread = t
                t.start()

            if not self._ready_event.wait(timeout=self._startup_timeout_s):
                self._stop_process(timeout_s=2.0)
                return False
            with self._lock:
                ok_new = (
                    not self._closed
                    and self._proc is not None
                    and self._proc.poll() is None
                    and self._ready_info.get("event") == "ready"
                )
            if not ok_new:
                self._stop_process(timeout_s=2.0)
                return False
            return True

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

    def _rpc_simple(self, cmd: str, *, timeout_s: float = 10.0, **extra) -> dict | None:
        if not self.ensure_started():
            return None
        req_id = f"{cmd}-{secrets.token_hex(6)}"
        q: queue.Queue = queue.Queue()
        with self._waiters_lock:
            self._waiters[req_id] = q
        try:
            if not self._send_line({"cmd": cmd, "id": req_id, **extra}):
                return None
            try:
                msg = q.get(timeout=timeout_s)
            except queue.Empty:
                return None
            return msg if isinstance(msg, dict) and msg.get("event") != "eof" else None
        finally:
            with self._waiters_lock:
                self._waiters.pop(req_id, None)

    def ping(self, timeout_s: float = 5.0) -> dict | None:
        return self._rpc_simple("ping", timeout_s=timeout_s)

    def status(self, timeout_s: float = 5.0) -> dict | None:
        return self._rpc_simple("status", timeout_s=timeout_s)

    def set_idle_park_sec(self, sec: int | float, *, timeout_s: float = 5.0) -> dict | None:
        val = max(0.0, float(sec))
        with self._lock:
            self._idle_park_sec = val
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

    def park(self, timeout_s: float = 10.0, *, force: bool = False) -> dict | None:
        with self._lock:
            running = self._proc is not None and self._proc.poll() is None
            if not running:
                return {"event": "parked", "parked": True, "vram": {"allocated_bytes": 0, "reserved_bytes": 0}}
            busy = (not self._ready_event.is_set()) or (self._active_synths > 0)
        if (not force) and busy:
            return {"event": "park_deferred", "parked": False, "busy": True}
        res = self._rpc_simple("park", timeout_s=timeout_s)
        if res is not None and res.get("event") == "parked":
            with self._lock:
                self._is_parked = bool(res.get("parked", True))
        return res

    def wake(self, timeout_s: float = 10.0) -> dict | None:
        res = self._rpc_simple("wake", timeout_s=timeout_s)
        if res is not None and res.get("event") == "woke":
            with self._lock:
                self._is_parked = bool(res.get("parked", False))
        return res

    def synthesize_stream(
        self,
        text: str,
        *,
        acoustics: str = DEFAULT_ACOUSTICS,
        speed: int = 100,
        cancel=None,
        park_after: bool = False,
        timeout_s: float = 35.0,
    ) -> Iterator[tuple[bytes, int]]:
        if cancel is not None and cancel.is_set():
            return
        with self._lock:
            self._active_synths += 1
        try:
            for attempt in range(2):
                if cancel is not None and cancel.is_set():
                    return
                was_running = self.is_running()
                was_parked_before = self.is_parked
                t_start_wake = time.perf_counter()
                try:
                    started = self.ensure_started(defer_warmup=True)
                except TypeError:
                    started = self.ensure_started()
                if not started:
                    raise RuntimeError("espeech_daemon_unavailable")
                proc_wake_ms = 0.0 if was_running else max(0.0, (time.perf_counter() - t_start_wake) * 1000.0)
                with self._lock:
                    self._last_wake_ms = round(proc_wake_ms, 2)
                    self._last_was_waking = bool((not was_running) or was_parked_before)
                req_id = f"syn-{secrets.token_hex(6)}"
                q: queue.Queue = queue.Queue()
                with self._waiters_lock:
                    self._waiters[req_id] = q
                cancel_sent = False
                first_chunk_seen = False
                retry_eof = False
                deadline = time.monotonic() + max(2.0, float(timeout_s))
                try:
                    ok = self._send_line(
                        {
                            "cmd": "synth",
                            "id": req_id,
                            "text": text,
                            "acoustics": acoustics,
                            "speed": int(speed),
                            "park_after": bool(park_after),
                        }
                    )
                    if not ok:
                        if attempt == 0 and not (cancel is not None and cancel.is_set()):
                            retry_eof = True
                        else:
                            raise RuntimeError("espeech_daemon_send_failed")
                    while not retry_eof:
                        if cancel is not None and cancel.is_set():
                            if not cancel_sent:
                                cancel_sent = True
                                self._send_line({"cmd": "cancel", "id": f"c-{req_id}", "target_id": req_id})
                            return
                        rem = deadline - time.monotonic()
                        if rem <= 0.0:
                            self._send_line({"cmd": "cancel", "id": f"t-{req_id}", "target_id": req_id})
                            raise TimeoutError("espeech_synth_timeout")
                        try:
                            msg = q.get(timeout=min(0.05, rem))
                        except queue.Empty:
                            continue
                        evt = str(msg.get("event") or "")
                        if evt == "chunk":
                            if cancel is not None and cancel.is_set():
                                if not cancel_sent:
                                    cancel_sent = True
                                    self._send_line({"cmd": "cancel", "id": f"c-{req_id}", "target_id": req_id})
                                return
                            if not first_chunk_seen:
                                first_chunk_seen = True
                                gpu_wake_ms = float(msg.get("wake_ms") or 0.0)
                                daemon_was_parked = bool(msg.get("was_parked", False))
                                with self._lock:
                                    self._last_wake_ms = round(proc_wake_ms + gpu_wake_ms, 2)
                                    self._last_was_waking = bool(
                                        (not was_running) or was_parked_before or daemon_was_parked or gpu_wake_ms >= 1.0
                                    )
                            b64 = str(msg.get("pcm16_b64") or "")
                            sr = int(msg.get("sample_rate") or 24000)
                            if b64:
                                pcm = base64.b64decode(b64)
                                if len(pcm) >= 2:
                                    yield (pcm, sr)
                        elif evt == "done":
                            return
                        elif evt == "error":
                            raise RuntimeError(str(msg.get("error") or "espeech_synth_error"))
                        elif evt == "eof":
                            if attempt == 0 and not first_chunk_seen and not (cancel is not None and cancel.is_set()):
                                retry_eof = True
                                break
                            raise RuntimeError("espeech_daemon_eof")
                finally:
                    with self._waiters_lock:
                        self._waiters.pop(req_id, None)
                if retry_eof:
                    try:
                        from ..voice import trace_log

                        trace_log("[GPU / ПАМЯТЬ]", "авторестарт демона ESpeech TTS после неожиданного eof")
                    except Exception:
                        pass
                    self._stop_process(timeout_s=0.5)
                    continue
                return
        finally:
            with self._lock:
                self._active_synths = max(0, self._active_synths - 1)

    def close(self, timeout_s: float = 5.0) -> None:
        with self._lock:
            self._closed = True
            proc = self._proc
            self._proc = None
            self._worker_pid = 0
        self._ready_event.set()
        self._shutdown_proc(proc, timeout_s=timeout_s)


# ---------------------------------------------------------------------------
# Unified Local Neural TTS Coordinator (Bank -> Cache -> Streaming Daemon)
# ---------------------------------------------------------------------------

_ACTIVE_TTS_LOCK = threading.Lock()
_ACTIVE_TTS_ENGINES: "weakref.WeakSet[LocalNeuralTtsEngine]" = weakref.WeakSet()


def get_active_tts_telemetry_v2() -> dict:
    """Return live telemetry of already-instantiated LocalNeuralTtsEngine objects (never spawns daemon)."""
    with _ACTIVE_TTS_LOCK:
        engines = list(_ACTIVE_TTS_ENGINES)
    pid = 0
    pids: list[int] = []
    vram_mib = 0.0
    warm = False
    parked = False
    daemon_running = False
    hosted_by_engine_exe = False
    for eng in reversed(engines):
        d = eng.daemon
        if d.is_running():
            daemon_running = True
            pid = d.pid
            pids = list(d.live_pids)
            hosted_by_engine_exe = bool(d.hosted_by_engine_exe)
            if d.is_parked:
                parked = True
                vram_mib = 0.0
            else:
                warm = True
                vram_mib = d.current_vram_mib()
            break
    if warm:
        state = "warm"
    elif parked:
        state = "parked"
    else:
        state = "bank_only"
    return {
        "pid": int(pid),
        "pids": pids,
        "state": state,
        "vram_mib": round(float(vram_mib), 1),
        "running": bool(daemon_running),
        "parked": bool(parked),
        "hosted_by_engine_exe": bool(hosted_by_engine_exe),
    }


class LocalNeuralTtsEngine:
    """Coordinated 100% local Russian female neural TTS backend used by Speech."""

    def __init__(
        self,
        *,
        assets_root: Path | None = None,
        bank_dir: Path | None = None,
        manifest_path: Path | None = None,
        idle_park_sec: float = 1200.0,
    ) -> None:
        self._assets_root = Path(assets_root) if assets_root is not None else None
        self.bank = VoiceBankV1(bank_dir=bank_dir, assets_root=self._assets_root)
        self.cache = LocalPcmCache()
        self.daemon = ESpeechDaemonClient(
            manifest_path=manifest_path,
            assets_root=self._assets_root,
            idle_park_sec=idle_park_sec,
        )
        self._prewarm_lock = threading.Lock()
        self._prewarming = False
        with _ACTIVE_TTS_LOCK:
            _ACTIVE_TTS_ENGINES.add(self)

    def is_gpu_active(self) -> bool:
        return self.daemon.is_gpu_active()

    def park(self, timeout_s: float = 10.0, *, force: bool = False) -> dict | None:
        return self.daemon.park(timeout_s=timeout_s, force=force)

    def set_idle_park_sec(self, sec: int | float) -> dict | None:
        return self.daemon.set_idle_park_sec(sec)

    def precache_phrase(
        self,
        raw_text: str,
        *,
        acoustics: str = DEFAULT_ACOUSTICS,
        speed: int = 100,
        disk_dir: Path | None = None,
        gaming_active: bool | None = None,
    ) -> bool:
        """Silently synthesize and persist a phrase in LocalPcmCache (0 audio output, skips if cached or gaming)."""
        clean = str(raw_text or "").strip()
        if not clean:
            return False
        if self.lookup_instant(clean, acoustics=acoustics, speed=speed, disk_dir=disk_dir) is not None:
            return False
        raw_game = (
            bool(detect_gaming_foreground() or detect_running_game_process_v2())
            if gaming_active is None
            else bool(gaming_active)
        )
        is_gaming = classify_gaming_load_level_v2(game_active=raw_game) != "none"
        if is_gaming or not self.daemon.is_gpu_active():
            return False
        try:
            _norm, gen = self.stream_dynamic(
                clean,
                acoustics=acoustics,
                speed=speed,
                disk_dir=disk_dir,
                gaming_active=False,
            )
            got_any = False
            for _pcm, _sr in gen:
                got_any = True
            return got_any
        except Exception:
            return False

    def prewarm_async(
        self,
        *,
        gaming_active: bool | None = None,
        start_parked: bool = False,
        precached_phrases: tuple[str, ...] | list[str] | None = None,
        acoustics: str = DEFAULT_ACOUSTICS,
        speed: int = 100,
        disk_dir: Path | None = None,
    ) -> bool:
        """Non-blocking, idempotent silent pre-warm / wake (or --start-parked in games) of ESpeech daemon."""
        with self._prewarm_lock:
            if self._prewarming:
                return False
        if not self.daemon.available():
            return False
        want_parked = bool(start_parked)
        raw_game = (
            bool(detect_gaming_foreground() or detect_running_game_process_v2())
            if gaming_active is None
            else bool(gaming_active)
        )
        is_gaming = classify_gaming_load_level_v2(game_active=raw_game) != "none"
        if want_parked:
            if self.daemon.is_running():
                return False
        else:
            if is_gaming:
                return False
            phrases = tuple(str(p).strip() for p in (precached_phrases or ()) if str(p).strip())
            needs_precache = any(
                self.lookup_instant(p, acoustics=acoustics, speed=speed, disk_dir=disk_dir) is None
                for p in phrases
            )
            if self.daemon.is_running() and not self.daemon.is_parked and not needs_precache:
                return False
        with self._prewarm_lock:
            if self._prewarming:
                return False
            if want_parked and self.daemon.is_running():
                return False
            self._prewarming = True

        phrases_to_cache = (
            ()
            if want_parked
            else tuple(str(p).strip() for p in (precached_phrases or ()) if str(p).strip())
        )

        def _worker() -> None:
            try:
                if want_parked:
                    if not self.daemon.is_running():
                        try:
                            self.daemon.ensure_started(start_parked=True)
                        except TypeError:
                            self.daemon.ensure_started()
                    return
                if not self.daemon.is_running():
                    try:
                        self.daemon.ensure_started(bg_warmup=True)
                    except TypeError:
                        self.daemon.ensure_started()
                elif self.daemon.is_parked:
                    self.daemon.wake()
                if (
                    phrases_to_cache
                    and self.daemon.is_gpu_active()
                    and not (detect_gaming_foreground() or detect_running_game_process_v2())
                ):
                    for phrase in phrases_to_cache:
                        if (
                            detect_gaming_foreground()
                            or detect_running_game_process_v2()
                            or not self.daemon.is_gpu_active()
                        ):
                            break
                        self.precache_phrase(
                            phrase,
                            acoustics=acoustics,
                            speed=speed,
                            disk_dir=disk_dir,
                            gaming_active=False,
                        )
            except Exception:
                pass
            finally:
                with self._prewarm_lock:
                    self._prewarming = False

        t = threading.Thread(target=_worker, name="skynet-tts-prewarm", daemon=True)
        t.start()
        return True

    def lookup_instant(
        self,
        raw_text: str,
        *,
        skill: str | None = None,
        acoustics: str = DEFAULT_ACOUSTICS,
        speed: int = 100,
        disk_dir: Path | None = None,
    ) -> tuple[str, str, bytes, int] | None:
        """Check pre-baked bank first, then sibling disk/RAM PCM cache.

        Returns `(source_tag, normalized_text, pcm16_bytes, sample_rate)` or None on miss.
        """
        normalized = normalize_for_tts_ru(raw_text, skill=skill)
        if not normalized:
            return None
        ac = str(acoustics or DEFAULT_ACOUSTICS).strip().lower()
        if ac not in VALID_ACOUSTICS:
            ac = DEFAULT_ACOUSTICS

        # Tier A1: Pre-baked voice bank (< 2 ms, 0 MiB VRAM) is baked at speed=100.
        # Honor non-default speed settings (|speed - 100| > 2) via sibling cache / ESpeech daemon
        # whenever the local daemon is available; on GPU-less hosts, keep instant bank playback.
        if abs(int(speed) - 100) <= 2 or not self.daemon.available():
            bank_hit = self.bank.lookup(normalized, acoustics=ac)
            if bank_hit is not None:
                return ("bank", normalized, bank_hit[0], bank_hit[1])

        # Tier A2: Sibling disk/RAM PCM LRU cache
        if self._is_cacheable(raw_text, normalized, skill):
            ckey = local_pcm_cache_key(normalized, acoustics=ac, speed=speed)
            cache_hit = self.cache.get(ckey, disk_dir=disk_dir)
            if cache_hit is not None:
                return ("cache", normalized, cache_hit[0], cache_hit[1])
        return None

    @staticmethod
    def _is_cacheable(raw_text: str, normalized_text: str, skill: str | None) -> bool:
        if skill == "SHOW_IP":
            return False
        if not normalized_text or len(normalized_text) > _PCM_CACHE_MAX_LEN:
            return False
        if has_ip_address(raw_text) or has_ip_address(normalized_text):
            return False
        return True

    def stream_dynamic(
        self,
        raw_text: str,
        *,
        skill: str | None = None,
        acoustics: str = DEFAULT_ACOUSTICS,
        speed: int = 100,
        disk_dir: Path | None = None,
        cancel=None,
        gaming_active: bool | None = None,
    ) -> tuple[str, Iterator[tuple[bytes, int]]]:
        """Stream sentences from local ESpeech-Skynet v2_3 daemon and persist full audio to cache."""
        normalized = normalize_for_tts_ru(raw_text, skill=skill)
        ac = str(acoustics or DEFAULT_ACOUSTICS).strip().lower()
        if ac not in VALID_ACOUSTICS:
            ac = DEFAULT_ACOUSTICS
        raw_game = (
            bool(detect_gaming_foreground() or detect_running_game_process_v2())
            if gaming_active is None
            else bool(gaming_active)
        )
        park_after = classify_gaming_load_level_v2(game_active=raw_game) != "none"
        cacheable = self._is_cacheable(raw_text, normalized, skill)
        ckey = local_pcm_cache_key(normalized, acoustics=ac, speed=speed) if cacheable else ""

        def _gen() -> Iterator[tuple[bytes, int]]:
            accum = bytearray()
            last_sr = 24000
            completed = False
            try:
                for pcm, sr in self.daemon.synthesize_stream(
                    normalized,
                    acoustics=ac,
                    speed=speed,
                    cancel=cancel,
                    park_after=park_after,
                ):
                    last_sr = sr
                    accum.extend(pcm)
                    yield (pcm, sr)
                completed = True
            finally:
                if completed and cacheable and accum and not (cancel is not None and cancel.is_set()):
                    self.cache.put(ckey, bytes(accum), last_sr, disk_dir=disk_dir)

        return (normalized, _gen())

    def close(self) -> None:
        self.daemon.close()
