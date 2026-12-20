"""Service adapters connecting Desktop 3.1 Qt UI to real Console/Host and Desktop.voice_state().

Boundaries:
- Never modifies Host/A2, VoiceState, NLU, models, or execution permissions.
- Reads Desktop.voice_state() strictly once per Qt update tick.
- Does not extend Host decision deadlines and does not fabricate confirmations
  when Host executes a command directly (e.g. first timer).
- External Windows actions, audio devices, and screen recording stay behind injectable boundaries.
"""
from __future__ import annotations

from dataclasses import dataclass
import time
import sqlite3
from typing import Callable, Protocol

from skynet.clockwork import Reader as TimerReader
from skynet.indication import Core, Mic, VoiceState
from skynet.intents import QUESTIONS
from skynet.responses import REFUSALS, preview as format_host_preview, submitted_reply
from .state import PendingClarification, PendingDecision


class CommandClient(Protocol):
    """Minimal protocol satisfied by skynet.interface.Console."""

    def invoke(self, verb: str, *args): ...


@dataclass
class ActionOutcome:
    kind: str  # "decision" | "clarification" | "completed" | "denied" | "blocked"
    message: str
    raw: dict | None = None
    decision: PendingDecision | None = None
    clarification: PendingClarification | None = None


CommandOutcome = ActionOutcome


_USER_SKILL_LABELS: dict[str, str] = {
    "CREATE_REMINDER": "Создать напоминание",
    "CANCEL_REMINDER": "Отменить напоминание",
    "SET_TIMER": "Установить таймер",
    "CANCEL_TIMER": "Отменить таймер",
    "CLOSE_APP": "Закрыть окно",
    "CLOSE_ACTIVE_WINDOW": "Закрыть активное окно",
    "OPEN_APP": "Открыть приложение",
    "OPEN_FOLDER": "Открыть папку",
    "OPEN_URL": "Открыть страницу",
    "SEARCH_WEB": "Выполнить поиск",
    "SEARCH_YOUTUBE": "Поиск на YouTube",
    "EMPTY_RECYCLE_BIN": "Очистить корзину",
    "LOCK_SCREEN": "Заблокировать экран",
    "EXIT_SKYNETVS": "Завершить помощник",
    "RESTART_SKYNETVS": "Перезапустить помощник",
    "START_SCREEN_RECORDING": "Начать запись экрана",
    "START_AUDIO_RECORDING": "Начать запись звука",
    "EXPORT_RECORDING": "Сохранить копию записи",
    "APPEND_DRAFT": "Вставить текст",
    "PRESS_ENTER": "Перенести строку",
    "PRESS_TAB": "Вставить табуляцию",
    "PRESS_BACKSPACE": "Удалить символ",
}


def _extract_target_and_action(result: dict) -> tuple[str, str, str]:
    """Extract untruncated human-readable action label, full target, and parameters from Host ASK."""
    code = result.get("code", "")
    prev = result.get("preview") or {}
    skill = str(prev.get("skill") or result.get("skill") or code or "ACTION")
    preview_txt = format_host_preview(result)
    human_action = _USER_SKILL_LABELS.get(skill, "Подтвердить действие")

    if skill == "CREATE_REMINDER":
        return "Создать напоминание", preview_txt, "Одноразовое подтверждение создания напоминания"
    if skill == "CANCEL_REMINDER":
        return "Отменить напоминание", preview_txt, "Одноразовое подтверждение отмены напоминания"
    if code == "replace":
        return "Заменить текущий таймер", preview_txt, "Подтверждение замены активного таймера"
    if code == "windows":
        target = prev.get("target")
        if isinstance(target, dict) and target.get("title"):
            title = str(target["title"])
            return human_action, f"«{title}»", "Одноразовое подтверждение без автоповтора"
        return human_action, preview_txt, "Одноразовое подтверждение без автоповтора"
    return human_action, preview_txt, "Одноразовое подтверждение действия"


