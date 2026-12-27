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
from .state import BehaviorMode, PendingDecision, QuickAction, SurfaceMode, UIState
from .window import ExpandedWindow


_AUDIO_UNDO_SKILLS = frozenset(
    {
        "SET_VOLUME",
        "VOLUME_UP",
        "VOLUME_DOWN",
        "MUTE",
        "UNMUTE",
        "AUDIO_OUTPUT_TOGGLE",
        "AUDIO_OUTPUT_HEADPHONES",
        "AUDIO_OUTPUT_SPEAKERS",
    }
)


def _format_media_subtitle(raw: dict | None) -> str:
    info = raw.get("media_info") if isinstance(raw, dict) else None
    if not isinstance(info, dict):
        return ""
    source_label = str(info.get("source_label") or "").strip()
    title = str(info.get("title") or "").strip()
    artist = str(info.get("artist") or "").strip()
    if not title:
        return ""
    item = f"{artist} — {title}" if artist else title
    return f"{source_label} · {item}" if source_label else item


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
        self.orb = Orb(side=68, state=self.state.voice_state, backend=orb_backend, animated=animated)
        self.compact = CompactCompanion()
        self.expanded = ExpandedWindow(animated=animated)
        self.compact.set_workarea(self._workarea)
        self.expanded.set_workarea(self._workarea)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(40)
        self._poll_timer.timeout.connect(self.poll_voice)

        self._rec_timer = QTimer(self)
        self._rec_timer.setInterval(1000)
        self._rec_timer.timeout.connect(self._tick_recording)

        self._stage_timer = QTimer(self)
        self._stage_timer.setInterval(1000)
        self._stage_timer.timeout.connect(self._tick_stage_live)

        self._wire_signals()
        self._sync_stage_live_data()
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
            for sig_name, slot in (
                ("push_to_talk_requested", self.trigger_push_to_talk),
                ("spoken_mode_cycle_requested", self.cycle_spoken_mode),
                ("edit_decision_in_input_requested", self.edit_decision_in_input),
                ("cancel_background_requested", self.cancel_background),
                ("dictation_apply_requested", self.apply_dictation),
                ("dictation_cancel_requested", self.cancel_dictation),
                ("suggestion_run_requested", self.run_voice_suggestion),
                ("suggestion_edit_requested", self.edit_voice_suggestion),
                ("suggestion_teach_requested", self.teach_voice_suggestion),
                ("suggestion_dismiss_requested", self.dismiss_voice_suggestion),
                ("quick_action_requested", self.run_quick_action),
            ):
                sig = getattr(view, sig_name, None)
                if sig is not None:
                    sig.connect(slot)

        self.compact.expand_requested.connect(self.open_expanded)
        self.compact.collapse_requested.connect(self.collapse_compact)
        self.compact.open_card_requested.connect(self.open_compact_card)
        self.compact.position_changed.connect(self._on_compact_moved)
        self.compact.position_committed.connect(self._on_compact_pos_committed)
        self.compact.spoken_mode_selected.connect(self.set_spoken_mode)
        self.compact.behavior_selected.connect(self.set_behavior_code)
        self.compact.open_page_requested.connect(self.open_expanded)
        self.compact.hide_to_tray_requested.connect(self.hide_to_tray)
        self.compact.exit_requested.connect(self.request_exit)
        self.expanded.to_compact_requested.connect(self.return_to_compact)
        self.expanded.behavior_toggle_requested.connect(self.toggle_behavior)
        self.expanded.settings_save_requested.connect(self.save_settings_isolated)
        self.expanded.teach_phrase_requested.connect(self.on_teach_phrase_requested)

    def start_polling(self) -> None:
        if not self._poll_timer.isActive():
            self._poll_timer.start()
        if not self._stage_timer.isActive():
            self._stage_timer.start()

    def stop_polling(self) -> None:
        self._poll_timer.stop()
        self._stage_timer.stop()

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

    def set_behavior_code(self, code: str) -> None:
        self.set_behavior(BehaviorMode.AUTO_EXPAND if code == "A" else BehaviorMode.SILENT)

    def toggle_behavior(self) -> None:
        nxt = BehaviorMode.AUTO_EXPAND if self.state.behavior == BehaviorMode.SILENT else BehaviorMode.SILENT
        self.set_behavior(nxt)

    def set_spoken_mode(self, mode: str) -> None:
        norm = mode if mode in ("always", "voice_only", "off") else "off"
        if self.state.spoken_mode != norm:
            self.state.spoken_mode = norm
            self._apply_all()

    def hide_to_tray(self) -> None:
        self.return_to_compact(collapse_to_orb=True)

    def request_exit(self) -> None:
        self.close_all()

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
        if (
            text.strip()
            and getattr(self.commands.host, "policy", "strict_lab") == "ergonomic"
            and (self.state.has_active_decision() or self.state.has_active_clarification())
        ):
            new_until = self.commands.extend_pending()
            if new_until is not None:
                if self.state.pending_decision is not None and not self.state.pending_decision.resolved:
                    self.state.pending_decision.until = float(new_until)
                if self.state.pending_clarification is not None:
                    self.state.pending_clarification.until = float(new_until)

    def _focus_active_input(self) -> None:
        target = self.expanded.cmd_input if self.state.surface == SurfaceMode.EXPANDED else self.compact.cmd_input
        target.setFocus()
        target.end(False)

    def _on_compact_moved(self, x: int, y: int) -> None:
        self.state.compact_pos = (x, y)

    def _on_compact_pos_committed(self, x: int, y: int) -> None:
        self.state.compact_pos = (int(x), int(y))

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
            self.state.window_choices = ()
            self.state.blocked_second_request = None
            self.state.last_result_text = "Срок уточняющего вопроса истёк. Действие не выполнялось."
            self.state.add_journal(
                clar.command,
                "Вопрос истёк",
                "warn",
                "Срок уточняющего вопроса истёк. Действие не выполнялось.",
            )
            expired_any = True
        if self.state.is_dictation_expired(now):
            item = self.state.pending_dictation
            assert item is not None
            self.state.pending_dictation = None
            self.state.last_result_text = "Срок проверки диктовки истёк. Повторите фразу."
            self.state.add_journal(
                item.raw_text,
                "Диктовка истекла",
                "warn",
                self.state.last_result_text,
                source="voice",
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

    def _sync_stage_live_data(self) -> bool:
        rem = self.commands.active_timer_remaining()
        up = self.commands.upcoming_reminders(limit=3)
        changed = (rem != self.state.timer_remaining_sec) or (up != self.state.upcoming_reminders)
        self.state.timer_remaining_sec = rem
        self.state.upcoming_reminders = up
        return changed

    def _tick_stage_live(self) -> None:
        if self._sync_stage_live_data():
            apply_live = getattr(self.expanded, "apply_stage_live_data", None)
            if callable(apply_live):
                apply_live(self.state)

    def _update_mic_level_widgets(self) -> None:
        vs = self.state.voice_state
        active_mic = vs.mic in (Mic.ADDRESS, Mic.COMMAND, Mic.INTERRUPT)
        lvl = self.state.mic_level if active_mic else 0.0
        db = self.state.mic_db if active_mic else -60.0
        # Live Orb pulsation: real assistant speech_level during Core.SPEAKING, real mic_level under R40,
        # or None when audio worker callback is absent / idle.
        if vs.core == Core.SPEAKING and self.voice._speech_level_fn is not None:
            self.orb.set_level(min(1.0, self.state.speech_level * 1.25))
        elif active_mic and self.voice._level_fn is not None:
            self.orb.set_level(lvl)
        else:
            self.orb.set_level(None)
        # R40 invariant: MicLevelMeter is ALWAYS fed strictly from mic_level (never speech_level).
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
        live_changed = self._sync_stage_live_data() if force else False
        snap, changed = self.voice.poll_once()
        allowed = self.voice.is_voice_allowed()
        active_mic = snap.mic in (Mic.ADDRESS, Mic.COMMAND, Mic.INTERRUPT)
        lvl, db = self.voice.poll_level(snap) if active_mic else (0.0, -60.0)
        sp_lvl, sp_db = self.voice.poll_speech_level(snap) if snap.core == Core.SPEAKING else (0.0, -60.0)
        level_changed = (
            (abs(lvl - self.state.mic_level) > 1e-4)
            or (abs(db - self.state.mic_db) > 0.05)
            or (abs(sp_lvl - self.state.speech_level) > 1e-4)
            or (abs(sp_db - self.state.speech_db) > 0.05)
        )
        self.state.mic_level = lvl
        self.state.mic_db = db
        self.state.speech_level = sp_lvl
        self.state.speech_db = sp_db
        if (
            not force
            and not changed
            and not expired
            and not hint_changed
            and not teach_cleared
            and not live_changed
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
            or (snap.mic == Mic.ERROR and prev_vs.mic != Mic.ERROR)
            or (
                self.state.behavior == BehaviorMode.AUTO_EXPAND
                and snap.mic == Mic.UNKNOWN
                and prev_vs.mic != Mic.UNKNOWN
            )
        )
        if entered_urgent:
            self.state.manual_collapsed = False
        self._apply_all()
        return True

    def open_expanded(self, page: str = "commands") -> None:
        self.state.surface = SurfaceMode.EXPANDED
        self.expanded.select_page(page)
        self._sync_stage_live_data()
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
        self.state.voice_suggestion = None
        if self.state.pending_dictation is not None:
            uid = self.state.pending_dictation.uid
            self.state.pending_dictation = None
            voice_obj = getattr(self.commands.client, "voice", None)
            if voice_obj is not None and hasattr(voice_obj, "discard_preview"):
                voice_obj.discard_preview(uid)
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
        self._consume_outcome(clean, outcome, independent=not reply_nonce, source="text")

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
        self.state.window_choices = ()
        self.state.last_result_text = outcome.message
        ok = outcome.kind == "completed"
        self.state.add_journal(clar.command, "Вопрос сброшен" if ok else "Сброс отклонён",
                               "warn" if ok else "err", outcome.message)
        self._apply_all()

    def approve_decision(self, card_id: str, *, source: str = "text") -> None:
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
        self.state.voice_suggestion = None
        self.state.quick_actions = self._extract_quick_actions(dec.command, outcome)
        self.state.last_result_text = outcome.message
        if outcome.kind == "completed":
            tone, status = "ok", ("Выполнено" if (outcome.raw or {}).get("status") == "SUBMITTED" else "Подтверждено")
        elif outcome.kind == "waiting":
            tone, status = "warn", "Ожидание ответа"
        elif outcome.kind == "submitted":
            tone, status = "warn", "Передано Windows"
        elif outcome.kind == "unknown":
            tone, status = "err", "Результат не подтверждён"
        else:
            tone, status = "err", "Отклонено"
        media_sub = _format_media_subtitle(outcome.raw) if outcome.kind == "completed" else ""
        self.state.add_journal(dec.command, status, tone, outcome.message, source=source, subtitle=media_sub)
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

    def reject_decision(self, card_id: str, *, source: str = "text") -> None:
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
        self.state.quick_actions = []
        self.state.last_result_text = outcome.message
        ok = outcome.kind == "completed"
        self.state.add_journal(dec.command, "Отменено владельцем" if ok else "Отмена отклонена",
                               "warn" if ok else "err", outcome.message, source=source)
        self.poll_voice(force=True)

    def edit_decision_in_input(self, card_id: str) -> None:
        if not card_id or card_id != self.state.card_id():
            return
        if self._expire_stale_pending():
            self._apply_all()
            return
        dec = self.state.pending_decision
        if dec is None:
            return
        cmd_text = dec.command
        outcome = self.commands.decline(dec)
        if self.state.pending_decision is not dec:
            return
        self.state.pending_decision = None
        self.state.blocked_second_request = None
        self.state.quick_actions = []
        ok = outcome.kind == "completed"
        self.state.last_result_text = (
            "Предложение перенесено в строку ввода. Измените команду и отправьте заново."
            if ok
            else outcome.message
        )
        self.state.add_journal(
            cmd_text,
            "Перенесено в ввод" if ok else "Отмена отклонена",
            "warn" if ok else "err",
            self.state.last_result_text,
        )
        if ok:
            self.set_draft(cmd_text)
            if self.state.surface == SurfaceMode.COMPACT:
                self.state.manual_collapsed = False
                self.state.manual_pinned = True
        self.poll_voice(force=True)
        if ok:
            self._focus_active_input()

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

    def _extract_quick_actions(self, command: str, outcome) -> list[QuickAction]:
        raw = getattr(outcome, "raw", None)
        if not isinstance(raw, dict) or raw.get("status") != "SUCCEEDED":
            return []
        created = raw.get("created_reminder")
        if isinstance(created, dict) and created.get("id"):
            base = {
                "id": str(created["id"]),
                "deadline": int(created.get("deadline", 0)),
                "body": str(created.get("body", "")),
                "local": str(created.get("local", "")),
                "command": command,
            }
            return [
                QuickAction("edit_reminder_time", "Изменить время", dict(base)),
                QuickAction("cancel_reminder", "Отменить напоминание", dict(base)),
            ]
        deleted = raw.get("deleted_reminder")
        if isinstance(deleted, dict) and deleted.get("body"):
            return [
                QuickAction(
                    "restore_reminder",
                    "Восстановить",
                    {
                        "id": str(deleted.get("id", "")),
                        "deadline": int(deleted.get("deadline", 0)),
                        "body": str(deleted.get("body", "")),
                        "local": str(deleted.get("local", "")),
                    },
                ),
            ]
        prior = raw.get("prior_audio")
        skill = str(raw.get("skill") or "")
        if isinstance(prior, dict) and skill in _AUDIO_UNDO_SKILLS:
            undoable = (
                (skill in ("MUTE", "UNMUTE") and "muted" in prior)
                or (skill in ("SET_VOLUME", "VOLUME_UP", "VOLUME_DOWN") and "level" in prior)
                or (
                    skill in ("AUDIO_OUTPUT_TOGGLE", "AUDIO_OUTPUT_HEADPHONES", "AUDIO_OUTPUT_SPEAKERS")
                    and prior.get("output") in ("headphones", "speakers")
                )
            )
            if undoable:
                return [
                    QuickAction(
                        "undo_audio",
                        "Вернуть звук",
                        {"skill": skill, "prior_audio": dict(prior)},
                    ),
                ]
        shot_dir = str(raw.get("screenshots_dir") or "").strip()
        if raw.get("skill") == "SCREENSHOT" and shot_dir:
            return [
                QuickAction(
                    "open_screenshots_dir",
                    "Открыть папку снимков",
                    {"path": shot_dir},
                ),
            ]
        return []

    def _on_outcome_consumed(self, command: str, outcome, *, source: str = "text") -> None:
        pass

    def _on_reminders_mutated(self) -> None:
        pass

    def _consume_outcome(self, command: str, outcome, *, independent: bool = False, source: str = "text") -> None:
        self.state.pending_clarification = None
        self.state.window_choices = ()
        self.state.teachable_phrase = None
        self.state.voice_suggestion = None
        self.state.quick_actions = self._extract_quick_actions(command, outcome)
        raw = outcome.raw or {}
        if outcome.kind == "decision" and outcome.decision is not None:
            self.state.pending_decision = outcome.decision
            self.state.last_result_text = outcome.message
            self.state.last_diagnostic_summary = (
                f"skill={outcome.decision.skill} · code={outcome.decision.code} · "
                f"until={int(outcome.decision.until)}"
            )
            self.state.update_pending_journal_or_add(
                command, "Ожидает решения", "warn", outcome.decision.target_full, source=source
            )
        elif outcome.kind == "clarification" and outcome.clarification is not None:
            self.state.pending_clarification = outcome.clarification
            if outcome.clarification.code == "ask_window":
                self.state.window_choices = tuple(outcome.clarification.options)
            self.state.last_result_text = outcome.message
            self.state.last_diagnostic_summary = (
                f"clarification={outcome.clarification.code} · until={int(outcome.clarification.until)}"
            )
            self.state.update_pending_journal_or_add(command, "Уточнение", "warn", outcome.message, source=source)
        elif outcome.kind == "completed":
            self.state.last_result_text = outcome.message
            self.state.last_diagnostic_summary = (
                f"status={raw.get('status', 'OK')} · skill={raw.get('skill', '-')}"
            )
            self.state.update_pending_journal_or_add(
                command,
                "Выполнено",
                "ok",
                outcome.message,
                source=source,
                subtitle=_format_media_subtitle(raw),
            )
        elif outcome.kind == "waiting":
            self.state.last_result_text = outcome.message
            self.state.last_diagnostic_summary = (
                f"status=WAITING · code={raw.get('code', '-')}"
            )
            self.state.update_pending_journal_or_add(command, "Ожидание ответа", "warn", outcome.message, source=source)
        elif outcome.kind == "submitted":
            self.state.last_result_text = outcome.message
            self.state.last_diagnostic_summary = (
                f"status=SUBMITTED · skill={raw.get('skill', '-')}"
            )
            self.state.update_pending_journal_or_add(command, "Передано Windows", "warn", outcome.message, source=source)
        elif outcome.kind == "unknown":
            self.state.last_result_text = outcome.message
            self.state.last_diagnostic_summary = (
                f"status=UNKNOWN · code={raw.get('code', '-')}"
            )
            self.state.update_pending_journal_or_add(
                command, "Результат не подтверждён", "err", outcome.message, source=source
            )
        else:
            self.state.last_result_text = outcome.message
            self.state.last_diagnostic_summary = (
                f"status={raw.get('status', 'DENIED')} · code={raw.get('code', '-')}"
            )
            self.state.update_pending_journal_or_add(command, "Отклонено", "err", outcome.message, source=source)
            if independent and raw.get("status") == "DENIED" and raw.get("code") == "unsupported":
                self.state.teachable_phrase = self._is_phrase_teachable(command)
        self._on_outcome_consumed(command, outcome, source=source)
        self.poll_voice(force=True)

    def trigger_push_to_talk(self) -> None:
        self.voice.trigger_push_to_talk()
        self.poll_voice(force=True)

    def cycle_spoken_mode(self) -> None:
        cur = self.state.spoken_mode
        self.state.spoken_mode = {"always": "voice_only", "voice_only": "off", "off": "always"}.get(cur, "always")
        self._apply_all()

    def cancel_background(self) -> None:
        self.state.waiting_label = ""
        self.state.waiting_cancellable = False
        self._apply_all()

    def apply_dictation(self, uid: str, skill: str, text: str) -> None:
        if self.state.pending_dictation is not None and self.state.pending_dictation.uid == uid:
            self.state.pending_dictation = None
            self._apply_all()

    def cancel_dictation(self, uid: str) -> None:
        if self.state.pending_dictation is not None and (not uid or self.state.pending_dictation.uid == uid):
            self.state.pending_dictation = None
            self._apply_all()

    def run_voice_suggestion(self) -> None:
        sug = self.state.voice_suggestion
        if sug is None:
            return
        phrase = sug.suggestion.strip()
        self.state.voice_suggestion = None
        self.state.teachable_phrase = None
        if sug.edit_ticket:
            voice_obj = getattr(self.commands.client, "voice", None)
            if voice_obj is not None and hasattr(voice_obj, "take_correction"):
                taken = voice_obj.take_correction(sug.edit_ticket)
                if taken:
                    phrase = taken
        if not phrase:
            self._apply_all()
            return
        self.submit_command(phrase)

    def edit_voice_suggestion(self) -> None:
        sug = self.state.voice_suggestion
        if sug is None:
            return
        text_to_edit = sug.suggestion.strip() or sug.recognized.strip()
        if sug.edit_ticket:
            voice_obj = getattr(self.commands.client, "voice", None)
            if voice_obj is not None and hasattr(voice_obj, "take_correction"):
                taken = voice_obj.take_correction(sug.edit_ticket)
                if taken:
                    text_to_edit = taken
        self.state.voice_suggestion = None
        self.set_draft(text_to_edit)
        if self.state.surface == SurfaceMode.COMPACT:
            self.state.manual_collapsed = False
            self.state.manual_pinned = True
        self._apply_all()
        self._focus_active_input()

    def teach_voice_suggestion(self) -> None:
        sug = self.state.voice_suggestion
        if sug is None:
            return
        if self.state.teachable_phrase is None and sug.recognized:
            self.state.teachable_phrase = self._is_phrase_teachable(sug.recognized)
        self.state.voice_suggestion = None
        if self.state.teachable_phrase is not None:
            self.on_teach_phrase_requested()
        else:
            self._apply_all()

    def dismiss_voice_suggestion(self) -> None:
        sug = self.state.voice_suggestion
        if sug is None:
            return
        if sug.edit_ticket:
            voice_obj = getattr(self.commands.client, "voice", None)
            if voice_obj is not None and hasattr(voice_obj, "take_correction"):
                voice_obj.take_correction(sug.edit_ticket)
        self.state.voice_suggestion = None
        self._apply_all()

    def acknowledge_due_notices(self) -> None:
        self.state.unread_count = 0
        self._apply_all()

    def run_quick_action(self, action_id: str) -> None:
        if action_id == "ack_due":
            self.acknowledge_due_notices()
            return
        action = next((a for a in self.state.quick_actions if a.action_id == action_id), None)
        if action is None:
            return
        payload = action.payload
        if action_id == "cancel_reminder":
            uid = str(payload.get("id") or "")
            if not uid:
                return
            outcome = self.commands.cancel_reminder_by_id(uid)
            self._consume_outcome("Отменить напоминание", outcome, independent=False, source="text")
            return
        if action_id == "edit_reminder_time":
            uid = str(payload.get("id") or "")
            if not uid:
                return
            outcome = self.commands.cancel_reminder_by_id(uid)
            cmd_draft = str(payload.get("command") or "").strip()
            if not cmd_draft or cmd_draft.startswith("Восстановить напоминание:"):
                body = str(payload.get("body") or "").strip()
                cmd_draft = f"напомни {body}" if body else ""
            self.state.quick_actions = []
            if outcome.kind == "completed":
                self.state.last_result_text = (
                    "Напоминание снято — измените время в строке ввода и отправьте снова."
                )
                self.state.add_journal("Изменить время", "Снято для правки", "ok", outcome.message)
                self.set_draft(cmd_draft)
                if self.state.surface == SurfaceMode.COMPACT:
                    self.state.manual_collapsed = False
                    self.state.manual_pinned = True
                self._on_reminders_mutated()
                self.poll_voice(force=True)
                self._focus_active_input()
            else:
                self._consume_outcome("Изменить время напоминания", outcome, independent=False, source="text")
            return
        if action_id == "restore_reminder":
            deadline = int(payload.get("deadline") or 0)
            body = str(payload.get("body") or "").strip()
            if not deadline or not body:
                return
            outcome = self.commands.restore_reminder(deadline, body)
            self._consume_outcome(f"Восстановить напоминание: {body}", outcome, independent=False, source="text")
            return
        if action_id == "undo_audio":
            skill = str(payload.get("skill") or "")
            prior = payload.get("prior_audio")
            if not isinstance(prior, dict):
                return
            cmd = ""
            if skill in ("MUTE", "UNMUTE") and "muted" in prior:
                cmd = "выключи звук" if prior["muted"] else "включи звук"
            elif skill in ("SET_VOLUME", "VOLUME_UP", "VOLUME_DOWN") and "level" in prior:
                lvl = max(0, min(100, int(prior["level"])))
                cmd = f"громкость {lvl}"
            elif skill in ("AUDIO_OUTPUT_TOGGLE", "AUDIO_OUTPUT_HEADPHONES", "AUDIO_OUTPUT_SPEAKERS"):
                out_role = prior.get("output")
                if out_role == "headphones":
                    cmd = "звук в наушники"
                elif out_role == "speakers":
                    cmd = "звук на колонки"
            if not cmd:
                return
            self.state.quick_actions = []
            self.submit_command(cmd)
            return
        if action_id == "open_screenshots_dir":
            folder = str(payload.get("path") or "").strip()
            if folder:
                try:
                    import os
                    from pathlib import Path

                    p = Path(folder)
                    if p.is_dir():
                        os.startfile(str(p))
                        self.state.last_result_text = f"Открыта папка снимков: {p}"
                        self._apply_all()
                except OSError:
                    self.state.last_result_text = "Не удалось открыть папку снимков."
                    self._apply_all()
            return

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
            self.orb.set_side(self.expanded.target_orb_size())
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
        self._stage_timer.stop()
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
