"""Production Desktop 3.2 shell bound to a single skynet.desk.Desktop owner.

Strict single-instance lifecycle:
- Reuses Desktop's single Host, Console, Windows port, Speech, Tray, and profile DB.
- Owns ONE native Orb widget transferred between CompactCompanion and ExpandedWindow.
- Enables real I06 calendar reminder revision, real Reminders/Timer, Core Chat,
  Learning/Memory, Windows/Recording, Settings (R39/F06), and Voice/Diagnostics.
- Never uses synthetic VoiceState, fake recording timers, fixed clocks, or verification imports.
"""
from __future__ import annotations

from dataclasses import replace as dc_replace
import time

from PySide6.QtCore import QRect, QTimer
from PySide6.QtWidgets import QApplication

from skynet.indication import Mic
from .compact import EDGE_PAD, ORB_COLLAPSED_SIDE
from .coordinator import DesktopShellCoordinator
from .hotkey import GlobalHotkeyManager
from .pages import (
    APP_VERSION,
    AUTOSAVE_RECORDING_SPOKEN,
    AUTOSAVE_SCREENSHOT_SPOKEN,
    CoreChatPage,
    DiagnosticsPage,
    Import089Wizard,
    LabUpdatePanel,
    LearningPage,
    RemindersPage,
    SettingsPage,
    WindowsRecordingPage,
    autosave_user_recording,
    autosave_user_screenshot,
    copy_screenshot_to_clipboard,
)
from .service import HostCommandService, VoiceSourceAdapter
from .state import BehaviorMode, PendingClarification, PendingDictation, SurfaceMode, VoiceSuggestion