class VoiceSourceAdapter:
    """Single-snapshot bridge to Desktop.voice_state() (or synthetic VoiceState provider in lab)."""

    def __init__(
        self,
        snapshot_fn: Callable[[], VoiceState],
        *,
        interrupt_fn: Callable[[], bool] | None = None,
        toggle_voice_fn: Callable[[], bool] | None = None,
        voice_allowed_fn: Callable[[], bool] | None = None,
        level_fn: Callable[[], tuple[float, float] | float] | None = None,
        speech_level_fn: Callable[[], tuple[float, float] | float] | None = None,
        push_to_talk_fn: Callable[[], None] | None = None,
    ):
        self._snapshot_fn = snapshot_fn
        self._interrupt_fn = interrupt_fn
        self._toggle_voice_fn = toggle_voice_fn
        self._voice_allowed_fn = voice_allowed_fn
        self._level_fn = level_fn
        self._speech_level_fn = speech_level_fn
        self._push_to_talk_fn = push_to_talk_fn
        self.last_snapshot: VoiceState | None = None
        self.poll_reads: int = 0
        self.interrupt_deliveries: int = 0

    @classmethod
    def from_desktop(cls, desktop) -> "VoiceSourceAdapter":
        """Attach cleanly to an existing skynet.desk.Desktop instance without altering its startup."""

        def _interrupt() -> bool:
            before_worker = desktop.worker
            desktop.interrupt_reply()
            return bool(before_worker and desktop.stop_event and desktop.stop_event.is_set())

        def _toggle() -> bool:
            desktop.toggle_standby()
            return bool(desktop.standby)

        return cls(
            snapshot_fn=desktop.voice_state,
            interrupt_fn=_interrupt,
            toggle_voice_fn=_toggle,
            voice_allowed_fn=lambda: bool(desktop.standby),
            level_fn=desktop.mic_level,
            speech_level_fn=getattr(desktop, "speech_level", None),
            push_to_talk_fn=getattr(desktop, "trigger_push_to_talk", None),
        )

    def poll_level(self, vs: VoiceState | None = None) -> tuple[float, float]:
        """R40 gate: non-zero microphone level ONLY when mic is in ADDRESS/COMMAND/INTERRUPT."""
        snap = vs if vs is not None else self.last_snapshot
        if snap is None or snap.mic not in (Mic.ADDRESS, Mic.COMMAND, Mic.INTERRUPT) or self._level_fn is None:
            return (0.0, -60.0)
        raw = self._level_fn()
        if isinstance(raw, tuple) and len(raw) == 2:
            lvl, db = float(raw[0]), float(raw[1])
        else:
            lvl = float(raw)
            db = -60.0 if lvl <= 0.0 else min(0.0, max(-60.0, -60.0 + lvl * 57.0))
        lvl = min(1.0, max(0.0, lvl))
        db = min(0.0, max(-60.0, db))
        return (lvl, db) if lvl > 0.0 else (0.0, -60.0)

    def poll_speech_level(self, vs: VoiceState | None = None) -> tuple[float, float]:
        """Assistant TTS amplitude strictly during Core.SPEAKING when speech_level_fn is provided."""
        snap = vs if vs is not None else self.last_snapshot
        if snap is None or snap.core != Core.SPEAKING or self._speech_level_fn is None:
            return (0.0, -60.0)
        raw = self._speech_level_fn()
        if isinstance(raw, tuple) and len(raw) == 2:
            lvl, db = float(raw[0]), float(raw[1])
        else:
            lvl = float(raw)
            db = -60.0 if lvl <= 0.0 else min(0.0, max(-60.0, -60.0 + lvl * 57.0))
        lvl = min(1.0, max(0.0, lvl))
        db = min(0.0, max(-60.0, db))
        return (lvl, db) if lvl > 0.0 else (0.0, -60.0)

    def poll_once(self) -> tuple[VoiceState, bool]:
        """Read VoiceState strictly ONCE per Qt update. Returns (snapshot, changed)."""
        self.poll_reads += 1
        snap = self._snapshot_fn()
        if not isinstance(snap, VoiceState):
            raise TypeError("Expected skynet.indication.VoiceState")
        changed = snap != self.last_snapshot
        self.last_snapshot = snap
        return snap, changed

    def is_voice_allowed(self) -> bool:
        return bool(self._voice_allowed_fn()) if self._voice_allowed_fn else False

    def request_interrupt(self) -> bool:
        self.interrupt_deliveries += 1
        if self._interrupt_fn:
            return bool(self._interrupt_fn())
        return False

    def request_toggle_voice(self) -> bool | None:
        if self._toggle_voice_fn:
            return bool(self._toggle_voice_fn())
        return None

    def trigger_push_to_talk(self) -> None:
        if self._push_to_talk_fn is not None:
            self._push_to_talk_fn()


