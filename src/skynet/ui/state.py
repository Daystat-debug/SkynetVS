"""Pure UI state model for SkynetVS Desktop 3.1 (no Qt widget dependencies).

Separates presentation state from PySide6 widgets and Host/Console service calls.
VoiceState from skynet.indication is the single semantic source of truth for voice/mic.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
import re
import time

from skynet.indication import Core, Mic, VoiceState

_ACTION_VERB_PREFIXES: tuple[str, ...] = (
    "закрыть",
    "открыть",
    "сохранить",
    "отменить",
    "заменить",
    "удалить",
    "очистить",
    "передать",
    "запомнить",
    "перенести",
    "начать",
    "заблокировать",
    "завершить",
    "перезапустить",
)
_PENDING_JOURNAL_STATUSES: frozenset[str] = frozenset(
    {
        "Ожидание ответа",
        "Проверка обновлений",
        "Скачивание",
    }
)
_RAW_SECONDS_RE = re.compile(r"(?<!\d)(\d{2,6})\s*с(?![А-Яа-яЁёA-Za-z0-9_])")


def format_human_duration_ru(seconds: int | float) -> str:
    """Format seconds into concise Russian duration ('10 мин', '4 мин 30 с', '45 с')."""
    sec = max(0, int(round(float(seconds))))
    if sec < 60:
        return f"{sec} с"
    mins, rem_s = divmod(sec, 60)
    hrs, rem_m = divmod(mins, 60)
    parts: list[str] = []
    if hrs > 0:
        parts.append(f"{hrs} ч")
    if rem_m > 0:
        parts.append(f"{rem_m} мин")
    if rem_s > 0:
        parts.append(f"{rem_s} с")
    return " ".join(parts) if parts else "0 с"


def humanize_seconds_text(text: str) -> str:
    """Replace raw large second counts (>= 60 с, e.g. '600 с') with human Russian durations."""
    raw = str(text or "")
    if not raw or "с" not in raw:
        return raw

    def _repl(match: re.Match[str]) -> str:
        val = int(match.group(1))
        if val < 60:
            return match.group(0)
        return format_human_duration_ru(val)

    return _RAW_SECONDS_RE.sub(_repl, raw)


def format_decision_target_text(action_label: str, target_full: str) -> str:
    """Format Host ASK target without duplicating action verb prefixes."""
    target = humanize_seconds_text(str(target_full or "")).strip()
    label = str(action_label or "").strip()
    if not target:
        return label
    low = target.casefold()
    if label and (low.startswith(label.casefold() + ":") or low.startswith(label.casefold() + " ")):
        return target
    for verb in _ACTION_VERB_PREFIXES:
        if low.startswith(verb + " ") or low.startswith(verb + "?") or low.startswith(verb + ":"):
            return target
    return f"{label}: {target}" if label else target


class BehaviorMode(StrEnum):
    SILENT = "B"
    AUTO_EXPAND = "A"


class SurfaceMode(StrEnum):
    COMPACT = "compact"
    EXPANDED = "expanded"


@dataclass
class PendingDecision:
    """One-time owner approval request returned by Host (never fabricated for first timer)."""

    nonce: str
    code: str
    until: float
    skill: str
    command: str
    action_label: str
    target_full: str
    preview_text: str
    params_text: str = ""
    resolved: bool = False
    version: int = 0
    literal: str = ""


@dataclass
class PendingClarification:
    """Active Host question waiting for owner reply or explicit dismissal."""

    nonce: str
    code: str
    until: float
    prompt: str
    command: str
    options: tuple[tuple[str, str], ...] = ()
    hint: str = ""


@dataclass(frozen=True)
class QuickAction:
    """Post-execution inline action for Tier 1 ergonomic results (undo / edit / restore)."""

    action_id: str  # "edit_reminder_time" | "cancel_reminder" | "restore_reminder" | "undo_audio"
    label: str      # "Изменить время" | "Отменить напоминание" | "Восстановить" | "Вернуть звук"
    payload: dict


@dataclass
class PendingDictation:
    """Non-blocking inline dictation preview awaiting owner Insert or Cancel."""

    uid: str
    raw_text: str
    skill: str      # "APPEND_DRAFT" | "PRESS_ENTER" | "PRESS_TAB" | "PRESS_BACKSPACE"
    action_label: str
    draft_text: str
    until: int = 0


@dataclass(frozen=True)
class VoiceSuggestion:
    """Non-blocking inline banner for voice DRAFT / CORRECTION / DISAGREEMENT."""

    kind: str       # "DRAFT" | "CORRECTION" | "DISAGREEMENT"
    recognized: str
    suggestion: str
    edit_ticket: str = ""
    can_teach: bool = False


@dataclass(frozen=True)
class StageTelemetrySnapshot:
    """Lightweight resource snapshot of PC hardware + SkynetVS share for Core Stage 2x2 HUD."""

    cpu_percent: float = 0.0
    ram_total_mb: float = 0.0
    core_ram_mb: float = 0.0
    stt_ram_mb: float = 0.0
    tts_ram_mb: float = 0.0
    llm_ram_mb: float = 0.0
    vram_total_mb: float = 0.0
    stt_vram_mb: float = 0.0
    tts_vram_mb: float = 0.0
    llm_vram_mb: float = 0.0
    gpu_mode: str = "parked"  # "warm_gpu" | "parked" | "gaming_parked" | "cpu_only"
    stack_label: str = "Zero-Vosk · FP16"
    last_turn_ttfa_ms: float | None = None
    last_turn_ttfa_age_s: float | None = None
    tunnel_label: str = ""
    pc_cpu_name: str = ""
    pc_cpu_percent: float = 0.0
    pc_cpu_ghz: float | None = None
    pc_cpu_temp_c: int | None = None
    pc_ram_used_gb: float = 0.0
    pc_ram_total_gb: float = 0.0
    pc_ram_percent: float = 0.0
    gpu_name: str = ""
    gpu_util_percent: float = 0.0
    gpu_temp_c: int | None = None
    gpu_vram_used_mb: float = 0.0
    gpu_vram_total_mb: float = 0.0
    nvml_available: bool = False
    gpu_telemetry_available: bool = False
    gpu_backend: str = ""
    gpu_is_integrated: bool = False
    hardware_tier: int = 3
    on_battery: bool = False
    battery_percent: int | None = None
    eco_battery_active: bool = False


@dataclass(frozen=True)
class JournalEntry:
    timestamp: str
    command: str
    status: str
    tone: str  # "ok" | "warn" | "err"
    detail: str
    source: str = "text"
    subtitle: str = ""


@dataclass
class UIState:
    voice_state: VoiceState = field(default_factory=lambda: VoiceState(Core.IDLE, Mic.OFF, False))
    voice_allowed: bool = False
    mic_level: float = 0.0
    mic_db: float = -60.0
    speech_level: float = 0.0
    speech_db: float = -60.0
    surface: SurfaceMode = SurfaceMode.COMPACT
    behavior: BehaviorMode = BehaviorMode.SILENT
    compact_expanded: bool = False
    manual_pinned: bool = False
    manual_collapsed: bool = False
    compact_pos: tuple[int, int] | None = None

    draft_text: str = ""
    pending_decision: PendingDecision | None = None
    pending_clarification: PendingClarification | None = None
    blocked_second_request: str | None = None
    last_user_text: str = ""
    last_result_text: str = (
        "Попробуйте «напомни завтра в девять утра купить хлеб» или «поставь таймер на пять минут»."
    )
    teachable_phrase: tuple[str, str, int] | None = None
    journal: list[JournalEntry] = field(default_factory=list)

    # Independent screen recording status (lab simulation when not attached to Desktop; real capture in production)
    recording_allowed: bool = False
    recording_active: bool = False
    recording_seconds: int = 0
    last_recording_duration: str | None = None
    last_diagnostic_summary: str = ""
    # Production shell metadata (empty in isolated lab mode)
    app_version: str = ""
    profile_label: str = ""
    is_production: bool = False
    spoken_mode: str = "off"
    waiting_label: str = ""
    waiting_cancellable: bool = False
    pending_dictation: PendingDictation | None = None
    voice_suggestion: VoiceSuggestion | None = None
    quick_actions: list[QuickAction] = field(default_factory=list)
    unread_count: int = 0
    global_hotkey: bool = True
    timer_remaining_sec: int | None = None
    upcoming_reminders: tuple[tuple[str, str, str], ...] = ()
    command_window_active: bool = False
    command_window_remaining_sec: int = 0
    command_window_paused: bool = False
    dialogue_followup_active: bool = False
    dialogue_followup_remaining_sec: int = 0
    dictation_active: bool = False
    orb_style: str = "salvation_ruby"
    orb_voice_wave: bool = True
    stage_neural_bg: bool = True
    show_stage_hud: bool = True
    pc_cpu_name: str = ""
    telemetry: StageTelemetrySnapshot = field(default_factory=StageTelemetrySnapshot)
    window_choices: tuple = ()

    def add_journal(
        self,
        command: str,
        status: str,
        tone: str,
        detail: str,
        *,
        source: str = "text",
        subtitle: str = "",
    ) -> None:
        stamp = time.strftime("%H:%M:%S")
        src = "voice" if source == "voice" else "text"
        self.journal.insert(0, JournalEntry(stamp, command, status, tone, detail, source=src, subtitle=str(subtitle or "")))
        if len(self.journal) > 60:
            del self.journal[60:]

    def update_pending_journal_or_add(
        self,
        command: str,
        status: str,
        tone: str,
        detail: str,
        *,
        source: str = "text",
        subtitle: str = "",
    ) -> None:
        """Update an active waiting journal[0] entry in place to avoid duplicate session rows."""
        cmd_norm = " ".join(str(command or "").split()).casefold()
        if self.journal:
            top = self.journal[0]
            top_norm = " ".join(str(top.command or "").split()).casefold()
            if top.status in _PENDING_JOURNAL_STATUSES and top_norm == cmd_norm:
                stamp = time.strftime("%H:%M:%S")
                src = "voice" if source == "voice" else (top.source if not source else "text")
                self.journal[0] = JournalEntry(
                    stamp,
                    command or top.command,
                    status,
                    tone,
                    detail,
                    source=src,
                    subtitle=str(subtitle or ""),
                )
                return
        self.add_journal(command, status, tone, detail, source=source, subtitle=subtitle)

    def card_id(self) -> str:
        if self.pending_decision and not self.pending_decision.resolved:
            return self.pending_decision.nonce
        if self.pending_clarification:
            return self.pending_clarification.nonce
        return ""

    def has_active_decision(self) -> bool:
        return bool(self.pending_decision and not self.pending_decision.resolved)

    def has_active_clarification(self) -> bool:
        return self.pending_clarification is not None

    def is_decision_expired(self, now: float) -> bool:
        dec = self.pending_decision
        return bool(dec and not dec.resolved and dec.until > 0 and now >= dec.until)

    def is_clarification_expired(self, now: float) -> bool:
        clar = self.pending_clarification
        return bool(clar and clar.until > 0 and now >= clar.until)

    def is_dictation_expired(self, now: float) -> bool:
        item = self.pending_dictation
        return bool(item and item.until > 0 and now >= item.until)

    def has_mic_warning(self) -> bool:
        vs = self.voice_state
        return bool(vs.input_release_unconfirmed or vs.mic == Mic.UNKNOWN)

    def should_auto_expand_compact(self) -> bool:
        vs = self.voice_state
        if self.behavior == BehaviorMode.SILENT:
            return bool(
                self.pending_clarification is not None
                or self.pending_dictation is not None
                or (
                    self.spoken_mode == "off"
                    and (self.has_active_decision() or self.pending_clarification is not None)
                )
                or vs.core == Core.ERROR
                or vs.mic == Mic.ERROR
            )
        urgent = (
            self.has_active_decision()
            or self.pending_clarification is not None
            or self.pending_dictation is not None
            or self.voice_suggestion is not None
            or bool(self.waiting_label)
            or vs.core in (Core.CONFIRMING, Core.ERROR)
            or vs.mic in (Mic.ERROR, Mic.UNKNOWN)
        )
        if urgent:
            return True
        return vs.core in (
            Core.WAKING,
            Core.RECEIVING,
            Core.PROCESSING,
            Core.SPEAKING,
            Core.STOPPING,
        )

    def recompute_compact_expanded(self) -> bool:
        if self.manual_pinned:
            self.compact_expanded = True
        elif self.manual_collapsed:
            if self.behavior == BehaviorMode.SILENT:
                self.compact_expanded = (
                    self.pending_clarification is not None
                    or self.pending_dictation is not None
                    or (self.spoken_mode == "off" and self.has_active_decision())
                )
            else:
                self.compact_expanded = (
                    self.has_active_decision()
                    or self.pending_clarification is not None
                    or self.pending_dictation is not None
                )
        else:
            self.compact_expanded = self.should_auto_expand_compact()
        return self.compact_expanded


CORE_LABELS: dict[Core, str] = {
    Core.IDLE: "Покой",
    Core.STANDBY: "Дежурство",
    Core.WAKING: "Пробуждение",
    Core.RECEIVING: "Приём команды",
    Core.PROCESSING: "Обработка запроса",
    Core.SPEAKING: "Озвучивание",
    Core.CONFIRMING: "Ожидает подтверждения",
    Core.STOPPING: "Остановка…",
    Core.ERROR: "Ошибка операции",
}

MIC_LABELS: dict[Mic, str] = {
    Mic.OFF: "Микрофон выключен",
    Mic.OPENING: "Открываю микрофон…",
    Mic.ADDRESS: "Ждёт «Скайнет»",
    Mic.COMMAND: "Слушает команду",
    Mic.INTERRUPT: "Доступно прерывание речи",
    Mic.REVOKING: "Освобождаю вход…",
    Mic.CLOSING: "Закрываю вход…",
    Mic.ERROR: "Ошибка аудиовхода",
    Mic.UNKNOWN: "Статус входа неизвестен",
}


def format_voice_warning(vs: VoiceState) -> str:
    """Single canonical warning string matching R40 635f185b."""
    if vs.mic == Mic.UNKNOWN:
        return "Статус микрофона неизвестен. Закрытие аудиовхода не подтверждено."
    if vs.input_release_unconfirmed:
        return "Прежний вход · закрытие не подтверждено. Предупреждение сохраняется при новом входе."
    return ""


def format_placeholder(vs: VoiceState, voice_allowed: bool) -> str:
    if vs.mic in (Mic.UNKNOWN, Mic.ERROR):
        return "Введите команду текстом (проверьте микрофон)…"
    if voice_allowed and vs.core == Core.STANDBY and vs.mic == Mic.ADDRESS:
        return "Введите команду или скажите «Скайнет»…"
    if vs.core == Core.RECEIVING and vs.mic == Mic.COMMAND:
        return "Говорите команду или введите текстом…"
    if vs.core == Core.SPEAKING and vs.mic == Mic.INTERRUPT:
        return "Введите команду или скажите «Скайнет, замолчи»…"
    if vs.mic == Mic.OPENING:
        return "Введите команду текстом (открываю микрофон…)"
    if vs.mic in (Mic.REVOKING, Mic.CLOSING):
        return "Введите команду текстом (освобождаю вход…)"
    return "Введите команду текстом…"


def format_compact_placeholder(vs: VoiceState, voice_allowed: bool) -> str:
    if vs.mic in (Mic.UNKNOWN, Mic.ERROR):
        return "Команда (проверьте микр.)…"
    if voice_allowed and vs.core == Core.STANDBY and vs.mic == Mic.ADDRESS:
        return "Скажите «Скайнет»…"
    if vs.core == Core.RECEIVING and vs.mic == Mic.COMMAND:
        return "Говорите команду…"
    if vs.core == Core.SPEAKING and vs.mic == Mic.INTERRUPT:
        return "Скажите «Скайнет, замолчи»…"
    if vs.mic == Mic.OPENING:
        return "Открываю микрофон…"
    if vs.mic in (Mic.REVOKING, Mic.CLOSING):
        return "Освобождаю микрофон…"
    return "Команда текстом…"
