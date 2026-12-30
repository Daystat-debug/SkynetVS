"""Only an owner review can submit a voice event. No command authority during playback."""
from collections import deque
from datetime import date, datetime
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time
from dataclasses import dataclass, replace
from io import BytesIO
import wave

from .intents import QUESTIONS
from .profile import token,check


VALID_TRACE_RETENTION_DAYS = (5, 7, 30)
DEFAULT_TRACE_RETENTION_DAYS = 7
VALID_TRACE_CATEGORIES = ("all", "perf", "actions", "system")
TRACE_PREFS_SCHEMA = "sv-trace-prefs-v1"
TRACE_PREFS_FILENAME = "trace_prefs.json"
PERF_TRACE_TAG = "[БЫСТРОДЕЙСТВИЕ]"
PERF_SPIKE_TRACE_TAG = "[БЫСТРОДЕЙСТВИЕ · ПРОСАДКА]"
_DAILY_TRACE_LOG_RE = re.compile(r"^voice_nlu_trace_(\d{4}-\d{2}-\d{2})\.log$")
_DAILY_PERF_LOG_RE = re.compile(r"^perf_trace_(\d{4}-\d{2}-\d{2})\.log$")
_DAILY_ACTIONS_LOG_RE = re.compile(r"^actions_windows_(\d{4}-\d{2}-\d{2})\.log$")
_DAILY_SYSTEM_LOG_RE = re.compile(r"^system_health_(\d{4}-\d{2}-\d{2})\.log$")
_TRACE_CATEGORY_PREFIX: dict[str, str] = {
    "all": "voice_nlu_trace",
    "perf": "perf_trace",
    "actions": "actions_windows",
    "system": "system_health",
}
_DAILY_CATEGORY_REGEX: dict[str, re.Pattern[str]] = {
    "all": _DAILY_TRACE_LOG_RE,
    "perf": _DAILY_PERF_LOG_RE,
    "actions": _DAILY_ACTIONS_LOG_RE,
    "system": _DAILY_SYSTEM_LOG_RE,
}
_ACTION_TRACE_TAGS = frozenset({
    "[ИСПОЛНЕНИЕ]",
    "[ЗАПИСЬ]",
    "[КОРЗИНА]",
    "[СЦЕНАРИЙ]",
    "[NLU v2 · СЦЕНАРИЙ]",
    "[NLU / ОЧЕРЕДЬ]",
    "[NLU / ОЧЕРЕДЬ v2]",
})
_DIRECT_SYSTEM_TAGS = frozenset({
    "[СИСТЕМА]",
    "[GPU / ПАМЯТЬ]",
    "[ОБНОВЛЕНИЯ LAB]",
    "[DEVTUNNEL]",
    "[МОНИТОР]",
    "[ОШИБКА]",
    "[ПРЕДУПРЕЖДЕНИЕ]",
})
_EXEC_FAILURE_STATUS_RE = re.compile(r"^[^«]*·\s*(?:FAILED|UNKNOWN|REFUSED|DENIED)\b")
_QUOTED_TRACE_SPAN_RE = re.compile(r"«[^»]*»")
_SPEECH_FAILURE_RE = re.compile(
    r"(?:ошибк|\beof\b|\bfallback\b|фолбэк|не\s+удалось|\bсбо[йяиюе])",
    re.I,
)
_ISO_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _normalize_trace_category(category: str = "all", *, perf_only: bool = False) -> str:
    cat = str(category or "all").strip().lower()
    if perf_only and cat == "all":
        cat = "perf"
    return cat if cat in VALID_TRACE_CATEGORIES else "all"


def _classify_trace_categories(clean_tag: str, clean_msg: str) -> tuple[bool, bool, bool]:
    is_perf = clean_tag.startswith("[БЫСТРОДЕЙСТВИЕ")
    is_actions = clean_tag in _ACTION_TRACE_TAGS
    is_direct_sys = (
        clean_tag in _DIRECT_SYSTEM_TAGS
        or clean_tag.startswith("[GPU")
        or clean_tag.startswith("[DEVTUNNEL")
    )
    is_exec_fail = clean_tag == "[ИСПОЛНЕНИЕ]" and bool(_EXEC_FAILURE_STATUS_RE.search(clean_msg))
    is_speech_tag = clean_tag in ("[STT]", "[TTS]", "[VOICE]") or clean_tag.startswith(
        ("[STT ", "[STT·", "[TTS ", "[TTS·", "[VOICE ", "[VOICE·")
    )
    unquoted_msg = _QUOTED_TRACE_SPAN_RE.sub("«»", clean_msg) if is_speech_tag else clean_msg
    is_speech_fail = is_speech_tag and bool(_SPEECH_FAILURE_RE.search(unquoted_msg))
    return (is_perf, is_actions, bool(is_direct_sys or is_exec_fail or is_speech_fail))

_PERF_NETWORK_SKILLS = frozenset({
    "WEATHER",
    "SHOW_IP",
    "SEARCH_WEB",
    "VOICE_UPDATE_CHECK",
    "DEVTUNNEL",
})