def _ru_plural(n: int, one: str, few: str, many: str) -> str:
    n_abs = abs(n) % 100
    if 11 <= n_abs <= 19:
        return many
    last = n_abs % 10
    if last == 1:
        return one
    if 2 <= last <= 4:
        return few
    return many


_DENIAL_EXPLANATIONS: dict[str, str] = {
    "ack_timer_first": (
        "Прежний таймер завершился. Сначала отметьте его уведомление прочитанным. Новый таймер не запущен."
    ),
    "duration_range": "Выберите время от 1 секунды до 24 часов.",
    "stale": "Состояние изменилось или срок предыдущего решения истёк. Действие не выполнялось.",
    "changed": "Состояние изменилось или срок подтверждения истёк. Действие не выполнялось.",
    "expired_or_untrusted": "Срок уточняющего вопроса истёк или состояние изменилось. Действие не выполнялось.",
    "busy": "Сейчас выполняется другая операция. Повторите попытку чуть позже.",
    "invalid": "Проверьте текст команды и повторите попытку.",
    "retired": "Сеанс помощника закрыт. Перезапустите приложение.",
    "late": "Срок действия команды истёк. Повторите запрос.",
    "consumed": "Этот запрос уже был обработан.",
    "no_native_effect": "Это действие недоступно в текущей конфигурации.",
    "evidence": "Сохранённая привязка изменилась. Проверьте раздел «Обучение».",
    "missing": "Такая личная привязка не найдена в памяти.",
    "ambiguous": "Найдено несколько совпадающих привязок. Уточните запрос.",
    "revoked": "Эта привязка была отозвана.",
    "permit": "Требуется явное подтверждение действия.",
    "windows_permit": "Требуется явное подтверждение действия Windows.",
    "not_confirmation": "Требуется явное подтверждение действия.",
    "clock_reversed": "Системное время изменилось. Повторите команду.",
    "stale_result": "Результат устарел. Проверьте состояние и повторите команду.",
    "not_due": "Уведомление уже отмечено прочитанным.",
    "window_reply": "Назовите номер окна из списка (например, «первое» или «второе») или выберите его кнопкой.",
}


_DIAGNOSTIC_DISPUTE_CODES = frozenset({"disabled_or_unresolved", "review_required"})
_ERGONOMIC_SUBMITTED_SKILLS = frozenset({"OPEN_URL", "OPEN_SETTINGS", "SEARCH_WEB", "SEARCH_YOUTUBE"})


def _friendly_denial(code: str, raw_msg: str) -> str:
    if code in _DENIAL_EXPLANATIONS:
        return _DENIAL_EXPLANATIONS[code]
    if code in _DIAGNOSTIC_DISPUTE_CODES and raw_msg.startswith("Действие отклонено. Код "):
        return "Действие заблокировано из-за спорной или отключённой операции (подробности в разделе «Диагностика»)."
    if code in REFUSALS:
        return REFUSALS[code]
    if raw_msg.startswith("Действие отклонено. Код "):
        suffix = raw_msg.removeprefix("Действие отклонено. Код ").strip()
        if suffix in _DENIAL_EXPLANATIONS:
            return _DENIAL_EXPLANATIONS[suffix]
        if suffix in REFUSALS:
            return REFUSALS[suffix]
        if suffix in _DIAGNOSTIC_DISPUTE_CODES:
            return "Действие заблокировано из-за спорной или отключённой операции (подробности в разделе «Диагностика»)."
        return "Действие не выполнено. Проверьте параметры команды."
    return raw_msg