_WAITING_LABELS: dict[str, str] = {
    "capture_start": "Подготавливаю запись…",
    "close_busy": "Проверяю закрытие окна…",
    "window_lookup": "Проверяю активное окно…",
    "close_lookup": "Сверяю окно и программу…",
    "launch_lookup": "Проверяю программу для запуска…",
    "launch_busy": "Запускаю программу и проверяю окно…",
    "copy_busy": "Сохраняю копию записи…",
    "media_lookup": "Ищу активный проигрыватель…",
    "media_busy": "Отправляю команду проигрывателю…",
    "yandex_music_launch": "Запускаю Яндекс Музыку…",
    "audio_busy": "Проверяю остановку звука…",
    "recording_busy": "Завершаю запись и проверяю файл…",
}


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
        self._waiting_source: str = "text"
        self._waiting_command: str = ""
        self._last_action_page: str | None = None
        self._reminders_speak_payload: dict | None = None
        self._voice_update_state: str = ""
        self._voice_update_source: str = "text"
        self._voice_update_version: str = ""
        self._voice_update_run_id: int = 0
        self._voice_update_apply_deadline: float = 0.0
        self._voice_update_apply_timer = QTimer()
        self._voice_update_apply_timer.setInterval(80)
        self._voice_update_apply_timer.timeout.connect(self._try_apply_voice_update)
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
        self.state.spoken_mode = desktop.get_spoken_mode()
        mode_opt = str(desktop.options.get("compact_mode", "B"))
        self.state.behavior = BehaviorMode.AUTO_EXPAND if mode_opt == "A" else BehaviorMode.SILENT
        self.state.global_hotkey = bool(desktop.options.get("global_hotkey", True))
        saved_pos = desktop.options.get("compact_pos")
        if (
            isinstance(saved_pos, (list, tuple))
            and len(saved_pos) == 2
            and type(saved_pos[0]) is int
            and type(saved_pos[1]) is int
        ):
            cx = max(
                self._workarea.left() + EDGE_PAD,
                min(saved_pos[0], self._workarea.right() - ORB_COLLAPSED_SIDE - EDGE_PAD + 1),
            )
            cy = max(
                self._workarea.top() + EDGE_PAD,
                min(saved_pos[1], self._workarea.bottom() - ORB_COLLAPSED_SIDE - EDGE_PAD + 1),
            )
            self.state.compact_pos = (cx, cy)
        self.hotkey_manager = GlobalHotkeyManager(self._on_global_hotkey)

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
        self.reminders_page.command_requested.connect(
            lambda txt: self._run_page_command(txt, stay_on_page=True, source_page="reminders")
        )
        self.reminders_page.decision_proposed.connect(self._present_external_proposal)
        self.reminders_page.state_refreshed.connect(self._after_page_mutation)
        self.learning_page.decision_proposed.connect(self._present_external_proposal)
        self.learning_page.state_refreshed.connect(self._after_page_mutation)
        self.windows_page.command_requested.connect(
            lambda txt: self._run_page_command(txt, stay_on_page=True, source_page="capture")
        )
        rec_direct_sig = getattr(self.windows_page, "start_recording_direct_requested", None)
        if rec_direct_sig is not None:
            rec_direct_sig.connect(self.start_recording_direct)
        export_sig = getattr(self.windows_page, "export_requested", None)
        if export_sig is not None:
            export_sig.connect(self.export_recording_inline)
        cancel_bg_sig = getattr(self.windows_page, "cancel_background_requested", None)
        if cancel_bg_sig is not None:
            cancel_bg_sig.connect(self.cancel_background)
        self.settings_page.switch_to_classic_requested.connect(desktop.open_classic_ui)
        self.settings_page.compact_mode_changed.connect(self._on_compact_mode_saved)
        self.settings_page.open_updates_requested.connect(lambda: self.open_expanded("diagnostics"))
        hotkey_sig = getattr(self.settings_page, "global_hotkey_changed", None)
        if hotkey_sig is not None:
            hotkey_sig.connect(self._on_settings_global_hotkey_changed)
        diag_classic_sig = getattr(self.diagnostics_page, "switch_to_classic_requested", None)
        if diag_classic_sig is not None:
            diag_classic_sig.connect(desktop.open_classic_ui)
        up = getattr(self.diagnostics_page, "update_panel", None)
        if up is not None:
            up.check_finished.connect(self._on_voice_update_check_finished)
            up.download_progress.connect(self._on_voice_update_download_progress)
            up.download_finished.connect(self._on_voice_update_download_finished)

        # In production, Stop Recording pill routes through Modern UI without classic send()/quiet().
        for view in (self.compact, self.expanded):
            try:
                view.stop_recording_requested.disconnect(self.stop_recording)
            except (TypeError, RuntimeError):
                pass
            view.stop_recording_requested.connect(self.stop_recording_modern)

        self.expanded.select_page("commands")

    def _orb_backend_label(self) -> str:
        if getattr(self.orb.volume, "software", True):
            return "CPU резерв (llvmpipe)" if self.orb.fallback else "CPU резерв"
        return "GPU OpenGL"

    def _sync_settings_control(self, key: str, value) -> None:
        sp = getattr(self, "settings_page", None)
        if sp is None or not hasattr(sp, "_controls"):
            return
        prev_sync = getattr(sp, "_syncing", False)
        sp._syncing = True
        try:
            w = sp._controls.get(key)
            if w is not None:
                if hasattr(w, "findData") and hasattr(w, "setCurrentIndex"):
                    idx = w.findData(value)
                    if idx >= 0:
                        w.setCurrentIndex(idx)
                elif hasattr(w, "setChecked"):
                    w.setChecked(bool(value))
            if key == "spoken_mode":
                chk = sp._controls.get("spoken")
                if chk is not None and hasattr(chk, "setChecked"):
                    chk.setChecked(value != "off")
        finally:
            sp._syncing = prev_sync

    def _sync_windows_waiting(self) -> None:
        wp = getattr(self, "windows_page", None)
        if wp is not None and hasattr(wp, "set_export_waiting"):
            wp.set_export_waiting(self.state.waiting_label, self.state.waiting_cancellable)

    def _on_compact_pos_committed(self, x: int, y: int) -> None:
        super()._on_compact_pos_committed(x, y)
        save_pos = getattr(self.desktop, "save_compact_pos", None)
        if callable(save_pos):
            save_pos(int(x), int(y))

    def _run_page_command(
        self,
        text: str,
        *,
        stay_on_page: bool = False,
        source_page: str = "",
    ) -> None:
        clean = str(text or "").strip()
        if not clean:
            return
        if getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic" and stay_on_page:
            self._last_action_page = source_page or None
            if self._expire_stale_pending():
                self._apply_all()
            if self.state.has_active_decision():
                self.state.blocked_second_request = clean
                note = "Сначала примите или отмените текущее решение."
                if source_page == "reminders" and hasattr(self, "reminders_page"):
                    self.reminders_page.note_label.setText(note)
                elif source_page == "capture" and hasattr(self, "windows_page"):
                    self.windows_page.recording_feedback.setText(note)
                self._apply_all()
                return
            self.state.last_user_text = clean
            self.state.blocked_second_request = None
            self.state.teachable_phrase = None
            self.state.voice_suggestion = None
            outcome = self.commands.submit_text(clean)
            if outcome.kind == "clarify_draft":
                self.state.last_result_text = outcome.message
                self.state.add_journal(clean, "Уточните запрос", "warn", outcome.message, source="text")
                if source_page == "reminders" and hasattr(self, "reminders_page"):
                    cb = getattr(self.reminders_page, "on_command_outcome", None)
                    if callable(cb):
                        cb(clean, outcome)
                    else:
                        self.reminders_page.note_label.setText(outcome.message)
                elif source_page == "capture" and hasattr(self, "windows_page"):
                    cb = getattr(self.windows_page, "on_command_outcome", None)
                    if callable(cb):
                        cb(clean, outcome)
                    else:
                        self.windows_page.recording_feedback.setText(outcome.message)
                self._apply_all()
                return
            handled_locally = (
                source_page == "reminders"
                and outcome.kind == "decision"
                and outcome.decision is not None
                and outcome.decision.code == "replace"
                and hasattr(self, "reminders_page")
                and callable(getattr(self.reminders_page, "on_command_outcome", None))
            )
            self._consume_outcome(clean, outcome, independent=True, source="text")
            if source_page == "reminders" and hasattr(self, "reminders_page"):
                cb = getattr(self.reminders_page, "on_command_outcome", None)
                if callable(cb):
                    cb(clean, outcome)
                else:
                    self.reminders_page.note_label.setText(outcome.message)
            elif source_page == "capture" and hasattr(self, "windows_page"):
                cb = getattr(self.windows_page, "on_command_outcome", None)
                if callable(cb):
                    cb(clean, outcome)
                else:
                    self.windows_page.recording_feedback.setText(outcome.message)
            if outcome.kind in ("decision", "clarification") and not handled_locally:
                self.open_expanded("commands")
            return
        self._last_action_page = "commands"
        self.open_expanded("commands")
        self.submit_command(clean, self.state.card_id())

    def export_recording_inline(self, item: str, dest, folder) -> None:
        """Modalless inline recording copy flow staying on WindowsRecordingPage."""
        wp = getattr(self, "windows_page", None)
        if self.desktop.port.background:
            msg = "Дождитесь завершения текущей операции."
            if wp is not None:
                wp.recording_feedback.setText(msg)
            return
        if self.state.has_active_decision():
            msg = "Сначала примите или отмените текущее решение."
            if wp is not None:
                wp.recording_feedback.setText(msg)
            return
        port = self.desktop.port
        port.export_item, port.export_destination, port.export_folder = item, dest, folder
        res: dict = {}
        keep_selection = False
        try:
            res = self.desktop.client.invoke("text", "сохрани копию записи")
            if (
                getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic"
                and res.get("status") == "ASK"
                and (res.get("preview") or {}).get("skill") == "EXPORT_RECORDING"
            ):
                res = self.desktop.client.invoke("approve", res["nonce"])
            elif res.get("status") == "ASK":
                keep_selection = True
        finally:
            if not keep_selection:
                port.export_item = port.export_destination = port.export_folder = None
        outcome = self.commands.interpret_raw(res, fallback_command="Сохранить копию записи")
        self._last_action_page = "capture"
        self.state.last_user_text = "Сохранить копию записи"
        self._consume_outcome("Сохранить копию записи", outcome, independent=False, source="text")
        self._sync_windows_waiting()
        if wp is not None:
            cb = getattr(wp, "on_command_outcome", None)
            if callable(cb):
                cb("Сохранить копию записи", outcome)
            else:
                wp.recording_feedback.setText(outcome.message)
            if outcome.kind == "completed":
                ref = getattr(wp, "refresh_recordings", None)
                if callable(ref):
                    ref()

    def _present_external_proposal(self, label: str, raw: dict) -> None:
        """Display a Host ASK proposal prepared by Reminders/Learning on the real Commands card."""
        outcome = self.commands.interpret_raw(raw, fallback_command=label)
        self.state.last_user_text = label
        self.open_expanded("commands")
        self._consume_outcome(label, outcome)

    def sync_spoken_mode_from_desktop(self) -> None:
        mode = self.desktop.get_spoken_mode()
        if self.state.spoken_mode != mode:
            self.state.spoken_mode = mode
            self._apply_all()
        self._sync_settings_control("spoken_mode", self.state.spoken_mode)

    def set_spoken_mode(self, mode: str) -> None:
        self.desktop.set_spoken_mode(mode)
        self.sync_spoken_mode_from_desktop()

    def cycle_spoken_mode(self) -> None:
        self.desktop.cycle_spoken_mode()

    def set_behavior_code(self, code: str) -> None:
        norm = "A" if code == "A" else "B"
        self.set_behavior(BehaviorMode.AUTO_EXPAND if norm == "A" else BehaviorMode.SILENT)
        setter = getattr(self.desktop, "set_compact_mode", None)
        if callable(setter):
            setter(norm)
        else:
            self.desktop.options["compact_mode"] = norm
        self._sync_settings_control("compact_mode", norm)

    def toggle_behavior(self) -> None:
        nxt = "A" if self.state.behavior == BehaviorMode.SILENT else "B"
        self.set_behavior_code(nxt)

    def hide_to_tray(self) -> None:
        if getattr(self.desktop, "tray", None) is not None and self.desktop.tray.isVisible():
            if self.desktop.client.voice.sample:
                self.desktop.stop_audio()
            self.hide_surfaces()
        else:
            self.return_to_compact(collapse_to_orb=True)

    def request_exit(self) -> None:
        self.desktop.exit()

    def set_global_hotkey_enabled(self, enabled: bool) -> bool:
        want = bool(enabled)
        self.state.global_hotkey = want
        if want:
            ok = self.hotkey_manager.register(QApplication.instance())
            if not ok and self.hotkey_manager.last_error:
                self.state.last_result_text = self.hotkey_manager.last_error
            return ok
        self.hotkey_manager.unregister(QApplication.instance())
        return True

    def _on_settings_global_hotkey_changed(self, enabled: bool) -> None:
        want = bool(enabled)
        if self.desktop.smoke and want == self.state.global_hotkey and not self.hotkey_manager.is_registered:
            return
        self.set_global_hotkey_enabled(want)

    def _on_global_hotkey(self) -> None:
        if not self._active or self.desktop.exiting:
            return
        if not self.expanded.isVisible() and not self.compact.isVisible():
            self.orb.set_animated(self._want_animated)
            self.start_polling()
            self.return_to_compact(collapse_to_orb=False)
            if not self.compact.isVisible():
                self.compact.show()
        self.trigger_push_to_talk()

    def start_recording_direct(self, skill: str) -> None:
        if skill not in ("START_SCREEN_RECORDING", "START_AUDIO_RECORDING"):
            return
        label = "Запись экрана" if skill == "START_SCREEN_RECORDING" else "Запись звука"
        outcome = self.commands.start_recording_direct(skill)
        self._last_action_page = "capture"
        self.state.last_user_text = label
        self._consume_outcome(label, outcome, independent=True, source="text")
        if hasattr(self, "windows_page"):
            self.windows_page.recording_feedback.setText(outcome.message)

    def _enter_waiting(self, raw: dict, *, command: str, source: str) -> None:
        code = str(raw.get("code") or "")
        skill = str(raw.get("skill") or raw.get("action") or "")
        self._waiting_source = source or "text"
        self._waiting_command = command
        if code == "recording_busy":
            self.desktop.capture_state()
        else:
            self.desktop.background_epoch = self.desktop.host.epoch
            if code == "capture_start":
                self.desktop.capture_state()
        self.desktop.warm_edge_socket_if_ready()
        if self.desktop.is_command_window_open():
            self.desktop.pause_command_window()
        fast_bg = skill == "WEATHER" or code in (
            "network_busy",
            "network",
            "launch_lookup",
            "media_lookup",
            "window_lookup",
        )
        spoken_mode = self.desktop.get_spoken_mode()
        will_speak = spoken_mode == "always" or (
            spoken_mode == "voice_only" and self._waiting_source == "voice"
        )
        if (
            fast_bg
            and will_speak
            and self.desktop.worker is not None
            and self.desktop.stop_event is not None
            and self.desktop.stop_event.kind == "address"
        ):
            self.desktop.ticket = None
            self.desktop.client.voice.listener = None
            self.desktop.stop_event.set()
            self.desktop.refresh_audio()
        self.state.waiting_label = _WAITING_LABELS.get(code, "Ожидаю ответ службы…")
        self.state.waiting_cancellable = code not in ("recording_busy", "audio_busy")
        self._sync_windows_waiting()

    def update_background_progress(self, job) -> None:
        if job is None:
            return
        label = self.state.waiting_label
        cancellable = self.state.waiting_cancellable
        if self.desktop.starting_capture():
            stopping = job.cancelled.is_set()
            label = "Отменяю запуск записи…" if stopping else "Подготавливаю запись…"
            cancellable = not stopping
        elif getattr(job, "audio", None):
            label = "Проверяю остановку звука…"
            cancellable = False
        elif getattr(job, "guarded", False):
            if job.cancelled.is_set() or getattr(job, "claimed", False):
                cancellable = False
                if job.cancelled.is_set():
                    label = "Отменяю операцию…"
                elif getattr(job, "window", False):
                    label = "Проверяю окно…"
                elif getattr(getattr(job, "media", None), "launch_mode", False):
                    label = "Запускаю Яндекс Музыку…"
                else:
                    label = "Проверяю плеер…"
        elif getattr(job, "transfer", None):
            copy = job.transfer
            cancellable = not (copy.cancelled.is_set() or copy.sealed)
            if copy.cancelled.is_set():
                label = "Останавливаю копирование…"
            elif copy.sealed:
                label = "Сверяю копию…"
            else:
                total = copy.before[2][1] if (copy.before and len(copy.before) > 2 and copy.before[2][1]) else 1
                percent = int(100 * copy.copied / total)
                label = f"Сохраняю копию · {percent}%"
        elif job.cancelled.is_set():
            cancellable = False
            label = "Ожидаю завершения запроса для сверки…"
        if label != self.state.waiting_label or cancellable != self.state.waiting_cancellable:
            self.state.waiting_label = label
            self.state.waiting_cancellable = cancellable
            self._sync_windows_waiting()
            self._apply_all()

    def clear_waiting(self) -> None:
        changed = bool(self.state.waiting_label) or self.state.waiting_cancellable
        self.state.waiting_label = ""
        self.state.waiting_cancellable = False
        self._waiting_source = "text"
        self._waiting_command = ""
        self._sync_windows_waiting()
        if changed:
            self._apply_all()

    def cancel_background(self) -> None:
        job = self.desktop.port.background
        if job and not job.cancelled.is_set():
            self.desktop.cancel_background()
            self.state.waiting_cancellable = False
            self.state.waiting_label = "Отменяю операцию…"
            self._sync_windows_waiting()
            self._apply_all()
        else:
            self.clear_waiting()

    def stop_recording_modern(self) -> None:
        if self.desktop.starting_capture():
            self.cancel_background()
            return
        if (
            self.desktop.port.recorder.proc
            and not self.desktop.port.finalizing
            and not self.desktop.port.recorder.closing
        ):
            self._run_page_command(
                "останови запись",
                stay_on_page=True,
                source_page=self._last_action_page or "capture",
            )

    def _autosave_recording_if_needed(self, result: dict):
        if not isinstance(result, dict):
            return None
        if result.get("skill") != "STOP_RECORDING" or result.get("status") != "SUCCEEDED":
            return None
        if getattr(self.desktop.host, "policy", "strict_lab") != "ergonomic":
            return None
        if getattr(self.desktop, "smoke", False) or self.desktop.host.closed:
            return None
        try:
            from skynet import recording as skynet_recording

            profile = self.desktop.host.profile
            items = skynet_recording.recordings(profile)
            if not items:
                return None
            rec_path = getattr(self.desktop.port.recorder, "path", None)
            candidate_name = rec_path.name if (rec_path is not None and rec_path.name in items) else items[0]
            source = profile.path / candidate_name
            if not source.is_file():
                return None
            return autosave_user_recording(source)
        except Exception:
            return None

    def on_recording_result(self, result: dict) -> None:
        cmd = self._waiting_command or "Остановка записи"
        src = self._waiting_source
        self.state.waiting_label = ""
        self.state.waiting_cancellable = False
        self._waiting_source = "text"
        self._waiting_command = ""
        self._sync_windows_waiting()
        display_result = result
        saved_path = self._autosave_recording_if_needed(result)
        if saved_path is not None:
            display_result = dict(result)
            display_result["message"] = f"Запись сохранена: {saved_path}"
            display_result["autosaved_path"] = str(saved_path)
            display_result["spoken_phrase"] = AUTOSAVE_RECORDING_SPOKEN
        outcome = self.commands.interpret_raw(display_result, fallback_command=cmd)
        self._consume_outcome(cmd, outcome, independent=False, source=src)
        wp = getattr(self, "windows_page", None)
        if wp is not None:
            cb = getattr(wp, "on_command_outcome", None)
            if callable(cb):
                cb(cmd, outcome)
            else:
                wp.recording_feedback.setText(outcome.message)
            ref = getattr(wp, "refresh_recordings", None)
            if callable(ref):
                ref()

    def on_background_result(self, result: dict, *, epoch_matches: bool = True) -> None:
        status = result.get("status", "")
        cmd = self._waiting_command or "Фоновая операция"
        src = self._waiting_source
        if status == "WAITING":
            self._enter_waiting(result, command=cmd, source=src)
            self.state.last_result_text = str(result.get("message") or self.state.waiting_label)
            self._apply_all()
            return
        self.state.waiting_label = ""
        self.state.waiting_cancellable = False
        self._waiting_source = "text"
        self._waiting_command = ""
        self._sync_windows_waiting()
        if not epoch_matches and status in ("ASK", "ANSWER"):
            self._apply_all()
            return
        outcome = self.commands.interpret_raw(result, fallback_command=cmd)
        speak_source = src if epoch_matches else ""
        self._consume_outcome(cmd, outcome, independent=False, source=speak_source)
        if (
            self.desktop.is_command_window_open()
            and not self.desktop.worker
            and self.desktop.standby
            and not self.desktop._command_window_should_pause()
        ):
            self.desktop.schedule_resume(80)
        wp = getattr(self, "windows_page", None)
        if wp is not None:
            skill = str((outcome.raw or {}).get("skill") or (outcome.raw or {}).get("action") or "")
            capture_related = self._last_action_page == "capture" or skill in (
                "START_SCREEN_RECORDING",
                "START_AUDIO_RECORDING",
                "STOP_RECORDING",
                "EXPORT_RECORDING",
                "TAKE_SCREENSHOT",
                "OPEN_FOLDER",
                "DICTATION_ON",
                "DICTATION_OFF",
            )
            if capture_related:
                cb = getattr(wp, "on_command_outcome", None)
                if callable(cb):
                    cb(cmd, outcome)
                else:
                    wp.recording_feedback.setText(outcome.message)
            if skill in ("START_SCREEN_RECORDING", "START_AUDIO_RECORDING", "STOP_RECORDING", "EXPORT_RECORDING"):
                ref = getattr(wp, "refresh_recordings", None)
                if callable(ref):
                    ref()

    def _on_reminders_mutated(self) -> None:
        if not self.desktop.host.closed:
            try:
                self.desktop.inbox.refresh(self.desktop.host.world.notices())
            except Exception:
                pass
            if hasattr(self, "reminders_page"):
                self.state.unread_count = self.reminders_page.refresh(force=True)
            if hasattr(self, "learning_page"):
                self.learning_page.refresh()
            self._sync_stage_live_data()
            self.desktop.refresh_facts()

    def acknowledge_due_notices(self) -> None:
        if self.desktop.host.closed:
            return
        try:
            notices = self.desktop.host.world.notices()
            due_rows = tuple(r for r in notices if r.status == "due")
        except Exception:
            return
        if not due_rows:
            self.state.unread_count = 0
            self.poll_voice(force=True)
            return
        try:
            self.desktop.host.mark_read(due_rows)
        except Exception:
            return
        acked_uids = {r.uid for r in due_rows}
        self.desktop.announcements = [u for u in self.desktop.announcements if u not in acked_uids]
        try:
            self.desktop.inbox.refresh(self.desktop.host.world.notices())
        except Exception:
            pass
        if hasattr(self, "reminders_page"):
            self.state.unread_count = self.reminders_page.refresh(force=True)
        else:
            self.state.unread_count = 0
        self._after_page_mutation()

    def _maybe_speak(self, raw: dict, fallback_msg: str, *, source: str = "text") -> None:
        if not source or not raw:
            return
        if not self.desktop.should_speak_result(raw, source=source):
            return
        from skynet.responses import spoken_reply

        spoken_override = str(raw.get("spoken_phrase") or "").strip()
        ergo = bool(self.desktop.modern_active or getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic")
        phrase = spoken_override or spoken_reply(raw, fallback_msg or str(raw.get("message") or ""), ergonomic=ergo)
        self.desktop.speak_reply(phrase, skill=raw.get("skill") or raw.get("action"))

    def _finish_command_window_after_outcome(
        self,
        raw: dict,
        outcome,
        *,
        will_speak: bool,
        reschedule: bool = False,
    ) -> None:
        skill = str(raw.get("skill") or raw.get("action") or "")
        status = str(raw.get("status") or "")
        is_audio_skill = status == "SUCCEEDED" and skill in (
            "MUSIC_PLAY",
            "VOLUME_UP",
            "VOLUME_DOWN",
            "SET_VOLUME",
            "UNMUTE",
        )
        if not will_speak and is_audio_skill:
            self.desktop._command_window_suppress_duck = True
            self.desktop._unduck_after_reply = False
            self.desktop._voice_duck_turn = False
            self.desktop._sync_audio_ducking()
        if (
            self.desktop.host.dictating()
            or skill in ("STOP_LISTEN", "EXIT_SKYNETVS", "RESTART_SKYNETVS")
            or not self.desktop.standby
        ):
            if self.desktop._command_window_open:
                self.desktop.close_command_window(reset_duck=not will_speak)
            return
        if not self.desktop.is_command_window_open():
            return
        if (
            outcome.kind in ("waiting", "decision", "clarification")
            or self.state.has_active_decision()
            or self.state.has_active_clarification()
            or bool(self.state.waiting_label)
            or self.state.pending_dictation is not None
        ):
            self.desktop.pause_command_window()
            return
        if will_speak:
            self.desktop.pause_command_window()
            return
        self.desktop.client.voice.awaiting = None
        self.desktop.reset_command_window_timer()
        if reschedule and not self.desktop.worker and self.desktop.standby and not self.desktop.exiting:
            self.desktop.schedule_resume(80)

    def _postprocess_screenshot_outcome(self, outcome):
        raw = getattr(outcome, "raw", None)
        if (
            not isinstance(raw, dict)
            or getattr(outcome, "kind", "") != "completed"
            or raw.get("status") != "SUCCEEDED"
            or raw.get("skill") != "SCREENSHOT"
        ):
            return outcome
        if getattr(self.desktop.host, "policy", "strict_lab") != "ergonomic":
            return outcome
        if getattr(self.desktop, "smoke", False) or self.desktop.host.closed:
            return outcome
        png_name = str(raw.get("value") or "").strip()
        if not png_name:
            return outcome
        src_path = self.desktop.host.profile.path / png_name
        if not src_path.is_file():
            return outcome
        custom_dir = getattr(self.desktop.port, "ergonomic_screenshots_dir", None)
        saved_path = autosave_user_screenshot(src_path, dest_dir=custom_dir)
        copied = copy_screenshot_to_clipboard(saved_path or src_path)
        new_raw = dict(raw)
        if saved_path is not None:
            new_raw["autosaved_screenshot"] = str(saved_path)
            new_raw["screenshots_dir"] = str(saved_path.parent)
            new_raw["clipboard_copied"] = bool(copied)
            if copied:
                new_msg = f"Снимок сохранён и скопирован в буфер обмена: {saved_path}"
                new_raw["spoken_phrase"] = AUTOSAVE_SCREENSHOT_SPOKEN
            else:
                new_msg = f"Снимок сохранён: {saved_path}"
            return dc_replace(outcome, message=new_msg, raw=new_raw)
        if copied:
            new_raw["clipboard_copied"] = True
            new_raw["spoken_phrase"] = AUTOSAVE_SCREENSHOT_SPOKEN
            return dc_replace(outcome, raw=new_raw)
        return outcome

    def _consume_outcome(self, command: str, outcome, *, independent: bool = False, source: str = "text") -> None:
        outcome = self._postprocess_screenshot_outcome(outcome)
        super()._consume_outcome(command, outcome, independent=independent, source=source)

    def _on_outcome_consumed(self, command: str, outcome, *, source: str = "text") -> None:
        raw = getattr(outcome, "raw", None) or {}
        if outcome.kind == "waiting":
            self._enter_waiting(raw, command=command, source=source or "text")
            return
        if self.state.waiting_label:
            self.state.waiting_label = ""
            self.state.waiting_cancellable = False
            self._sync_windows_waiting()
        skill = str(raw.get("skill") or raw.get("action") or "")
        status = str(raw.get("status") or "")
        if skill.startswith("AUDIO_OUTPUT_"):
            try:
                self.desktop.enumerate_outputs()
            except Exception:
                pass
            if status == "UNKNOWN":
                return
        if skill in ("START_SCREEN_RECORDING", "START_AUDIO_RECORDING", "STOP_RECORDING", "EXPORT_RECORDING"):
            wp = getattr(self, "windows_page", None)
            if wp is not None:
                cb = getattr(wp, "on_command_outcome", None)
                if callable(cb):
                    cb(command, outcome)
                else:
                    wp.recording_feedback.setText(outcome.message)
                if status == "SUCCEEDED":
                    ref = getattr(wp, "refresh_recordings", None)
                    if callable(ref):
                        ref()
        if status == "LEARNED" or (
            status == "SUCCEEDED"
            and skill in ("CREATE_REMINDER", "CANCEL_REMINDER", "SET_TIMER", "CANCEL_TIMER")
        ):
            self._on_reminders_mutated()
        will_speak = bool(source and raw and self.desktop.should_speak_result(raw, source=source))
        if will_speak:
            if status == "SUCCEEDED" and self.desktop.mark_unduck_after_reply(skill):
                pass
            else:
                self.desktop._command_window_suppress_duck = False
                self.desktop._unduck_after_reply = False
        dec = getattr(outcome, "decision", None) if outcome.kind == "decision" else None
        ergo_decision = (
            dec is not None
            and getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic"
            and dec.code in ("windows", "action", "replace")
            and bool(dec.nonce)
        )
        if ergo_decision and will_speak and (self.desktop.standby or source == "voice"):
            self.desktop.arm_decision_direct_listen(dec.nonce)
        rem_clar_nonce = ""
        if (
            getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic"
            and raw.get("status") == "ANSWER"
            and raw.get("skill") == "LIST_REMINDERS"
            and not raw.get("filtered")
        ):
            items = list(raw.get("value") or ())
            if len(items) >= 4:
                from skynet.profile import token as skynet_token
                from skynet.responses import filter_today_reminders

                now_ts = raw.get("clock_now")
                today_items = filter_today_reminders(items, now=now_ts)
                rem_clar_nonce = "ui-rem-" + skynet_token()[:12]
                prompt_txt = (
                    f"Всего напоминаний — {len(items)}, на сегодня — {len(today_items)}. "
                    "Озвучить на сегодня или все?"
                )
                self._reminders_speak_payload = {
                    "nonce": rem_clar_nonce,
                    "items": items,
                    "clock_now": now_ts,
                }
                self.state.pending_clarification = PendingClarification(
                    nonce=rem_clar_nonce,
                    code="reminders_speak",
                    until=float(self.desktop.host.clock() + 60),
                    prompt=prompt_txt,
                    command=command,
                    options=(
                        ("На сегодня", "today"),
                        ("Все", "all"),
                        ("Не озвучивать", "none"),
                    ),
                    hint="Нажмите кнопку или скажите «на сегодня», «все» или «не надо».",
                )
                if will_speak and (self.desktop.standby or source == "voice"):
                    self.desktop.arm_clarify_direct_listen(rem_clar_nonce)
        else:
            self._reminders_speak_payload = None
        self._maybe_speak(raw, outcome.message, source=source)
        if ergo_decision and not will_speak and source == "voice":
            if self.desktop.arm_decision_direct_listen(dec.nonce):
                self.desktop.open_decision_direct_listen()
        elif rem_clar_nonce and not will_speak and source == "voice":
            if self.desktop.arm_clarify_direct_listen(rem_clar_nonce):
                self.desktop.open_clarify_direct_listen()
        self._finish_command_window_after_outcome(raw, outcome, will_speak=will_speak, reschedule=False)

    def _handle_reminders_speak_choice(self, choice_raw: str, *, source: str = "text") -> bool:
        from skynet import voice as skynet_voice
        from skynet.responses import filter_today_reminders, format_reminders_spoken

        clar = self.state.pending_clarification
        if clar is None or clar.code != "reminders_speak":
            return False
        choice = skynet_voice.normalize_reminders_speak_choice(choice_raw)
        if choice not in ("today", "all", "none"):
            return False
        payload = self._reminders_speak_payload
        self._reminders_speak_payload = None
        self.state.pending_clarification = None
        self.desktop._direct_clarify_nonce = None
        items = list((payload or {}).get("items") or ())
        now_ts = (payload or {}).get("clock_now")
        spoken = ""
        if choice == "today":
            today_items = filter_today_reminders(items, now=now_ts)
            spoken = (
                format_reminders_spoken(today_items, now=now_ts, limit=380)
                if today_items
                else "На сегодня напоминаний нет."
            )
        elif choice == "all":
            spoken = format_reminders_spoken(items, now=now_ts, limit=380)
        mode = self.desktop.get_spoken_mode()
        will_speak = bool(spoken) and (mode == "always" or (mode == "voice_only" and source == "voice"))
        if will_speak:
            self.desktop.speak_reply(spoken, skill="LIST_REMINDERS")
        elif self.desktop.is_command_window_open():
            self.desktop.client.voice.awaiting = None
            self.desktop.reset_command_window_timer()
            if not self.desktop.worker and self.desktop.standby and not self.desktop.exiting:
                self.desktop.schedule_resume(80)
        self.poll_voice(force=True)
        return True

    def _speak_update_phrase(self, phrase: str, *, source: str = "text") -> bool:
        if not phrase or self.desktop.exiting or self.desktop.host.closed:
            return False
        mode = self.desktop.get_spoken_mode()
        will_speak = (mode == "always") or (mode == "voice_only" and source == "voice")
        if will_speak:
            self.desktop.speak_reply(phrase)
            return True
        return False

    def _is_recording_active_for_update(self) -> bool:
        rec = self.desktop.port.recorder
        return bool(
            rec.proc
            or self.desktop.starting_capture()
            or self.desktop.port.finalizing
            or rec.closing
        )

    def start_voice_update_check(self, text: str = "проверь обновления", *, source: str = "text") -> None:
        if self._shut_down or self.desktop.exiting or self.desktop.host.closed:
            return
        cmd = str(text or "проверь обновления").strip()
        if self._is_recording_active_for_update():
            msg = "Сначала остановите запись перед обновлением."
            self.state.last_user_text = cmd
            self.state.last_result_text = msg
            self.state.add_journal(cmd, "Обновление отклонено", "warn", msg, source=source)
            self._speak_update_phrase(msg, source=source)
            self._apply_all()
            return
        up = self.diagnostics_page.update_panel
        if self._voice_update_state in ("checking", "downloading", "applying") or up.job is not None:
            msg = "Проверка или загрузка обновления уже выполняется."
            self.state.last_user_text = cmd
            self.state.last_result_text = msg
            self._apply_all()
            return
        self.state.voice_suggestion = None
        self.state.teachable_phrase = None
        self.state.quick_actions = []
        if self.state.pending_clarification is not None and self.state.pending_clarification.code in (
            "reminders_speak",
            "voice_update_confirm",
        ):
            self.state.pending_clarification = None
            self.desktop._direct_clarify_nonce = None
        if self.desktop.is_command_window_open():
            self.desktop.pause_command_window()
        self._voice_update_state = "checking"
        self._voice_update_source = source
        self._voice_update_version = ""
        self.state.last_user_text = cmd
        self.state.waiting_label = "Проверяю обновления…"
        self.state.waiting_cancellable = False
        self.state.last_result_text = "Проверяю обновления…"
        self._apply_all()
        up.start_check()
        self._voice_update_run_id = int(getattr(up, "_job_seq", 0))
        if up.job is None and self._voice_update_state == "checking":
            self._on_voice_update_check_finished(self._voice_update_run_id, False, None, "client_unavailable")

    def _on_voice_update_check_finished(self, run_id: int, ok: bool, rel, err_text: str) -> None:
        if self._voice_update_state != "checking" or (self._voice_update_run_id and run_id != self._voice_update_run_id):
            return
        source = self._voice_update_source
        self.state.waiting_label = ""
        self.state.waiting_cancellable = False
        cmd = self.state.last_user_text or "Проверка обновлений"
        if not ok or rel is None:
            self._voice_update_state = ""
            msg = "Не удалось проверить обновления."
            self.state.last_result_text = msg
            self.state.add_journal(cmd, "Ошибка обновления", "warn", msg, source=source)
            self._speak_update_phrase(msg, source=source)
            self._apply_all()
            return
        cur_ver, _ch, _port, num_ver = self.diagnostics_page.update_panel._lab_meta()
        if num_ver(rel.version) <= num_ver(cur_ver):
            self._voice_update_state = ""
            msg = f"Установлена актуальная версия {cur_ver}."
            self.state.last_result_text = msg
            self.state.add_journal(cmd, "Актуальная версия", "ok", msg, source=source)
            self._speak_update_phrase("Установлена актуальная версия.", source=source)
            self._apply_all()
            return
        if getattr(self.desktop, "lab_link", None) is None:
            self._voice_update_state = ""
            msg = f"Доступно обновление {rel.version} (установка слота доступна в установленном режиме Lab)."
            self.state.last_result_text = msg
            self.state.add_journal(cmd, "Доступно обновление", "info", msg, source=source)
            self._speak_update_phrase("Доступна новая версия, но сейчас запущен стендовый режим.", source=source)
            self._apply_all()
            return
        from skynet.profile import token as skynet_token

        nonce = "ui-upd-" + skynet_token()[:12]
        self._voice_update_state = "confirming"
        self._voice_update_version = str(rel.version)
        prompt_txt = f"Вышло новое обновление {rel.version}. Запустить обновление?"
        self.state.pending_clarification = PendingClarification(
            nonce=nonce,
            code="voice_update_confirm",
            until=float(self.desktop.host.clock() + 60),
            prompt=prompt_txt,
            command="Обновление SkynetVS",
            options=(
                ("Обновить и перезапустить", "approve"),
                ("Отмена", "reject"),
            ),
            hint="Нажмите «Обновить и перезапустить» или скажите «Да», «Обновляй» или «Отмена».",
        )
        self.state.last_result_text = prompt_txt
        self.state.add_journal(cmd, "Ожидает подтверждения", "warn", prompt_txt, source=source)
        mode = self.desktop.get_spoken_mode()
        will_speak = (mode == "always") or (mode == "voice_only" and source == "voice")
        if will_speak:
            if self.desktop.standby or source == "voice" or not self.desktop.smoke:
                self.desktop.arm_clarify_direct_listen(nonce)
            self.desktop.speak_reply(prompt_txt)
        elif self.desktop.standby or source == "voice":
            if self.desktop.arm_clarify_direct_listen(nonce):
                self.desktop.open_clarify_direct_listen(seconds=7)
        self._apply_all()

    def _handle_voice_update_decision(self, choice_raw: str, *, source: str = "text") -> bool:
        from skynet import voice as skynet_voice

        clar = self.state.pending_clarification
        if clar is None or clar.code != "voice_update_confirm":
            return False
        decision = skynet_voice.normalize_voice_update_decision(choice_raw)
        if decision not in ("approve", "reject"):
            return False
        self.state.pending_clarification = None
        self.desktop._direct_clarify_nonce = None
        if decision == "reject":
            self._voice_update_state = ""
            self.state.last_result_text = "Отменено."
            self.state.add_journal("Обновление SkynetVS", "Отменено", "warn", "Отменено.", source=source)
            self._speak_update_phrase("Отменено.", source=source)
            self.poll_voice(force=True)
            return True
        if self._is_recording_active_for_update():
            self._voice_update_state = ""
            msg = "Сначала остановите запись перед обновлением."
            self.state.last_result_text = msg
            self.state.add_journal("Обновление SkynetVS", "Обновление отклонено", "warn", msg, source=source)
            self._speak_update_phrase(msg, source=source)
            self.poll_voice(force=True)
            return True
        up = self.diagnostics_page.update_panel
        ver = self._voice_update_version or str(getattr(up.offered_release, "version", "") or "")
        self._voice_update_state = "downloading"
        self._voice_update_source = source
        self.state.waiting_label = f"Скачивание обновления {ver} · 0%…" if ver else "Скачивание обновления…"
        self.state.waiting_cancellable = False
        self.state.last_result_text = "Скачиваю и устанавливаю обновление."
        self.state.add_journal(
            "Обновление SkynetVS",
            "Скачивание",
            "info",
            f"Запущено скачивание обновления {ver}." if ver else "Запущено скачивание обновления.",
            source=source,
        )
        self._speak_update_phrase("Скачиваю и устанавливаю обновление.", source=source)
        self._apply_all()
        up.start_download()
        self._voice_update_run_id = int(getattr(up, "_job_seq", 0))
        if up.job is None and self._voice_update_state == "downloading":
            self._on_voice_update_download_finished(self._voice_update_run_id, False, None, "download_unavailable")
        return True

    def _on_voice_update_download_progress(self, run_id: int, pct: int) -> None:
        if self._voice_update_state != "downloading" or (self._voice_update_run_id and run_id != self._voice_update_run_id):
            return
        ver = self._voice_update_version or str(getattr(self.diagnostics_page.update_panel.offered_release, "version", "") or "")
        label = f"Скачивание обновления {ver} · {int(pct)}%…" if ver else f"Скачивание обновления · {int(pct)}%…"
        if label != self.state.waiting_label:
            self.state.waiting_label = label
            self._apply_all()

    def _on_voice_update_download_finished(self, run_id: int, ok: bool, pkg_path, err_text: str) -> None:
        if self._voice_update_state != "downloading" or (self._voice_update_run_id and run_id != self._voice_update_run_id):
            return
        source = self._voice_update_source
        if not ok or pkg_path is None:
            self._voice_update_state = ""
            self.state.waiting_label = ""
            self.state.waiting_cancellable = False
            msg = "Не удалось скачать обновление."
            self.state.last_result_text = msg
            self.state.add_journal("Обновление SkynetVS", "Ошибка скачивания", "warn", msg, source=source)
            self._speak_update_phrase(msg, source=source)
            if self.desktop.standby and not self.desktop.worker and not self.desktop.exiting:
                self.desktop.schedule_resume(120)
            self._apply_all()
            return
        ver = self._voice_update_version or str(getattr(self.diagnostics_page.update_panel.verified_release, "version", "") or "")
        self._voice_update_state = "applying"
        self.state.waiting_label = (
            f"Устанавливаю обновление {ver} и перезапускаюсь…" if ver else "Устанавливаю обновление…"
        )
        self._apply_all()
        self._voice_update_apply_deadline = time.monotonic() + 1.5
        self._try_apply_voice_update()

    def _try_apply_voice_update(self) -> None:
        if self._voice_update_state != "applying" or self._shut_down or self.desktop.exiting:
            self._voice_update_apply_timer.stop()
            return
        if (
            self.desktop.worker is not None
            and self.desktop.stop_event is not None
            and self.desktop.stop_event.kind == "speak"
            and time.monotonic() < self._voice_update_apply_deadline
        ):
            if not self._voice_update_apply_timer.isActive():
                self._voice_update_apply_timer.start()
            return
        self._voice_update_apply_timer.stop()
        was_standby = bool(self.desktop.standby)
        wrote_state = False
        if was_standby:
            wrote_state = self.desktop.save_restart_state(resume_standby_once=True) is not None
        self.desktop.end_listening()
        self.desktop.pause_audio_for_lock(join_timeout=0.8)
        applied = self.diagnostics_page.update_panel.confirm_and_apply(rollback=False, skip_confirm=True)
        self._voice_update_state = ""
        if applied:
            self.state.waiting_label = "Перезапуск SkynetVS для установки обновления…"
            self.state.last_result_text = "Обновление проверено. Запускаю установку и перезапуск…"
            self.state.add_journal(
                "Обновление SkynetVS",
                "Установка",
                "ok",
                self.state.last_result_text,
                source=self._voice_update_source,
            )
            self._apply_all()
            return
        if wrote_state:
            self.desktop.clear_restart_state()
        if was_standby and not self.desktop.standby and not self.desktop.exiting and not self.desktop.host.closed:
            self.desktop.toggle_standby()
        self.state.waiting_label = ""
        self.state.last_result_text = (
            self.diagnostics_page.update_panel.status_label.text()
            or "Не удалось запустить установку обновления."
        )
        self._apply_all()

    def submit_command(self, text: str, card_id: str | None = None) -> None:
        from skynet import voice as skynet_voice

        clar = self.state.pending_clarification
        if clar is not None and clar.code == "reminders_speak":
            choice = skynet_voice.normalize_reminders_speak_choice(text)
            if choice in ("today", "all", "none"):
                self.state.draft_text = ""
                self._handle_reminders_speak_choice(choice, source="text")
                return
            self._reminders_speak_payload = None
            self.state.pending_clarification = None
            self.desktop._direct_clarify_nonce = None
            super().submit_command(text, card_id=None)
            return
        if clar is not None and clar.code == "voice_update_confirm":
            decision = skynet_voice.normalize_voice_update_decision(text)
            if decision in ("approve", "reject"):
                self.state.draft_text = ""
                self._handle_voice_update_decision(decision, source="text")
                return
            self._voice_update_state = ""
            self.state.pending_clarification = None
            self.desktop._direct_clarify_nonce = None
            super().submit_command(text, card_id=None)
            return
        if (
            getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic"
            and not self.desktop.host.pending
            and not self.desktop.host.dictating()
            and not self.state.has_active_decision()
            and skynet_voice.normalize_voice_update_command(text)
        ):
            self.state.draft_text = ""
            self.start_voice_update_check(text, source="text")
            return
        super().submit_command(text, card_id=card_id)

    def answer_clarification(self, reply_text: str, card_id: str) -> None:
        clar = self.state.pending_clarification
        if clar is not None and clar.code == "reminders_speak" and card_id == self.state.card_id():
            self._handle_reminders_speak_choice(reply_text, source="text")
            return
        if clar is not None and clar.code == "voice_update_confirm" and card_id == self.state.card_id():
            self._handle_voice_update_decision(reply_text, source="text")
            return
        super().answer_clarification(reply_text, card_id)

    def dismiss_clarification(self, card_id: str) -> None:
        clar = self.state.pending_clarification
        if clar is not None and clar.code == "reminders_speak" and card_id == self.state.card_id():
            self._handle_reminders_speak_choice("none", source="text")
            return
        if clar is not None and clar.code == "voice_update_confirm" and card_id == self.state.card_id():
            self._handle_voice_update_decision("reject", source="text")
            return
        super().dismiss_clarification(card_id)

    def notify_voice_status(self, message: str) -> None:
        if message:
            self.state.last_result_text = str(message)
            self.poll_voice(force=True)

    def handle_voice_result(self, r: dict, *, raw_result: object = "", from_command_window: bool = False) -> None:
        """Modalless Modern UI voice router (zero QMessageBox/QDialog calls)."""
        from skynet import voice as skynet_voice

        status = str(r.get("status") or "")
        raw_val = raw_result.text if isinstance(raw_result, skynet_voice.Endpoint) else raw_result
        if isinstance(raw_val, skynet_voice.Readings):
            raw_spoken = str(raw_val.first or "")
        elif isinstance(raw_val, skynet_voice.Disagreement):
            raw_spoken = str(raw_val.small or "")
        elif isinstance(raw_val, str):
            raw_spoken = raw_val
        else:
            raw_spoken = ""
        had_prefix = bool(raw_spoken and skynet_voice.address(raw_spoken) is not None)
        cw_active = bool(from_command_window or self.desktop.is_command_window_open())

        if status == "WAKE":
            self.desktop.warm_edge_socket_if_ready()
            if cw_active and self.desktop.is_command_window_open():
                self.desktop.client.voice.awaiting = None
                self.desktop.reset_command_window_timer()
                self.poll_voice(force=True)
                return
            self.state.last_result_text = "Слушаю…"
            self.desktop.write("Скайнет", "Слушаю.")
            opened_cw = self.desktop.open_command_window(paused=True)
            if self.desktop.get_spoken_mode() != "off":
                self.desktop.say("Слушаю.", ack=True)
            elif opened_cw:
                self.desktop.client.voice.awaiting = None
                self.desktop.reset_command_window_timer()
            if not self.desktop.worker:
                self.desktop.refresh_audio()
            self.poll_voice(force=True)
            return

        if self.state.has_active_decision():
            from skynet import voice as skynet_voice

            dec_cur = self.state.pending_decision
            dec_skill = str(
                r.get("decision_skill")
                or getattr(dec_cur, "skill", "")
                or ""
            )
            uid = r.get("review")
            spoken_text = str(r.get("text") or "").strip()
            norm_fn = getattr(skynet_voice, "normalize_voice_decision", None)
            dec_voice = r.get("decision_voice") or (
                norm_fn(spoken_text, skill=dec_skill) if callable(norm_fn) else None
            )
            if uid and hasattr(self.desktop.client.voice, "discard_preview"):
                self.desktop.client.voice.discard_preview(uid)
            if dec_voice == "approve":
                self.state.last_user_text = spoken_text or "подтверждаю"
                self.approve_decision(self.state.card_id(), source="voice")
                return
            if dec_voice == "reject":
                self.state.last_user_text = spoken_text or "отмена"
                self.reject_decision(self.state.card_id(), source="voice")
                return
            if raw_result is None:
                self.desktop.stop_audio()
                self.state.last_result_text = "Ошибка устройства или модели распознавания речи."
                self.poll_voice(force=True)
                return
            if status == "DECISION_IGNORED" or spoken_text:
                if dec_skill == "EMPTY_RECYCLE_BIN":
                    hint = getattr(
                        skynet_voice,
                        "RECYCLE_VOICE_CONFIRM_HINT",
                        "Для очистки корзины скажите «Подтверждаю очистку» или «Отмена».",
                    )
                    self.state.last_user_text = spoken_text
                    self.state.last_result_text = hint
                    if self.desktop.get_spoken_mode() != "off":
                        if dec_cur is not None and dec_cur.nonce:
                            self.desktop.arm_decision_direct_listen(dec_cur.nonce, allow_rearm=True)
                        self.desktop.speak_reply(hint, skill="EMPTY_RECYCLE_BIN")
                else:
                    self.state.last_result_text = "Для подтверждения скажите «Да» или «Отмена»."
                self.poll_voice(force=True)
                return
            self.poll_voice(force=True)
            return

        if (
            self.state.pending_clarification is not None
            and self.state.pending_clarification.code == "reminders_speak"
        ):
            if r.get("review") and hasattr(self.desktop.client.voice, "discard_preview"):
                self.desktop.client.voice.discard_preview(r["review"])
            if r.get("edit") and hasattr(self.desktop.client.voice, "take_correction"):
                self.desktop.client.voice.take_correction(r["edit"])
            spoken_text = str(r.get("text") or raw_spoken or "").strip()
            choice = skynet_voice.normalize_reminders_speak_choice(spoken_text)
            if choice in ("today", "all", "none"):
                self.state.last_user_text = spoken_text
                self._handle_reminders_speak_choice(choice, source="voice")
                return
            if raw_result is None:
                self.desktop.stop_audio()
                self.state.last_result_text = "Ошибка устройства или модели распознавания речи."
                self.poll_voice(force=True)
                return
            self.poll_voice(force=True)
            return

        if (
            self.state.pending_clarification is not None
            and self.state.pending_clarification.code == "voice_update_confirm"
        ):
            if r.get("review") and hasattr(self.desktop.client.voice, "discard_preview"):
                self.desktop.client.voice.discard_preview(r["review"])
            if r.get("edit") and hasattr(self.desktop.client.voice, "take_correction"):
                self.desktop.client.voice.take_correction(r["edit"])
            spoken_text = str(r.get("text") or raw_spoken or "").strip()
            decision = skynet_voice.normalize_voice_update_decision(spoken_text)
            if decision in ("approve", "reject"):
                self.state.last_user_text = spoken_text
                self._handle_voice_update_decision(decision, source="voice")
                return
            if raw_result is None:
                self.desktop.stop_audio()
                self.state.last_result_text = "Ошибка устройства или модели распознавания речи."
                self.poll_voice(force=True)
                return
            self.poll_voice(force=True)
            return

        if status == "VOICE_UPDATE_CHECK":
            self.start_voice_update_check(str(r.get("text") or raw_spoken or "проверь обновления"), source="voice")
            return

        if (
            cw_active
            and not self.desktop.host.dictating()
            and not self.state.has_active_clarification()
            and not self.desktop.host.pending
        ):
            spoken_candidate = str(r.get("text") or raw_spoken or "").strip()
            close_kind = skynet_voice.normalize_command_window_close(spoken_candidate)
            if close_kind in ("thanks", "close"):
                if r.get("review") and hasattr(self.desktop.client.voice, "discard_preview"):
                    self.desktop.client.voice.discard_preview(r["review"])
                if r.get("edit") and hasattr(self.desktop.client.voice, "take_correction"):
                    self.desktop.client.voice.take_correction(r["edit"])
                will_say_thanks = close_kind == "thanks" and self.desktop.get_spoken_mode() != "off"
                self.desktop.close_command_window(reset_duck=not will_say_thanks)
                self.state.last_user_text = spoken_candidate
                self.state.voice_suggestion = None
                self.state.teachable_phrase = None
                if close_kind == "thanks":
                    self.state.last_result_text = "Пожалуйста."
                    self.state.add_journal(spoken_candidate, "Окно закрыто", "ok", "Пожалуйста.", source="voice")
                    if will_say_thanks:
                        self.desktop.speak_reply("Пожалуйста.")
                else:
                    self.state.last_result_text = "Окно команд закрыто. Жду обращения «Скайнет»."
                    self.state.add_journal(
                        spoken_candidate,
                        "Окно закрыто",
                        "ok",
                        "Окно команд закрыто. Жду обращения «Скайнет».",
                        source="voice",
                    )
                self.poll_voice(force=True)
                return

        if status == "DRAFT" and cw_active and not had_prefix:
            if self.desktop.is_command_window_open():
                self.desktop._advance_command_window_clock()
                if self.desktop._command_window_remaining <= 0.25:
                    self.desktop.close_command_window(reset_duck=True)
            self.poll_voice(force=True)
            return

        if status in ("CORRECTION", "DISAGREEMENT", "DRAFT"):
            self.state.quick_actions = []
            recognized = str(r.get("text") or "").strip()
            suggestion = str(r.get("suggestion") or "").strip()
            edit_ticket = str(r.get("edit") or "")
            tp = self._is_phrase_teachable(recognized) if status == "DRAFT" else None
            self.state.teachable_phrase = tp
            self.state.voice_suggestion = VoiceSuggestion(
                kind=status,
                recognized=recognized,
                suggestion=suggestion,
                edit_ticket=edit_ticket,
                can_teach=(tp is not None),
            )
            self.state.last_user_text = recognized
            if status == "CORRECTION":
                note = f"Распознано «{recognized}». Возможно, имелось в виду «{suggestion}»."
                j_status = "Уточнение голоса"
            elif status == "DISAGREEMENT":
                note = f"Модели распознавания разошлись: «{recognized}» и «{suggestion}»."
                j_status = "Расхождение моделей"
            else:
                note = "Голосовая фраза не распознана как готовая команда."
                if suggestion:
                    note += f" Вариант: «{suggestion}»."
                j_status = "Черновик голоса"
            self.state.last_result_text = note
            self.state.add_journal(recognized or "Голос", j_status, "warn", note, source="voice")
            self.poll_voice(force=True)
            return

        if "review" in r:
            uid = r["review"]
            current = self.desktop.client.voice.inspect_review(uid)
            if not current:
                self.state.last_result_text = "Голосовой запрос устарел. Повторите команду."
                self.poll_voice(force=True)
                return
            text, question = current
            self.state.last_user_text = text
            self.state.voice_suggestion = None
            if question:
                res = self.desktop.client.invoke("review_answer", uid, text)
                self.desktop._command_window_suppress_duck = False
                if self.desktop.is_command_window_open():
                    self.desktop.pause_command_window()
                outcome = self.commands.interpret_raw(res, fallback_command=text)
                self._consume_outcome(text, outcome, independent=False, source="voice")
                return
            if self.desktop.host.dictating():
                from skynet.language import FIELD_ACTIONS, dictated

                intent = dictated(text)
                if intent.skill in ("APPEND_DRAFT", "PRESS_ENTER", "PRESS_TAB", "PRESS_BACKSPACE"):
                    if (
                        getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic"
                        and getattr(self.desktop.port, "field", None) is None
                        and getattr(self.desktop.port, "dictation", None) == ("ergonomic_free",)
                    ):
                        field_val = intent.value if intent.skill == "APPEND_DRAFT" else ""
                        res = self.desktop.client.invoke("review_field", uid, intent.skill, field_val)
                        self.desktop._command_window_suppress_duck = False
                        outcome = self.commands.interpret_raw(res, fallback_command=text)
                        self._consume_outcome(text, outcome, independent=False, source="voice")
                        return
                    action_label = str(FIELD_ACTIONS[intent.skill])
                    draft_text = intent.value if intent.skill == "APPEND_DRAFT" else text
                    preview_item = self.desktop.client.voice.preview
                    until = (
                        int(preview_item[1].expires)
                        if (preview_item and preview_item[0] == uid)
                        else int(self.desktop.host.clock() + 12)
                    )
                    self.state.quick_actions = []
                    self.state.pending_dictation = PendingDictation(
                        uid=uid,
                        raw_text=text,
                        skill=intent.skill,
                        action_label=action_label,
                        draft_text=draft_text,
                        until=until,
                    )
                    self.state.last_result_text = (
                        f"Диктовка: проверьте действие «{action_label}» и нажмите «Вставить» или «Отмена»."
                    )
                    self.poll_voice(force=True)
                    return
            res = self.desktop.client.invoke("review", uid)
            self.desktop._command_window_suppress_duck = False
            if self.desktop.is_command_window_open():
                self.desktop.pause_command_window()
            outcome = self.commands.interpret_raw(res, fallback_command=text)
            self._consume_outcome(text, outcome, independent=True, source="voice")
            return

        if status == "DECISION_IGNORED":
            self.state.last_result_text = "Для подтверждения скажите «подтверждаю» или «отмена»."
            self.poll_voice(force=True)
            return
        if raw_result is None:
            self.desktop.stop_audio()
            self.state.last_result_text = "Ошибка устройства или модели распознавания речи."
            self.poll_voice(force=True)
            return
        if not self.desktop.standby:
            self.state.last_result_text = (
                "Нет подтверждённой команды. Повторите фразу целиком и сделайте паузу в конце."
            )
            self.poll_voice(force=True)
        elif cw_active:
            if self.desktop.is_command_window_open():
                self.desktop._advance_command_window_clock()
                if self.desktop._command_window_remaining <= 0.25:
                    self.desktop.close_command_window(reset_duck=True)
            self.poll_voice(force=True)

    def apply_dictation(self, uid: str, skill: str, text: str) -> None:
        cur = self.state.pending_dictation
        if cur is None or cur.uid != uid:
            return
        value = text if skill == "APPEND_DRAFT" else ""
        self.state.pending_dictation = None
        res = self.desktop.client.invoke("review_field", uid, skill, value)
        outcome = self.commands.interpret_raw(res, fallback_command=cur.raw_text)
        self._consume_outcome(cur.raw_text, outcome, independent=False, source="voice")

    def cancel_dictation(self, uid: str) -> None:
        cur = self.state.pending_dictation
        if cur is None or (uid and cur.uid != uid):
            return
        self.state.pending_dictation = None
        if hasattr(self.desktop.client.voice, "discard_preview"):
            self.desktop.client.voice.discard_preview(cur.uid)
        self.state.last_result_text = "Вставка диктовки отменена."
        self.state.add_journal(
            cur.raw_text, "Диктовка отменена", "warn", self.state.last_result_text, source="voice"
        )
        self.poll_voice(force=True)

    def _after_page_mutation(self) -> None:
        if self.state.pending_decision is not None and not self.desktop.host.pending:
            self.state.pending_decision.resolved = True
            self.state.pending_decision = None
            self.state.blocked_second_request = None
        if (
            self.state.pending_clarification is not None
            and self.state.pending_clarification.code not in ("reminders_speak", "voice_update_confirm")
            and not self.desktop.host.pending
        ):
            self.state.pending_clarification = None
            self.state.blocked_second_request = None
        self._refresh_clarification_hint()
        self._sync_stage_live_data()
        self.poll_voice(force=True)
        self.desktop.refresh_facts()

    def _on_compact_mode_saved(self, mode_code: str) -> None:
        self.set_behavior(BehaviorMode.AUTO_EXPAND if mode_code == "A" else BehaviorMode.SILENT)

    def _on_page_selected(self, key: str) -> None:
        if key == "commands":
            if self._sync_stage_live_data():
                self.expanded.apply_stage_live_data(self.state)
        elif key == "reminders":
            self.state.unread_count = self.reminders_page.refresh(force=True)
        elif key == "chat":
            self.chat_page.ensure_open()
        elif key == "learning":
            self.learning_page.refresh()
        elif key == "capture":
            self.windows_page.program_note.setText(self.desktop.program_note.text())
            ref = getattr(self.windows_page, "refresh_recordings", None)
            if callable(ref):
                ref()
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
        self.state.quick_actions = []
        self.state.last_user_text = clean
        note = "Голосовая фраза не распознана как готовая команда."
        if suggestion:
            note += f" Вариант: «{suggestion}»."
        self.state.last_result_text = note
        self.state.add_journal(clean, "Черновик голоса", "warn", note, source="voice")
        tp = self._is_phrase_teachable(clean)
        self.state.teachable_phrase = tp
        self.state.voice_suggestion = VoiceSuggestion(
            kind="DRAFT",
            recognized=clean,
            suggestion=str(suggestion or "").strip(),
            can_teach=(tp is not None),
        )
        self._apply_all()

    def on_teach_phrase_requested(self) -> None:
        item = self.state.teachable_phrase
        if item is None:
            return
        text, snap_ctx, snap_epoch = item
        d = self.desktop
        h = d.host
        standby_address_only = bool(
            d.worker is not None
            and d.stop_event is not None
            and getattr(d.stop_event, "kind", None) == "address"
        )
        if (
            h.closed
            or h.context != snap_ctx
            or h.epoch != snap_epoch
            or h.pending
            or h.dictating()
            or (d.worker and not d.client.voice.output and not standby_address_only)
        ):
            self.state.teachable_phrase = None
            self.state.voice_suggestion = None
            d.show_correction()
            self.state.last_result_text = (
                "Контекст или состояние сеанса изменились. Фраза не перенесена в обучение."
            )
            self._apply_all()
            return
        if self.learning_page.phrase_input.text().strip() != "":
            self.state.teachable_phrase = None
            self.state.voice_suggestion = None
            d.show_correction()
            self.open_expanded("learning")
            self.learning_page.note_label.setText(
                "Завершите или очистите текущий черновик фразы."
            )
            return
        self.state.teachable_phrase = None
        self.state.voice_suggestion = None
        d.show_correction()
        was_standby = bool(d.standby)
        if standby_address_only and hasattr(d, "pause_standby_address"):
            d.pause_standby_address()
            d.offer()
        elif was_standby and d.worker and d.client.voice.output:
            d.interrupt_reply()
            d.offer()
        else:
            d.cancel()
        self.open_expanded("learning")
        self.learning_page.fill_lesson(text)
        self.learning_page.phrase_input.setFocus()
        if was_standby and d.standby and not d.exiting and not h.closed:
            d.resume_audio()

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
        cw_active, cw_rem, cw_paused = self.desktop.command_window_status()
        cw_changed = (
            cw_active != self.state.command_window_active
            or cw_rem != self.state.command_window_remaining_sec
            or cw_paused != self.state.command_window_paused
        )
        self.state.command_window_active = cw_active
        self.state.command_window_remaining_sec = cw_rem
        self.state.command_window_paused = cw_paused
        updated = super().poll_voice(force=force or rec_changed or unread_changed or cw_changed)
        if updated and hasattr(self, "diagnostics_page"):
            self.diagnostics_page.update_from_state(self.state)
        return updated

    def approve_decision(self, card_id: str, *, source: str = "text") -> None:
        self._last_approved_decision = None
        dec_before = self.state.pending_decision
        is_lock_screen = (
            dec_before is not None
            and dec_before.nonce == card_id
            and dec_before.skill == "LOCK_SCREEN"
        )
        lock_was_standby = False
        if is_lock_screen:
            if getattr(self.desktop.host, "policy", "strict_lab") == "ergonomic":
                lock_was_standby = bool(self.desktop.standby)
                self.desktop.pause_audio_for_lock(join_timeout=0.6)
            else:
                self.desktop.stop_audio()
        try:
            super().approve_decision(card_id, source=source)
            if dec_before is not None and dec_before.skill == "EXPORT_RECORDING":
                self.desktop.port.export_item = self.desktop.port.export_destination = self.desktop.port.export_folder = None
            approved = self._last_approved_decision
            self._last_approved_decision = None
            if approved is not None:
                dec, outcome = approved
                raw = getattr(outcome, "raw", None) or {}
                if outcome.kind == "waiting":
                    self._enter_waiting(raw, command=dec.command, source=source)
                elif dec.code == "learn" and raw.get("status") == "LEARNED":
                    if dec.command.startswith("Личная фраза"):
                        self.learning_page.phrase_input.clear()
                        self.learning_page.note_label.setText("Фраза сохранена в текущем контексте.")
                    elif dec.command.startswith("Запомнить"):
                        self.learning_page.short_name.clear()
                        self.learning_page.note_label.setText("Короткое имя сохранено в текущем контексте.")
                if raw.get("skill", "").startswith("AUDIO_OUTPUT_"):
                    try:
                        self.desktop.enumerate_outputs()
                    except Exception:
                        pass
                will_speak = False
                if outcome.kind != "waiting" and not (
                    raw.get("skill", "").startswith("AUDIO_OUTPUT_") and raw.get("status") == "UNKNOWN"
                ):
                    will_speak = bool(source and raw and self.desktop.should_speak_result(raw, source=source))
                    if will_speak:
                        skill = str(raw.get("skill") or raw.get("action") or "")
                        if raw.get("status") == "SUCCEEDED" and self.desktop.mark_unduck_after_reply(skill):
                            pass
                        else:
                            self.desktop._command_window_suppress_duck = False
                            self.desktop._unduck_after_reply = False
                    self._maybe_speak(raw, outcome.message, source=source)
                self._finish_command_window_after_outcome(raw, outcome, will_speak=will_speak, reschedule=True)
            # Keep real pages synchronized right after approval (reminders, learning, diagnostics)
            if not self.desktop.host.closed:
                self.state.unread_count = self.reminders_page.refresh(force=True)
                self.learning_page.refresh()
                self.desktop.refresh_facts()
                self._apply_all()
        finally:
            if (
                is_lock_screen
                and lock_was_standby
                and self.desktop.standby
                and not self.desktop.exiting
                and not self.desktop.host.closed
                and self.desktop.worker is None
            ):
                self.desktop.resume_audio()

    def reject_decision(self, card_id: str, *, source: str = "text") -> None:
        dec_before = self.state.pending_decision
        super().reject_decision(card_id, source=source)
        if dec_before is not None and self.state.pending_decision is None:
            if dec_before.skill == "EXPORT_RECORDING":
                self.desktop.port.export_item = self.desktop.port.export_destination = self.desktop.port.export_folder = None
            if source == "voice" and self.desktop.get_spoken_mode() != "off":
                self.desktop.speak_reply("Отменено.")
            elif self.desktop.is_command_window_open():
                self.desktop.client.voice.awaiting = None
                self.desktop.reset_command_window_timer()
                if not self.desktop.worker and self.desktop.standby and not self.desktop.exiting:
                    self.desktop.schedule_resume(80)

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
        self.state.spoken_mode = self.desktop.get_spoken_mode()
        self.state.global_hotkey = bool(self.desktop.options.get("global_hotkey", True))
        self.orb.set_animated(self._want_animated)
        self.settings_page.sync_from_options()
        self.windows_page.sync_from_options()
        self.learning_page.refresh()
        self.state.unread_count = self.reminders_page.refresh(force=True)
        if surface == SurfaceMode.COMPACT:
            self.return_to_compact(collapse_to_orb=True)
        else:
            self.open_expanded(page)
        if (
            not self.desktop.smoke
            and self.state.global_hotkey
            and QApplication.platformName().lower() == "windows"
        ):
            self.hotkey_manager.register(QApplication.instance())
        elif not self.state.global_hotkey:
            self.hotkey_manager.unregister(QApplication.instance())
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
        self.hotkey_manager.unregister(QApplication.instance())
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
        self.hotkey_manager.unregister(QApplication.instance())
        self.desktop.port.export_item = self.desktop.port.export_destination = self.desktop.port.export_folder = None
        if getattr(self.desktop, "modern_shell", None) is self:
            self.desktop.modern_shell = None
        self.stop_polling()
        self._rec_timer.stop()
        self._voice_update_apply_timer.stop()
        self.orb.set_animated(False)
        self.chat_page.shutdown()
        self.settings_page.pack_view.shutdown()
        self.diagnostics_page.update_panel.shutdown()
        self.expanded._close_handler = None
        self.close_all()