def _trace_has_reparse_flag(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return bool(getattr(st, "st_file_attributes", 0) & 1024) or path.is_symlink()


def _is_safe_trace_path(path: Path) -> bool:
    if not path.is_absolute() or ".." in path.parts:
        return False
    for part in path.parts:
        if part.lower().startswith("foundation-"):
            return False
    for ancestor in (*reversed(path.parents), path):
        if os.path.lexists(ancestor) and _trace_has_reparse_flag(ancestor):
            return False
    return True


def _parse_iso_day(date_str: str) -> date | None:
    if not isinstance(date_str, str) or not _ISO_DAY_RE.fullmatch(date_str):
        return None
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return None


class VoiceTraceRecorder:
    """Thread-safe Flight Recorder: ring buffer (300 lines) + optional rotating UTF-8 log outside foundation-*."""

    MAX_LINES = 300
    MAX_FILE_BYTES = 2 * 1024 * 1024
    VALID_TRACE_RETENTION_DAYS = VALID_TRACE_RETENTION_DAYS
    DEFAULT_TRACE_RETENTION_DAYS = DEFAULT_TRACE_RETENTION_DAYS
    VALID_TRACE_CATEGORIES = VALID_TRACE_CATEGORIES

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._lines: deque[str] = deque(maxlen=self.MAX_LINES)
        self._perf_lines: deque[str] = deque(maxlen=self.MAX_LINES)
        self._actions_lines: deque[str] = deque(maxlen=self.MAX_LINES)
        self._system_lines: deque[str] = deque(maxlen=self.MAX_LINES)
        self._seq: int = 0
        self._log_path: Path | None = None
        self._disk_enabled: bool = False
        self._owner_token: object | None = None
        self._last_pruned_day: str = ""

    @property
    def log_path(self) -> Path | None:
        with self._lock:
            return self._log_path

    @property
    def disk_enabled(self) -> bool:
        with self._lock:
            return self._disk_enabled

    def _resolve_base_dir_locked(self, base_dir: Path | None = None) -> Path | None:
        if base_dir is not None:
            return Path(base_dir)
        if self._log_path is not None:
            return self._log_path.parent
        return None

    def configure(
        self,
        log_path: Path | None,
        *,
        disk_enabled: bool = False,
        owner: object | None = None,
    ) -> None:
        with self._lock:
            if log_path is None and owner is not None and self._owner_token is not None and self._owner_token is not owner:
                return
            self._log_path = Path(log_path) if log_path is not None else None
            self._disk_enabled = bool(disk_enabled and self._log_path is not None)
            self._owner_token = owner if log_path is not None else None
            self._last_pruned_day = ""
            if self._disk_enabled and self._log_path is not None:
                lt = time.localtime()
                today_d = date(lt.tm_year, lt.tm_mon, lt.tm_mday)
                logs_dir = self._log_path.parent / "logs"
                if os.path.lexists(logs_dir) and logs_dir.is_dir() and _is_safe_trace_path(logs_dir):
                    self._prune_daily_logs_locked(self._log_path.parent, today_date=today_d)
                    self._last_pruned_day = f"{lt.tm_year:04d}-{lt.tm_mon:02d}-{lt.tm_mday:02d}"

    def record(self, tag: str, message: str) -> str:
        clean_tag = str(tag or "[TRACE]").strip()
        clean_msg = " ".join(str(message or "").splitlines()).strip()
        now_t = time.time()
        lt = time.localtime(now_t)
        ms = int((now_t - int(now_t)) * 1000.0) % 1000
        line = f"{lt.tm_hour:02d}:{lt.tm_min:02d}:{lt.tm_sec:02d}.{ms:03d} {clean_tag} {clean_msg}"
        is_perf, is_actions, is_system = _classify_trace_categories(clean_tag, clean_msg)
        with self._lock:
            self._lines.append(line)
            if is_perf:
                self._perf_lines.append(line)
            if is_actions:
                self._actions_lines.append(line)
            if is_system:
                self._system_lines.append(line)
            self._seq += 1
            path = self._log_path if self._disk_enabled else None
            if path is not None:
                self._append_disk_locked(
                    path,
                    line,
                    lt,
                    is_perf=is_perf,
                    is_actions=is_actions,
                    is_system=is_system,
                )
        return line

    def _read_retention_days_locked(self, base_dir: Path | None) -> int:
        if base_dir is None or not _is_safe_trace_path(base_dir):
            return DEFAULT_TRACE_RETENTION_DAYS
        prefs_file = base_dir / TRACE_PREFS_FILENAME
        if not os.path.lexists(prefs_file) or _trace_has_reparse_flag(prefs_file) or not prefs_file.is_file():
            return DEFAULT_TRACE_RETENTION_DAYS
        try:
            if prefs_file.stat().st_size > 16 * 1024:
                return DEFAULT_TRACE_RETENTION_DAYS
            doc = json.loads(prefs_file.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            return DEFAULT_TRACE_RETENTION_DAYS
        if not isinstance(doc, dict):
            return DEFAULT_TRACE_RETENTION_DAYS
        val = doc.get("retention_days")
        if type(val) is int and val in VALID_TRACE_RETENTION_DAYS:
            return val
        return DEFAULT_TRACE_RETENTION_DAYS

    def _prune_daily_logs_locked(self, base_dir: Path | None, *, today_date: date | None = None) -> int:
        if base_dir is None or not _is_safe_trace_path(base_dir):
            return 0
        logs_dir = base_dir / "logs"
        if not os.path.lexists(logs_dir) or _trace_has_reparse_flag(logs_dir) or not logs_dir.is_dir():
            return 0
        if not _is_safe_trace_path(logs_dir):
            return 0
        retention = self._read_retention_days_locked(base_dir)
        max_age = max(0, int(retention) - 1)
        if today_date is None:
            lt = time.localtime()
            today_date = date(lt.tm_year, lt.tm_mon, lt.tm_mday)
        removed = 0
        try:
            for child in list(logs_dir.iterdir()):
                m = (
                    _DAILY_TRACE_LOG_RE.fullmatch(child.name)
                    or _DAILY_PERF_LOG_RE.fullmatch(child.name)
                    or _DAILY_ACTIONS_LOG_RE.fullmatch(child.name)
                    or _DAILY_SYSTEM_LOG_RE.fullmatch(child.name)
                )
                if not m:
                    continue
                if _trace_has_reparse_flag(child) or not child.is_file():
                    continue
                file_date = _parse_iso_day(m.group(1))
                if file_date is None:
                    continue
                age_days = (today_date - file_date).days
                if age_days > max_age:
                    try:
                        child.unlink()
                        removed += 1
                    except OSError:
                        pass
        except OSError:
            pass
        return removed

    def _append_daily_file_locked(self, logs_dir: Path, filename: str, line: str) -> None:
        daily_path = logs_dir / filename
        if not _is_safe_trace_path(daily_path):
            return
        if os.path.lexists(daily_path):
            if _trace_has_reparse_flag(daily_path) or not daily_path.is_file():
                return
            try:
                sz = daily_path.stat().st_size
            except OSError:
                sz = 0
            if sz > self.MAX_FILE_BYTES:
                try:
                    raw = daily_path.read_bytes()
                    keep = raw[-(self.MAX_FILE_BYTES // 2):]
                    nl = keep.find(b"\n")
                    if nl >= 0:
                        keep = keep[nl + 1:]
                    tmp = logs_dir / f".{daily_path.name}.{secrets.token_hex(4)}.tmp"
                    try:
                        with tmp.open("wb") as tfh:
                            tfh.write(keep)
                            tfh.write((line + "\n").encode("utf-8"))
                            tfh.flush()
                            os.fsync(tfh.fileno())
                        os.replace(tmp, daily_path)
                        return
                    finally:
                        if os.path.lexists(tmp):
                            try:
                                tmp.unlink()
                            except OSError:
                                pass
                except OSError:
                    return
        with daily_path.open("a", encoding="utf-8", newline="\n") as dfh:
            dfh.write(line + "\n")

    def _append_daily_archive_locked(
        self,
        base_dir: Path,
        today_str: str,
        line: str,
        *,
        is_perf: bool = False,
        is_actions: bool = False,
        is_system: bool = False,
    ) -> None:
        logs_dir = base_dir / "logs"
        if not _is_safe_trace_path(logs_dir):
            return
        logs_dir.mkdir(parents=True, exist_ok=True)
        if not _is_safe_trace_path(logs_dir):
            return
        self._append_daily_file_locked(logs_dir, f"voice_nlu_trace_{today_str}.log", line)
        if is_perf:
            self._append_daily_file_locked(logs_dir, f"perf_trace_{today_str}.log", line)
        if is_actions:
            self._append_daily_file_locked(logs_dir, f"actions_windows_{today_str}.log", line)
        if is_system:
            self._append_daily_file_locked(logs_dir, f"system_health_{today_str}.log", line)

    def _append_disk_locked(
        self,
        path: Path,
        line: str,
        lt: time.struct_time | None = None,
        *,
        is_perf: bool = False,
        is_actions: bool = False,
        is_system: bool = False,
    ) -> None:
        try:
            if not _is_safe_trace_path(path):
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            if not _is_safe_trace_path(path):
                return
            if lt is None:
                lt = time.localtime()
            today_str = f"{lt.tm_year:04d}-{lt.tm_mon:02d}-{lt.tm_mday:02d}"
            today_d = date(lt.tm_year, lt.tm_mon, lt.tm_mday)
            reset_for_new_day = False
            if os.path.lexists(path):
                if _trace_has_reparse_flag(path) or not path.is_file():
                    return
                try:
                    st = path.stat()
                    file_lt = time.localtime(st.st_mtime)
                    file_day = f"{file_lt.tm_year:04d}-{file_lt.tm_mon:02d}-{file_lt.tm_mday:02d}"
                    if file_day != today_str:
                        reset_for_new_day = True
                    elif st.st_size > self.MAX_FILE_BYTES:
                        prev_path = path.with_name("voice_nlu_trace.prev.log")
                        if _is_safe_trace_path(prev_path):
                            os.replace(path, prev_path)
                except OSError:
                    pass
            open_mode = "w" if reset_for_new_day else "a"
            with path.open(open_mode, encoding="utf-8", newline="\n") as fh:
                fh.write(line + "\n")
            self._append_daily_archive_locked(
                path.parent,
                today_str,
                line,
                is_perf=is_perf,
                is_actions=is_actions,
                is_system=is_system,
            )
            if self._last_pruned_day != today_str:
                self._last_pruned_day = today_str
                self._prune_daily_logs_locked(path.parent, today_date=today_d)
        except OSError:
            pass

    def get_retention_days(self, base_dir: Path | None = None) -> int:
        with self._lock:
            resolved = self._resolve_base_dir_locked(base_dir)
            return self._read_retention_days_locked(resolved)

    def set_retention_days(self, days: int, *, base_dir: Path | None = None) -> int:
        if type(days) is not int or days not in VALID_TRACE_RETENTION_DAYS:
            raise ValueError("invalid_trace_retention_days")
        with self._lock:
            resolved = self._resolve_base_dir_locked(base_dir)
            if resolved is not None:
                if not _is_safe_trace_path(resolved):
                    raise ValueError("unsafe_trace_prefs_dir")
                resolved.mkdir(parents=True, exist_ok=True)
                prefs_file = resolved / TRACE_PREFS_FILENAME
                if not _is_safe_trace_path(prefs_file):
                    raise ValueError("unsafe_trace_prefs_path")
                payload = {
                    "schema": TRACE_PREFS_SCHEMA,
                    "retention_days": int(days),
                }
                raw = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
                tmp = resolved / f".{TRACE_PREFS_FILENAME}.{secrets.token_hex(4)}.tmp"
                try:
                    with tmp.open("wb") as fh:
                        fh.write(raw)
                        fh.flush()
                        os.fsync(fh.fileno())
                    os.replace(tmp, prefs_file)
                finally:
                    if os.path.lexists(tmp):
                        try:
                            tmp.unlink()
                        except OSError:
                            pass
                self._prune_daily_logs_locked(resolved)
            return int(days)

    def prune_daily_logs(self, base_dir: Path | None = None, *, today: date | None = None) -> int:
        with self._lock:
            resolved = self._resolve_base_dir_locked(base_dir)
            return self._prune_daily_logs_locked(resolved, today_date=today)

    def list_daily_logs(
        self,
        base_dir: Path | None = None,
        *,
        perf_only: bool = False,
        category: str = "all",
    ) -> list[tuple[str, Path]]:
        cat = _normalize_trace_category(category, perf_only=perf_only)
        with self._lock:
            resolved = self._resolve_base_dir_locked(base_dir)
        if resolved is None or not _is_safe_trace_path(resolved):
            return []
        logs_dir = resolved / "logs"
        if not os.path.lexists(logs_dir) or _trace_has_reparse_flag(logs_dir) or not logs_dir.is_dir():
            return []
        if not _is_safe_trace_path(logs_dir):
            return []
        rx = _DAILY_CATEGORY_REGEX[cat]
        items: list[tuple[str, Path]] = []
        try:
            for child in logs_dir.iterdir():
                m = rx.fullmatch(child.name)
                if not m:
                    continue
                if _trace_has_reparse_flag(child) or not child.is_file():
                    continue
                if _parse_iso_day(m.group(1)) is None:
                    continue
                items.append((m.group(1), child))
        except OSError:
            return []
        items.sort(key=lambda pair: pair[0], reverse=True)
        return items

    def read_daily_log(
        self,
        date_str: str,
        tail_lines: int = 400,
        *,
        base_dir: Path | None = None,
        perf_only: bool = False,
        category: str = "all",
    ) -> str:
        if _parse_iso_day(date_str) is None:
            return ""
        cat = _normalize_trace_category(category, perf_only=perf_only)
        with self._lock:
            resolved = self._resolve_base_dir_locked(base_dir)
        if resolved is None or not _is_safe_trace_path(resolved):
            return ""
        prefix = _TRACE_CATEGORY_PREFIX[cat]
        target = resolved / "logs" / f"{prefix}_{date_str}.log"
        if not _is_safe_trace_path(target) or not os.path.lexists(target):
            return ""
        if _trace_has_reparse_flag(target) or not target.is_file():
            return ""
        try:
            text = target.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        lines = text.splitlines()
        if tail_lines is not None and int(tail_lines) > 0 and len(lines) > int(tail_lines):
            lines = lines[-int(tail_lines):]
        return "\n".join(lines)

    def seq(self) -> int:
        with self._lock:
            return self._seq

    def _buffer_for_category_locked(self, cat: str) -> deque[str]:
        if cat == "perf":
            return self._perf_lines
        if cat == "actions":
            return self._actions_lines
        if cat == "system":
            return self._system_lines
        return self._lines

    def tail(self, count: int = MAX_LINES, *, category: str = "all") -> list[str]:
        n = max(0, int(count))
        cat = _normalize_trace_category(category)
        with self._lock:
            if n == 0:
                return []
            buf = self._buffer_for_category_locked(cat)
            if n >= len(buf):
                return list(buf)
            return list(buf)[-n:]

    def tail_perf(self, count: int = MAX_LINES) -> list[str]:
        return self.tail(count, category="perf")

    def tail_actions(self, count: int = MAX_LINES) -> list[str]:
        return self.tail(count, category="actions")

    def tail_system(self, count: int = MAX_LINES) -> list[str]:
        return self.tail(count, category="system")

    def format_text(self, count: int = MAX_LINES, *, category: str = "all") -> str:
        return "\n".join(self.tail(count, category=category))

    def format_perf_text(self, count: int = MAX_LINES) -> str:
        return "\n".join(self.tail_perf(count))

    def format_actions_text(self, count: int = MAX_LINES) -> str:
        return "\n".join(self.tail_actions(count))

    def format_system_text(self, count: int = MAX_LINES) -> str:
        return "\n".join(self.tail_system(count))

    def clear(self) -> None:
        with self._lock:
            self._lines.clear()
            self._perf_lines.clear()
            self._actions_lines.clear()
            self._system_lines.clear()
            self._seq += 1


VOICE_TRACE = VoiceTraceRecorder()


def get_voice_trace() -> VoiceTraceRecorder:
    return VOICE_TRACE


def trace_log(tag: str, message: str) -> str:
    return VOICE_TRACE.record(tag, message)


class TurnPerfTracker:
    """Zero-overhead (< 0.02 ms) 6-phase latency waterfall tracker for voice and text turns."""

    END_SILENCE_BUDGET_MS = 550.0
    STT_WAKE_BUDGET_MS = 100.0
    STT_DECODE_BUDGET_MS = 450.0
    NLU_BUDGET_MS = 40.0
    TTS_TTFA_BUDGET_MS = 550.0
    TOTAL_LOCAL_BUDGET_MS = 1000.0

    def __init__(self, *, source: str = "voice", command: str = "") -> None:
        self.source: str = "text" if source == "text" else "voice"
        self.command: str = " ".join(str(command or "").split()).strip()
        self.created_at: float = time.perf_counter()
        self.end_silence_ms: float = 0.0
        self.stt_wake_ms: float = 0.0
        self.stt_warm: bool = True
        self.stt_decode_ms: float = 0.0
        self.stt_backend: str = "текст" if self.source == "text" else "Vosk"
        self.nlu_ms: float = 0.0
        self.exec_ms: float = 0.0
        self.tts_ttfa_ms: float = 0.0
        self.tts_wake_ms: float = 0.0
        self.tts_source: str = "без озвучки"
        self.skill: str = ""
        self.is_network: bool = False
        self.speaker_emb: tuple[float, ...] | None = None
        self.speaker_ms: float = 0.0
        self.utterance_duration_s: float = 0.0
        self._exec_start: float | None = None
        self._emitted: bool = False
        self._lock = threading.Lock()

    @property
    def stt_state(self) -> str:
        return "warm" if self.stt_warm else "cold"

    @property
    def total_to_voice_ms(self) -> float:
        return (
            max(0.0, float(self.end_silence_ms))
            + max(0.0, float(self.stt_wake_ms))
            + max(0.0, float(self.stt_decode_ms))
            + max(0.0, float(self.nlu_ms))
            + max(0.0, float(self.exec_ms))
            + max(0.0, float(self.tts_ttfa_ms))
        )

    def set_end_silence(self, ms: float) -> None:
        with self._lock:
            self.end_silence_ms = max(0.0, float(ms))

    def set_stt(
        self,
        *,
        wake_ms: float = 0.0,
        decode_ms: float = 0.0,
        backend: str = "Vosk",
        warm: bool = True,
        speaker_emb: tuple[float, ...] | None = None,
        speaker_ms: float = 0.0,
        duration_s: float = 0.0,
    ) -> None:
        with self._lock:
            self.stt_wake_ms = max(0.0, float(wake_ms))
            self.stt_decode_ms = max(0.0, float(decode_ms))
            self.stt_backend = str(backend or "Vosk").strip()
            self.stt_warm = bool(warm)
            if speaker_emb is not None:
                self.speaker_emb = tuple(float(v) for v in speaker_emb)
            self.speaker_ms = max(0.0, float(speaker_ms))
            if duration_s > 0.0:
                self.utterance_duration_s = float(duration_s)

    def set_nlu(self, ms: float, *, command: str | None = None) -> None:
        with self._lock:
            self.nlu_ms = max(0.0, float(ms))
            if command:
                clean = " ".join(str(command).split()).strip()
                if clean:
                    self.command = clean

    def mark_exec_start(self, *, command: str | None = None, is_network: bool | None = None) -> None:
        with self._lock:
            self._exec_start = time.perf_counter()
            if command:
                clean = " ".join(str(command).split()).strip()
                if clean:
                    self.command = clean
            if is_network is not None:
                self.is_network = bool(is_network)

    def mark_exec_end(
        self,
        *,
        skill: str = "",
        is_network: bool | None = None,
        exec_ms: float | None = None,
    ) -> float:
        now = time.perf_counter()
        with self._lock:
            if exec_ms is not None:
                self.exec_ms = max(0.0, float(exec_ms))
            elif self._exec_start is not None:
                self.exec_ms = max(0.0, (now - self._exec_start) * 1000.0)
            self._exec_start = None
            if skill:
                sk = str(skill).strip().upper()
                self.skill = sk
                if sk in _PERF_NETWORK_SKILLS:
                    self.is_network = True
            if is_network is not None:
                self.is_network = bool(is_network)
            return self.exec_ms

    def finish_tts(
        self,
        *,
        ttfa_ms: float = 0.0,
        source: str = "без озвучки",
        wake_ms: float = 0.0,
    ) -> None:
        with self._lock:
            self.tts_ttfa_ms = max(0.0, float(ttfa_ms))
            self.tts_source = str(source or "без озвучки").strip()
            self.tts_wake_ms = max(0.0, float(wake_ms))

    def analyze(self) -> tuple[bool, str, float]:
        """Detect latency spike and identify the primary bottleneck phase."""
        with self._lock:
            end_s = max(0.0, float(self.end_silence_ms))
            stt_w = max(0.0, float(self.stt_wake_ms))
            stt_d = max(0.0, float(self.stt_decode_ms))
            nlu = max(0.0, float(self.nlu_ms))
            exc = max(0.0, float(self.exec_ms))
            ttfa = max(0.0, float(self.tts_ttfa_ms))
            is_net = bool(self.is_network)

        total = end_s + stt_w + stt_d + nlu + exc + ttfa
        breaches: list[tuple[str, float]] = []
        if end_s > self.END_SILENCE_BUDGET_MS:
            breaches.append(("конец речи", end_s))
        if stt_w > self.STT_WAKE_BUDGET_MS:
            breaches.append(("STT прогрев", stt_w))
        if stt_d > self.STT_DECODE_BUDGET_MS:
            breaches.append(("STT декод", stt_d))
        if nlu > self.NLU_BUDGET_MS:
            breaches.append(("NLU", nlu))
        if ttfa > self.TTS_TTFA_BUDGET_MS:
            breaches.append(("TTS 1-й звук", ttfa))

        if breaches:
            phase, val = max(breaches, key=lambda item: item[1])
            return (True, phase, val)
        if not is_net and total > self.TOTAL_LOCAL_BUDGET_MS:
            all_phases = (
                ("конец речи", end_s),
                ("STT прогрев", stt_w),
                ("STT декод", stt_d),
                ("NLU", nlu),
                ("действие", exc),
                ("TTS 1-й звук", ttfa),
            )
            phase, val = max(all_phases, key=lambda item: item[1])
            return (True, phase, val)
        return (False, "", 0.0)

    def format_entry(self) -> tuple[str, str]:
        is_spike, b_phase, b_ms = self.analyze()
        with self._lock:
            cmd = self.command or "команда"
            if len(cmd) > 96:
                cmd = cmd[:95].rstrip() + "…"
            end_s = max(0.0, float(self.end_silence_ms))
            stt_w = max(0.0, float(self.stt_wake_ms))
            stt_d = max(0.0, float(self.stt_decode_ms))
            nlu = max(0.0, float(self.nlu_ms))
            exc = max(0.0, float(self.exec_ms))
            ttfa = max(0.0, float(self.tts_ttfa_ms))
            tts_w = max(0.0, float(self.tts_wake_ms))
            src = self.source
            stt_backend = self.stt_backend
            stt_warm = self.stt_warm
            tts_src = self.tts_source

        total = end_s + stt_w + stt_d + nlu + exc + ttfa
        if src == "text":
            stt_meta = "текст"
        else:
            warm_ru = "тёплый" if stt_warm else "холодный"
            stt_meta = f"{stt_backend}, {warm_ru}"
        if tts_w >= 1.0:
            tts_meta = f"{tts_src}, прогрев={tts_w:.0f} мс"
        else:
            tts_meta = tts_src

        msg = (
            f"«{cmd}» -> до 1-го звука {total:.0f} мс "
            f"(конец речи={end_s:.0f} мс | STT прогрев={stt_w:.0f} мс, декод={stt_d:.0f} мс [{stt_meta}] "
            f"| NLU={nlu:.0f} мс | действие={exc:.0f} мс | TTS 1-й звук={ttfa:.0f} мс [{tts_meta}])"
        )
        if is_spike:
            msg += f" | УЗКОЕ МЕСТО: {b_phase} ({b_ms:.0f} мс)"
            return (PERF_SPIKE_TRACE_TAG, msg)
        return (PERF_TRACE_TAG, msg)

    def emit(self) -> str | None:
        with self._lock:
            if self._emitted:
                return None
            self._emitted = True
            total_ms = (
                max(0.0, float(self.end_silence_ms))
                + max(0.0, float(self.stt_wake_ms))
                + max(0.0, float(self.stt_decode_ms))
                + max(0.0, float(self.nlu_ms))
                + max(0.0, float(self.exec_ms))
                + max(0.0, float(self.tts_ttfa_ms))
            )
        record_last_turn_ttfa_ms(total_ms)
        tag, msg = self.format_entry()
        return trace_log(tag, msg)


_TURN_PERF_LOCK = threading.Lock()
_ACTIVE_VOICE_PERF: TurnPerfTracker | None = None
_PENDING_TTS_PERF: TurnPerfTracker | None = None
_LAST_TURN_TTFA_MS: float | None = None
_PERF_SLOT_TTL_S = 20.0


def record_last_turn_ttfa_ms(val: float | None) -> None:
    global _LAST_TURN_TTFA_MS
    with _TURN_PERF_LOCK:
        _LAST_TURN_TTFA_MS = round(float(val), 1) if isinstance(val, (int, float)) and val >= 0.0 else None


def get_last_turn_ttfa_ms() -> float | None:
    with _TURN_PERF_LOCK:
        return _LAST_TURN_TTFA_MS


def set_active_voice_perf(tracker: TurnPerfTracker | None) -> None:
    global _ACTIVE_VOICE_PERF
    with _TURN_PERF_LOCK:
        _ACTIVE_VOICE_PERF = tracker


def peek_active_voice_perf() -> TurnPerfTracker | None:
    global _ACTIVE_VOICE_PERF
    with _TURN_PERF_LOCK:
        tr = _ACTIVE_VOICE_PERF
        if tr is not None and (time.perf_counter() - tr.created_at) > _PERF_SLOT_TTL_S:
            _ACTIVE_VOICE_PERF = None
            return None
        return tr


def take_active_voice_perf() -> TurnPerfTracker | None:
    global _ACTIVE_VOICE_PERF
    with _TURN_PERF_LOCK:
        tr = _ACTIVE_VOICE_PERF
        _ACTIVE_VOICE_PERF = None
        if tr is not None and (time.perf_counter() - tr.created_at) > _PERF_SLOT_TTL_S:
            return None
        return tr


def attach_pending_tts_perf(tracker: TurnPerfTracker | None) -> None:
    global _PENDING_TTS_PERF
    with _TURN_PERF_LOCK:
        _PENDING_TTS_PERF = tracker


def take_pending_tts_perf() -> TurnPerfTracker | None:
    global _PENDING_TTS_PERF
    with _TURN_PERF_LOCK:
        tr = _PENDING_TTS_PERF
        _PENDING_TTS_PERF = None
        if tr is not None and (time.perf_counter() - tr.created_at) > _PERF_SLOT_TTL_S:
            return None
        return tr


@dataclass(frozen=True)
class Window:
    id: str
    epoch: int
    expires: int
    device: str


@dataclass(frozen=True)
class ExampleWindow(Window):
    context: str
    generation: int
    version: int


@dataclass(frozen=True)
class Disagreement:
    small: str
    large: str


@dataclass(frozen=True)
class Readings:
    first: str
    alternatives: tuple[str,...]


@dataclass(frozen=True)
class Endpoint:
    text: str | Disagreement | Readings
    finished: float
    duration: float


_STRICT_ADDRESS_RE = re.compile(r"(?:скай ?н[еэ]т|skynet)(?:[ ,.!?:;—-]+(.*))?", re.I)
_ERGONOMIC_ADDRESS_RE = re.compile(
    r"(?:(?:с\s+)?(?:скай ?н[еэиі][тдк]|skynet|skynit)|с ?кай ?н[еэиі][тдк]|скон[еэ][тдк]|с ?кон[её]к|сай ?н[еэ]т)"
    r"(?:[ ,.!?:;…—–-]+(.*))?",
    re.I,
)


def address(text, *, ergonomic: bool = False):
    """Return None for a missing prefix, empty text for a standalone address."""
    rx = _ERGONOMIC_ADDRESS_RE if ergonomic else _STRICT_ADDRESS_RE
    m = rx.fullmatch(text.strip())
    return (m[1] or "").strip() if m else None


_INTERRUPTION_COMMANDS = frozenset({
    "замолчи",
    "замолча",
    "стоп",
    "хватит",
    "хватит говорить",
    "перестань говорить",
    "прекрати говорить",
})
_TRAILING_ADDRESS_INTERRUPTION_RE = re.compile(
    r"(.+?)[ ,.!?:;…—–-]+(?:скай ?н[еэ]т|skynet)[ ,.!?:;…—–-]*$",
    re.I,
)


def interruption(text):
    if not isinstance(text, str):
        return False
    raw = text.strip()
    if not raw:
        return False
    command = address(raw)
    if command is None:
        m = _TRAILING_ADDRESS_INTERRUPTION_RE.fullmatch(raw)
        if not m:
            return False
        command = (m.group(1) or "").strip()
    norm = " ".join(command.strip().strip(" .!?…,:;—–-").lower().replace("ё", "е").split())
    return norm in _INTERRUPTION_COMMANDS


def _sanitize_dictation_text_v2(text: str, *, max_chars: int = 256) -> str:
    """Replace non-printable characters/newlines with spaces and trim at word boundary to <= max_chars."""
    cleaned = "".join(ch if ch.isprintable() else " " for ch in text)
    cleaned = " ".join(cleaned.split()).strip()
    if len(cleaned) <= max_chars:
        return cleaned
    cut = cleaned[:max_chars]
    if len(cleaned) > max_chars and cleaned[max_chars] != " " and " " in cut:
        trimmed = cut.rsplit(" ", 1)[0].rstrip()
        if trimmed:
            return trimmed
    return cut.rstrip()


VOICE_APPROVE_PHRASES = frozenset({
    "да",
    "давай",
    "подтверждаю",
    "подтвердить",
    "принять",
    "выполняй",
    "выполни",
    "хорошо",
    "ладно",
    "закрой",
    "запускай",
    "yeah",
    "yep",
    "yes",
})
VOICE_RECYCLE_APPROVE_PHRASES = frozenset({
    "подтверждаю очистку",
    "подтверждаю удаление",
    "подтвердить очистку",
    "подтвердить удаление",
    "да подтверждаю очистку",
    "да подтвердить очистку",
    "да очисти корзину",
    "да очистить корзину",
    "очистить корзину",
    "очисти корзину",
})
VOICE_REJECT_PHRASES = frozenset({
    "нет",
    "отмена",
    "отменить",
    "не надо",
    "не нужно",
    "стоп",
    "отбой",
})
RECYCLE_VOICE_CONFIRM_HINT = "Для очистки корзины скажите «Подтверждаю очистку» или «Отмена»."

COMMAND_WINDOW_CLOSE_PHRASES = frozenset({
    "спасибо",
    "все",
    "достаточно",
    "хватит",
    "отбой",
    "все спасибо",
})
COMMAND_WINDOW_THANK_PHRASES = frozenset({
    "спасибо",
    "все спасибо",
})


def normalize_command_window_close(text: str) -> str | None:
    if type(text) is not str:
        return None
    body = address(text, ergonomic=True)
    raw = body if body is not None else text
    norm = " ".join(raw.lower().replace("ё", "е").strip(" .,!?;:—-«»\"'„“").split())
    if norm in COMMAND_WINDOW_THANK_PHRASES:
        return "thanks"
    if norm in COMMAND_WINDOW_CLOSE_PHRASES:
        return "close"
    return None


REMINDERS_SPEAK_TODAY_PHRASES = frozenset({
    "на сегодня",
    "сегодня",
    "сегодняшние",
    "только на сегодня",
    "только сегодня",
    "за сегодня",
    "today",
})
REMINDERS_SPEAK_ALL_PHRASES = frozenset({
    "все",
    "все напоминания",
    "озвучь все",
    "прочитай все",
    "читай все",
    "давай все",
    "all",
})
REMINDERS_SPEAK_NONE_PHRASES = frozenset({
    "не надо",
    "не нужно",
    "не озвучивать",
    "не озвучивай",
    "не читай",
    "отмена",
    "отменить",
    "нет",
    "ничего",
    "стоп",
    "отбой",
    "хватит",
    "спасибо",
    "none",
})


def normalize_reminders_speak_choice(text: str) -> str | None:
    if type(text) is not str:
        return None
    body = address(text, ergonomic=True)
    raw = body if body is not None else text
    norm = " ".join(raw.lower().replace("ё", "е").strip(" .,!?;:—-«»\"'„“").split())
    if norm in REMINDERS_SPEAK_TODAY_PHRASES:
        return "today"
    if norm in REMINDERS_SPEAK_ALL_PHRASES:
        return "all"
    if norm in REMINDERS_SPEAK_NONE_PHRASES:
        return "none"
    return None


VOICE_UPDATE_CHECK_PHRASES = frozenset({
    "проверь обновление",
    "проверь обновления",
    "проверить обновление",
    "проверить обновления",
    "есть ли обновление",
    "есть ли обновления",
    "обнови скайнет",
    "обнови помощник",
    "обнови программу",
    "обновись",
    "запусти обновление",
})
VOICE_UPDATE_APPROVE_PHRASES = frozenset({
    "да",
    "давай",
    "желаю",
    "обнови",
    "обновляй",
    "установи",
    "запускай",
    "запусти",
    "подтверждаю",
    "подтвердить",
    "хорошо",
    "yeah",
    "yep",
    "yes",
})


def _strip_politeness_and_address(text: str) -> str:
    body = address(text, ergonomic=True)
    raw = body if body is not None else text
    norm = " ".join(raw.lower().replace("ё", "е").strip(" .,!?;:—-«»\"'„“").split())
    parts = [p.strip(" .,!?;:—-«»\"'„“") for p in norm.split()]
    parts = [p for p in parts if p and p != "пожалуйста"]
    return " ".join(parts)


def normalize_voice_update_command(text: str) -> bool:
    if type(text) is not str:
        return False
    return _strip_politeness_and_address(text) in VOICE_UPDATE_CHECK_PHRASES


def normalize_voice_update_decision(text: str) -> str | None:
    if type(text) is not str:
        return None
    clean = _strip_politeness_and_address(text)
    if clean in VOICE_REJECT_PHRASES or clean == "reject":
        return "reject"
    if clean in VOICE_UPDATE_APPROVE_PHRASES or clean == "approve":
        return "approve"
    return None


SCENARIO_CLOSE_APPROVE_PHRASES = frozenset(
    VOICE_APPROVE_PHRASES
    | {
        "подтвердить сценарий",
        "подтверждаю сценарий",
        "выполнить сценарий",
        "выполни сценарий",
        "запустить сценарий",
        "запусти сценарий",
        "закрывай",
        "закрыть",
    }
)


def normalize_scenario_close_decision(text: str) -> str | None:
    if type(text) is not str:
        return None
    clean = _strip_politeness_and_address(text)
    if clean in VOICE_REJECT_PHRASES or clean == "reject":
        return "reject"
    if clean in SCENARIO_CLOSE_APPROVE_PHRASES or clean == "approve":
        return "approve"
    return None


OPEN_SCREENSHOTS_DIR_PHRASES = frozenset({
    "открой папку снимков",
    "открой папку скриншотов",
    "покажи папку снимков",
    "покажи папку скриншотов",
    "покажи снимки",
    "покажи скриншоты",
    "открой снимки",
    "открой скриншоты",
})
OPEN_RECORDINGS_DIR_PHRASES = frozenset({
    "открой папку записей",
    "покажи папку записей",
    "открой мои записи",
    "покажи мои записи",
})
TIME_QUERY_PHRASES = frozenset({
    "который час",
    "сколько времени",
    "сколько сейчас времени",
    "подскажи время",
    "скажи время",
    "текущее время",
    "скажи который час",
    "подскажи который час",
    "скажи сколько времени",
    "скажи сколько сейчас времени",
    "подскажи сколько времени",
    "назови время",
    "сколько время",
    "время скажи",
    "время подскажи",
})
DATE_QUERY_PHRASES = frozenset({
    "какая сегодня дата",
    "какое сегодня число",
    "какой сегодня день",
    "сегодняшняя дата",
    "назови дату",
    "скажи какая сегодня дата",
    "скажи какое сегодня число",
    "скажи какой сегодня день",
    "подскажи какая сегодня дата",
    "подскажи какое сегодня число",
    "подскажи дату",
    "скажи дату",
    "число сегодня какое",
    "какое число",
    "какая дата",
})
_RU_WEEKDAYS = (
    "понедельник",
    "вторник",
    "среда",
    "четверг",
    "пятница",
    "суббота",
    "воскресенье",
)
_RU_MONTHS_GEN = (
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)


def normalize_open_folder_shortcut(text: str) -> str | None:
    if type(text) is not str:
        return None
    clean = _strip_politeness_and_address(text)
    if clean in OPEN_SCREENSHOTS_DIR_PHRASES:
        return "screenshots"
    if clean in OPEN_RECORDINGS_DIR_PHRASES:
        return "recordings"
    return None


def normalize_time_date_command(text: str) -> str | None:
    if type(text) is not str:
        return None
    clean = _strip_politeness_and_address(text)
    if clean in TIME_QUERY_PHRASES:
        return "time"
    if clean in DATE_QUERY_PHRASES:
        return "date"
    return None


def format_local_time_date(kind: str, *, now: float | None = None) -> str:
    from datetime import datetime
    dt = datetime.fromtimestamp(now) if now is not None else datetime.now()
    if kind == "time":
        return f"Сейчас {dt.hour:02d}:{dt.minute:02d}."
    if kind == "date":
        wd = _RU_WEEKDAYS[dt.weekday()]
        mon = _RU_MONTHS_GEN[dt.month - 1]
        return f"Сегодня {wd}, {dt.day} {mon} {dt.year} года."
    raise ValueError("clock_kind")


_CHAIN_MAX_STEPS = 5
_STRONG_CHAIN_SEP_RE = re.compile(
    r"(?:\s*;\s*|(?:,\s*|\s+)(?:(?:а|и)\s+(?:потом|затем|после\s+этого|после\s+чего|дальше|далее)|а\s+также|после\s+этого|после\s+чего|затем|потом|дальше|далее)(?:,\s*|\s+))",
    re.I,
)
_AND_CHAIN_SEP_RE = re.compile(r"(?:,\s*|\s+)и\s+", re.I)
_SPACE_CHAIN_SEP_RE = re.compile(r"(?:,\s*|\s+)")
_CHAIN_COMMAND_HEADS = frozenset({
    "открой", "запусти", "закрой", "включи", "включай", "выключи", "отключи",
    "покажи", "найди", "поищи", "ищи", "поиск", "погугли", "загугли",
    "напиши", "напечатай", "введи", "поставь", "установи", "выставь", "заведи",
    "сделай", "увеличь", "добавь", "прибавь", "подними", "уменьши", "убавь",
    "понизь", "снизь", "верни", "восстанови", "разблокируй", "заглуши", "убери",
    "переключи", "продолжи", "возобнови", "воспроизведи", "играй", "останови",
    "остановись", "приостанови", "тормозни", "пропусти", "скипни", "повтори",
    "начни", "начинай", "закончи", "заверши", "прекрати", "выйди", "перейди",
    "нажми", "вставь", "сотри", "удали", "стереть", "отмени", "сними",
    "напомни", "создай", "проверь", "проверить", "обнови", "обновись",
    "сохрани", "запиши", "записывай", "заблокируй", "очисти",
    "перезапусти", "перезапустись", "перезагрузи", "перезагрузись",
    "скажи", "расскажи", "подскажи", "назови", "определи",
    "привет", "здравствуй", "добрый", "алло", "ты",
    "громче", "тише", "громкость", "звук", "пауза", "музыку", "песню", "трек",
    "видео", "ролик", "следующий", "следующая", "следующее",
    "предыдущий", "предыдущая", "предыдущее", "прошлый", "прошлая", "прошлое",
    "назад", "с", "таймер", "статус", "состояние", "диагностика", "отчет",
    "список", "мои", "напоминания", "погода", "какая", "какое", "какой",
    "какие", "что", "сколько", "который", "текущее", "сегодняшняя", "есть",
    "время", "число", "дата",
    "мой", "ip", "айпи", "ай", "скрин", "скриншот", "снимок", "активное",
    "режим", "новая", "перенос", "ввод", "enter", "энтер", "таб", "tab",
    "стоп", "хватит", "замолчи", "ютуб", "youtube", "сейчас",
})


def _starts_with_command_head(text: str) -> bool:
    norm = " ".join(text.lower().replace("ё", "е").strip(" .,!?;:—-«»\"'„“").split())
    norm = re.sub(r"^пожалуйста[, ]+", "", norm)
    if not norm:
        return False
    first = norm.split(" ", 1)[0].strip(" .,!?;:—-«»\"'„“")
    return first in _CHAIN_COMMAND_HEADS


def is_ergonomic_shell_command(text: str) -> bool:
    return bool(
        normalize_voice_update_command(text)
        or normalize_open_folder_shortcut(text) is not None
        or normalize_time_date_command(text) is not None
    )


_INCOMPLETE_IF_EMPTY_SKILLS = frozenset({
    "OPEN_APP", "CLOSE_APP", "OPEN_FOLDER", "OPEN_URL", "OPEN_SETTINGS", "SET_VOLUME", "ASK_PROVIDER",
})


def _classify_chain_step_ex(seg: str, *, now=None) -> tuple[bool, bool, bool]:
    """Return (is_valid_step, is_free_text_argument_command, is_complete_closed_command)."""
    clean = seg.strip().rstrip(",;").strip()
    if not clean or len(clean) > 256 or not clean.isprintable():
        return (False, False, False)
    if is_ergonomic_shell_command(clean):
        return (True, False, True)
    from .language import parse
    intent = parse(clean, now)
    if intent.skill == "DENY":
        return (False, False, False)
    if intent.skill in ("APPEND_DRAFT", "SEARCH_WEB", "SEARCH_YOUTUBE", "CREATE_REMINDER"):
        return (True, True, False)
    if intent.skill in ("LIST_REMINDERS", "CANCEL_REMINDER") and bool(getattr(intent.value, "phrase", "")):
        return (True, True, False)
    complete = True
    if intent.lookup or intent.skill == "ASK_PROVIDER":
        complete = False
    elif intent.skill in _INCOMPLETE_IF_EMPTY_SKILLS and not intent.value:
        complete = False
    elif intent.skill == "SET_TIMER":
        from .kernel.language import parse as kparse
        complete = bool(intent.value and kparse(intent.value).act == "set")
    return (True, False, complete)


def _classify_chain_step(seg: str, *, now=None) -> tuple[bool, bool]:
    """Return (is_valid_step, is_free_text_argument_command)."""
    ok, is_free, _ = _classify_chain_step_ex(seg, now=now)
    return (ok, is_free)


def split_ergonomic_command_chain(text: str, *, now=None, max_steps: int = _CHAIN_MAX_STEPS) -> list[str]:
    """Split a multi-command ergonomic Russian utterance into 2..5 validated standalone commands.

    Returns a single-element list [cleaned] for single commands, invalid splits, or chains exceeding max_steps.
    """
    if type(text) is not str or not text.isprintable():
        return []
    raw = " ".join(text.split()).strip()
    if not raw or len(raw) > 512:
        return []
    body = address(raw, ergonomic=True)
    if body == "":
        return [raw]
    cleaned = body.strip() if body is not None else raw
    if not cleaned:
        return []

    # kind: 2 = strong connector, 1 = weak conjunction «и», 0 = punctuationless boundary after closed command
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
        if _starts_with_command_head(cleaned[me:]):
            space_spans.append((ms, me, 0))

    candidates = sorted(explicit_spans + space_spans[:28], key=lambda item: item[0])
    if not candidates:
        return [cleaned]

    step_cache: dict[str, tuple[bool, bool, bool]] = {}

    def classify(segment: str) -> tuple[bool, bool, bool]:
        res = step_cache.get(segment)
        if res is None:
            res = _classify_chain_step_ex(segment, now=now)
            step_cache[segment] = res
        return res

    memo: dict[tuple[int, int], list[str] | None] = {}
    hard_cap = max(max_steps + 2, 8)

    def solve(pos: int, depth: int) -> list[str] | None:
        key = (pos, depth)
        if key in memo:
            return memo[key]
        rem = cleaned[pos:].strip().rstrip(",;").strip()
        if not rem:
            memo[key] = None
            return None
        rem_ok, _, _ = classify(rem)
        best: list[str] | None = None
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
                if not right_raw or not _starts_with_command_head(right_raw):
                    continue
                left_ok, left_free, left_complete = classify(left)
                if not left_ok:
                    continue
                if sep_kind == 1 and left_free:
                    continue
                if sep_kind == 0 and (left_free or not left_complete):
                    continue
                tail = solve(sep_end, depth + 1)
                if tail is not None:
                    cand = [left, *tail]
                    if best is None or len(cand) > len(best):
                        best = cand
        if best is not None:
            memo[key] = best
            return best
        memo[key] = [rem] if rem_ok else None
        return memo[key]

    result = solve(0, 0)
    if result is not None and 2 <= len(result) <= max_steps:
        return result
    return [cleaned]


def diagnose_ergonomic_chain_failure(text: str, *, now=None) -> str | None:
    """When text contains chain connectors but did not split into 2..5 steps, return human-readable Russian diagnosis."""
    if type(text) is not str:
        return None
    raw = " ".join(text.split()).strip()
    if not raw:
        return None
    body = address(raw, ergonomic=True)
    cleaned = body.strip() if body is not None else raw
    if not cleaned:
        return None
    strong_spans = [(m.start(), m.end(), True, m.group(0).strip()) for m in _STRONG_CHAIN_SEP_RE.finditer(cleaned)]
    weak_spans = []
    for m in _AND_CHAIN_SEP_RE.finditer(cleaned):
        ms, me = m.start(), m.end()
        if any(not (me <= ss or ms >= se) for ss, se, _, _ in strong_spans):
            continue
        weak_spans.append((ms, me, False, m.group(0).strip()))
    seps = sorted(strong_spans + weak_spans, key=lambda item: item[0])
    if not seps:
        return None
    parts: list[tuple[str, bool | None, str]] = []
    cursor = 0
    for s_start, s_end, is_strong, sep_txt in seps:
        seg = cleaned[cursor:s_start].strip().rstrip(",;").strip()
        parts.append((seg, is_strong, sep_txt))
        cursor = s_end
    parts.append((cleaned[cursor:].strip().rstrip(",;").strip(), None, ""))
    if len(parts) > _CHAIN_MAX_STEPS:
        return f"превышен лимит {_CHAIN_MAX_STEPS} шагов (найдено {len(parts)} сегментов по связкам)"
    for idx, (seg, next_strong, sep_txt) in enumerate(parts, 1):
        if not seg:
            return f"пустой сегмент #{idx} около связки «{sep_txt}»"
        ok, is_free, _ = _classify_chain_step_ex(seg, now=now)
        if not ok:
            return f"сегмент #{idx} «{seg}» не прошёл проверку команды (DENY)"
        if next_strong is False and is_free:
            return f"связка «и» защищена внутри свободного текста команды «{seg}»"
        if idx > 1 and not _starts_with_command_head(seg):
            return f"сегмент #{idx} «{seg}» не начинается с известного слова команды"
    return "комбинация сегментов не прошла полную валидацию цепочки"


def normalize_voice_decision(text: str, *, skill: str = "") -> str | None:
    if type(text) is not str:
        return None
    body = address(text, ergonomic=True)
    raw = body if body is not None else text
    norm = " ".join(raw.lower().replace("ё", "е").strip(" .,!?;:—-«»\"'„“").split())
    if norm in VOICE_REJECT_PHRASES:
        return "reject"
    if str(skill or "") == "EMPTY_RECYCLE_BIN":
        if norm in VOICE_RECYCLE_APPROVE_PHRASES:
            return "approve"
        return None
    if norm in VOICE_APPROVE_PHRASES:
        return "approve"
    return None


def pcm(data):
    check(type(data) is bytes and 44<=len(data)<=400000,"wav_size")
    with wave.open(BytesIO(data),"rb") as wav:
        check(wav.getnchannels()==1 and wav.getframerate()==16000 and wav.getsampwidth()==2
              and wav.getcomptype()=="NONE" and 1600<=wav.getnframes()<=160000,"wav_format")
        samples = wav.readframes(wav.getnframes())
        check(len(samples)==2*wav.getnframes(),"truncated")
        return samples


def correction(first,options,addressed):
    """One editable reading. Never invent text or rank a winner across meanings."""
    from difflib import SequenceMatcher
    from .language import parse,normalize
    from .targets import ITEM
    from .search import protected

    if type(options) is not tuple or not 1<=len(options)<=8:
        return None
    blocked = r"\b(?:не|нет|ни|нельзя|без|и|или|либо|если|вместо|отмен\w*|пример|цитата|сказа\w*|потом|давай|но|только|хватит|стоп|передумал\w*)\b"
    def safe(s):
        return bool(re.fullmatch("[а-я -]{2,96}",s) and not re.search(blocked,s))
    raw = normalize(first)
    if not safe(raw) or parse(raw).skill!="DENY":
        return None
    found = {}
    for value in options:
        if type(value) is not str or len(value)>120 or not value.isprintable():
            return None
        prefix = address(value)
        if addressed!=(prefix is not None) or prefix=="":
            return None
        text = normalize(prefix or value)
        if not safe(text) or protected(text):
            return None
        intent = parse(text)
        if intent.skill!="DENY":
            found.setdefault(intent,text)
    if len(found)!=1:
        return None
    (intent,text), = found.items()
    music_skills = {"MUSIC_PLAY","MUSIC_PAUSE","MUSIC_NEXT","MUSIC_PREV","MUSIC_RESTART"}
    if intent.lookup or not (
            intent.skill in {"OPEN_APP","OPEN_FOLDER","OPEN_SETTINGS","OPEN_URL"} and intent.value in ITEM
            or intent.skill in music_skills and intent.value in ("","browser")
            or intent.skill in {"SHOW_IP","SYSTEM_STATUS","GREET","VOLUME_UP","VOLUME_DOWN","MUTE","UNMUTE"}):
        return None
    # Keep the first word and require close agreement on the entire phrase.
    if (raw.split()[0]!=text.split()[0] or len(raw.split())<2
            or SequenceMatcher(None,raw,text,autojunk=False).ratio()<.85):
        return None
    if intent.skill=="SHOW_IP":
        scope = r"\b(?:внешн|публичн|наружн|локальн|внутренн)"
        if re.findall(scope,raw)!=re.findall(scope,text):
            return None
    else:
        if intent.skill in music_skills:
            browser_cue = r"\b(?:видео\w*|ролик\w*|браузер\w*|ютуб\w*)"
            music_cue = r"\b(?:музык\w*|трек\w*|песн\w*|песен\w*|композиц\w*)"
            raw_browser = bool(re.search(browser_cue,raw))
            raw_music = bool(re.search(music_cue,raw))
            if intent.value=="browser" and (not raw_browser or raw_music):
                return None
            if intent.value=="" and raw_browser:
                return None
        if raw.split()[-1]!=text.split()[-1]:
            return None
    return text,intent.skill


def _read_live_volume_for_nlu(text: str) -> int | None:
    """Read current Windows master volume (0..100) lazily ONLY for relative volume commands."""
    from .nlu.morphology import needs_current_volume

    if not needs_current_volume(text):
        return None
    try:
        from . import win32 as _win32

        _, info = _win32.volume()
        lvl = float(info[1])
        if 0.0 <= lvl <= 1.0:
            return max(0, min(100, round(lvl * 100.0)))
    except Exception:
        return None
    return None


class Voice:
    def __init__(self,host):
        self.host = host
        self.window = self.preview = self.edit = None
        self.output = None
        self.device = "lab"
        self.awaiting = None
        self.sample = None
        self.require_address = self.field_input = False
        self.listener = None

    def _detach(self):
        self.window = self.preview = self.output = self.listener = self.sample = self.edit = None
        self.awaiting = None

    def discard_preview(self, uid: str | None = None) -> bool:
        with self.host.lock:
            if self.preview is not None and (uid is None or self.preview[0] == uid):
                self.preview = None
                return True
            return False

    def _ergonomic_decision_pending(self, now=None) -> bool:
        if self.host.closed or getattr(self.host, "policy", "strict_lab") != "ergonomic":
            return False
        p = self.host.pending
        if not p or p[2] not in ("windows", "action", "replace"):
            return False
        return p[1] > (self.host.ready() if now is None else now)

    def _ergonomic_pending_skill(self) -> str:
        p = self.host.pending
        if not p or len(p) < 4:
            return ""
        kind, payload = p[2], p[3]
        if kind == "replace":
            return "SET_TIMER"
        if kind in ("windows", "action") and isinstance(payload, tuple) and len(payload) >= 2:
            return str(getattr(payload[1], "skill", "") or "")
        return ""

    def reset(self,device=None):
        with self.host.lock:
            self._detach()
            self.device = device or self.device
            self.host.cancel()

    def enter_text(self):
        """Revoke every audio ticket. Only Host can consume the original question."""
        with self.host.lock:
            self._detach()
            pending = self.host.pending
            if pending and pending[2] in QUESTIONS:
                # Bind even a late answer so it cannot become a fresh command.
                return pending[0]
            self.host.cancel()
            return ""

    def begin_sample(self,*,example=False):
        """The lesson microphone has no route to receive(), accept_local() or submit()."""
        with self.host.lock:
            check(not self.output and not self.host.dictating(),"sample_busy")
            if example:
                check(not self.host.pending and not self.host.blocked("START_LEARNING"),"example_busy")
            self.reset()
            fields = (token(),self.host.epoch,self.host.ready()+12,self.device)
            self.sample = (ExampleWindow(*fields,self.host.context,self.host.platform.generation,self.host.profile.version)
                           if example else Window(*fields))
            return self.sample.id

    def finish_sample(self,uid,text,*,example=False):
        with self.host.lock:
            w = self.sample
            if not w or w.id!=uid:
                return None
            self.sample = None
            ergo_policy = getattr(self.host, "policy", "strict_lab") == "ergonomic"
            if ergo_policy and type(text) is str and text.isprintable():
                text = " ".join(re.sub(r"[.,!?;:…—–\-«»\"'„“]+", " ", text).split())
            if (self.host.closed or example!=isinstance(w,ExampleWindow) or self.host.dictating()
                    or self.output or w.epoch!=self.host.epoch or self.host.ready()>=w.expires or
                    w.device!=self.device or type(text) is not str or not text.isprintable()
                    or not 1<=len(text)<=120):
                return None
            if example:
                from .examples import Example
                from .knowledge import phrase_key
                if (w.context!=self.host.context or w.generation!=self.host.platform.generation
                        or w.version!=self.host.profile.version):
                    return None
                return self.host._voice_example(Example(uid,w.context,phrase_key(text)))
            return text.strip() or None

    def speaking(self,ack=False):
        with self.host.lock:
            pending = self.host.pending
            if (pending and pending[2] in QUESTIONS) or (ack and self.awaiting) or self._ergonomic_decision_pending():
                self.window = self.preview = self.edit = None
            else:
                self.reset()
            self.listener = self.sample = self.edit = None
            self.output = token()
            return self.output

    def finished(self,uid):
        with self.host.lock:
            if self.output==uid:
                self.output = None

    def open(self,wake=False):
        with self.host.lock:
            check(not self.output,"echo")
            self.listener = self.sample = self.edit = None
            now = self.host.ready()
            follow,self.awaiting = self.awaiting,None
            active = bool(wake and follow and follow[0]==self.host.epoch and follow[1]>now)
            p = self.host.pending
            answer = bool(p and p[2] in QUESTIONS and p[1]>now)
            decision = self._ergonomic_decision_pending(now)
            if answer or active or decision:
                self.window = self.preview = self.edit = None
            else:
                self.reset()
            self.binding = self.host.platform.generation
            self.field_input = self.host.dictating()
            self.require_address = wake and not (active or answer or self.host.dictating())
            if getattr(self.host, "policy", "strict_lab") == "ergonomic":
                span = 28 if self.field_input else 22
            else:
                span = 12
            expires = min(now+span,follow[1]) if active else now+span
            if answer or decision:
                expires = min(expires,p[1])
            self.window = Window(token(),self.host.epoch,expires,self.device)
            return self.window

    def arm(self):
        """Long idle time grants no command window. Consume this ticket at one endpoint."""
        with self.host.lock:
            self.host.ready()
            decision = self._ergonomic_decision_pending()
            check(not self.output and (not self.host.pending or decision) and not self.awaiting
                  and not self.host.dictating(),"standby_busy")
            if decision:
                self._detach()
            else:
                self.reset()
            uid = token()
            self.listener = (uid,self.host.epoch,self.host.platform.generation,self.device,time.monotonic())
            return uid

    def endpoint(self,uid,result):
        with self.host.lock:
            ticket = self.listener
            if ticket is None or uid!=ticket[0]:
                if isinstance(result, Endpoint):
                    trace_log("[VOICE]", "отклонено в endpoint: неактивный или устаревший тикет слушателя (IGNORED)")
                return None
            self.listener = None
            decision = self._ergonomic_decision_pending()
            ergo_policy = getattr(self.host, "policy", "strict_lab") == "ergonomic"
            max_dur = 18.0 if ergo_policy else 9.0
            fresh_limit = 4.0 if ergo_policy else 1.0
            if not isinstance(result,Endpoint):
                if result is not None:
                    trace_log("[VOICE]", f"отклонено в endpoint: неожиданный тип результата {type(result).__name__} (IGNORED)")
                return None
            now_m = time.monotonic()
            age_s = now_m - result.finished
            reject_reason = None
            if self.output:
                reject_reason = "активно озвучивание (echo)"
            elif self.host.pending and not decision:
                reject_reason = "есть незакрытое ожидание в Host"
            elif self.awaiting:
                reject_reason = "уже открыто окно пробуждения"
            elif self.host.epoch != ticket[1]:
                reject_reason = f"не совпал epoch ({ticket[1]} != {self.host.epoch})"
            elif self.host.platform.generation != ticket[2]:
                reject_reason = "сменилось поколение платформы"
            elif self.device != ticket[3]:
                reject_reason = "сменилось устройство микрофона"
            elif self.host.dictating():
                reject_reason = "активен режим диктовки"
            elif not 0 < result.duration <= max_dur:
                reject_reason = f"длительность речи {result.duration:.2f} с вне лимита {max_dur:.1f} с"
            elif result.finished < ticket[4]:
                reject_reason = "метка окончания фразы раньше старта слушателя"
            elif not 0 <= age_s < fresh_limit:
                reject_reason = f"истекло окно доставки endpoint ({age_s:.2f} с >= {fresh_limit:.1f} с)"
            if reject_reason is not None:
                raw_txt = (
                    result.text.first if isinstance(result.text, Readings)
                    else result.text.small if isinstance(result.text, Disagreement)
                    else str(result.text)
                )
                trace_log("[VOICE]", f"отклонено в endpoint «{raw_txt[:100]}» — причина: {reject_reason} (IGNORED)")
                return None
            window = self.open(wake=True)
            return self.receive(window.id,result.text,final=True)

    def receive(self,uid,text,*,final,variants=()):
        t_nlu0 = time.perf_counter()
        result = self._receive_impl(uid,text,final=final,variants=variants)
        nlu_ms = (time.perf_counter() - t_nlu0) * 1000.0
        if result is None:
            take_active_voice_perf()
        elif isinstance(result, dict):
            st = str(result.get("status") or "")
            if st in ("DRAFT", "CORRECTION", "DISAGREEMENT", "DECISION_IGNORED"):
                take_active_voice_perf()
            else:
                perf = peek_active_voice_perf()
                if perf is None:
                    perf = TurnPerfTracker(source="voice")
                    set_active_voice_perf(perf)
                cmd_txt = str(result.get("text") or "").strip()
                if not cmd_txt and st == "WAKE":
                    cmd_txt = "Скайнет"
                perf.set_nlu(nlu_ms, command=cmd_txt)
        return result

    def _receive_impl(self,uid,text,*,final,variants=()):
        with self.host.lock:
            w = self.window
            if not w or w.id!=uid or self.output or final is not True:
                if isinstance(text, str) and text.strip():
                    reason = "активно озвучивание (echo)" if self.output else "неактивное окно ввода или нефинальный результат"
                    trace_log("[VOICE]", f"отклонено в receive «{text[:100]}» — причина: {reason} (IGNORED)")
                return None
            self.window = None
            readings = text if isinstance(text,Readings) else None
            if readings:
                text = readings.first
            pair = text if isinstance(text,Disagreement) else None
            if pair:
                text = pair.small
            ergo_policy = getattr(self.host, "policy", "strict_lab") == "ergonomic"
            if ergo_policy and self.host.dictating() and type(text) is str and not pair and not readings and not variants:
                if not text.isprintable() or len(text) > 256:
                    text = _sanitize_dictation_text_v2(text, max_chars=256)
            max_len = 384 if ergo_policy else 256
            if (self.host.epoch!=w.epoch or self.host.ready()>=w.expires or w.device!=self.device
                    or type(text) is not str or len(text)>max_len or not text.isprintable()
                    or len(variants)>5 or any(v!=text for v in variants)
                    or not text.strip()):
                if type(text) is str and text.strip():
                    if self.host.epoch != w.epoch:
                        r_txt = f"не совпал epoch ({w.epoch} != {self.host.epoch})"
                    elif self.host.ready() >= w.expires:
                        r_txt = "истёк срок окна ввода"
                    elif w.device != self.device:
                        r_txt = "сменилось устройство микрофона"
                    elif len(text) > max_len:
                        r_txt = f"длина фразы {len(text)} > лимита {max_len}"
                    else:
                        r_txt = "некорректные символы или варианты расшифровки"
                    trace_log("[VOICE]", f"отклонено в receive «{text[:100]}» — причина: {r_txt} (IGNORED)")
                return None
            if pair:
                # A disagreement can only fill an editable draft after a local click.
                if (self.binding!=self.host.platform.generation or self.host.pending
                        or self.host.dictating() or type(pair.large) is not str or not pair.large.isprintable()
                        or not 1<=len(pair.large)<=256 or pair.large==text):
                    trace_log("[VOICE]", f"отклонено расхождение моделей для «{text[:80]}» (IGNORED)")
                    return None
                first,second = address(text, ergonomic=ergo_policy),address(pair.large, ergonomic=ergo_policy)
                if self.require_address and (not first or not second):
                    trace_log("[VOICE]", f"отклонено расхождение моделей «{text[:80]}» — нет обращения «Скайнет» (IGNORED)")
                    return None
                if (first is None)!=(second is None) or first=="" or second=="":
                    trace_log("[VOICE]", f"отклонено расхождение моделей «{text[:80]}» — несовпадение обращения (IGNORED)")
                    return None
                trace_log("[VOICE]", f"расхождение моделей: «{first or text}» / «{second or pair.large}» (DISAGREEMENT)")
                return dict(status="DISAGREEMENT",text=first or text,suggestion=second or pair.large)
            reply = ""
            from .language import interpret_request
            from .search import protected
            p = self.host.pending
            if self.binding!=self.host.platform.generation or self.field_input!=self.host.dictating():
                trace_log("[VOICE]", f"отклонено в receive «{text[:100]}» — причина: сменилось поколение платформы или режим диктовки (IGNORED)")
                return None
            prefix = address(text, ergonomic=ergo_policy)
            if self.require_address and prefix is None:
                trace_log("[VOICE]", f"отклонено в receive «{text[:100]}» — причина: требуется стартовое обращение «Скайнет» (IGNORED)")
                return None
            if self._ergonomic_decision_pending():
                spoken = prefix if prefix else text
                pending_skill = self._ergonomic_pending_skill()
                dec_action = normalize_voice_decision(spoken, skill=pending_skill)
                if dec_action in ("approve", "reject"):
                    event = self.host.event(spoken, "", uid=w.id)
                    self.preview = (token(), w, event, None)
                    trace_log("[VOICE]", f"голосовое решение для {pending_skill}: «{spoken}» -> {dec_action}")
                    return dict(
                        text=spoken,
                        review=self.preview[0],
                        decision_voice=dec_action,
                        decision_skill=pending_skill,
                    )
                trace_log("[VOICE]", f"голосовое решение не распознано для {pending_skill}: «{spoken}» (DECISION_IGNORED)")
                return dict(status="DECISION_IGNORED", text=spoken, decision_skill=pending_skill)
            if readings and (p or self.host.dictating() or prefix=="" or
                             interpret_request(prefix or text,self.host.ready()).skill!="DENY"):
                trace_log("[VOICE]", f"отклонено Readings для «{text[:100]}» — контекст изменился или фраза уже распознана (IGNORED)")
                return None
            if prefix=="":
                if p:
                    trace_log("[VOICE]", "отклонено одиночное обращение «Скайнет» при активном вопросе (IGNORED)")
                    return None
                self.awaiting = (w.epoch,self.host.ready()+15)
                trace_log("[VOICE]", "пробуждение по обращению «Скайнет» (WAKE)")
                return dict(status="WAKE")
            raw_before_wake = text
            had_wake_prefix = bool(prefix)
            if prefix:
                text = prefix
            original_spoken_text = text
            effective_text = text
            nlu_cmd = None
            now_ts = self.host.ready()
            if ergo_policy and self.host.dictating() and not p:
                from .language import dictated as _dictated_cmd
                from .nlu.stt_local_v2 import _DICTATION_LITERAL_LEAD_RE, normalize_dictation_control_v2

                is_literal_lead = bool(
                    _DICTATION_LITERAL_LEAD_RE.match(" ".join(raw_before_wake.split()).strip())
                )
                sanitized = _sanitize_dictation_text_v2(text, max_chars=256)
                ctrl_cmd = (
                    None
                    if is_literal_lead
                    else normalize_dictation_control_v2(sanitized, had_wake_prefix=had_wake_prefix)
                )
                bare = ctrl_cmd or sanitized.strip().strip(".,!?;:—–-«»\"'„“").lower().replace("ё", "е")
                if not is_literal_lead and bare and _dictated_cmd(bare).skill != "APPEND_DRAFT":
                    text = bare
                    effective_text = bare
                elif had_wake_prefix and not is_literal_lead:
                    trace_log(
                        "[VOICE]",
                        f"нераспознанная или отменённая адресная команда в диктовке: «{sanitized}» — вставка текста подавлена (IGNORED)",
                    )
                    return None
                else:
                    text = sanitized
                    original_spoken_text = sanitized
                    effective_text = sanitized
            if ergo_policy and not p and not self.host.dictating():
                from .nlu import (
                    CONTEXT_TRACE_TAG,
                    SCENARIO_TRACE_TAG,
                    canonicalize_ergonomic_command,
                    format_context_trace_v2,
                    format_scenario_trace_v2,
                    load_scenarios_v2,
                    match_personal_scenario_v2,
                    normalize_stt_command_text_v2,
                    resolve_contextual_followup_v2,
                    split_ergonomic_chain_v2,
                )

                cmd_text = normalize_stt_command_text_v2(text) or text
                text = cmd_text
                effective_text = cmd_text
                cur_vol = _read_live_volume_for_nlu(cmd_text)

                # 1. Personal voice scenarios (macros 2..10 steps) stored in runtime-foundation-*
                scenarios = load_scenarios_v2(self.host.profile.path)
                matched_sc = match_personal_scenario_v2(
                    cmd_text, scenarios, active_context=self.host.context
                )
                if matched_sc is not None:
                    trace_log(SCENARIO_TRACE_TAG, format_scenario_trace_v2(original_spoken_text, matched_sc))
                    return dict(
                        status="VOICE_COMMAND_CHAIN",
                        steps=list(matched_sc.steps),
                        raw_steps=list(matched_sc.steps),
                        skipped=[],
                        total_segments=len(matched_sc.steps),
                        stopped_before_focus_step=False,
                        segments=[],
                        text=original_spoken_text,
                        scenario_title=matched_sc.title,
                        scenario_id=matched_sc.id,
                    )

                # 2. Short-term 60-second dialogue context follow-ups (anaphora, ellipsis, corrections)
                dlg_ctx = getattr(self.host, "dialogue_context", None)
                ctx_snap = dlg_ctx.snapshot(now=now_ts) if dlg_ctx is not None else None
                ctx_cmd = (
                    resolve_contextual_followup_v2(
                        cmd_text, dlg_ctx, now=now_ts, current_volume=cur_vol
                    )
                    if ctx_snap is not None
                    else None
                )
                if ctx_cmd is not None and ctx_cmd.ok:
                    trace_log(
                        CONTEXT_TRACE_TAG,
                        format_context_trace_v2(
                            original_spoken_text, ctx_cmd, ctx_snap.last_skill, ctx_snap.age_s
                        ),
                    )
                    if ctx_cmd.kind == "shell":
                        if ctx_cmd.shell_kind == "update_check":
                            return dict(status="VOICE_UPDATE_CHECK", text=original_spoken_text)
                        if ctx_cmd.shell_kind in ("folder", "clock", "devtunnel", "help_drawer", "memory_screen"):
                            return dict(
                                status="VOICE_SHELL_COMMAND",
                                kind=ctx_cmd.shell_kind,
                                target=ctx_cmd.shell_target,
                                text=original_spoken_text,
                            )
                    elif ctx_cmd.kind == "intent":
                        effective_text = ctx_cmd.canonical_text
                        nlu_cmd = ctx_cmd
                else:
                    chain_v2 = split_ergonomic_chain_v2(cmd_text, now=now_ts, current_volume=cur_vol)
                    if chain_v2.is_chain:
                        return dict(
                            status="VOICE_COMMAND_CHAIN",
                            steps=[step.canonical_text for step in chain_v2.executable_steps],
                            raw_steps=[step.raw_text for step in chain_v2.executable_steps],
                            skipped=list(chain_v2.skipped_segments),
                            total_segments=chain_v2.total_segments,
                            stopped_before_focus_step=chain_v2.stopped_before_focus_step,
                            segments=[
                                (
                                    seg.index,
                                    seg.raw_text,
                                    seg.recognized,
                                    seg.command.canonical_text,
                                    seg.command.label,
                                    seg.blocked_after_unknown,
                                )
                                for seg in chain_v2.segments
                            ],
                            text=original_spoken_text,
                        )
                    if len(cmd_text) > 256:
                        trace_log("[VOICE]", f"отклонено в receive «{cmd_text[:100]}…» — длина {len(cmd_text)} > 256 для одиночной команды (IGNORED)")
                        return None
                    nlu_cmd = canonicalize_ergonomic_command(cmd_text, now=now_ts, current_volume=cur_vol)
                    if nlu_cmd.kind == "shell":
                        if nlu_cmd.transformed:
                            if nlu_cmd.reason == "nlu_v2_model":
                                trace_log(
                                    "[NLU v2 · МОДЕЛЬ]",
                                    f"«{original_spoken_text}» -> класс {nlu_cmd.model_label} "
                                    f"(conf={nlu_cmd.model_conf:.2f}, margin={nlu_cmd.model_margin:.2f}) "
                                    f"-> канон «{nlu_cmd.canonical_text}» -> {nlu_cmd.label}",
                                )
                            else:
                                tag = "[NLU v2 · VOSK-ЛЕЧЕНИЕ]" if nlu_cmd.healed else "[NLU v2]"
                                trace_log(tag, f"«{original_spoken_text}» -> канон «{nlu_cmd.canonical_text}» -> {nlu_cmd.label}")
                        if nlu_cmd.shell_kind == "update_check":
                            return dict(status="VOICE_UPDATE_CHECK", text=original_spoken_text)
                        if nlu_cmd.shell_kind in ("folder", "clock", "devtunnel", "help_drawer", "memory_screen"):
                            return dict(
                                status="VOICE_SHELL_COMMAND",
                                kind=nlu_cmd.shell_kind,
                                target=nlu_cmd.shell_target,
                                text=original_spoken_text,
                            )
                    elif nlu_cmd.kind == "intent":
                        effective_text = nlu_cmd.canonical_text
                        if nlu_cmd.transformed:
                            if nlu_cmd.reason == "nlu_v2_model":
                                trace_log(
                                    "[NLU v2 · МОДЕЛЬ]",
                                    f"«{original_spoken_text}» -> класс {nlu_cmd.model_label} "
                                    f"(conf={nlu_cmd.model_conf:.2f}, margin={nlu_cmd.model_margin:.2f}) "
                                    f"-> канон «{effective_text}» -> {nlu_cmd.label}",
                                )
                            else:
                                tag = "[NLU v2 · VOSK-ЛЕЧЕНИЕ]" if nlu_cmd.healed else "[NLU v2]"
                                trace_log(tag, f"«{original_spoken_text}» -> канон «{effective_text}» -> {nlu_cmd.label}")
            elif ergo_policy and p and p[2] in QUESTIONS and not self.host.dictating():
                from .nlu import normalize_stt_command_text_v2

                norm_ans = normalize_stt_command_text_v2(text) or text
                if len(norm_ans) > 256:
                    trace_log("[VOICE]", f"отклонено в receive «{norm_ans[:100]}…» — длина {len(norm_ans)} > 256 для ответа на вопрос (IGNORED)")
                    return None
                text = norm_ans
                effective_text = norm_ans
            elif len(text) > 256:
                trace_log("[VOICE]", f"отклонено в receive «{text[:100]}…» — длина {len(text)} > 256 (IGNORED)")
                return None
            command = None
            if p and p[2] in QUESTIONS:
                reply = p[0]
            elif not self.host.dictating():
                command = interpret_request(effective_text, now_ts)
                if ergo_policy and command.skill == "DENY":
                    from .nlu.app_atlas import parse_ergonomic_app_command

                    dyn_cmd = parse_ergonomic_app_command(effective_text)
                    if dyn_cmd is not None:
                        command = dyn_cmd
            if command and command.skill=="DENY":
                chain_diag = diagnose_ergonomic_chain_failure(text, now=now_ts) if ergo_policy else None
                if chain_diag:
                    trace_log("[NLU / ОЧЕРЕДЬ]", f"вход (voice): «{text}» -> цепочка не разбилась: {chain_diag}")
                if protected(text):
                    trace_log("[VOICE]", f"отклонено «{text[:100]}» — причина: защищённая фраза (DENY / IGNORED)")
                    return None
                evidence = self.host.personal(text)
                if ergo_policy and evidence.state=="missing":
                    punct_free = " ".join(re.sub(r"[.,!?;:…—–-]+", " ", text).split())
                    if punct_free and punct_free != text and not protected(punct_free):
                        evidence2 = self.host.personal(punct_free)
                        if evidence2.state != "missing":
                            evidence = evidence2
                            if evidence.state == "unique":
                                effective_text = punct_free
                if evidence.state!="unique":
                    if evidence.state=="missing":
                        if readings and ergo_policy and not p and not self.host.dictating():
                            from .nlu import resolve_vosk_readings_v2

                            healed_alt = resolve_vosk_readings_v2(
                                text,
                                readings.alternatives,
                                addressed=(prefix is not None),
                                now=now_ts,
                                current_volume=_read_live_volume_for_nlu(" ".join(readings.alternatives)),
                            )
                            if healed_alt is not None and not (
                                    healed_alt.kind == "intent" and self.host.blocked(healed_alt.skill)):
                                trace_log(
                                    "[NLU v2 · VOSK-ЛЕЧЕНИЕ]",
                                    f"«{original_spoken_text}» -> канон «{healed_alt.canonical_text}» -> {healed_alt.label}",
                                )
                                if healed_alt.kind == "shell":
                                    if healed_alt.shell_kind == "update_check":
                                        return dict(
                                            status="VOICE_UPDATE_CHECK",
                                            text=original_spoken_text,
                                        )
                                    return dict(
                                        status="VOICE_SHELL_COMMAND",
                                        kind=healed_alt.shell_kind,
                                        target=healed_alt.shell_target,
                                        text=original_spoken_text,
                                    )
                                effective_text = healed_alt.canonical_text
                                command = interpret_request(effective_text, now_ts)
                                if ergo_policy and command.skill == "DENY":
                                    from .nlu.app_atlas import parse_ergonomic_app_command

                                    dyn_cmd2 = parse_ergonomic_app_command(effective_text)
                                    if dyn_cmd2 is not None:
                                        command = dyn_cmd2
                        if command and command.skill=="DENY":
                            if readings:
                                alternative = correction(text,readings.alternatives,prefix is not None)
                                if alternative:
                                    phrase,skill = alternative
                                    if self.host.blocked(skill):
                                        trace_log("[VOICE]", f"отклонено исправление «{phrase}» — навык {skill} заблокирован (IGNORED)")
                                        return None
                                    self.edit = (token(),w,phrase,skill)
                                    trace_log("[VOICE]", f"предложено исправление: «{text}» -> «{phrase}» ({skill}, CORRECTION)")
                                    return dict(status="CORRECTION",text=text,suggestion=phrase,edit=self.edit[0])
                            suggestion = self.host.platform.language.draft(text)
                            if suggestion:
                                trace_log("[VOICE]", f"фраза не распознана NLU (DENY), черновик: «{text}» -> «{suggestion}» (DRAFT)")
                                return dict(status="DRAFT",suggestion=suggestion,text=text)
                            trace_log("[VOICE]", f"фраза не распознана NLU (DENY): «{text[:100]}» (IGNORED)")
                            return None
                    else:
                        trace_log("[VOICE]", f"фраза не распознана NLU (DENY): «{text[:100]}» (IGNORED)")
                        return None
            focus = None
            if (command and command.skill=="ACTIVE_WINDOW_INFO"
                    and "ACTIVE_WINDOW_INFO" in self.host.platform.reads):
                focus = self.host.platform.preview_focus()
            elif (command and command.skill=="CLOSE_ACTIVE_WINDOW" and command.value=="foreground"
                  and command.skill in self.host.platform.skills):
                focus = self.host.platform.preview_close()
            event = self.host.event(effective_text,reply,uid=w.id)
            if self.field_input:
                event = replace(event,expires=min(event.expires,w.expires))
            self.preview = (token(),w,event,focus)
            out_dict = dict(text=original_spoken_text,review=self.preview[0])
            if effective_text != original_spoken_text:
                out_dict["canonical_text"] = effective_text
            if had_wake_prefix:
                out_dict["had_wake_prefix"] = True
            return out_dict

    def take_correction(self,uid):
        """One local edit. This path cannot submit an event or confirm a pending action."""
        with self.host.lock:
            item,self.edit = self.edit,None
            if not item or item[0]!=uid:
                return None
            _,w,text,skill = item
            if (self.host.closed or self.output or self.host.pending or self.host.dictating()
                    or self.host.epoch!=w.epoch or self.host.ready()>=w.expires
                    or self.device!=w.device or self.binding!=self.host.platform.generation
                    or self.host.blocked(skill)):
                return None
            return text

    def _review(self,uid):
        item = self.preview
        if not item or item[0]!=uid or self.output or self.host.closed:
            return None
        _,w,event,_ = item
        if (self.host.epoch!=w.epoch or self.binding!=self.host.platform.generation
                or self.field_input!=self.host.dictating()
                or self.device!=w.device or self.host.ready()>=w.expires):
            return None
        if event.reply:
            p = self.host.pending
            if not p or p[0]!=event.reply or p[2] not in QUESTIONS:
                return None
        return event

    def inspect_review(self,uid):
        """Show the actual event. A reply is never copied into the command composer."""
        with self.host.lock:
            event = self._review(uid)
            if not event:
                return None
            if not event.reply:
                return event.text,None
            question = self.host.answer_slot(event.reply)
            if question:
                return event.text,question

    def stream_field(self, uid: str, seq: int, text: str) -> dict:
        """Stream an intermediate free-dictation preview strictly for the active dictation listen ticket."""
        with self.host.lock:
            w = self.window
            if (
                not w
                or type(uid) is not str
                or w.id != uid
                or self.output
                or not self.field_input
                or self.host.epoch != w.epoch
                or self.binding != self.host.platform.generation
                or self.device != w.device
                or self.host.ready() >= w.expires
            ):
                return dict(status="IGNORED", code="stale_window", erased=0, typed=0, committed="")
            return self.host.stream_dictation_preview(uid, seq, text)

    def rollback_stream_field(self, uid: str = "") -> dict:
        """Roll back any uncommitted live dictation preview through Host."""
        with self.host.lock:
            return self.host.rollback_dictation_preview(uid)

    def accept_field(self,uid,skill,value):
        """One local selection in the same dictation turn. No command fallback."""
        from .language import FIELD_ACTIONS,dictated
        with self.host.lock:
            # A late callback must not consume a newer transcript.
            if type(uid) is not str or not self.preview or self.preview[0]!=uid:
                return None
            event = self._review(uid)
            self.preview = None
            if (not event or not self.field_input or event.reply or self.host.pending
                    or dictated(event.text).skill not in FIELD_ACTIONS
                    or type(skill) is not str or skill not in FIELD_ACTIONS or type(value) is not str):
                return None
            if skill=="APPEND_DRAFT":
                if not value.isprintable() or not value.strip() or len(value)>256:
                    return None
                event = replace(event,text=value)
            elif value:
                return None
            return self.host.submit(event,field_action=skill)

    def accept_local(self,uid,*,answer=None):
        with self.host.lock:
            # A late callback must not consume a newer transcript.
            if type(uid) is not str or not self.preview or self.preview[0]!=uid:
                return None
            event = self._review(uid)
            focus = self.preview[3] if event else None
            self.preview = None
            if not event:
                return None
            if answer is not None:
                # The owner may change only the text of this same bounded reply.
                if (not event.reply or type(answer) is not str or not answer.isprintable()
                        or not answer.strip() or len(answer)>256):
                    return None
                event = replace(event,text=answer)
            return self.host.submit(event,focus=focus) if focus is not None else self.host.submit(event)
