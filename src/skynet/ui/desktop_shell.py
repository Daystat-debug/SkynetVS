"""Production Desktop 3.2 shell bound to a single skynet.desk.Desktop owner.

Strict single-instance lifecycle:
- Reuses Desktop's single Host, Console, Windows port, Speech, Tray, and profile DB.
- Owns ONE native Orb widget transferred between CompactCompanion and ExpandedWindow.
- Enables real I06 calendar reminder revision, real Reminders/Timer, Core Chat,
  Learning/Memory, Windows/Recording, Settings (R39/F06), and Voice/Diagnostics.
- Never uses synthetic VoiceState, fake recording timers, fixed clocks, or verification imports.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from skynet.indication import Mic
from .coordinator import DesktopShellCoordinator
from .pages import (
    APP_VERSION,
    CoreChatPage,
    DiagnosticsPage,
    Import089Wizard,
    LabUpdatePanel,
    LearningPage,
    RemindersPage,
    SettingsPage,
    WindowsRecordingPage,
)
from .service import HostCommandService, VoiceSourceAdapter
from .state import BehaviorMode, SurfaceMode


class ProductionDesktopShell(DesktopShellCoordinator):
    """Full Desktop 3.2 shell running on top of a real skynet.desk.Desktop controller."""

    def __init__(
        self,
        desktop,
        *,
        orb_backend: str = "auto",
        animated: bool = True,
        workarea: QRect | None = None,
    ):
        self.desktop = desktop
        self._want_animated = bool(animated)
        self._active = False
        self._shut_down = False
        if getattr(desktop, "modern_shell", None) is None:
            desktop.modern_shell = self
        if workarea is None:
            screen = QApplication.primaryScreen()
            workarea = QRect(screen.availableGeometry()) if screen is not None else QRect(0, 0, 1536, 816)

        voice = VoiceSourceAdapter.from_desktop(desktop)
        commands = HostCommandService(desktop.client)
        super().__init__(
            commands,
            voice,
            orb_backend=orb_backend,
            animated=animated,
            workarea=workarea,
            enable_calendar_edits=True,
        )

        # Production metadata (real profile name & version, zero lab simulation markers)
        self.state.is_production = True
        self.state.app_version = APP_VERSION
        self.state.profile_label = desktop.host.profile.path.name
        mode_opt = str(desktop.options.get("compact_mode", "B"))
        self.state.behavior = BehaviorMode.AUTO_EXPAND if mode_opt == "A" else BehaviorMode.SILENT

        # Build and install all 6 real Desktop 3.2 pages
        self.reminders_page = RemindersPage(desktop, self.expanded)
        self.chat_page = CoreChatPage(desktop, self.expanded)
        self.learning_page = LearningPage(desktop, self.expanded)
        self.windows_page = WindowsRecordingPage(desktop, self.expanded)
        self.settings_page = SettingsPage(desktop, self.expanded)
        self.diagnostics_page = DiagnosticsPage(desktop, self._orb_backend_label, self.expanded)

        self.expanded.install_production_pages(
            {
                "reminders": self.reminders_page,
                "chat": self.chat_page,
                "learning": self.learning_page,
                "capture": self.windows_page,
                "settings": self.settings_page,
                "diagnostics": self.diagnostics_page,
            },
            app_version=APP_VERSION,
            profile_label=self.state.profile_label,
        )
        self.expanded.setWindowIcon(desktop.windowIcon())
        self.compact.setWindowIcon(desktop.windowIcon())
        self.expanded._close_handler = self._on_expanded_close

        # Wire real page signals
        self.expanded.switch_to_classic_requested.connect(desktop.open_classic_ui)
        self.expanded.page_selected.connect(self._on_page_selected)
        self.reminders_page.command_requested.connect(self._run_page_command)
        self.reminders_page.decision_proposed.connect(self._present_external_proposal)
        self.reminders_page.state_refreshed.connect(self._after_page_mutation)
        self.learning_page.decision_proposed.connect(self._present_external_proposal)
        self.learning_page.state_refreshed.connect(self._after_page_mutation)
        self.windows_page.command_requested.connect(self._run_page_command)
        self.settings_page.switch_to_classic_requested.connect(desktop.open_classic_ui)
        self.settings_page.compact_mode_changed.connect(self._on_compact_mode_saved)
        self.settings_page.open_updates_requested.connect(lambda: self.open_expanded("diagnostics"))

        # In production, Stop Recording button stops the REAL recorder through Desktop!
        for view in (self.compact, self.expanded):
            try:
                view.stop_recording_requested.disconnect(self.stop_recording)
            except (TypeError, RuntimeError):
                pass
            view.stop_recording_requested.connect(desktop.stop_recording)

        self.expanded.select_page("commands")

    def _orb_backend_label(self) -> str:
        if getattr(self.orb.volume, "software", True):
            return "CPU резерв (llvmpipe)" if self.orb.fallback else "CPU резерв"
        return "GPU OpenGL"

    def _run_page_command(self, text: str) -> None:
        self.open_expanded("commands")
        self.submit_command(text, self.state.card_id())

    def _present_external_proposal(self, label: str, raw: dict) -> None:
        """Display a Host ASK proposal prepared by Reminders/Learning on the real Commands card."""
        outcome = self.commands._interpret(label, raw)
        self.state.last_user_text = label
        self.open_expanded("commands")
        self._consume_outcome(label, outcome)

    def _after_page_mutation(self) -> None:
        self._refresh_clarification_hint()
        self.poll_voice(force=True)
        self.desktop.refresh_facts()

    def _on_compact_mode_saved(self, mode_code: str) -> None:
        self.set_behavior(BehaviorMode.AUTO_EXPAND if mode_code == "A" else BehaviorMode.SILENT)

    def _on_page_selected(self, key: str) -> None:
        if key == "reminders":
            self.state.unread_count = self.reminders_page.refresh(force=True)
        elif key == "chat":
            self.chat_page.ensure_open()
        elif key == "learning":
            self.learning_page.refresh()
        elif key == "capture":
            self.windows_page.program_note.setText(self.desktop.program_note.text())
        elif key == "settings":
            self.settings_page.pack_view.refresh()
            self.settings_page.refresh_import_sources()
        elif key == "diagnostics":
            self.diagnostics_page.update_from_state(self.state)
            self.diagnostics_page.refresh()

    def refresh_lab_context(self) -> None:
        self.diagnostics_page.update_panel.refresh_context()
        self.settings_page.refresh_import_sources()

    def _on_mic_level_fast_update(self) -> None:
        if hasattr(self, "diagnostics_page"):
            vs = self.state.voice_state
            active_mic = vs.mic in (Mic.ADDRESS, Mic.COMMAND, Mic.INTERRUPT)
            self.diagnostics_page.mic_meter.set_reading(
                self.state.mic_level,
                self.state.mic_db,
                active=active_mic,
            )

    def notify_voice_draft(self, text: str, suggestion: str | None = None) -> None:
        """Synchronize voice DRAFT outcome from Desktop into Modern UI with teachable phrase check."""
        clean = str(text or "").strip()
        if not clean:
            return
        self.state.last_user_text = clean
        note = "Голосовая фраза не распознана как готовая команда."
        if suggestion:
            note += f" Вариант: «{suggestion}»."
        self.state.last_result_text = note
        self.state.add_journal(clean, "Черновик голоса", "warn", note)
        self.state.teachable_phrase = self._is_phrase_teachable(clean)
        self._apply_all()

    def on_teach_phrase_requested(self) -> None:
        item = self.state.teachable_phrase
        if item is None:
            return
        text, snap_ctx, snap_epoch = item
        d = self.desktop
        h = d.host
        if (
            h.closed
            or h.context != snap_ctx
            or h.epoch != snap_epoch
            or h.pending
            or h.dictating()
            or (d.worker and not d.client.voice.output)
        ):
            self.state.teachable_phrase = None
            d.show_correction()
            self.state.last_result_text = (
                "Контекст или состояние сеанса изменились. Фраза не перенесена в обучение."
            )
            self._apply_all()
            return
        if self.learning_page.phrase_input.text().strip() != "":
            self.state.teachable_phrase = None
            d.show_correction()
            self.open_expanded("learning")
            self.learning_page.note_label.setText(
                "Завершите или очистите текущий черновик фразы."
            )
            return
        self.state.teachable_phrase = None
        d.show_correction()
        d.cancel()
        self.open_expanded("learning")
        self.learning_page.fill_lesson(text)
        self.learning_page.phrase_input.setFocus()

    def _sync_real_recording(self) -> bool:
        """Reflect real recorder state from Desktop/Windows port without any fake lab timer."""
        d = self.desktop
        rec = d.port.recorder
        active = bool(rec.proc or d.starting_capture() or d.port.finalizing or rec.closing)
        elapsed = int(time.monotonic() - rec.started) if (rec.proc and rec.started) else 0
        changed = (active != self.state.recording_active) or (active and elapsed != self.state.recording_seconds)
        self.state.recording_active = active
        self.state.recording_allowed = bool(d.options.get("capture", False))
        self.state.recording_seconds = elapsed
        return changed

    def poll_voice(self, *, force: bool = False) -> bool:
        rec_changed = self._sync_real_recording()
        unread = self.state.unread_count
        if not self.desktop.host.closed:
            try:
                unread = sum(1 for r in self.desktop.host.world.notices() if r.status == "due")
            except Exception:
                pass
        unread_changed = unread != self.state.unread_count
        self.state.unread_count = unread
        updated = super().poll_voice(force=force or rec_changed or unread_changed)
        if updated and hasattr(self, "diagnostics_page"):
            self.diagnostics_page.update_from_state(self.state)
        return updated

    def approve_decision(self, card_id: str) -> None:
        self._last_approved_decision = None
        super().approve_decision(card_id)
        approved = self._last_approved_decision
        self._last_approved_decision = None
        if approved is not None:
            dec, outcome = approved
            raw = getattr(outcome, "raw", None) or {}
            if dec.code == "learn" and raw.get("status") == "LEARNED":
                if dec.command.startswith("Личная фраза"):
                    self.learning_page.phrase_input.clear()
                    self.learning_page.note_label.setText("Фраза сохранена в текущем контексте.")
                elif dec.command.startswith("Запомнить"):
                    self.learning_page.short_name.clear()
                    self.learning_page.note_label.setText("Короткое имя сохранено в текущем контексте.")
        # Keep real pages synchronized right after approval (reminders, learning, diagnostics)
        if not self.desktop.host.closed:
            self.state.unread_count = self.reminders_page.refresh(force=True)
            self.learning_page.refresh()
            self.desktop.refresh_facts()
            self._apply_all()

    def _on_expanded_close(self, event) -> None:
        d = self.desktop
        if (
            not d.exiting
            and d.options.get("tray")
            and d.tray.isVisible()
            and not d.port.recorder.proc
            and not d.starting_capture()
        ):
            if d.client.voice.sample:
                d.stop_audio()
            self.hide_surfaces()
            event.ignore()
            return
        event.accept()
        if not d.exiting:
            d.exit()

    def activate(self, *, surface: SurfaceMode = SurfaceMode.EXPANDED, page: str = "commands") -> None:
        self._active = True
        self.orb.set_animated(self._want_animated)
        self.settings_page.sync_from_options()
        self.windows_page.sync_from_options()
        self.learning_page.refresh()
        self.state.unread_count = self.reminders_page.refresh(force=True)
        if surface == SurfaceMode.COMPACT:
            self.return_to_compact(collapse_to_orb=True)
        else:
            self.open_expanded(page)
        self.start_polling()
        self.poll_voice(force=True)

    def hide_surfaces(self) -> None:
        """Stop all hidden-state animation/polling and hide both Qt surfaces without closing Host."""
        self.stop_polling()
        self.orb.set_animated(False)
        self.compact.hide()
        self.expanded.hide()

    def deactivate_to_classic(self) -> None:
        self._active = False
        self.hide_surfaces()
        self.chat_page.shutdown()

    def reveal(self) -> None:
        self._active = True
        self.orb.set_animated(self._want_animated)
        self.start_polling()
        if self.state.surface == SurfaceMode.COMPACT:
            self.compact.show()
            self.compact.showNormal()
            self.compact.raise_()
            self.compact.activateWindow()
        else:
            self.expanded.showNormal()
            self.expanded.raise_()
            self.expanded.activateWindow()
        self.poll_voice(force=True)

    def shutdown(self) -> None:
        if self._shut_down:
            return
        self._shut_down = True
        self._active = False
        if getattr(self.desktop, "modern_shell", None) is self:
            self.desktop.modern_shell = None
        self.stop_polling()
        self._rec_timer.stop()
        self.orb.set_animated(False)
        self.chat_page.shutdown()
        self.settings_page.pack_view.shutdown()
        self.diagnostics_page.update_panel.shutdown()
        self.expanded._close_handler = None
        self.close_all()
