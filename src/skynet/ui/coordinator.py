"""Single-assistant Desktop 3.1 Qt coordinator.

Owns ONE native Orb instance and reparents it seamlessly between CompactCompanion
and ExpandedWindow so there is NEVER more than one visible Skynet assistant.
Preserves anchor position, focus, draft text, clarification, pending Host decision,
and journal across every surface and mode switch.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QObject, QRect, QTimer, Signal
from PySide6.QtWidgets import QApplication

from skynet.indication import Core, Mic, VoiceState
from skynet.knowledge import phrase_allowed, phrase_key
from skynet.search import protected as search_protected
from .compact import CompactCompanion, EDGE_PAD, ORB_COLLAPSED_SIDE
from .orb import Orb
from .service import HostCommandService, VoiceSourceAdapter
from .state import BehaviorMode, PendingDecision, SurfaceMode, UIState
from .window import ExpandedWindow


class DesktopShellCoordinator(QObject):
    state_changed = Signal(object)

    def __init__(
        self,
        command_service: HostCommandService,
        voice_source: VoiceSourceAdapter,
        *,
        orb_backend: str = "auto",
        animated: bool = True,
        workarea: QRect | None = None,
        clock: Callable[[], float] | None = None,
        enable_calendar_edits: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.commands = command_service
        self.voice = voice_source
        self._clock: Callable[[], float] = clock or command_service.clock
        self._enable_calendar_edits = bool(enable_calendar_edits)
        self.state = UIState()
        self._draft_after_expiry = ""
        self._last_approved_decision: tuple[PendingDecision, object] | None = None
        self._workarea = QRect(workarea) if workarea is not None else QRect(0, 0, 1536, 816)
        self.state.compact_pos = (
            self._workarea.right() - ORB_COLLAPSED_SIDE - 16,
            self._workarea.bottom() - ORB_COLLAPSED_SIDE - 16,
        )

        # Strictly ONE native Orb widget shared across compact & expanded views!
        self.orb = Orb(side=56, state=self.state.voice_state, backend=orb_backend, animated=animated)
        self.compact = CompactCompanion()
        self.expanded = ExpandedWindow()
        self.compact.set_workarea(self._workarea)
        self.expanded.set_workarea(self._workarea)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(40)
        self._poll_timer.timeout.connect(self.poll_voice)

        self._rec_timer = QTimer(self)
        self._rec_timer.setInterval(1000)
        self._rec_timer.timeout.connect(self._tick_recording)

        self._wire_signals()
        self.poll_voice(force=True)
        self._apply_all()

    def _wire_signals(self) -> None:
        for view in (self.compact, self.expanded):
            view.submit_requested.connect(self.submit_command)
            view.draft_changed.connect(self.set_draft)
            view.approve_requested.connect(self.approve_decision)
            view.reject_requested.connect(self.reject_decision)
            view.clarify_option_requested.connect(self.answer_clarification)
            view.dismiss_clarify_requested.connect(self.dismiss_clarification)
            view.return_to_plan_requested.connect(self.clear_blocked_notice)
            view.cancel_first_plan_requested.connect(self.reject_decision)
            view.interrupt_requested.connect(self.request_interrupt)
            view.toggle_voice_requested.connect(self.request_toggle_voice)
            view.stop_recording_requested.connect(self.stop_recording)

        self.compact.expand_requested.connect(self.open_expanded)
        self.compact.collapse_requested.connect(self.collapse_compact)
        self.compact.open_card_requested.connect(self.open_compact_card)
        self.compact.position_changed.connect(self._on_compact_moved)
        self.expanded.to_compact_requested.connect(self.return_to_compact)
        self.expanded.behavior_toggle_requested.connect(self.toggle_behavior)
        self.expanded.settings_save_requested.connect(self.save_settings_isolated)
        self.expanded.teach_phrase_requested.connect(self.on_teach_phrase_requested)

    def start_polling(self) -> None:
        if not self._poll_timer.isActive():
            self._poll_timer.start()

    def stop_polling(self) -> None:
        self._poll_timer.stop()

    def set_workarea(self, rect: QRect) -> None:
        self._workarea = QRect(rect)
        self.compact.set_workarea(self._workarea)
        self.expanded.set_workarea(self._workarea)
        if self.state.compact_pos is None:
            self.state.compact_pos = (
                rect.right() - ORB_COLLAPSED_SIDE - 16,
                rect.bottom() - ORB_COLLAPSED_SIDE - 16,
            )
        else:
            x, y = self.state.compact_pos
            x = max(rect.left() + EDGE_PAD, min(x, rect.right() - ORB_COLLAPSED_SIDE - EDGE_PAD + 1))
            y = max(rect.top() + EDGE_PAD, min(y, rect.bottom() - ORB_COLLAPSED_SIDE - EDGE_PAD + 1))
            self.state.compact_pos = (x, y)
        self._apply_all()

    def set_behavior(self, mode: BehaviorMode) -> None:
        self.state.behavior = mode
        self.state.manual_pinned = False
        self.state.manual_collapsed = False
        self._apply_all()

    def toggle_behavior(self) -> None:
        nxt = BehaviorMode.AUTO_EXPAND if self.state.behavior == BehaviorMode.SILENT else BehaviorMode.SILENT
        self.set_behavior(nxt)

    def set_draft(self, text: str) -> None:
        # A newly edited command after a decision expired can be sent.
        # An answer begun under a question stays bound until cleared or reviewed.
        if not text.strip() or (self._draft_after_expiry == "decision" and
                               text.strip() != self.state.draft_text.strip()):
            self._draft_after_expiry = ""
        self.state.draft_text = text
        if self.compact.cmd_input.text() != text:
            self.compact.cmd_input.setText(text)
        if self.expanded.cmd_input.text() != text:
            self.expanded.cmd_input.setText(text)

    def _on_compact_moved(self, x: int, y: int) -> None:
        self.state.compact_pos = (x, y)

    def _expire_stale_pending(self) -> bool:
        """Expire pending decision/clarification at the exact Host clock boundary (now >= until).

        Preserves user draft, never auto-submits it, and never invokes stale approve or global cancel.
        """
        now = float(self._clock())
        expired_any = False
        was_question = self.state.pending_clarification is not None
        if self.state.is_decision_expired(now):
            dec = self.state.pending_decision
            assert dec is not None
            dec.resolved = True
            self.state.pending_decision = None
            self.state.blocked_second_request = None
            self.state.last_result_text = "Срок подтверждения истёк. Действие не выполнялось."
            self.state.add_journal(
                dec.command,
                "Срок истёк",
                "warn",
                "Срок подтверждения истёк. Действие не выполнялось.",
            )
            expired_any = True
        if self.state.is_clarification_expired(now):
            clar = self.state.pending_clarification
            assert clar is not None
            self.state.pending_clarification = None
            self.state.blocked_second_request = None
            self.state.last_result_text = "Срок уточняющего вопроса истёк. Действие не выполнялось."
            self.state.add_journal(
                clar.command,
                "Вопрос истёк",
                "warn",
                "Срок уточняющего вопроса истёк. Действие не выполнялось.",
            )
            expired_any = True
        # A poll can retire the card just before the submit event arrives.
        if expired_any and self.state.draft_text.strip():
            self._draft_after_expiry = "question" if was_question else "decision"
        return expired_any

    def _refresh_clarification_hint(self) -> bool:
        """Keep ask_unit consequence text synchronized with real timer state (e.g. if prior timer expired)."""
        clar = self.state.pending_clarification
        if clar is None or clar.code != "ask_unit":
            return False
        new_hint = self.commands.unit_clarification_hint(clar.nonce)
        if new_hint != clar.hint:
            clar.hint = new_hint
            return True
        return False

    def _is_phrase_teachable(self, text: str) -> tuple[str, str, int] | None:
        if not isinstance(text, str) or not (0 < len(text) <= 120):
            return None
        if search_protected(text) or not phrase_allowed(phrase_key(text)):
            return None
        host = getattr(self.commands.client, "host", None)
        if host is not None:
            if host.closed or host.pending or host.dictating():
                return None
            return (text, str(host.context), int(host.epoch))
        return (text, "home", 0)

    def _validate_teachable_phrase(self) -> bool:
        tp = self.state.teachable_phrase
        if tp is None:
            return False
        _txt, snap_ctx, snap_epoch = tp
        if self.state.has_active_decision() or self.state.has_active_clarification():
            self.state.teachable_phrase = None
            return True
        host = getattr(self.commands.client, "host", None)
        if host is not None:
            if (
                host.closed
                or host.context != snap_ctx
                or host.epoch != snap_epoch
                or bool(host.pending)
                or bool(host.dictating())
            ):
                self.state.teachable_phrase = None
                return True
        return False

    def _update_mic_level_widgets(self) -> None:
        vs = self.state.voice_state
        active_mic = vs.mic in (Mic.ADDRESS, Mic.COMMAND, Mic.INTERRUPT)
        lvl = self.state.mic_level if active_mic else 0.0
        db = self.state.mic_db if active_mic else -60.0
        # R40 + Orb contract: pass None when mic is not open so Core.SPEAKING TTS wave is never muted!
        self.orb.set_level(lvl if active_mic else None)
        self.expanded.update_mic_level(lvl, db, active=active_mic)
        self.compact.update_mic_level(lvl, db, active=active_mic)

    def _on_mic_level_fast_update(self) -> None:
        pass

    def on_teach_phrase_requested(self) -> None:
        if self.state.teachable_phrase is None:
            return
        self.state.teachable_phrase = None
        self.open_expanded("learning")

    def poll_voice(self, *, force: bool = False) -> bool:
        """Read Desktop.voice_state() strictly ONCE and update Orb + labels atomically."""
        expired = self._expire_stale_pending()
        hint_changed = self._refresh_clarification_hint()
        teach_cleared = self._validate_teachable_phrase()
        snap, changed = self.voice.poll_once()
        allowed = self.voice.is_voice_allowed()
        active_mic = snap.mic in (Mic.ADDRESS, Mic.COMMAND, Mic.INTERRUPT)
        lvl, db = self.voice.poll_level(snap) if active_mic else (0.0, -60.0)
        level_changed = (abs(lvl - self.state.mic_level) > 1e-4) or (abs(db - self.state.mic_db) > 0.05)
        self.state.mic_level = lvl
        self.state.mic_db = db
        if (
            not force
            and not changed
            and not expired
            and not hint_changed
            and not teach_cleared
            and allowed == self.state.voice_allowed
        ):
            if level_changed:
                self._update_mic_level_widgets()
                self._on_mic_level_fast_update()
            return False
        prev_vs = self.state.voice_state
        self.state.voice_state = snap
        self.state.voice_allowed = allowed
        entered_urgent = (
            (snap.core == Core.ERROR and prev_vs.core != Core.ERROR)
            or (snap.mic in (Mic.ERROR, Mic.UNKNOWN) and prev_vs.mic not in (Mic.ERROR, Mic.UNKNOWN))
        )
        if entered_urgent or (
            snap.core in (Core.STANDBY, Core.IDLE)
            and not self.state.has_active_decision()
            and not self.state.pending_clarification
        ):
            self.state.manual_collapsed = False
        self._apply_all()
        return True

    def open_expanded(self, page: str = "commands") -> None:
        self.state.surface = SurfaceMode.EXPANDED
        self.expanded.select_page(page)
        self._apply_all()

    def return_to_compact(self, *, collapse_to_orb: bool = True) -> None:
        self.state.surface = SurfaceMode.COMPACT
        self.state.manual_pinned = False
        self.state.manual_collapsed = collapse_to_orb
        self._apply_all()

    def open_compact_card(self) -> None:
        self.state.surface = SurfaceMode.COMPACT
        self.state.manual_collapsed = False
        self.state.manual_pinned = True
        self._apply_all()

    def collapse_compact(self) -> None:
        self.state.surface = SurfaceMode.COMPACT
        self.state.manual_pinned = False
        self.state.manual_collapsed = True
        self.state.compact_expanded = False
        self._apply_all()

    def clear_blocked_notice(self) -> None:
        self.state.blocked_second_request = None
        self._apply_all()

    def submit_command(self, text: str, card_id: str | None = None) -> None:
        clean = text.strip()
        if not clean:
            return
        if card_id is not None and card_id != self.state.card_id():
            return
        if self._expire_stale_pending() or self._draft_after_expiry:
            self._draft_after_expiry = ""
            self.state.draft_text = text
            self.state.last_result_text += " Черновик сохранён. Проверьте его перед новой отправкой."
            self._apply_all()
            return
        # Guard: NEVER drop an active pending decision or wipe draft on a second request!
        if self.state.has_active_decision():
            dec = self.state.pending_decision
            if (
                self._enable_calendar_edits
                and dec is not None
                and dec.skill == "CREATE_REMINDER"
                and dec.version > 0
                and self._handle_calendar_edit(dec, text, clean)
            ):
                return
            self.state.draft_text = text
            self.state.blocked_second_request = clean
            if self.state.surface == SurfaceMode.COMPACT:
                self.state.manual_pinned = True
            self._apply_all()
            return

        reply_nonce = ""
        had_clarification = self.state.pending_clarification is not None
        if had_clarification:
            reply_nonce = self.state.pending_clarification.nonce

        if had_clarification and not reply_nonce:
            self.state.draft_text = text
            self.state.last_result_text = "У вопроса нет идентификатора. Текст сохранён."
            self._apply_all()
            return
        self.state.draft_text = ""
        self.state.last_user_text = clean
        self.state.blocked_second_request = None
        self.state.teachable_phrase = None
        outcome = self.commands.submit_text(clean, reply_nonce=reply_nonce)
        if outcome.kind == "clarify_draft":
            self.state.draft_text = text
            self.state.last_result_text = outcome.message
            self.state.add_journal(clean, "Уточните запрос", "warn", outcome.message)
            self._apply_all()
            return
        if had_clarification and outcome.kind == "denied":
            # Host cleared the pending clarification; preserve typed text as draft without auto-resending!
            self.state.draft_text = text
            outcome.message = (
                f"{outcome.message} Предыдущий вопрос закрыт. "
                "Ваш текст сохранён в строке ввода — отправьте его повторно или измените."
            )
        self._consume_outcome(clean, outcome, independent=not reply_nonce)

    def answer_clarification(self, reply_text: str, card_id: str) -> None:
        if not card_id or card_id != self.state.card_id():
            return
        if self._expire_stale_pending():
            self._apply_all()
            return
        clar = self.state.pending_clarification
        if clar is None:
            return
        outcome = self.commands.submit_text(reply_text, reply_nonce=clar.nonce)
        if self.state.pending_clarification is not clar:
            return
        self._consume_outcome(f"{clar.command} → {reply_text}", outcome)

    def dismiss_clarification(self, card_id: str) -> None:
        if not card_id or card_id != self.state.card_id():
            return
        if self._expire_stale_pending():
            self._apply_all()
            return
        if self.state.pending_clarification is None:
            return
        clar = self.state.pending_clarification
        outcome = self.commands.decline(clar)
        if self.state.pending_clarification is not clar:
            return
        self.state.pending_clarification = None
        self.state.last_result_text = outcome.message
        ok = outcome.kind == "completed"
        self.state.add_journal(clar.command, "Вопрос сброшен" if ok else "Сброс отклонён",
                               "warn" if ok else "err", outcome.message)
        self._apply_all()

    def approve_decision(self, card_id: str) -> None:
        if not card_id or card_id != self.state.card_id():
            return
        if self._expire_stale_pending():
            self._apply_all()
            return
        dec = self.state.pending_decision
        if dec is None or dec.resolved:
            return
        # I06 guard: an unsubmitted or unclear edit in the input box must never confirm the old time.
        if (
            self._enable_calendar_edits
            and dec.skill == "CREATE_REMINDER"
            and dec.version > 0
            and self.state.draft_text.strip()
        ):
            self.state.last_result_text = (
                "Сначала отправьте поправку или очистите строку ввода и проверьте прежнее время."
            )
            self._apply_all()
            return
        if self.state.surface == SurfaceMode.COMPACT and self.compact.approve_blocked_in_compact:
            return
        outcome = self.commands.approve(dec)
        if self.state.pending_decision is not dec:
            return
        self._last_approved_decision = (dec, outcome)
        self.state.pending_decision = None
        self.state.blocked_second_request = None
        self.state.teachable_phrase = None
        self.state.last_result_text = outcome.message
        if outcome.kind == "completed":
            tone, status = "ok", "Подтверждено"
        elif outcome.kind == "waiting":
            tone, status = "warn", "Ожидание ответа"
        elif outcome.kind == "submitted":
            tone, status = "warn", "Передано Windows"
        elif outcome.kind == "unknown":
            tone, status = "err", "Результат не подтверждён"
        else:
            tone, status = "err", "Отклонено"
        self.state.add_journal(dec.command, status, tone, outcome.message)
        self.poll_voice(force=True)

    def _handle_calendar_edit(self, dec: PendingDecision, raw_text: str, clean: str) -> bool:
        """Route a follow-up text for an active I06 reminder card through Host capture_edit/apply_edit."""
        try:
            result = self.commands.submit_calendar_edit(dec.nonce, dec.version, clean)
        except (ValueError, KeyError):
            return False
        if self.state.pending_decision is not dec:
            return True
        status = result.get("status", "")
        if (
            status == "ASK"
            and result.get("version")
            and (result.get("preview") or {}).get("skill") == "CREATE_REMINDER"
        ):
            out = self.commands._interpret(clean, result)
            if out.decision is not None:
                dec.resolved = True
                self.state.last_user_text = clean
                self.state.draft_text = ""
                self.state.blocked_second_request = None
                self._consume_outcome(clean, out)
                return True
        if status == "SAME":
            self.state.draft_text = ""
            self.state.last_result_text = "Время осталось прежним. Проверьте карточку."
            self.state.add_journal(clean, "Без изменений", "warn", self.state.last_result_text)
            self._apply_all()
            return True
        if status == "CANCELLED":
            dec.resolved = True
            self.state.pending_decision = None
            self.state.blocked_second_request = None
            if result.get("reason") == "switch":
                self.state.draft_text = raw_text
                self.state.last_result_text = (
                    "Предложение отменено. Другая задача не запущена. Отправьте её отдельно."
                )
            else:
                self.state.draft_text = ""
                self.state.last_result_text = "Предложение отменено. Напоминание не создано."
            self.state.add_journal(clean, "Отменено", "warn", self.state.last_result_text)
            self.poll_voice(force=True)
            return True
        if status == "CLARIFY" or result.get("code") == "not_edit":
            self.state.draft_text = raw_text
            self.state.last_result_text = (
                str(result.get("message") or "") or "Уточните поправку. Время в карточке не менялось."
            )
            if "не менялось" not in self.state.last_result_text:
                self.state.last_result_text += " Время в карточке не менялось."
            self.state.add_journal(clean, "Уточните поправку", "warn", self.state.last_result_text)
            self._apply_all()
            return True
        if result.get("code") in ("stale", "changed"):
            dec.resolved = True
            self.state.pending_decision = None
            self.state.blocked_second_request = None
        self.state.draft_text = raw_text
        self.state.last_result_text = "Проверьте состояние и срок предложения. Текст сохранён."
        self._apply_all()
        return True

    def reject_decision(self, card_id: str) -> None:
        if not card_id or card_id != self.state.card_id():
            return
        if self._expire_stale_pending():
            self._apply_all()
            return
        dec = self.state.pending_decision
        if dec is None:
            return
        outcome = self.commands.decline(dec)
        if self.state.pending_decision is not dec:
            return
        self.state.pending_decision = None
        self.state.blocked_second_request = None
        self.state.last_result_text = outcome.message
        ok = outcome.kind == "completed"
        self.state.add_journal(dec.command, "Отменено владельцем" if ok else "Отмена отклонена",
                               "warn" if ok else "err", outcome.message)
        self.poll_voice(force=True)

    def inject_pending_decision(self, decision: PendingDecision) -> None:
        """Laboratory helper for boundary-mocked Windows window-close review scenarios."""
        self._expire_stale_pending()
        if self.state.has_active_decision():
            self.state.blocked_second_request = decision.command
            self._apply_all()
            return
        self.state.pending_decision = decision
        self.state.pending_clarification = None
        self.state.blocked_second_request = None
        self.state.last_user_text = decision.command
        self.state.last_result_text = "План подготовлен — проверьте точную цель и примите решение."
        self.state.add_journal(decision.command, "Ожидает решения", "warn", decision.target_full)
        self._apply_all()

    def _consume_outcome(self, command: str, outcome, *, independent: bool = False) -> None:
        self.state.pending_clarification = None
        self.state.teachable_phrase = None
        raw = outcome.raw or {}
        if outcome.kind == "decision" and outcome.decision is not None:
            self.state.pending_decision = outcome.decision
            self.state.last_result_text = outcome.message
            self.state.last_diagnostic_summary = (
                f"skill={outcome.decision.skill} · code={outcome.decision.code} · "
                f"until={int(outcome.decision.until)}"
            )
            self.state.add_journal(command, "Ожидает решения", "warn", outcome.decision.target_full)
        elif outcome.kind == "clarification" and outcome.clarification is not None:
            self.state.pending_clarification = outcome.clarification
            self.state.last_result_text = outcome.message
            self.state.last_diagnostic_summary = (
                f"clarification={outcome.clarification.code} · until={int(outcome.clarification.until)}"
            )
            self.state.add_journal(command, "Уточнение", "warn", outcome.message)
        elif outcome.kind == "completed":
            self.state.last_result_text = outcome.message
            self.state.last_diagnostic_summary = (
                f"status={raw.get('status', 'OK')} · skill={raw.get('skill', '-')}"
            )
            self.state.add_journal(command, "Выполнено", "ok", outcome.message)
        elif outcome.kind == "waiting":
            self.state.last_result_text = outcome.message
            self.state.last_diagnostic_summary = (
                f"status=WAITING · code={raw.get('code', '-')}"
            )
            self.state.add_journal(command, "Ожидание ответа", "warn", outcome.message)
        elif outcome.kind == "submitted":
            self.state.last_result_text = outcome.message
            self.state.last_diagnostic_summary = (
                f"status=SUBMITTED · skill={raw.get('skill', '-')}"
            )
            self.state.add_journal(command, "Передано Windows", "warn", outcome.message)
        elif outcome.kind == "unknown":
            self.state.last_result_text = outcome.message
            self.state.last_diagnostic_summary = (
                f"status=UNKNOWN · code={raw.get('code', '-')}"
            )
            self.state.add_journal(command, "Результат не подтверждён", "err", outcome.message)
        else:
            self.state.last_result_text = outcome.message
            self.state.last_diagnostic_summary = (
                f"status={raw.get('status', 'DENIED')} · code={raw.get('code', '-')}"
            )
            self.state.add_journal(command, "Отклонено", "err", outcome.message)
            if independent and raw.get("status") == "DENIED" and raw.get("code") == "unsupported":
                self.state.teachable_phrase = self._is_phrase_teachable(command)
        self.poll_voice(force=True)

    def request_interrupt(self) -> None:
        self.voice.request_interrupt()
        self.poll_voice(force=True)

    def request_toggle_voice(self) -> None:
        self.voice.request_toggle_voice()
        self.poll_voice(force=True)

    # Independent screen recording simulation boundary
    def set_recording_allowed(self, allowed: bool) -> None:
        self.state.recording_allowed = bool(allowed)
        if not allowed and self.state.recording_active:
            self.stop_recording()
        else:
            self._apply_all()

    def start_recording(self) -> bool:
        if not self.state.recording_allowed or self.state.recording_active:
            return False
        self.state.recording_active = True
        self.state.recording_seconds = 0
        self._rec_timer.start()
        self._apply_all()
        return True

    def stop_recording(self) -> None:
        if not self.state.recording_active:
            return
        mm, ss = divmod(self.state.recording_seconds, 60)
        self.state.last_recording_duration = f"{mm:02d}:{ss:02d}"
        self.state.recording_active = False
        self._rec_timer.stop()
        self._apply_all()

    def _tick_recording(self) -> None:
        self._expire_stale_pending()
        self._refresh_clarification_hint()
        self.state.recording_seconds += 1
        self._apply_all()

    def recording_status_summary(self) -> str:
        if self.state.recording_active:
            mm, ss = divmod(self.state.recording_seconds, 60)
            return f"активна ({mm:02d}:{ss:02d})"
        if self.state.last_recording_duration:
            return f"остановлена (последняя длительность {self.state.last_recording_duration})"
        if self.state.recording_allowed:
            return "разрешена на сеанс, не запущена"
        return "разрешение выключено, не активна"

    def save_settings_isolated(self) -> None:
        """R40: service message stays on Settings page and NEVER overwrites header voice status/warning."""
        self.expanded.show_settings_feedback(
            "В демонстрационном окне настройки доступны только для просмотра. Изменений нет."
        )

    def show_initial(self) -> None:
        self._apply_all(show_windows=True)

    def _apply_all(self, *, show_windows: bool = False) -> None:
        # VoiceState from Desktop is NEVER overwritten by pending_decision!
        vs = self.state.voice_state
        self.orb.set_state(vs)
        self._update_mic_level_widgets()
        self.state.recompute_compact_expanded()

        if self.state.surface == SurfaceMode.EXPANDED:
            self.compact.hide()
            self.expanded.mount_orb(self.orb)
            self.orb.set_side(44)
            self.expanded.apply_state(self.state)
            if show_windows or not self.expanded.isVisible():
                self.expanded.show()
        else:
            self.expanded.hide()
            self.compact.mount_orb(self.orb)
            self.orb.set_side(self.compact.target_orb_size(self.state))
            anchor = self.state.compact_pos or (
                self._workarea.right() - ORB_COLLAPSED_SIDE - 16,
                self._workarea.bottom() - ORB_COLLAPSED_SIDE - 16,
            )
            self.compact.apply_state(self.state, anchor)
            if show_windows or not self.compact.isVisible():
                # WA_ShowWithoutActivating ensures automatic show NEVER steals focus from background editor!
                self.compact.show()
        self.state_changed.emit(self.state)

    def close_all(self) -> None:
        self.stop_polling()
        self._rec_timer.stop()
        self.compact.hide()
        self.expanded.hide()
        self.orb.set_animated(False)
        self.compact.close()
        self.expanded.close()
        self.orb.close()
        self.orb.deleteLater()
        app = QApplication.instance()
        if app is not None:
            app.processEvents()