class HostCommandService:
    """Thin facade over real skynet.interface.Console / Host without altering Host semantics."""

    def __init__(
        self,
        client: CommandClient,
        *,
        recording_status_fn: Callable[[], str] | None = None,
    ):
        self.client = client
        self._recording_status_fn = recording_status_fn

    @property
    def host(self):
        return getattr(self.client, "host", None)

    def clock(self) -> float:
        """Read the exact same clock as Host when attached to Console(host)."""
        host = getattr(self.client, "host", None)
        clk = getattr(host, "clock", None)
        if callable(clk):
            return float(clk())
        return float(time.time())

    def timer_lifecycle_state(self) -> str:
        """A delivered alert no longer blocks a new timer, even before the next write."""
        host = getattr(self.client, "host", None)
        try:
            snap = TimerReader(host.profile).read()
            if snap.active(int(self.clock())):
                return "active"
            if snap.state == "active" and snap.operation in dict(host.world.alerts()):
                return "expired"
            return "idle"
        except (AttributeError, OSError, ValueError, sqlite3.Error):
            return "unknown"

    def active_timer_remaining(self) -> int | None:
        """Return remaining seconds for an active durable timer, or None if idle/unavailable."""
        host = getattr(self.client, "host", None)
        if host is None or getattr(host, "closed", False):
            return None
        try:
            now = int(self.clock())
            snap = TimerReader(host.profile).read()
            if snap.active(now):
                return max(0, int(snap.deadline) - now)
            return None
        except (AttributeError, OSError, ValueError, sqlite3.Error):
            return None

    def upcoming_reminders(self, limit: int = 3) -> tuple[tuple[str, str, str], ...]:
        """Return up to `limit` due/waiting non-timer reminders as (status, when_label, body)."""
        host = getattr(self.client, "host", None)
        if host is None or getattr(host, "closed", False):
            return ()
        try:
            rows = host.world.notices()
            items = [r for r in rows if not r.timer and r.status in ("due", "waiting")]
            items.sort(key=lambda r: (0 if r.status == "due" else 1, int(r.deadline)))
            out: list[tuple[str, str, str]] = []
            for r in items[: max(0, int(limit))]:
                when = time.strftime("%d.%m %H:%M", time.localtime(int(r.deadline)))
                out.append((str(r.status), when, str(r.body)))
            return tuple(out)
        except (AttributeError, OSError, ValueError, sqlite3.Error):
            return ()

    def _linked_ask_unit_number(self, nonce: str) -> int | None:
        """Read the pending timer number directly from Host.answer_slot(nonce) without re-parsing."""
        host = getattr(self.client, "host", None)
        answer_slot = getattr(host, "answer_slot", None)
        if not callable(answer_slot) or not nonce:
            return None
        try:
            slot = answer_slot(nonce)
        except Exception:
            return None
        if isinstance(slot, tuple) and len(slot) == 2 and slot[0] == "ask_unit":
            val = slot[1]
            if isinstance(val, int) and val > 0:
                return val
            if isinstance(val, str) and val.isdecimal() and int(val) > 0:
                return int(val)
        return None

    def unit_clarification_hint(self, nonce: str) -> str:
        state = self.timer_lifecycle_state()
        if state == "unknown":
            return "Состояние таймера недоступно. Проверьте его перед выбором."
        if state == "expired":
            if getattr(self.host, "policy", "strict_lab") == "ergonomic":
                return "Прежний таймер завершился: выбор варианта сразу запустит новый таймер."
            return "Прежний таймер завершился. Сначала отметьте уведомление прочитанным."
        n = self._linked_ask_unit_number(nonce)
        if n is None:
            return "Проверьте актуальность вопроса. Выбор может сразу запустить таймер."
        if state == "active":
            return "Сейчас уже идёт таймер: выбор подготовит замену (потребуется подтверждение)."
        return "Выбор варианта сразу запустит таймер без дополнительного подтверждения."

    def submit_text(self, text: str, reply_nonce: str = "") -> ActionOutcome:
        clean = text.strip()
        if not clean:
            return ActionOutcome("denied", "Пустая команда.")
        args = (clean, reply_nonce) if reply_nonce else (clean,)
        result = self.client.invoke("text", *args)
        return self._interpret(clean, result)

    def interpret_raw(self, raw: dict, *, fallback_command: str = "") -> ActionOutcome:
        """Convert a raw Console/Host result dict (e.g. voice review or background completion) into ActionOutcome."""
        return self._interpret(fallback_command, raw)

    def cancel_reminder_by_id(self, uid: str) -> ActionOutcome:
        result = self.client.invoke("cancel_reminder_id", str(uid))
        return self._interpret("Отменить напоминание", result)

    def restore_reminder(self, deadline: int, body: str) -> ActionOutcome:
        result = self.client.invoke("restore_reminder", int(deadline), str(body))
        return self._interpret(f"Восстановить напоминание: {body}", result)

    def start_recording_direct(self, skill: str) -> ActionOutcome:
        label = "Запись экрана" if skill == "START_SCREEN_RECORDING" else "Запись звука"
        result = self.client.invoke("start_recording_direct", skill)
        return self._interpret(label, result)

    def extend_pending(self, extra: int = 15, cap: int = 120) -> int | None:
        host = self.host
        if host is None or getattr(host, "policy", "strict_lab") != "ergonomic":
            return None
        ext = getattr(host, "extend_pending", None)
        if not callable(ext):
            return None
        return ext(extra=extra, cap=cap)

    def submit_calendar_edit(self, nonce: str, version: int, text: str) -> dict:
        """Capture and atomically apply a pre-consent calendar edit under Host.lock."""
        captured = self.client.invoke("capture_edit", nonce, version, text)
        if captured.get("status") != "CAPTURED":
            return captured
        return self.client.invoke("apply_edit", captured["ticket"])

    def _ergonomic_submitted(self, result: dict, fallback_msg: str) -> ActionOutcome | None:
        if (
            getattr(self.host, "policy", "strict_lab") == "ergonomic"
            and result.get("skill") in _ERGONOMIC_SUBMITTED_SKILLS
        ):
            natural = submitted_reply(result)
            return ActionOutcome("completed", natural or fallback_msg, raw=result)
        return None

    def approve(self, decision: PendingDecision) -> ActionOutcome:
        if decision.resolved:
            return ActionOutcome("denied", "Решение уже обработано (повтор заблокирован).")
        result = self.client.invoke("approve", decision.nonce)
        decision.resolved = True
        status = result.get("status", "")
        code = str(result.get("code") or "")
        msg = str(result.get("message") or status)
        if status in ("SUCCEEDED", "ANSWER", "LEARNED", "QUEUED", "WITHDRAWN"):
            return ActionOutcome("completed", msg, raw=result)
        if status == "WAITING":
            return ActionOutcome("waiting", msg, raw=result)
        if status == "SUBMITTED":
            ergo_out = self._ergonomic_submitted(result, msg)
            if ergo_out is not None:
                return ergo_out
            return ActionOutcome("submitted", msg, raw=result)
        if status == "UNKNOWN":
            return ActionOutcome("unknown", msg, raw=result)
        return ActionOutcome("denied", _friendly_denial(code, msg), raw=result)

    def decline(self, card: PendingDecision | PendingClarification) -> ActionOutcome:
        """Card actions never invoke session-wide cancel."""
        question = isinstance(card, PendingClarification)
        if not card.nonce:
            return ActionOutcome("denied", _DENIAL_EXPLANATIONS["stale"])
        reply = self.client.invoke("dismiss" if question else "reject", card.nonce)
        if reply.get("status") != "CANCELLED":
            code = str(reply.get("code") or "")
            return ActionOutcome("denied", _DENIAL_EXPLANATIONS.get(code, "Отмена не подтверждена."), raw=reply)
        if question:
            return ActionOutcome("completed", "Уточняющий вопрос сброшен. Действие не выполнялось.", raw=reply)
        card.resolved = True
        return ActionOutcome("completed", f"Отменено владельцем: «{card.target_full}».", raw=reply)

    def _make_clarification(self, command: str, payload: dict, fallback_msg: str) -> ActionOutcome:
        code = str(payload.get("code") or "")
        nonce = str(payload.get("nonce") or "")
        inner_msg = str(payload.get("message") or "")
        prompt = fallback_msg if (fallback_msg and len(fallback_msg) >= len(inner_msg)) else (inner_msg or fallback_msg)
        options: list[tuple[str, str]] = []
        hint = "Ответьте на уточнение или сбросьте вопрос без запуска."
        if code == "ask_unit":
            number = self._linked_ask_unit_number(nonce)
            hint = self.unit_clarification_hint(nonce)
            if number is not None:
                specs = (
                    ("минут", f"{number} {_ru_plural(number, 'минута', 'минуты', 'минут')}"),
                    ("секунд", f"{number} {_ru_plural(number, 'секунда', 'секунды', 'секунд')}"),
                    ("часов", f"{number} {_ru_plural(number, 'час', 'часа', 'часов')}"),
                )
            else:
                specs = (
                    ("минут", "Минуты"),
                    ("секунд", "Секунды"),
                    ("часов", "Часы"),
                )
                if command and command not in prompt:
                    prompt = f"{prompt} (фраза: «{command}»)"
            if number is not None and number > 24:
                prompt += " Максимум — 24 часа."
            from skynet.kernel.language import UNITS
            for unit_word, label in specs:
                if number is None or 1 <= number * UNITS[unit_word] <= 86400:
                    options.append((label, unit_word))
        elif code == "ask_window":
            hint = "Выберите окно кнопкой или скажите «первое», «второе». Далее потребуется подтверждение закрытия."
            items = payload.get("preview")
            if isinstance(items, (list, tuple)):
                for i, item in enumerate(items, 1):
                    raw_t = str(item.get("title") if isinstance(item, dict) else item or "").strip()
                    short_t = raw_t if len(raw_t) <= 36 else raw_t[:35].rstrip() + "…"
                    label = f"{i}. {short_t}" if short_t else f"Окно {i}"
                    options.append((label, str(i)))
        elif code == "ask_reminder":
            hint = "Выберите напоминание кнопкой или назовите его номер (например, «номер два»)."
            items = payload.get("preview")
            if isinstance(items, (list, tuple)):
                for i, item in enumerate(items, 1):
                    if isinstance(item, dict) and "deadline" in item:
                        when = time.strftime("%d.%m %H:%M", time.localtime(int(item["deadline"])))
                        body = str(item.get("body") or "").strip()
                        short_b = body if len(body) <= 26 else body[:25].rstrip() + "…"
                        label = f"{i}. {when} · {short_b}" if short_b else f"{i}. {when}"
                    else:
                        label = f"Вариант {i}"
                    options.append((label, str(i)))
        elif code == "ask_provider":
            hint = "Выберите поисковый сервис кнопкой или назовите его."
            prev = payload.get("preview")
            providers = prev.get("providers") if isinstance(prev, dict) else ()
            if isinstance(providers, (list, tuple)):
                for prov in providers:
                    p_name = str(prov or "").strip()
                    if p_name:
                        options.append((p_name, p_name))
        clar = PendingClarification(
            nonce=nonce,
            code=code,
            until=float(payload.get("until") or 0.0),
            prompt=prompt,
            command=command,
            options=tuple(options),
            hint=hint,
        )
        return ActionOutcome("clarification", prompt, raw=payload, clarification=clar)

    def _interpret(self, command: str, result: dict) -> ActionOutcome:
        status = result.get("status", "")
        code = result.get("code", "")
        msg = str(result.get("message") or status)

        if status == "ASK" and code in QUESTIONS:
            return self._make_clarification(command, result, msg)

        if status == "DENIED":
            followup = result.get("followup")
            if isinstance(followup, dict) and followup.get("status") == "ASK" and followup.get("code") in QUESTIONS:
                return self._make_clarification(command, followup, msg)

        if status == "ASK":
            action_label, target_full, params_text = _extract_target_and_action(result)
            version = int(result.get("version") or 0)
            literal = str(result.get("literal") or "")
            if version and (result.get("preview") or {}).get("skill") == "CREATE_REMINDER":
                params_text = f"Вариант {version}. Можно уточнить день или время до подтверждения."
                if literal:
                    msg = f"Вы ввели «{literal}». Проверьте дату и время на карточке."
            dec = PendingDecision(
                nonce=str(result.get("nonce") or ""),
                code=code,
                until=float(result.get("until") or 0.0),
                skill=str((result.get("preview") or {}).get("skill") or code),
                command=command,
                action_label=action_label,
                target_full=target_full,
                preview_text=format_host_preview(result),
                params_text=params_text,
                resolved=False,
                version=version,
                literal=literal,
            )
            return ActionOutcome("decision", msg, raw=result, decision=dec)

        if status == "CLARIFY":
            return ActionOutcome("clarify_draft", msg, raw=result)

        if status == "WAITING":
            return ActionOutcome("waiting", msg, raw=result)

        if status == "SUBMITTED":
            ergo_out = self._ergonomic_submitted(result, msg)
            if ergo_out is not None:
                return ergo_out
            return ActionOutcome("submitted", msg, raw=result)

        if status == "UNKNOWN":
            return ActionOutcome("unknown", msg, raw=result)

        if status in ("SUCCEEDED", "ANSWER", "LEARNED", "QUEUED", "WITHDRAWN"):
            if self._recording_status_fn and result.get("skill") == "SYSTEM_STATUS":
                extra = self._recording_status_fn()
                if extra:
                    # Keep real system capture strictly distinct from laboratory UI simulation
                    lines = msg.splitlines()
                    cleaned = [
                        "Реальный захват Windows: остановлен." if ln.strip() == "Запись остановлена." else ln
                        for ln in lines
                    ]
                    cleaned.append(f"Имитация записи (лабораторный UI, без реального захвата): {extra}")
                    msg = "\n".join(cleaned)
            return ActionOutcome("completed", msg, raw=result)

        return ActionOutcome("denied", _friendly_denial(code, msg), raw=result)
