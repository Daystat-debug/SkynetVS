"""Real production Desktop 3.2 pages wired to a single Desktop/Host/Console owner.

No mock timers, no synthetic VoiceState, no verification imports, and zero duplicate
SQLite writers or background listeners.
"""
from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import sys
import threading
import time
from typing import Callable

from PySide6 import __version__ as PYSIDE_VERSION
from PySide6.QtCore import QPersistentModelIndex, QProcess, QTimer, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from skynet import output as audio_output
from skynet import win32
from skynet.chat import (
    ARCHIVE,
    DRAFT,
    IMPLEMENTATION,
    SNAPSHOT,
    TIMEOUT_MS,
    VERSION as CHAT_VERSION,
    ChatSessionState,
    describe as chat_describe,
    feed_core_payload,
    format_unsent_preview,
    merge_unsent,
    old_dialogs,
    start_core_request,
    swap_unsent,
    validate_message,
    saved_core_details,
    verify_core_record,
)
from skynet.clockwork import Reader as TimerReader
from skynet.indication import Mic, VoiceState
from skynet.knowledge import APPS, PHRASE_ACTIONS, PHRASE_READS, phrase_key, phrase_label
from skynet.pack_ui import PackView
from skynet.sound import input_devices
from skynet.lab_release import VERSION as LAB_RELEASE_VERSION
from .compact import MicLevelMeter
from .state import CORE_LABELS, MIC_LABELS, UIState, format_voice_warning

APP_VERSION = f"SkynetVS Desktop {LAB_RELEASE_VERSION} Lab"


def _preflight_busy_reason(desktop) -> str | None:
    """Block slot switching, update installation, or profile restart while active operations are running."""
    if desktop.worker or desktop.stopping() or desktop.standby:
        return "Сначала завершите голосовой ввод/озвучивание и отключите дежурный режим микрофона."
    if desktop.host.pending:
        return "Сначала примите или отмените активное решение либо уточняющий вопрос."
    if desktop.host.dictating():
        return "Сначала выключите режим диктовки."
    rec = desktop.port.recorder
    if rec.proc or desktop.starting_capture() or desktop.port.finalizing or rec.closing:
        return "Сначала остановите и завершите запись экрана или аудио."
    if desktop.port.background:
        return "Дождитесь завершения фоновой операции Windows."
    shell = getattr(desktop, "modern_shell", None)
    if getattr(desktop.pack, "job", None) is not None or (
        shell is not None and getattr(shell.settings_page.pack_view, "job", None) is not None
    ):
        return "Дождитесь завершения загрузки или проверки модели речи Vosk."
    if (shell is not None and getattr(shell.chat_page, "active", None) is not None) or (
        getattr(desktop, "chat", None) is not None and getattr(desktop.chat, "active", None) is not None
    ):
        return "Дождитесь завершения ответа Core 0.53 или отмените активный запрос в чате."
    return None


def _card(parent: QWidget, *, spacing: int = 8) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame(parent)
    frame.setObjectName("PanelCard")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(12, 10, 12, 10)
    lay.setSpacing(spacing)
    return frame, lay


class RemindersPage(QWidget):
    """Real durable reminders & timer inbox. Explicit read receipts and Host-confirmed removal."""

    command_requested = Signal(str)
    decision_proposed = Signal(str, dict)
    state_refreshed = Signal()

    def __init__(self, desktop, parent=None):
        super().__init__(parent)
        self.desktop = desktop
        self._rows = None
        self._visible_due_at_press: tuple | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("Напоминания и таймер", self)
        title.setObjectName("PageTitle")
        self.summary_label = QLabel("Новых 0 · Запланировано 0 · Прочитано 0", self)
        self.summary_label.setObjectName("MutedNote")
        head.addWidget(title, 1)
        head.addWidget(self.summary_label)
        root.addLayout(head)

        # Real Timer status card
        t_card, tl = _card(self, spacing=6)
        t_row = QHBoxLayout()
        t_cap = QLabel("ТАЙМЕР", t_card)
        t_cap.setObjectName("SectionCap")
        self.timer_label = QLabel("Нет активного таймера", t_card)
        self.timer_label.setWordWrap(True)
        self.btn_cancel_timer = QPushButton("Отменить таймер", t_card)
        self.btn_cancel_timer.clicked.connect(lambda: self.command_requested.emit("отмени таймер"))
        t_row.addWidget(t_cap)
        t_row.addWidget(self.timer_label, 1)
        t_row.addWidget(self.btn_cancel_timer)
        tl.addLayout(t_row)
        root.addWidget(t_card)

        # Reminders & notifications card
        r_card, rl = _card(self, spacing=8)
        self.search_input = QLineEdit(r_card)
        self.search_input.setPlaceholderText("Найти напоминание по тексту или дате…")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._apply_filter)
        rl.addWidget(self.search_input)

        self.list_widget = QListWidget(r_card)
        self.list_widget.setWordWrap(True)
        self.list_widget.currentRowChanged.connect(self._sync_selection)
        rl.addWidget(self.list_widget, 1)

        self.note_label = QLabel("", r_card)
        self.note_label.setTextFormat(Qt.PlainText)
        self.note_label.setWordWrap(True)
        self.note_label.setStyleSheet("color:#8df5e5;font-size:12px;")
        rl.addWidget(self.note_label)

        btn_row = QHBoxLayout()
        self.btn_mark_read = QPushButton("Прочитано", r_card)
        self.btn_mark_read.setObjectName("PrimaryBtn")
        self.btn_mark_all = QPushButton("Нет новых", r_card)
        self.btn_remove = QPushButton("Отменить напоминание…", r_card)
        self.btn_remove.setObjectName("DangerBtn")
        self.btn_refresh = QPushButton("Обновить", r_card)
        btn_row.addWidget(self.btn_mark_read)
        btn_row.addWidget(self.btn_mark_all)
        btn_row.addWidget(self.btn_remove)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_refresh)
        rl.addLayout(btn_row)
        root.addWidget(r_card, 1)

        self.btn_mark_read.clicked.connect(self.mark_selected_read)
        self.btn_mark_all.pressed.connect(self._freeze_visible_due)
        self.btn_mark_all.clicked.connect(self.mark_all_visible_read)
        self.btn_remove.clicked.connect(self.request_remove_selected)
        self.btn_refresh.clicked.connect(lambda: self.refresh(force=True))
        self._sync_selection()

    def current_row(self):
        item = self.list_widget.currentItem()
        return item.data(Qt.UserRole) if item and not item.isHidden() else None

    def _sync_selection(self) -> None:
        row = self.current_row()
        self.btn_mark_read.setEnabled(bool(row and row.status == "due"))
        self.btn_remove.setEnabled(bool(row and not row.timer))

    def _apply_filter(self) -> None:
        q = self.search_input.text().casefold().strip()
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            item.setHidden(q not in item.text().casefold())
        if not self.current_row():
            self.list_widget.setCurrentRow(-1)
        self._sync_selection()

    def _freeze_visible_due(self) -> None:
        rows = []
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            if not item.isHidden():
                r = item.data(Qt.UserRole)
                if r and r.status == "due":
                    rows.append(r)
        self._visible_due_at_press = tuple(rows)

    def refresh(self, *, force: bool = False) -> int:
        host = self.desktop.host
        if host.closed:
            self.timer_label.setText("Сеанс закрыт — требуется перезапуск.")
            self.btn_cancel_timer.setEnabled(False)
            self.btn_mark_read.setEnabled(False)
            self.btn_mark_all.setEnabled(False)
            self.btn_remove.setEnabled(False)
            return 0
        try:
            now = host.ready()
            snap = TimerReader(host.profile).read()
            if snap.active(now):
                rem = max(0, snap.deadline - now)
                mm, ss = divmod(rem, 60)
                hh, mm = divmod(mm, 60)
                span = f"{hh:02d}:{mm:02d}:{ss:02d}" if hh else f"{mm:02d}:{ss:02d}"
                self.timer_label.setText(f"Активен · осталось {span}")
                self.btn_cancel_timer.setEnabled(True)
            elif snap.state == "active" and snap.operation in dict(host.world.alerts()):
                self.timer_label.setText("Таймер завершился — отметьте уведомление прочитанным.")
                self.btn_cancel_timer.setEnabled(False)
            else:
                self.timer_label.setText("Нет активного таймера.")
                self.btn_cancel_timer.setEnabled(False)

            rows = host.world.notices()
        except Exception:
            self.note_label.setText("Не удалось прочитать список уведомлений.")
            return 0

        due_count = sum(1 for r in rows if r.status == "due")
        if not force and rows == self._rows:
            return due_count
        selected = self.current_row()
        self._rows = rows
        self.list_widget.clear()
        labels = {"due": "Новое", "waiting": "Запланировано", "read": "Прочитано"}
        counts = dict.fromkeys(labels, 0)
        for group in labels:
            for r in rows:
                if r.status != group:
                    continue
                counts[group] += 1
                when = time.strftime("%d.%m.%Y %H:%M:%S", time.localtime(r.deadline))
                kind = "Таймер" if r.timer else labels[group]
                item = QListWidgetItem(f"{kind}  ·  {when}\n{r.body}")
                item.setData(Qt.UserRole, r)
                self.list_widget.addItem(item)
                if selected == r:
                    self.list_widget.setCurrentItem(item)
        self._apply_filter()
        self.summary_label.setText(
            f"Новых {counts['due']}  ·  Запланировано {counts['waiting']}  ·  Прочитано {counts['read']}"
        )
        self.btn_mark_all.setEnabled(counts["due"] > 0)
        self.btn_mark_all.setText(f"Все прочитаны ({counts['due']})" if counts["due"] else "Нет новых")
        return counts["due"]

    def mark_selected_read(self) -> None:
        row = self.current_row()
        if row and row.status == "due":
            self._mark_rows((row,))

    def mark_all_visible_read(self) -> None:
        frozen, self._visible_due_at_press = self._visible_due_at_press, None
        if frozen is None:
            self._freeze_visible_due()
            frozen, self._visible_due_at_press = self._visible_due_at_press, None
        if frozen:
            self._mark_rows(frozen)

    def _mark_rows(self, rows: tuple) -> None:
        host = self.desktop.host
        try:
            host.mark_read(rows)
            self.refresh(force=True)
            msg = f"Отмечено прочитанными: {len(rows)}."
            if host.pending and any(r.timer for r in rows):
                msg += " Сбросьте прежний вопрос и повторите команду целиком."
            elif any(r.timer for r in rows):
                msg += " Теперь можно поставить новый таймер."
        except ValueError:
            msg = "Список изменился. Проверьте уведомления заново."
        except Exception:
            msg = "Прочтение не подтверждено. Проверьте список после перезапуска."
        self.note_label.setText(msg)
        self.state_refreshed.emit()

    def request_remove_selected(self) -> None:
        row = self.current_row()
        if not row or row.timer:
            return
        d = self.desktop
        h = d.host
        if d.worker or d.standby or h.pending or h.dictating():
            self.note_label.setText("Сначала завершите голосовой ввод, диктовку или текущее решение.")
            return
        try:
            draft = h.draft_removal(row)
            if draft.get("status") != "ASK" or draft.get("code") != "action":
                self.note_label.setText("Не удалось подготовить отмену. Проверьте список и диагностику.")
                return
            self.note_label.setText("Подтвердите или отмените удаление на карточке решения.")
            self.decision_proposed.emit(f"Отменить напоминание: {row.body}", draft)
        except Exception:
            self.note_label.setText("Не удалось подготовить отмену. Проверьте профиль.")


class CoreChatPage(QWidget):
    """Embedded Core 0.53 chat page sharing the single profile chat.sqlite3 and 0.8.9 archive.

    Uses the single shared Core launcher from skynet.chat. Answers are strictly informational
    and NEVER dispatched to Host.
    """

    def __init__(self, desktop, parent=None):
        super().__init__(parent)
        self.desktop = desktop
        self.profile_path = Path(desktop.host.profile.path).resolve()
        self._session = ChatSessionState.for_desktop(desktop, self.profile_path)
        self.db: sqlite3.Connection | None = None
        self.runtime = None
        self.runtime_error = ""
        self.pending = None
        self.active = None
        self._req_seq = 0
        self._reloading_dialogs = False
        self.unsent_texts: tuple[str, ...] = ()
        self.dialog = QPersistentModelIndex()
        self.archive: dict = {}
        self._initialized = False

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(8)

        top = QHBoxLayout()
        title = QLabel("Спросить Core · 0.53", self)
        title.setObjectName("PageTitle")
        self.dialogs = QComboBox(self)
        self.dialogs.setMinimumWidth(200)
        self.btn_new = QPushButton("Новый диалог", self)
        top.addWidget(title, 1)
        top.addWidget(self.dialogs)
        top.addWidget(self.btn_new)
        root.addLayout(top)

        self.archive_warn = QLabel("", self)
        self.archive_warn.setStyleSheet("color:#ffd27a;font-size:11.5px;")
        self.archive_warn.setWordWrap(True)
        self.archive_warn.hide()
        root.addWidget(self.archive_warn)

        subtitle = QLabel(
            "Собственное доказательное ядро (30516bb). Ответы чата не исполняются как команды Windows.",
            self,
        )
        subtitle.setObjectName("MutedNote")
        subtitle.setWordWrap(True)
        root.addWidget(subtitle)

        self.messages = QListWidget(self)
        self.messages.setWordWrap(True)
        self.messages.setSpacing(6)
        self.messages.currentItemChanged.connect(self._show_details)
        root.addWidget(self.messages, 3)

        self.toggle_details = QPushButton("Подробности выбранного ответа", self)
        self.toggle_details.setCheckable(True)
        root.addWidget(self.toggle_details, 0, Qt.AlignLeft)

        self.tabs = QTabWidget(self)
        self.pages: list[QPlainTextEdit] = []
        for tab_title in ("Интерпретация", "Канонический вопрос", "Предпосылки", "Доказательство"):
            view = QPlainTextEdit(self.tabs)
            view.setReadOnly(True)
            self.tabs.addTab(view, tab_title)
            self.pages.append(view)
        self.tabs.hide()
        self.toggle_details.toggled.connect(self.tabs.setVisible)
        root.addWidget(self.tabs, 2)

        self.unsent_bar = QFrame(self)
        self.unsent_bar.setStyleSheet(
            "QFrame {background:#2b2314;border:1px solid #8a6420;border-radius:6px;padding:4px}"
        )
        unsent_lay = QHBoxLayout(self.unsent_bar)
        unsent_lay.setContentsMargins(8, 4, 8, 4)
        self.unsent_label = QLabel("", self.unsent_bar)
        self.unsent_label.setTextFormat(Qt.PlainText)
        self.unsent_label.setWordWrap(True)
        self.unsent_label.setStyleSheet("color:#ffd88c;font-size:11.5px;border:none;background:transparent;")
        self.btn_swap_unsent = QPushButton("Поменять с полем ввода", self.unsent_bar)
        self.btn_swap_unsent.clicked.connect(self.swap_unsent_draft)
        self.btn_discard_unsent = QPushButton("Убрать", self.unsent_bar)
        self.btn_discard_unsent.clicked.connect(self.discard_unsent_draft)
        unsent_lay.addWidget(self.unsent_label, 1)
        unsent_lay.addWidget(self.btn_swap_unsent)
        unsent_lay.addWidget(self.btn_discard_unsent)
        self.unsent_bar.hide()
        root.addWidget(self.unsent_bar)

        self.input = QPlainTextEdit(self)
        self.input.setPlaceholderText("Введите вопрос для Core (Ctrl+Enter — отправить)…")
        self.input.setMaximumHeight(88)
        root.addWidget(self.input)

        bottom = QHBoxLayout()
        self.status_label = QLabel("Готов к вопросу", self)
        self.status_label.setObjectName("MutedNote")
        self.status_label.setWordWrap(True)
        self.btn_cancel = QPushButton("Отменить", self)
        self.btn_cancel.setEnabled(False)
        self.btn_send = QPushButton("Отправить", self)
        self.btn_send.setObjectName("PrimaryBtn")
        bottom.addWidget(self.status_label, 1)
        bottom.addWidget(self.btn_cancel)
        bottom.addWidget(self.btn_send)
        root.addLayout(bottom)

        self.btn_new.clicked.connect(self.new_dialog)
        self.btn_send.clicked.connect(self.submit)
        self.btn_cancel.clicked.connect(self.cancel_request)
        self.dialogs.model().rowsAboutToBeRemoved.connect(self._on_rows_removed)
        self.dialogs.currentIndexChanged.connect(self._select_dialog)
        self._shortcut = QShortcut(QKeySequence("Ctrl+Return"), self.input)
        self._shortcut.activated.connect(self.submit)

    def _on_rows_removed(self, _parent, first: int, last: int) -> None:
        if self._reloading_dialogs:
            return
        for row in range(first, last + 1):
            ident = self.dialogs.itemData(row)
            if isinstance(ident, int) and ident >= 0:
                self._session.drop(ident)

    def _refresh_unsent_bar(self) -> None:
        if self.unsent_texts and not self._archived():
            self.unsent_label.setText(format_unsent_preview(self.unsent_texts))
            self.unsent_label.setToolTip(self.unsent_texts[0])
            self.unsent_bar.show()
        else:
            self.unsent_label.clear()
            self.unsent_label.setToolTip("")
            self.unsent_bar.hide()

    def _preserve_failed_text(self, failed_text: str) -> None:
        new_input, new_unsent = merge_unsent(self.input.toPlainText(), failed_text, self.unsent_texts)
        self.unsent_texts = new_unsent
        if new_input != self.input.toPlainText():
            self.input.setPlainText(new_input)
            self.input.moveCursor(QTextCursor.End)
        self._refresh_unsent_bar()

    def swap_unsent_draft(self) -> None:
        if not self.unsent_texts or self._archived():
            return
        new_input, new_unsent = swap_unsent(self.input.toPlainText(), self.unsent_texts)
        self.unsent_texts = new_unsent
        self.input.setPlainText(new_input)
        self.input.moveCursor(QTextCursor.End)
        self._refresh_unsent_bar()
        self.save_session_state()
        self.input.setFocus()

    def discard_unsent_draft(self) -> None:
        if not self.unsent_texts:
            return
        self.unsent_texts = self.unsent_texts[1:]
        self._refresh_unsent_bar()
        self.save_session_state()

    def save_session_state(self) -> None:
        if not self._initialized:
            return
        if self.dialog.isValid():
            ident = self.dialog.data(Qt.UserRole)
            if isinstance(ident, int) and ident not in self.archive:
                self._session.save(ident, self.input.toPlainText(), self.pending, self.unsent_texts)
            if isinstance(ident, int):
                self._session.current_dialog_id = ident

    def ensure_open(self) -> None:
        """Lazily open chat.sqlite3 and archive once the page is visited (closing any classic Chat dialog)."""
        current_profile = Path(self.desktop.host.profile.path).resolve()
        if current_profile != self.profile_path:
            self.shutdown()
            self.profile_path = current_profile
            self._session = ChatSessionState.for_desktop(self.desktop, self.profile_path)
        if self._initialized and self.db is not None:
            return
        if getattr(self.desktop, "chat", None) is not None:
            try:
                self.desktop.chat.close()
                self.desktop.chat.db.close()
            except Exception:
                pass
            self.desktop.chat = None
        self._session = ChatSessionState.for_desktop(self.desktop, self.profile_path)
        try:
            self.runtime = self.desktop.port.assets.get("chat")
            self.runtime_error = ""
        except Exception as exc:
            self.runtime = None
            self.runtime_error = f"Ресурсы Core недоступны ({type(exc).__name__})."
        try:
            self.archive = old_dialogs(self.profile_path)
            self.archive_warn.hide()
        except Exception:
            self.archive = {}
            self.archive_warn.setText("Архив 0.8.9 недоступен. Проверьте копию и контрольную сумму.")
            self.archive_warn.show()
        self.db = sqlite3.connect(self.profile_path / "chat.sqlite3")
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS dialogs (id INTEGER PRIMARY KEY, created TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS turns (id INTEGER PRIMARY KEY, dialog INTEGER NOT NULL,
                version TEXT, implementation TEXT, snapshot TEXT, question TEXT, reply TEXT,
                state TEXT, answer TEXT, diagnostic TEXT);
            """
        )
        self._reloading_dialogs = True
        self.dialogs.blockSignals(True)
        try:
            self.dialogs.clear()
            self.dialog = QPersistentModelIndex()
            for ident, (created, _) in self.archive.items():
                self.dialogs.addItem(f"Архив 0.8.9 · {-ident} · {created}", ident)
            live_ids = []
            model = self.dialogs.model()
            for ident, created in self.db.execute("SELECT id, created FROM dialogs ORDER BY id"):
                self.dialogs.addItem(f"Диалог {ident} · {created}", ident)
                live_ids.append(ident)
            self._session.prune(live_ids)
            for row in range(self.dialogs.count()):
                ident = self.dialogs.itemData(row)
                if ident in self._session.drafts:
                    saved = self._session.load(ident)
                    model.setData(model.index(row, 0), (saved.text, saved.pending, saved.unsent), DRAFT)
        finally:
            self.dialogs.blockSignals(False)
            self._reloading_dialogs = False
        self._initialized = True
        if self.dialogs.count() > len(self.archive):
            target = self.dialogs.count() - 1
            if self._session.current_dialog_id is not None:
                idx = self.dialogs.findData(self._session.current_dialog_id)
                if idx >= 0:
                    target = idx
            self.dialogs.setCurrentIndex(target)
            self._select_dialog()
        else:
            self.new_dialog()
        if self.runtime_error:
            self.status_label.setText(self.runtime_error)

    def _archived(self) -> bool:
        return self.dialogs.currentData() in self.archive

    def _set_busy(self, active: bool) -> None:
        writable = self.dialogs.currentIndex() >= 0 and not self._archived() and self.db is not None
        self.input.setEnabled(writable)
        self.btn_send.setEnabled(not active and writable)
        self.btn_cancel.setEnabled(active or self.pending is not None)
        self.dialogs.setEnabled(not active)

    def new_dialog(self) -> None:
        self.ensure_open()
        if self.db is None:
            return
        now = datetime.now().strftime("%d.%m %H:%M")
        try:
            with self.db:
                ident = self.db.execute("INSERT INTO dialogs(created) VALUES (?)", (now,)).lastrowid
        except sqlite3.Error as exc:
            self.status_label.setText(f"Не удалось создать диалог: {exc}")
            return
        self._session.drop(ident)
        self.dialogs.addItem(f"Диалог {ident} · {now}", ident)
        self.dialogs.setCurrentIndex(self.dialogs.count() - 1)
        self.input.setFocus()

    def _select_dialog(self) -> None:
        if not self._initialized or self.db is None:
            return
        model = self.dialogs.model()
        current = model.index(self.dialogs.currentIndex(), 0)
        if self.dialog.isValid() and self.dialog == current:
            return
        self.stop_worker()
        if self.dialog.isValid() and self.dialog.data(Qt.UserRole) not in self.archive:
            prev_id = self.dialog.data(Qt.UserRole)
            model.setData(self.dialog, (self.input.toPlainText(), self.pending, self.unsent_texts), DRAFT)
            self._session.save(prev_id, self.input.toPlainText(), self.pending, self.unsent_texts)
        self.dialog = QPersistentModelIndex(current)
        self.messages.clear()
        saved = current.data(DRAFT)
        if saved is None and current.isValid():
            cur_id = current.data(Qt.UserRole)
            if isinstance(cur_id, int) and cur_id in self._session.drafts:
                loaded = self._session.load(cur_id)
                saved = (loaded.text, loaded.pending, loaded.unsent)
        if saved and len(saved) == 3:
            text, self.pending, self.unsent_texts = saved
        elif saved:
            text, self.pending = saved
            self.unsent_texts = ()
        else:
            text, self.pending, self.unsent_texts = "", None, ()
        self.input.setPlainText(text)
        if saved:
            model.setData(current, None, DRAFT)
        self.input.moveCursor(QTextCursor.End)
        self._refresh_unsent_bar()
        self._set_busy(False)
        if not current.isValid():
            return
        cur_id = self.dialogs.currentData()
        if isinstance(cur_id, int):
            self._session.current_dialog_id = cur_id
        if self._archived():
            for key, question, reply, state, answer, public in self.archive[cur_id][1]:
                body = "Вы\n" + question + ("" if reply is None else "\nУточнение\n" + reply)
                item = QListWidgetItem(body + "\n\nАрхив Core 0.53 · " + state + "\n" + answer)
                item.setData(Qt.UserRole, (key, public))
                self.messages.addItem(item)
            self.messages.setCurrentRow(self.messages.count() - 1)
            self.status_label.setText("Архив только для чтения. Ответы не проверялись повторно.")
            return
        for row in self.db.execute(
            "SELECT id,question,reply,answer FROM turns WHERE dialog=? ORDER BY id",
            (cur_id,),
        ):
            self._add_message(*row)
        self.status_label.setText(
            self.runtime_error or ("Ожидается ответ на уточнение" if self.pending else "Готов к вопросу")
        )

    def _add_message(self, ident, question, reply, answer) -> None:
        item = QListWidgetItem("Вы\n" + (question if reply is None else reply) + "\n\nCore 0.53\n" + answer)
        item.setData(Qt.UserRole, ident)
        self.messages.addItem(item)
        self.messages.setCurrentItem(item)
        self.messages.scrollToBottom()

    def _show_details(self, item, previous=None) -> None:
        values = [None] * 4
        if item and self._archived():
            key, public = item.data(Qt.UserRole)
            values = [f"Архив 0.8.9 · сообщение {key}. Ответ не проверялся повторно.", None, None, public]
        elif item and self.db is not None:
            row = self.db.execute("SELECT diagnostic FROM turns WHERE id=?", (item.data(Qt.UserRole),)).fetchone()
            if row:
                values = saved_core_details(row[0])
        for page, value in zip(self.pages, values):
            page.setPlainText(
                value
                if isinstance(value, str)
                else "—"
                if value is None
                else json.dumps(value, ensure_ascii=False, indent=2)
            )

    def _matches_active(self, process, req_id=None) -> bool:
        if not self.active or self.active[0] is not process or self.db is None:
            return False
        meta = self.active[5]
        if req_id is not None and meta["req_id"] != req_id:
            return False
        return meta["profile"] == self.profile_path and meta["dialog_id"] == self.dialogs.currentData()

    def submit(self) -> None:
        self.ensure_open()
        if self.active or not self.dialog.isValid() or self._archived() or self.db is None:
            return
        text = self.input.toPlainText()
        err = validate_message(text)
        if err is not None:
            if err:
                self.status_label.setText(err)
            return
        if self.runtime is None:
            self.status_label.setText(self.runtime_error or "Ресурсы Core недоступны. Текст сохранён.")
            return
        question, reply = (self.pending, text) if self.pending is not None else (text, None)
        self._req_seq += 1
        req_id = self._req_seq
        dialog_id = self.dialogs.currentData()
        revision = self.input.document().revision()
        box = [None]

        def on_started() -> None:
            proc = box[0]
            if self._matches_active(proc, req_id):
                if not feed_core_payload(proc, payload):
                    self._abort(proc, "Не удалось передать запрос Core.", req_id=req_id)

        def on_finished(code, status) -> None:
            self._on_finished(box[0], code, status, req_id=req_id)

        def on_error(error) -> None:
            self._abort(box[0], f"Не удалось запустить процесс Core ({error}).", req_id=req_id)

        def on_timeout() -> None:
            self._abort(box[0], "Превышено время ожидания ответа Core.", req_id=req_id)

        try:
            process, timer, folder, payload, launch = start_core_request(
                self,
                self.runtime,
                question,
                reply,
                on_started=on_started,
                on_finished=on_finished,
                on_error=on_error,
                on_timeout=on_timeout,
            )
        except (OSError, ValueError) as exc:
            self.status_label.setText(f"Ошибка Core: {exc} Черновик сохранён.")
            return
        box[0] = process
        meta = {
            "req_id": req_id,
            "profile": self.profile_path,
            "dialog_id": dialog_id,
            "sent_text": text,
            "timer": timer,
        }
        self.active = (process, folder, question, reply, revision, meta)
        self._set_busy(True)
        self.status_label.setText("Core обрабатывает вопрос…")
        try:
            launch()
        except OSError:
            self._abort(process, "Не удалось запустить Core.", req_id=req_id)

    def _on_finished(self, process, code, status, req_id=None) -> None:
        if not self._matches_active(process, req_id):
            return
        _, folder, question, reply, revision, meta = self.active
        self.active = None
        meta["timer"].stop()
        out = bytes(process.readAllStandardOutput())
        err = bytes(process.readAllStandardError()).decode("utf-8", errors="replace").strip()
        try:
            if status != QProcess.NormalExit or code != 0:
                raise ValueError(err or f"Core завершился с кодом {code}.")
            record, state, answer, pending = verify_core_record(out, question, reply)
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
            self._preserve_failed_text(meta["sent_text"])
            self.status_label.setText(f"Ошибка Core: {exc} Черновик сохранён.")
        else:
            try:
                if self._archived() or self.dialogs.currentData() != meta["dialog_id"]:
                    raise ValueError("read-only archive")
                with self.db:
                    row = self.db.execute(
                        "INSERT INTO turns(dialog,version,implementation,snapshot,question,"
                        "reply,state,answer,diagnostic) VALUES (?,?,?,?,?,?,?,?,?)",
                        (
                            meta["dialog_id"],
                            CHAT_VERSION,
                            IMPLEMENTATION,
                            SNAPSHOT,
                            question,
                            reply,
                            state,
                            answer,
                            json.dumps(record, ensure_ascii=False),
                        ),
                    )
                self._add_message(row.lastrowid, question, reply, answer)
            except (sqlite3.Error, ValueError) as exc:
                self._preserve_failed_text(meta["sent_text"])
                self.status_label.setText(
                    f"Запись ответа в историю не состоялась ({exc}). Текст сохранён для повтора."
                )
            else:
                self.pending = question if pending else None
                if self.input.document().revision() == revision:
                    self.input.clear()
                self.status_label.setText("Ожидается ответ на уточнение" if self.pending else "Ответ получен")
        self.save_session_state()
        self._set_busy(False)
        folder.cleanup()
        process.deleteLater()

    def _abort(self, process, reason: str, req_id=None) -> None:
        if not self.active or self.active[0] is not process:
            return
        meta = self.active[5]
        if req_id is not None and meta["req_id"] != req_id:
            return
        folder = self.active[1]
        self.active = None
        meta["timer"].stop()
        process.kill()
        process.waitForFinished(2000)
        folder.cleanup()
        process.deleteLater()
        # currentIndexChanged has already moved the combo. The editor still belongs
        # to the old persistent index until the selection handler loads the new draft.
        if (meta["profile"] == self.profile_path and self.dialog.isValid()
                and meta["dialog_id"] == self.dialog.data(Qt.UserRole)):
            self._preserve_failed_text(meta["sent_text"])
        self.save_session_state()
        self._set_busy(False)
        self.status_label.setText(f"Ошибка Core: {reason} Черновик сохранён.")

    def cancel_request(self) -> None:
        if self.active:
            self.stop_worker()
            self.status_label.setText("Запрос отменён. Черновик сохранён.")
        elif self.pending is not None:
            self.pending = None
            self.save_session_state()
            self.status_label.setText("Уточнение сброшено.")
        self._set_busy(False)

    def stop_worker(self) -> None:
        if self.active:
            self._abort(self.active[0], "Запрос отменён.")

    def shutdown(self) -> None:
        # After handoff the shared state belongs to Classic. A hidden page may
        # still display its previous draft and must never write it back again.
        if not self._initialized and self.db is None and self.active is None:
            return
        self.stop_worker()
        self.save_session_state()
        if self.db is not None:
            try:
                self.db.close()
            except Exception:
                pass
            self.db = None
        self._initialized = False
        self.dialog = QPersistentModelIndex()
        self.pending = None
        self.unsent_texts = ()
        self.input.clear()
        self._refresh_unsent_bar()


class LearningPage(QWidget):
    """Real personal phrases, short aliases/durations, examples queue, and revocation via Host."""

    decision_proposed = Signal(str, dict)
    state_refreshed = Signal()

    def __init__(self, desktop, parent=None):
        super().__init__(parent)
        self.desktop = desktop
        self._queue_items: list = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget(scroll)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        root = QVBoxLayout(body)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("Обучение и память", body)
        title.setObjectName("PageTitle")
        self.context_combo = QComboBox(body)
        self.context_combo.addItem("Дома", "home")
        self.context_combo.addItem("На работе", "work")
        self.context_combo.currentIndexChanged.connect(self._on_context_changed)
        head.addWidget(title, 1)
        head.addWidget(QLabel("Контекст:", body))
        head.addWidget(self.context_combo)
        root.addLayout(head)

        banner = QLabel(
            "Сохранение примеров и личных фраз действует только по точному совпадению в выбранном контексте. "
            "Веса модели NLU не изменяются, переобучение отключено.",
            body,
        )
        banner.setObjectName("MutedNote")
        banner.setWordWrap(True)
        root.addWidget(banner)

        # Short names card
        alias_card, al = _card(body, spacing=6)
        al_cap = QLabel("КОРОТКИЕ ИМЕНА (ПРИЛОЖЕНИЯ И ДЛИТЕЛЬНОСТИ)", alias_card)
        al_cap.setObjectName("SectionCap")
        al.addWidget(al_cap)
        al_row = QHBoxLayout()
        self.kind_combo = QComboBox(alias_card)
        self.kind_combo.addItem("Приложение", "alias")
        self.kind_combo.addItem("Длительность", "duration")
        self.short_name = QLineEdit(alias_card)
        self.short_name.setPlaceholderText("Короткое имя (напр. «заметки» или «чай»)")
        self.app_combo = QComboBox(alias_card)
        for label_txt, code in APPS.items():
            self.app_combo.addItem(label_txt.capitalize(), code)
        self.short_secs = QSpinBox(alias_card)
        self.short_secs.setRange(1, 86400)
        self.short_secs.setSuffix(" с")
        self.short_secs.setValue(180)
        self.val_stack = QStackedWidget(alias_card)
        self.val_stack.addWidget(self.app_combo)
        self.val_stack.addWidget(self.short_secs)
        self.val_stack.setMaximumHeight(36)
        self.kind_combo.currentIndexChanged.connect(self.val_stack.setCurrentIndex)
        self.btn_add_short = QPushButton("Запомнить", alias_card)
        self.btn_add_short.setObjectName("PrimaryBtn")
        al_row.addWidget(self.kind_combo)
        al_row.addWidget(self.short_name, 1)
        al_row.addWidget(self.val_stack)
        al_row.addWidget(self.btn_add_short)
        al.addLayout(al_row)
        root.addWidget(alias_card)

        # Personal phrases card
        ph_card, pl = _card(body, spacing=6)
        pl_cap = QLabel("ЛИЧНЫЕ ФРАЗЫ (2–16 РУССКИХ СЛОВ)", ph_card)
        pl_cap.setObjectName("SectionCap")
        pl.addWidget(pl_cap)
        self.phrase_input = QLineEdit(ph_card)
        self.phrase_input.setMaxLength(120)
        self.phrase_input.setPlaceholderText("Например: «пора заваривать чай»")
        self.meaning_combo = QComboBox(ph_card)
        self.meaning_combo.addItem("Выберите смысл", None)
        for key, label_txt in PHRASE_READS.items():
            self.meaning_combo.addItem(label_txt, key)
        self.meaning_combo.addItem("Запустить таймер", "SET_TIMER")
        for key, label_txt in PHRASE_ACTIONS.items():
            self.meaning_combo.addItem(label_txt, key)
        self.phrase_duration = QSpinBox(ph_card)
        self.phrase_duration.setRange(1, 86400)
        self.phrase_duration.setSuffix(" с")
        self.phrase_duration.setValue(180)
        self.phrase_duration.hide()
        self.meaning_combo.currentIndexChanged.connect(
            lambda: self.phrase_duration.setVisible(self.meaning_combo.currentData() == "SET_TIMER")
        )
        self.phrase_input.textChanged.connect(self._reset_meaning)
        self.btn_bind_phrase = QPushButton("Привязать", ph_card)
        self.btn_bind_phrase.setObjectName("PrimaryBtn")
        p_row = QHBoxLayout()
        p_row.addWidget(self.phrase_input, 2)
        p_row.addWidget(self.meaning_combo, 1)
        p_row.addWidget(self.phrase_duration)
        p_row.addWidget(self.btn_bind_phrase)
        pl.addLayout(p_row)
        self.note_label = QLabel("", ph_card)
        self.note_label.setTextFormat(Qt.PlainText)
        self.note_label.setWordWrap(True)
        self.note_label.setStyleSheet("color:#8df5e5;font-size:12px;")
        pl.addWidget(self.note_label)
        root.addWidget(ph_card)

        # Examples queue card
        q_card, ql = _card(body, spacing=6)
        ql_cap = QLabel("ОЧЕРЕДЬ ПРИМЕРОВ ПРИВЕТСТВИЙ (НЕАКТИВНЫ ДО ПОДТВЕРЖДЕНИЯ)", q_card)
        ql_cap.setObjectName("SectionCap")
        ql.addWidget(ql_cap)
        self.queue_list = QListWidget(q_card)
        self.queue_list.setMaximumHeight(100)
        ql.addWidget(self.queue_list)
        q_btns = QHBoxLayout()
        self.btn_use_example = QPushButton("В личные фразы", q_card)
        self.btn_withdraw_example = QPushButton("Удалить из очереди", q_card)
        self.btn_use_example.setEnabled(False)
        self.btn_withdraw_example.setEnabled(False)
        q_btns.addWidget(self.btn_use_example)
        q_btns.addWidget(self.btn_withdraw_example)
        q_btns.addStretch(1)
        ql.addLayout(q_btns)
        root.addWidget(q_card)

        # Saved bindings card
        f_card, fl = _card(body, spacing=6)
        fl_cap = QLabel("СОХРАНЁННЫЕ ПРИВЯЗКИ", f_card)
        fl_cap.setObjectName("SectionCap")
        fl.addWidget(fl_cap)
        self.facts_list = QListWidget(f_card)
        self.facts_list.setMinimumHeight(110)
        fl.addWidget(self.facts_list)
        f_btns = QHBoxLayout()
        self.btn_erase = QPushButton("Отозвать и удалить", f_card)
        self.btn_erase.setObjectName("DangerBtn")
        self.btn_save_copy = QPushButton("Сохранить копию", f_card)
        self.btn_restore_copy = QPushButton("Восстановить копию", f_card)
        f_btns.addWidget(self.btn_erase)
        f_btns.addWidget(self.btn_save_copy)
        f_btns.addWidget(self.btn_restore_copy)
        f_btns.addStretch(1)
        fl.addLayout(f_btns)
        root.addWidget(f_card)

        self.btn_add_short.clicked.connect(self.submit_short_binding)
        self.btn_bind_phrase.clicked.connect(self.submit_phrase_binding)
        self.queue_list.itemSelectionChanged.connect(self._sync_queue_buttons)
        self.btn_use_example.clicked.connect(lambda: self._review_queue_item(withdraw=False))
        self.btn_withdraw_example.clicked.connect(lambda: self._review_queue_item(withdraw=True))
        self.btn_erase.clicked.connect(self.erase_selected)
        self.btn_save_copy.clicked.connect(lambda: self._memory_admin("save"))
        self.btn_restore_copy.clicked.connect(lambda: self._memory_admin("restore"))

    def _reset_meaning(self) -> None:
        self.meaning_combo.setCurrentIndex(0)
        self.note_label.setText("")

    def fill_lesson(self, text: str) -> None:
        """Populate phrase lesson strictly WITHOUT pre-selecting meaning (voice-dialogue-media.md 33-34)."""
        clean = phrase_key(text) or text.strip()
        self.phrase_input.setText(clean)
        self.meaning_combo.setCurrentIndex(0)
        language = self.desktop.port.language
        suggestion = language.choice(text)
        if suggestion in PHRASE_ACTIONS and not language.suggestion(text):
            suggestion = None
        idx = self.meaning_combo.findData(suggestion) if suggestion else -1
        if idx > 0:
            meaning_title = self.meaning_combo.itemText(idx)
            self.note_label.setText(
                f"Возможный смысл по оценке NLU: {meaning_title}. Выберите действие вручную."
            )
        else:
            self.note_label.setText(
                "Проверьте фразу и выберите действие вручную. Пока ничего не сохранено."
            )

    def _on_context_changed(self) -> None:
        ctx = self.context_combo.currentData()
        if ctx and not self.desktop.host.closed:
            try:
                self.desktop.client.invoke("context", ctx)
            except Exception:
                pass
            self.refresh()

    def _sync_queue_buttons(self) -> None:
        sel = len(self.queue_list.selectedItems()) == 1
        self.btn_use_example.setEnabled(sel)
        self.btn_withdraw_example.setEnabled(sel)

    def refresh(self) -> None:
        host = self.desktop.host
        if host.closed:
            return
        self.context_combo.blockSignals(True)
        idx = self.context_combo.findData(host.context)
        if idx >= 0:
            self.context_combo.setCurrentIndex(idx)
        self.context_combo.blockSignals(False)

        self.facts_list.clear()
        for fact in host.memory.records():
            val = phrase_label(fact["value"]) if fact["kind"] == "phrase" else fact["value"]
            ctx_idx = self.context_combo.findData(fact["context"])
            ctx_lbl = self.context_combo.itemText(ctx_idx) if ctx_idx >= 0 else fact["context"]
            if fact["kind"] == "alias":
                a_idx = self.app_combo.findData(val)
                val = self.app_combo.itemText(a_idx) if a_idx >= 0 else val
            elif fact["kind"] == "duration":
                val += " с"
            item = QListWidgetItem(f"{ctx_lbl}  ·  {fact['name']}  →  {val}")
            item.setData(Qt.UserRole, fact["id"])
            item.setToolTip(fact["id"])
            self.facts_list.addItem(item)

        self.queue_list.clear()
        try:
            self._queue_items = list(host.memory.examples.rows(host.context))
        except Exception:
            self._queue_items = []
        for ex in self._queue_items:
            self.queue_list.addItem(ex.text)
        self._sync_queue_buttons()

    def submit_short_binding(self) -> None:
        d = self.desktop
        kind = self.kind_combo.currentData()
        name = self.short_name.text().strip()
        value = self.app_combo.currentData() if kind == "alias" else str(self.short_secs.value())
        if not name:
            self.note_label.setText("Введите короткое русское имя.")
            return
        try:
            proposal = d.client.invoke("teach", kind, name, value)
        except ValueError:
            self.note_label.setText("Проверьте тип, русское имя и значение.")
            return
        self.note_label.setText("Подтвердите сохранение на карточке решения.")
        self.decision_proposed.emit(f"Запомнить «{name}»", proposal)

    def submit_phrase_binding(self) -> None:
        d = self.desktop
        key = self.meaning_combo.currentData()
        if d.worker or not key or d.host.dictating():
            self.note_label.setText("Завершите ввод и выберите смысл фразы.")
            return
        value = str(self.phrase_duration.value()) if key == "SET_TIMER" else key
        try:
            proposal = d.client.invoke("teach", "phrase", self.phrase_input.text(), value)
        except ValueError as exc:
            self.note_label.setText(
                {
                    "already_bound": "Фраза уже занята. Сначала отзовите прежнюю привязку.",
                    "reserved_phrase": "Это уже команда. Выберите другую фразу.",
                }.get(str(exc), "Выберите другую короткую фразу без команд, чисел и отрицания.")
            )
            return
        self.note_label.setText("Подтвердите привязку фразы на карточке решения.")
        self.decision_proposed.emit(f"Личная фраза «{self.phrase_input.text().strip()}»", proposal)

    def _review_queue_item(self, *, withdraw: bool) -> None:
        row_idx = self.queue_list.currentRow()
        if not 0 <= row_idx < len(self._queue_items):
            return
        item = self._queue_items[row_idx]
        d = self.desktop
        if d.worker or d.host.closed or d.host.pending or d.port.background:
            self.note_label.setText("Завершите текущую операцию перед разбором очереди.")
            return
        try:
            verb = "withdraw_example" if withdraw else "use_example"
            proposal = d.client.invoke(verb, item)
        except (ValueError, OSError, sqlite3.Error):
            self.note_label.setText("Не удалось подготовить действие с примером.")
            return
        self.note_label.setText("Подтвердите действие с примером на карточке решения.")
        self.decision_proposed.emit(f"Пример «{item.text}»", proposal)

    def erase_selected(self) -> None:
        item = self.facts_list.currentItem()
        if not item:
            return
        box = QMessageBox(self)
        box.setWindowTitle("Отзыв привязки")
        box.setTextFormat(Qt.PlainText)
        box.setText("Удалить выбранную привязку и отозвать разрешение?\n" + item.text())
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        if box.exec() == QMessageBox.Yes:
            self.desktop.client.invoke("erase", item.data(Qt.UserRole))
            self.refresh()
            self.note_label.setText("Привязка отозвана и удалена.")
            self.state_refreshed.emit()

    def _memory_admin(self, cmd: str) -> None:
        try:
            self.desktop.client.invoke(cmd)
            self.refresh()
            self.note_label.setText("Копия памяти сохранена." if cmd == "save" else "Память восстановлена из копии.")
            self.state_refreshed.emit()
        except Exception:
            self.note_label.setText("Не удалось выполнить операцию с копией памяти.")


class WindowsRecordingPage(QWidget):
    """Real Windows target/field selection, snapshot consent, and isolated recording controls (F06/R39)."""

    command_requested = Signal(str)
    start_recording_direct_requested = Signal(str)

    def __init__(self, desktop, parent=None):
        super().__init__(parent)
        self.desktop = desktop
        self._syncing = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget(scroll)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        root = QVBoxLayout(body)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        title = QLabel("Окна и запись", body)
        title.setObjectName("PageTitle")
        root.addWidget(title)

        # Target window & dictation card
        w_card, wl = _card(body, spacing=7)
        w_cap = QLabel("ЦЕЛЕВОЕ ОКНО И ДИКТОВКА", w_card)
        w_cap.setObjectName("SectionCap")
        wl.addWidget(w_cap)
        wl_note = QLabel(
            "Выберите окно для снимка, закрытия или диктовки. Выбор поля и переключение страниц "
            "не включают микрофон и не запускают захват.",
            w_card,
        )
        wl_note.setObjectName("MutedNote")
        wl_note.setWordWrap(True)
        wl.addWidget(wl_note)

        t_row = QHBoxLayout()
        self.targets_combo = QComboBox(w_card)
        self.targets_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.targets_combo.setMinimumContentsLength(24)
        self.btn_refresh_windows = QPushButton("Обновить окна", w_card)
        t_row.addWidget(self.targets_combo, 1)
        t_row.addWidget(self.btn_refresh_windows)
        wl.addLayout(t_row)

        self.fields_combo = QComboBox(w_card)
        self.fields_combo.addItem("Выберите поле для ввода", None)
        wl.addWidget(self.fields_combo)

        self.program_note = QLabel("Дополнительная программа не выбрана.", w_card)
        self.program_note.setObjectName("MutedNote")
        self.program_note.setWordWrap(True)
        wl.addWidget(self.program_note)

        p_row = QHBoxLayout()
        self.btn_pin_prog = QPushButton("Дать имя программе…", w_card)
        self.btn_forget_prog = QPushButton("Забыть программу", w_card)
        self.btn_dict_on = QPushButton("Включить диктовку", w_card)
        self.btn_dict_off = QPushButton("Выключить диктовку", w_card)
        p_row.addWidget(self.btn_pin_prog)
        p_row.addWidget(self.btn_forget_prog)
        p_row.addWidget(self.btn_dict_on)
        p_row.addWidget(self.btn_dict_off)
        p_row.addStretch(1)
        wl.addLayout(p_row)

        self.chk_screens = QCheckBox("Разрешить снимки экранов до выхода из помощника", w_card)
        wl.addWidget(self.chk_screens)
        s_row = QHBoxLayout()
        self.btn_shot_win = QPushButton("Снимок окна", w_card)
        self.btn_shot_main = QPushButton("Основной экран", w_card)
        self.btn_shot_all = QPushButton("Все экраны", w_card)
        s_row.addWidget(self.btn_shot_win)
        s_row.addWidget(self.btn_shot_main)
        s_row.addWidget(self.btn_shot_all)
        s_row.addStretch(1)
        wl.addLayout(s_row)
        root.addWidget(w_card)

        # Recording card (strictly isolated from general Settings — F06/R39!)
        r_card, rl = _card(body, spacing=7)
        r_cap = QLabel("ЗАПИСЬ ЭКРАНА И ЗВУКА (СЕАНСОВЫЕ РАЗРЕШЕНИЯ)", r_card)
        r_cap.setObjectName("SectionCap")
        rl.addWidget(r_cap)
        r_note = QLabel(
            "Запись отключена при запуске. Снятие флажка немедленно останавливает запись с этим источником. "
            "Для включения нажмите «Применить настройки записи».",
            r_card,
        )
        r_note.setObjectName("MutedNote")
        r_note.setWordWrap(True)
        rl.addWidget(r_note)

        self.chk_capture = QCheckBox("Разрешить запись в этом сеансе", r_card)
        self.chk_record_mic = QCheckBox("Включить микрофон записи", r_card)
        self.chk_loopback = QCheckBox("Включить системный звук", r_card)
        rl.addWidget(self.chk_capture)
        rl.addWidget(self.chk_record_mic)
        rl.addWidget(self.chk_loopback)

        q_row = QHBoxLayout()
        self.quality_combo = QComboBox(r_card)
        self.quality_combo.addItem("720p · 15 FPS", 0)
        self.quality_combo.addItem("1080p · 30 FPS", 1)
        self.bitrate_combo = QComboBox(r_card)
        for kbps in (96, 128, 192):
            self.bitrate_combo.addItem(f"{kbps} kbps", kbps * 1000)
        self.btn_apply_recording = QPushButton("Применить настройки записи", r_card)
        self.btn_apply_recording.setObjectName("PrimaryBtn")
        q_row.addWidget(self.quality_combo)
        q_row.addWidget(self.bitrate_combo)
        q_row.addWidget(self.btn_apply_recording)
        q_row.addStretch(1)
        rl.addLayout(q_row)

        self.recording_feedback = QLabel("", r_card)
        self.recording_feedback.setTextFormat(Qt.PlainText)
        self.recording_feedback.setWordWrap(True)
        self.recording_feedback.setStyleSheet("color:#8df5e5;font-size:12px;")
        rl.addWidget(self.recording_feedback)

        act_row = QHBoxLayout()
        self.btn_rec_screen = QPushButton("Запись экрана", r_card)
        self.btn_rec_audio = QPushButton("Запись звука", r_card)
        self.btn_rec_stop = QPushButton("Остановить запись", r_card)
        self.btn_rec_stop.setObjectName("DangerBtn")
        act_row.addWidget(self.btn_rec_screen)
        act_row.addWidget(self.btn_rec_audio)
        act_row.addWidget(self.btn_rec_stop)
        act_row.addStretch(1)
        rl.addLayout(act_row)

        exp_row = QHBoxLayout()
        self.btn_open_folder = QPushButton("Папка профиля", r_card)
        self.btn_export_stand = QPushButton("Копия на стенде…", r_card)
        self.btn_export_as = QPushButton("Сохранить как…", r_card)
        exp_row.addWidget(self.btn_open_folder)
        exp_row.addWidget(self.btn_export_stand)
        exp_row.addWidget(self.btn_export_as)
        exp_row.addStretch(1)
        rl.addLayout(exp_row)
        root.addWidget(r_card)
        root.addStretch(1)

        # Wire events
        self.btn_refresh_windows.clicked.connect(self.refresh_windows)
        self.targets_combo.currentIndexChanged.connect(self._on_target_changed)
        self.fields_combo.currentIndexChanged.connect(self._on_field_changed)
        self.btn_pin_prog.clicked.connect(self._on_pin_program)
        self.btn_forget_prog.clicked.connect(self._on_forget_program)
        self.btn_dict_on.clicked.connect(lambda: self.command_requested.emit("включи диктовку"))
        self.btn_dict_off.clicked.connect(lambda: self.command_requested.emit("выключи диктовку"))
        self.chk_screens.toggled.connect(self._on_screens_toggled)
        self.btn_shot_win.clicked.connect(lambda: self.command_requested.emit("сделай снимок выбранного окна"))
        self.btn_shot_main.clicked.connect(lambda: self.command_requested.emit("сделай снимок основного экрана"))
        self.btn_shot_all.clicked.connect(lambda: self.command_requested.emit("сделай снимок всех экранов"))

        for key, chk in (
            ("capture", self.chk_capture),
            ("record_mic", self.chk_record_mic),
            ("loopback", self.chk_loopback),
        ):
            chk.toggled.connect(lambda checked, k=key: self._on_capture_toggle(k, checked))
        self.btn_apply_recording.clicked.connect(self.apply_recording_settings)
        self.btn_rec_screen.clicked.connect(
            lambda: self.start_recording_direct_requested.emit("START_SCREEN_RECORDING")
        )
        self.btn_rec_audio.clicked.connect(
            lambda: self.start_recording_direct_requested.emit("START_AUDIO_RECORDING")
        )
        self.btn_rec_stop.clicked.connect(self.desktop.stop_recording)
        self.btn_open_folder.clicked.connect(lambda: self.command_requested.emit("открой папку стенда"))
        self.btn_export_stand.clicked.connect(lambda: self.desktop.export_recording(False))
        self.btn_export_as.clicked.connect(lambda: self.desktop.export_recording(True))

        self.sync_from_options()

    def sync_from_options(self) -> None:
        self._syncing = True
        try:
            opts = self.desktop.options
            self.chk_screens.setChecked(bool(self.desktop.port.screens))
            self.chk_capture.setChecked(bool(opts.get("capture", False)))
            self.chk_record_mic.setChecked(bool(opts.get("record_mic", False)))
            self.chk_loopback.setChecked(bool(opts.get("loopback", False)))
            self.quality_combo.setCurrentIndex(max(0, self.quality_combo.findData(opts.get("quality", 0))))
            self.bitrate_combo.setCurrentIndex(max(0, self.bitrate_combo.findData(opts.get("bitrate", 128000))))
            self.program_note.setText(self.desktop.program_note.text())
        finally:
            self._syncing = False

    def refresh_windows(self) -> None:
        self._syncing = True
        try:
            self.targets_combo.clear()
            self.targets_combo.addItem("Не выбрано", None)
            try:
                for t in win32.windows():
                    self.targets_combo.addItem(self.desktop.port.caption(t)[:100], t)
            except Exception:
                self.recording_feedback.setText("Не удалось получить список окон Windows.")
        finally:
            self._syncing = False

    def _on_target_changed(self) -> None:
        if self._syncing:
            return
        self.desktop.cancel()
        target = self.targets_combo.currentData()
        self.desktop.port.target = target
        self._syncing = True
        try:
            self.fields_combo.clear()
            self.fields_combo.addItem("Выберите поле для ввода", None)
            if target:
                try:
                    for field in win32.editors(target):
                        self.fields_combo.addItem(win32.field_name(field), field)
                    if self.fields_combo.count() == 2:
                        self.fields_combo.setCurrentIndex(1)
                except Exception:
                    self.recording_feedback.setText("Окно изменилось. Обновите список окон.")
        finally:
            self._syncing = False
        if self.fields_combo.currentData() is not None:
            self.desktop.port.choose_field(self.fields_combo.currentData())

    def _on_field_changed(self) -> None:
        if self._syncing:
            return
        self.desktop.cancel()
        self.desktop.port.choose_field(self.fields_combo.currentData())

    def _on_pin_program(self) -> None:
        self.desktop.pin_program()
        self.program_note.setText(self.desktop.program_note.text())

    def _on_forget_program(self) -> None:
        self.desktop.forget_program()
        self.program_note.setText(self.desktop.program_note.text())

    def _on_screens_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        self.desktop.screen_access(checked)

    def _on_capture_toggle(self, key: str, checked: bool) -> None:
        if self._syncing:
            return
        self.recording_feedback.clear()
        self.desktop.capture_access(key, checked)

    def apply_recording_settings(self) -> None:
        """Apply ONLY recording options atomically via Desktop.save(recording=True) (F06/R39)."""
        d = self.desktop
        d.widgets["capture"].blockSignals(True)
        d.widgets["record_mic"].blockSignals(True)
        d.widgets["loopback"].blockSignals(True)
        try:
            d.widgets["capture"].setChecked(self.chk_capture.isChecked())
            d.widgets["record_mic"].setChecked(self.chk_record_mic.isChecked())
            d.widgets["loopback"].setChecked(self.chk_loopback.isChecked())
            d.widgets["quality"].setCurrentIndex(max(0, d.widgets["quality"].findData(self.quality_combo.currentData())))
            d.widgets["bitrate"].setCurrentIndex(max(0, d.widgets["bitrate"].findData(self.bitrate_combo.currentData())))
        finally:
            d.widgets["capture"].blockSignals(False)
            d.widgets["record_mic"].blockSignals(False)
            d.widgets["loopback"].blockSignals(False)
        d.save(recording=True)
        self.recording_feedback.setText(d.recording_saved.text())


class Import089Wizard(QFrame):
    """One-click Desktop 0.8.9 import wizard with structured read-only preview and R34 safety guarantees."""

    _SETTING_LABELS = {
        "device": "Микрофон",
        "model": "Модель Vosk",
        "voice": "Голос",
        "speed": "Темп, %",
        "gain": "Громкость, %",
        "quality": "Видео",
        "bitrate": "Битрейт",
    }

    def __init__(self, desktop, parent=None):
        super().__init__(parent)
        self.desktop = desktop
        self.current_plan = None
        self.current_source: tuple[str, str, Path] | None = None
        self.imported_profile_name: str | None = None
        self._syncing = False

        self.setObjectName("PanelCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(7)

        head_row = QHBoxLayout()
        cap = QLabel("МАСТЕР ИМПОРТА ДАННЫХ ИЗ 0.8.9", self)
        cap.setObjectName("SectionCap")
        self.source_combo = QComboBox(self)
        self.source_combo.setMinimumWidth(240)
        self.btn_refresh_sources = QPushButton("Обновить", self)
        head_row.addWidget(cap)
        head_row.addStretch(1)
        head_row.addWidget(QLabel("Источник:", self))
        head_row.addWidget(self.source_combo)
        head_row.addWidget(self.btn_refresh_sources)
        lay.addLayout(head_row)

        self.preview_box = QFrame(self)
        self.preview_box.setStyleSheet(
            "QFrame {background-color: #0b141e; border: 1px solid rgba(136, 196, 188, 44); border-radius: 8px;}"
        )
        pl = QVBoxLayout(self.preview_box)
        pl.setContentsMargins(10, 8, 10, 8)
        pl.setSpacing(4)

        self.target_label = QLabel("", self.preview_box)
        self.target_label.setTextFormat(Qt.PlainText)
        self.target_label.setWordWrap(True)
        self.target_label.setStyleSheet("color:#9ef5e6;font-weight:600;font-size:12px;border:none;background:transparent;")

        self.settings_summary_label = QLabel("", self.preview_box)
        self.settings_summary_label.setTextFormat(Qt.PlainText)
        self.settings_summary_label.setWordWrap(True)
        self.settings_summary_label.setStyleSheet("color:#dcebe8;font-size:11.5px;border:none;background:transparent;")

        self.reminders_summary_label = QLabel("", self.preview_box)
        self.reminders_summary_label.setTextFormat(Qt.PlainText)
        self.reminders_summary_label.setWordWrap(True)
        self.reminders_summary_label.setStyleSheet("color:#dcebe8;font-size:11.5px;border:none;background:transparent;")

        self.archive_summary_label = QLabel("", self.preview_box)
        self.archive_summary_label.setTextFormat(Qt.PlainText)
        self.archive_summary_label.setWordWrap(True)
        self.archive_summary_label.setStyleSheet("color:#dcebe8;font-size:11.5px;border:none;background:transparent;")

        pl.addWidget(self.target_label)
        pl.addWidget(self.settings_summary_label)
        pl.addWidget(self.reminders_summary_label)
        pl.addWidget(self.archive_summary_label)
        lay.addWidget(self.preview_box)

        self.r34_badge = QLabel(
            "Исходные файлы 0.8.9 не изменяются (безопасный откат). "
            "Разрешения, .env, логи, веса и трассировки ошибок не переносятся.",
            self,
        )
        self.r34_badge.setTextFormat(Qt.PlainText)
        self.r34_badge.setWordWrap(True)
        self.r34_badge.setStyleSheet(
            "background-color: rgba(38, 184, 160, 20); border: 1px solid rgba(76, 224, 200, 78); "
            "border-radius: 7px; padding: 5px 8px; color: #bfece4; font-size: 11px;"
        )
        lay.addWidget(self.r34_badge)

        act_row = QHBoxLayout()
        self.btn_import = QPushButton("Импортировать из 0.8.9", self)
        self.btn_import.setObjectName("PrimaryBtn")
        self.btn_restart_imported = QPushButton("Перезапустить с импортированным профилем", self)
        self.btn_restart_imported.setObjectName("ApproveBtn")
        self.btn_restart_imported.hide()
        act_row.addWidget(self.btn_import)
        act_row.addWidget(self.btn_restart_imported)
        act_row.addStretch(1)
        lay.addLayout(act_row)

        self.status_label = QLabel("", self)
        self.status_label.setTextFormat(Qt.PlainText)
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("color:#8df5e5;font-size:11.5px;")
        self.status_label.hide()
        lay.addWidget(self.status_label)

        self.btn_refresh_sources.clicked.connect(self.refresh_sources)
        self.source_combo.currentIndexChanged.connect(self._on_source_changed)
        self.btn_import.clicked.connect(self.run_import)
        self.btn_restart_imported.clicked.connect(self.restart_into_imported)
        self.refresh_sources()

    def _set_status(self, text: str) -> None:
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))

    def _is_already_imported(self, plan) -> bool:
        from skynet.profile import home

        target = home(plan.name)
        if not target.is_dir():
            return False
        try:
            ready_ok = (target / "ready").read_bytes() == b"SV-LAB-1"
            receipt = json.loads((target / "import-089.json").read_text("utf-8"))
            return bool(ready_ok and receipt.get("source") == plan.fingerprint)
        except Exception:
            return False

    def _discover_sources(self) -> list[tuple[str, str, Path]]:
        from skynet import transfer

        assets = self.desktop.port.assets
        outer = getattr(self.desktop, "lab_outer_profile", None)
        if hasattr(transfer, "list_import_sources"):
            try:
                return list(transfer.list_import_sources(assets, outer))
            except Exception:
                pass
        found: list[tuple[str, str, Path]] = []
        if outer is not None:
            outer_p = Path(outer)
            if outer_p.is_dir() and any((outer_p / rel).is_file() for rel in transfer.FILES):
                found.append(("installed", f"Профиль 0.8.9 Lab ({outer_p.name})", outer_p))
        imports_dir = assets.pack.root.parent / "imports"
        if imports_dir.is_dir():
            for child in sorted(imports_dir.iterdir()):
                if child.is_dir() and not child.is_symlink():
                    found.append(("stand", child.name, child))
        return found

    def refresh_sources(self) -> None:
        prev_path = self.current_source[2] if self.current_source is not None else None
        sources = self._discover_sources()
        self._syncing = True
        try:
            self.source_combo.clear()
            for kind, title, folder in sources:
                self.source_combo.addItem(title, (kind, title, Path(folder)))
            if not sources:
                self.source_combo.addItem("Источники 0.8.9 не найдены", None)
                self.source_combo.setEnabled(False)
            else:
                self.source_combo.setEnabled(True)
                pick_idx = 0
                if getattr(self.desktop, "lab_outer_profile", None) is not None:
                    inst_idx = next(
                        (i for i, (k, _t, _p) in enumerate(sources) if k == "installed"),
                        -1,
                    )
                    if inst_idx >= 0:
                        pick_idx = inst_idx
                elif prev_path is not None:
                    same_idx = next(
                        (i for i, (_k, _t, p) in enumerate(sources) if Path(p) == prev_path),
                        -1,
                    )
                    if same_idx >= 0:
                        pick_idx = same_idx
                self.source_combo.setCurrentIndex(pick_idx)
        finally:
            self._syncing = False
        self.refresh_preview()

    def _on_source_changed(self) -> None:
        if self._syncing:
            return
        self._set_status("")
        self.refresh_preview()

    def _compute_preview(self, kind: str, title: str, folder: Path):
        from skynet import transfer

        assets = self.desktop.port.assets
        if hasattr(transfer, "preview_folder"):
            return transfer.preview_folder(folder)
        if kind == "stand":
            return transfer.preview(assets, folder.name)
        files, fingerprint = transfer.contents(folder)
        items, excluded = transfer.reminders(
            files.get("data/reminders.json", {"version": 1, "reminders": []}),
            int(time.time()),
        )
        return transfer.Preview(
            folder,
            fingerprint,
            transfer.preferences(files),
            items,
            excluded,
            files.get(transfer.HISTORY, ()),
        )

    def refresh_preview(self) -> None:
        from skynet import transfer

        data = self.source_combo.currentData()
        self.current_plan = None
        self.current_source = data if isinstance(data, tuple) else None
        if self.current_source is None:
            imports_dir = self.desktop.port.assets.pack.root.parent / "imports"
            self.target_label.setText("Нет доступного профиля или копии 0.8.9 для предпросмотра.")
            self.settings_summary_label.setText(
                f"Поместите копию профиля 0.8.9 в папку {imports_dir} и нажмите «Обновить»."
            )
            self.reminders_summary_label.setText("Напоминания: К переносу: 0 · Исключено: 0")
            self.archive_summary_label.setText("Архив чата Core 0.53: Диалогов: 0 · Сообщений: 0 (доступны в режиме чтения)")
            self.btn_import.setEnabled(False)
            return

        kind, title, folder = self.current_source
        try:
            plan = self._compute_preview(kind, title, folder)
        except Exception as exc:
            self.target_label.setText(f"Источник: {folder}")
            self.settings_summary_label.setText(transfer.failure(exc))
            self.reminders_summary_label.setText("Напоминания: предпросмотр недоступен")
            self.archive_summary_label.setText("Архив чата Core 0.53: предпросмотр недоступен")
            self.btn_import.setEnabled(False)
            return

        self.current_plan = plan
        imported = self._is_already_imported(plan)
        active_now = (not self.desktop.host.closed) and (self.desktop.host.profile.path.name == plan.name)
        state_txt = "Уже импортирован и проверен" if imported else "Новый профиль"
        if active_now:
            state_txt += " (активен сейчас)"
        self.target_label.setText(f"Целевой профиль B: {plan.name}  ·  Статус: {state_txt}")

        if plan.settings:
            parts = []
            for k, v in plan.settings:
                lbl = self._SETTING_LABELS.get(k, k)
                if k == "quality":
                    val_txt = ("720p · 15 FPS", "1080p · 30 FPS")[int(v)]
                elif k == "bitrate":
                    val_txt = f"{int(v) // 1000} kbps"
                elif k == "device":
                    val_txt = str(v) if v else "Системный вход"
                else:
                    val_txt = str(v)
                parts.append(f"{lbl}: {val_txt}")
            self.settings_summary_label.setText(
                f"Настройки к переносу ({len(plan.settings)}): " + "  ·  ".join(parts)
            )
        else:
            self.settings_summary_label.setText("Настройки к переносу (0): нет пользовательских параметров")

        sorted_items = sorted(plan.items, key=lambda r: r[0])
        rem_lines = [f"Напоминания — К переносу: {len(sorted_items)}  ·  Исключено: {len(plan.excluded)}"]
        for due, body in sorted_items[:5]:
            when = time.strftime("%d.%m.%Y %H:%M", time.localtime(due))
            rem_lines.append(f"  • {when} · {body}")
        if len(sorted_items) > 5:
            rem_lines.append(f"  … и ещё {len(sorted_items) - 5} напоминаний")
        if plan.excluded:
            reasons: dict[str, int] = {}
            for why, _due, _body in plan.excluded:
                reasons[why] = reasons.get(why, 0) + 1
            reason_summary = ", ".join(f"{k}: {n}" for k, n in reasons.items())
            rem_lines.append(f"  Причины исключения: {reason_summary}")
        self.reminders_summary_label.setText("\n".join(rem_lines))

        dialogs_n = len(plan.archive)
        turns_n = sum(len(d[2]) for d in plan.archive)
        self.archive_summary_label.setText(
            f"Архив чата Core 0.53: Диалогов: {dialogs_n} · Сообщений: {turns_n} (доступны в режиме чтения)"
        )
        has_any = bool(plan.settings or plan.items or plan.archive)
        self.btn_import.setEnabled(has_any)
        if imported and getattr(self.desktop, "lab_outer_profile", None) is not None and not active_now:
            self.imported_profile_name = plan.name
            self.btn_restart_imported.show()

    def _install_plan(self, kind: str, folder: Path, plan) -> tuple[str, bool]:
        from hashlib import sha256
        from skynet import transfer
        from skynet.desk import DEFAULTS
        from skynet.host import Host
        from skynet.language import Understanding
        from skynet.native import Windows
        from skynet.profile import check, home, token

        assets = self.desktop.port.assets
        if hasattr(transfer, "install_folder"):
            return transfer.install_folder(assets, folder, plan)
        if self._is_already_imported(plan):
            return (plan.name, False)
        if kind == "stand" and not os.path.lexists(home(plan.name)):
            return (transfer.install(assets, plan), True)
        check(plan.items or plan.settings or plan.archive, "no_selection")
        target = home(plan.name)
        check(not os.path.lexists(target) and self._compute_preview(kind, "", folder) == plan, "changed")
        expected = dict(DEFAULTS, **dict(plan.settings))
        stage_name = "import-" + token()
        stage = home(stage_name)
        h = Host(stage_name, True, platform=Windows(assets, Understanding(), {}))
        try:
            transfer.write(stage / "settings.json", dict(plan.settings))
            if plan.archive:
                transfer.write(stage / ARCHIVE, plan.archive)
            for due, body in plan.items:
                q = h.draft_import_reminder(due, body)
                check(
                    q.get("code") == "action"
                    and q["preview"]["skill"] == "CREATE_REMINDER"
                    and q["preview"]["target"]["body"] == body
                    and q["preview"]["target"]["deadline"] == due,
                    "consent",
                )
                check(h.confirm(q["nonce"])["status"] == "SUCCEEDED", "create")
            transfer.verify(h, plan, expected)
            receipt = {"source": plan.fingerprint, "count": len(plan.items), "omitted": len(plan.excluded)}
            if plan.archive:
                receipt.update(
                    dialogs=len(plan.archive),
                    turns=sum(len(d[2]) for d in plan.archive),
                    archive=sha256((stage / ARCHIVE).read_bytes()).hexdigest(),
                )
            transfer.write(stage / "import-089.json", receipt)
        finally:
            h.close()
        h2 = Host(stage_name, platform=Windows(assets, Understanding(), {}))
        try:
            transfer.verify(h2, plan, expected)
        finally:
            h2.close()
        proof = transfer.inventory(stage)
        check(self._compute_preview(kind, "", folder) == plan and proof == transfer.inventory(stage), "changed")
        os.rename(stage, target)
        check(transfer.inventory(target) == proof, "published")
        return (plan.name, True)

    def _activate_installed_b_profile(self, outer_profile: Path, profile_name: str) -> None:
        try:
            from skynet import lab_runtime

            lab_runtime.set_active_b_profile(outer_profile, profile_name)
            return
        except ImportError:
            pass
        b_dir = Path(outer_profile) / "desktop-b"
        b_dir.mkdir(parents=True, exist_ok=True)
        ptr = b_dir / "active-profile.json"
        tmp = b_dir / f".active-profile.{os.getpid()}.tmp"
        with tmp.open("w", encoding="utf-8", newline="\n") as f:
            json.dump({"profile": profile_name}, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, ptr)

    def run_import(self) -> None:
        from skynet import transfer

        busy = _preflight_busy_reason(self.desktop)
        if busy:
            self._set_status(busy)
            return
        if self.current_plan is None or self.current_source is None:
            self._set_status("Выберите доступный источник 0.8.9 и обновите предпросмотр.")
            return
        kind, _title, folder = self.current_source
        plan = self.current_plan
        try:
            profile_name, created = self._install_plan(kind, folder, plan)
        except ValueError as exc:
            if str(exc) == "changed":
                self.refresh_preview()
                self._set_status(
                    "Данные или сроки напоминаний изменились с момента предпросмотра. "
                    "Список обновлён — проверьте его и нажмите «Импортировать из 0.8.9» повторно."
                )
                return
            self._set_status(transfer.failure(exc))
            return
        except Exception as exc:
            self._set_status(transfer.failure(exc))
            return

        self.imported_profile_name = profile_name
        outer = getattr(self.desktop, "lab_outer_profile", None)
        if outer is not None:
            try:
                self._activate_installed_b_profile(Path(outer), profile_name)
            except Exception as exc:
                self._set_status(f"Профиль {profile_name} проверен, но не удалось переключить указатель Lab: {exc}")
                return
            self.refresh_preview()
            self.btn_restart_imported.show()
            if created:
                self._set_status(
                    f"Профиль {profile_name} создан, проверен и активирован в Lab. "
                    "Нажмите «Перезапустить с импортированным профилем» для перехода."
                )
            else:
                self._set_status(
                    f"Профиль {profile_name} уже импортирован и проверен (повтор без перезаписи) и назначен активным."
                )
        else:
            self.refresh_preview()
            if created:
                self._set_status(
                    f"Профиль {profile_name} создан и проверен. Для запуска на стенде: sv.py start --profile {profile_name}"
                )
            else:
                self._set_status(
                    f"Профиль {profile_name} уже импортирован и проверен (идемпотентный повтор без изменений)."
                )

    def restart_into_imported(self) -> None:
        busy = _preflight_busy_reason(self.desktop)
        if busy:
            self._set_status(busy)
            return
        self.desktop.restart = True
        self.desktop.exit()


class SettingsPage(QWidget):
    """Real Desktop settings page with dirty-state notice, atomic R39 save, 0.8.9 import wizard, and UI switch."""

    switch_to_classic_requested = Signal()
    compact_mode_changed = Signal(str)
    open_updates_requested = Signal()

    def __init__(self, desktop, parent=None):
        super().__init__(parent)
        self.desktop = desktop
        self._syncing = False
        self._controls: dict[str, QWidget] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel("Настройки", self)
        title.setObjectName("PageTitle")
        self.dirty_badge = QLabel("Есть неприменённые изменения", self)
        self.dirty_badge.setStyleSheet(
            "background:#3a2b10;color:#ffd88c;border:1px solid #8a6420;border-radius:10px;padding:2px 9px;font-size:11px;"
        )
        self.dirty_badge.hide()
        self.btn_open_updates = QPushButton("Обновления и откат версии →", self)
        self.btn_open_updates.setToolTip("Перейти к управлению обновлениями и откатом канала Lab")
        self.btn_open_updates.clicked.connect(self.open_updates_requested)
        self.btn_classic = QPushButton("Переключиться в прежний интерфейс", self)
        self.btn_classic.setToolTip(
            "Переключает окно на текущий сеанс без сохранения настроек и прав записи. "
            "Режим при запуске сохраняется кнопкой «Сохранить»."
        )
        self.btn_classic.clicked.connect(self.switch_to_classic_requested)
        head.addWidget(title, 1)
        head.addWidget(self.dirty_badge)
        head.addWidget(self.btn_open_updates)
        head.addWidget(self.btn_classic)
        root.addLayout(head)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll_body = QWidget(scroll)
        scroll_lay = QVBoxLayout(scroll_body)
        scroll_lay.setContentsMargins(0, 0, 4, 0)
        scroll_lay.setSpacing(10)

        self.import_wizard = Import089Wizard(self.desktop, scroll_body)
        scroll_lay.addWidget(self.import_wizard)

        opts_widget, opts_card_lay = _card(scroll_body, spacing=8)
        opts_cap = QLabel("ОСНОВНЫЕ НАСТРОЙКИ И РАЗРЕШЕНИЯ СЕАНСА", opts_widget)
        opts_cap.setObjectName("SectionCap")
        opts_card_lay.addWidget(opts_cap)
        form_host = QWidget(opts_widget)
        form = QFormLayout(form_host)
        form.setContentsMargins(2, 2, 2, 2)
        form.setSpacing(8)
        opts_card_lay.addWidget(form_host)
        scroll_lay.addWidget(opts_widget)
        scroll_lay.addStretch(1)

        scroll.setWidget(scroll_body)
        root.addWidget(scroll, 1)

        def add_combo(key: str, pairs: list[tuple[str, object]], label_text: str) -> QComboBox:
            cb = QComboBox(opts_widget)
            cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(22)
            for caption, val in pairs:
                cb.addItem(caption, val)
            cb.currentIndexChanged.connect(self._mark_dirty)
            self._controls[key] = cb
            form.addRow(label_text, cb)
            return cb

        add_combo(
            "ui_mode",
            [("Новый интерфейс (3.2)", "modern"), ("Прежний интерфейс", "classic")],
            "Интерфейс при запуске",
        )
        add_combo(
            "compact_mode",
            [("Режим Б · тихий (по умолчанию)", "B"), ("Режим А · автораскрытие", "A")],
            "Компактный спутник",
        )
        add_combo(
            "voice",
            [
                ("Ирина · Windows", "irina"),
                ("Павел · Windows", "pavel"),
                ("Руслан · Piper", "ruslan"),
                ("Светлана · Edge, сеть", "edge"),
            ],
            "Озвучивание",
        )
        spoken_cb = add_combo(
            "spoken_mode",
            [
                ("Всегда (текст и голос)", "always"),
                ("Только на голос и уведомления", "voice_only"),
                ("Выключено", "off"),
            ],
            "Режим озвучивания",
        )
        spoken_cb.currentIndexChanged.connect(self._on_spoken_mode_changed)
        add_combo("model", [("Малая", "small"), ("Большая · при наличии", "large")], "Модель Vosk")

        self.pack_view = PackView(self.desktop.port.assets.pack)
        form.addRow("Пакет речи", self.pack_view)

        self.microphones = QComboBox(opts_widget)
        self.microphones.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.microphones.setMinimumContentsLength(22)
        self.microphones.currentIndexChanged.connect(self._mark_dirty)
        self._controls["device"] = self.microphones
        mic_row = QHBoxLayout()
        mic_row.addWidget(self.microphones, 1)
        btn_enum_in = QPushButton("Перечислить входы", opts_widget)
        btn_enum_in.clicked.connect(self.enumerate_inputs)
        mic_row.addWidget(btn_enum_in)
        form.addRow("Микрофон", mic_row)

        for key, label_text, lo, hi in (
            ("gain", "Громкость речи, %", 0, 100),
            ("volume_step", "Шаг громкости Windows, п. п.", 1, 100),
            ("speed", "Темп, %", 70, 150),
            ("seconds", "Одиночный ввод и ответ, с", 2, 9),
        ):
            spin = QSpinBox(opts_widget)
            spin.setRange(lo, hi)
            spin.valueChanged.connect(self._mark_dirty)
            self._controls[key] = spin
            form.addRow(label_text, spin)

        for key, label_text in zip(audio_output.OPTIONS, ("Наушники", "Колонки")):
            cb = QComboBox(opts_widget)
            cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(22)
            cb.currentIndexChanged.connect(self._mark_dirty)
            self._controls[key] = cb
            form.addRow(label_text, cb)

        self.outputs_note = QLabel("", opts_widget)
        self.outputs_note.setObjectName("MutedNote")
        self.outputs_note.setWordWrap(True)
        out_btn = QPushButton("Обновить выходы", opts_widget)
        out_btn.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        out_btn.clicked.connect(self.enumerate_outputs)
        form.addRow(self.outputs_note)
        form.addRow(out_btn)

        city_edit = QLineEdit(opts_widget)
        city_edit.textChanged.connect(self._mark_dirty)
        self._controls["city"] = city_edit
        form.addRow("Город для погоды", city_edit)

        self.sites_edit = QLineEdit(opts_widget)
        self.sites_edit.setPlaceholderText("Например: example.com docs.example.com")
        self.sites_edit.textChanged.connect(self._mark_dirty)
        form.addRow("Дополнительные сайты", self.sites_edit)

        spoken_chk = QCheckBox("Озвучивать ответы", opts_widget)
        spoken_chk.hide()
        spoken_chk.toggled.connect(self._on_spoken_checkbox_toggled)
        self._controls["spoken"] = spoken_chk

        for key, text in (
            ("wake", "Ожидать «Скайнет» в начале голосовой команды"),
            ("finish_phrase", "При звуке продлевать одиночный ввод и ответ до 9 с на сеанс"),
            ("interrupt", "В дежурном режиме слушать «Скайнет, замолчи» даже при озвучивании"),
            ("include_calls", "Переключать также выход связи до конца сеанса"),
            ("tray", "Сворачивать в трей при закрытии"),
            ("network", "Разрешить веб и погоду на сеанс"),
            ("system", "Разрешить блокировку компьютера на сеанс"),
            ("recycle", "Разрешить просмотр состава и очистку корзины на сеанс"),
        ):
            chk = QCheckBox(text, opts_widget)
            chk.toggled.connect(self._mark_dirty)
            self._controls[key] = chk
            form.addRow(chk)

        self.settings_feedback = QLabel("", self)
        self.settings_feedback.setTextFormat(Qt.PlainText)
        self.settings_feedback.setWordWrap(True)
        self.settings_feedback.setStyleSheet("color:#8df5e5;font-size:12px;")
        self.settings_feedback.hide()
        root.addWidget(self.settings_feedback)

        bottom = QHBoxLayout()
        self.btn_preview_voice = QPushButton("Проверить голос", self)
        self.btn_save = QPushButton("Сохранить", self)
        self.btn_save.setObjectName("PrimaryBtn")
        bottom.addWidget(self.btn_preview_voice)
        bottom.addStretch(1)
        bottom.addWidget(self.btn_save)
        root.addLayout(bottom)

        self.btn_preview_voice.clicked.connect(self._preview_voice)
        self.btn_save.clicked.connect(self.save_settings)
        self.enumerate_inputs()
        self.enumerate_outputs()
        self.sync_from_options()

    def enumerate_inputs(self) -> None:
        self._syncing = True
        try:
            self.microphones.clear()
            self.microphones.addItem("Системный вход", "")
            try:
                for index, name in input_devices():
                    self.microphones.addItem(f"{index} · {name}", name)
            except Exception:
                self.show_feedback("Не удалось получить список микрофонов.")
            val = self.desktop.options.get("device", "")
            idx = self.microphones.findData(val)
            if idx == -1:
                self.microphones.addItem("Недоступен · " + val, val)
                idx = self.microphones.count() - 1
            self.microphones.setCurrentIndex(idx)
        finally:
            self._syncing = False

    def enumerate_outputs(self) -> None:
        self._syncing = True
        try:
            try:
                view = audio_output.snapshot()
                self.outputs_note.setText("\n".join(f"{role} · {value}" for role, value in view.describe().items()))
            except Exception:
                view = None
                self.outputs_note.setText("Не удалось прочитать назначения аудиовыходов Windows.")
            for key in audio_output.OPTIONS:
                box: QComboBox = self._controls[key]  # type: ignore[assignment]
                selected = box.currentData() if box.count() else self.desktop.options.get(key, "")
                box.clear()
                box.addItem("Не выбрано", "")
                if view:
                    for dev in view.active:
                        box.addItem(dev.label(), dev.id)
                idx = box.findData(selected)
                if idx < 0:
                    box.addItem("Недоступен · выберите выход заново", selected)
                    idx = box.count() - 1
                box.setCurrentIndex(idx)
        finally:
            self._syncing = False

    def sync_from_options(self) -> None:
        self._syncing = True
        try:
            opts = self.desktop.options
            if hasattr(self.desktop, "get_spoken_mode"):
                spoken_mode = str(self.desktop.get_spoken_mode())
            else:
                raw_mode = opts.get("spoken_mode")
                if raw_mode in ("always", "voice_only", "off"):
                    spoken_mode = raw_mode
                    if opts.get("spoken") is False:
                        spoken_mode = "off"
                    elif opts.get("spoken") is True and spoken_mode == "off":
                        spoken_mode = "always"
                else:
                    spoken_mode = "always" if opts.get("spoken") else "off"
            if spoken_mode not in ("always", "voice_only", "off"):
                spoken_mode = "always" if opts.get("spoken") else "off"
            for key, w in self._controls.items():
                if key == "spoken_mode":
                    val = spoken_mode
                elif key == "spoken":
                    val = spoken_mode != "off"
                else:
                    val = opts.get(key)
                if isinstance(w, QCheckBox):
                    w.setChecked(bool(val))
                elif isinstance(w, QSpinBox):
                    w.setValue(int(val))
                elif isinstance(w, QComboBox):
                    idx = w.findData(val)
                    if idx >= 0:
                        w.setCurrentIndex(idx)
                elif isinstance(w, QLineEdit):
                    w.setText(str(val or ""))
            self.sites_edit.setText(" ".join(sorted(self.desktop.port.sites)))
            self.dirty_badge.hide()
            self.pack_view.refresh()
        finally:
            self._syncing = False

    def _on_spoken_mode_changed(self) -> None:
        if self._syncing:
            return
        cb = self._controls.get("spoken_mode")
        chk = self._controls.get("spoken")
        if isinstance(cb, QComboBox) and isinstance(chk, QCheckBox):
            mode = str(cb.currentData() or "off")
            self._syncing = True
            try:
                chk.setChecked(mode != "off")
            finally:
                self._syncing = False
        self._mark_dirty()

    def _on_spoken_checkbox_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        cb = self._controls.get("spoken_mode")
        if isinstance(cb, QComboBox):
            cur = str(cb.currentData() or "off")
            target = "off" if not checked else (cur if cur != "off" else "always")
            idx = cb.findData(target)
            if idx >= 0:
                self._syncing = True
                try:
                    cb.setCurrentIndex(idx)
                finally:
                    self._syncing = False
        self._mark_dirty()

    def _mark_dirty(self) -> None:
        if self._syncing:
            return
        self.dirty_badge.show()

    def show_feedback(self, text: str) -> None:
        self.settings_feedback.setText(text)
        self.settings_feedback.setVisible(bool(text))

    def _push_to_desktop_widgets(self) -> None:
        """Copy ONLY general settings into Desktop widgets; NEVER touch RECORDING_OPTIONS (F06)."""
        d = self.desktop
        spoken_cb = self._controls.get("spoken_mode")
        mode = str(spoken_cb.currentData() or "off") if isinstance(spoken_cb, QComboBox) else "off"
        if mode not in ("always", "voice_only", "off"):
            mode = "off"
        spoken_chk = self._controls.get("spoken")
        if isinstance(spoken_chk, QCheckBox):
            prev_sync = self._syncing
            self._syncing = True
            try:
                spoken_chk.setChecked(mode != "off")
            finally:
                self._syncing = prev_sync
        for key, w in self._controls.items():
            if key not in d.widgets:
                continue
            target = d.widgets[key]
            if isinstance(w, QCheckBox) and isinstance(target, QCheckBox):
                target.setChecked(w.isChecked())
            elif isinstance(w, QSpinBox) and isinstance(target, QSpinBox):
                target.setValue(w.value())
            elif isinstance(w, QComboBox) and isinstance(target, QComboBox):
                val = w.currentData()
                idx = target.findData(val)
                if idx < 0:
                    target.addItem(w.currentText(), val)
                    idx = target.count() - 1
                target.setCurrentIndex(idx)
            elif isinstance(w, QLineEdit) and isinstance(target, QLineEdit):
                target.setText(w.text())
        if "spoken" in d.widgets and isinstance(d.widgets["spoken"], QCheckBox):
            d.widgets["spoken"].setChecked(mode != "off")
        d.sites.setText(self.sites_edit.text())

    def save_settings(self) -> None:
        """Atomic R39 save via Desktop.save(recording=False). Header VoiceState is never overwritten."""
        self._push_to_desktop_widgets()
        d = self.desktop
        mode = str(self._controls["spoken_mode"].currentData() or "off")
        if mode not in ("always", "voice_only", "off"):
            mode = "off"
        if "spoken" in d.widgets and isinstance(d.widgets["spoken"], QCheckBox):
            d.widgets["spoken"].setChecked(mode != "off")
        d.options_pending_ui = {
            "ui_mode": self._controls["ui_mode"].currentData(),
            "compact_mode": self._controls["compact_mode"].currentData(),
            "spoken_mode": mode,
        }
        d.save(recording=False)
        msg = d.saved.text()
        self.show_feedback(msg)
        if msg.startswith("Сохранено."):
            self.dirty_badge.hide()
            if getattr(d, "modern_shell", None) is not None and hasattr(d.modern_shell, "state"):
                if hasattr(d.modern_shell.state, "spoken_mode"):
                    d.modern_shell.state.spoken_mode = str(d.options.get("spoken_mode", mode))
            self.compact_mode_changed.emit(str(d.options.get("compact_mode", "B")))

    def _preview_voice(self) -> None:
        self._push_to_desktop_widgets()
        self.desktop.preview_voice()
        self.show_feedback(self.desktop.saved.text())

    def refresh_import_sources(self) -> None:
        self.import_wizard.refresh_sources()


class LabUpdatePanel(QFrame):
    """Non-blocking Lab channel update, Ed25519/SHA-256 verification, and supervisor slot rollback panel."""

    check_finished = Signal(int, bool, object, str)
    download_progress = Signal(int, int)
    download_finished = Signal(int, bool, object, str)

    def __init__(self, desktop, parent=None, *, client_factory=None, auto_confirm: bool = False):
        super().__init__(parent)
        self.desktop = desktop
        self.client_factory = client_factory
        self.auto_confirm = bool(auto_confirm)
        self.offered_release = None
        self.verified_release = None
        self.verified_path: Path | None = None
        self._job: threading.Thread | None = None
        self._job_kind: str | None = None
        self._active_client = None
        self._job_seq = 0
        self._waiting_supervisor = False

        self.setObjectName("PanelCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)

        cap = QLabel("ОБНОВЛЕНИЯ И ОТКАТ · КАНАЛ LAB", self)
        cap.setObjectName("SectionCap")
        lay.addWidget(cap)

        self.meta_label = QLabel("", self)
        self.meta_label.setTextFormat(Qt.PlainText)
        self.meta_label.setWordWrap(True)
        self.meta_label.setStyleSheet("color:#dcebe8;font-size:12px;")
        lay.addWidget(self.meta_label)

        self.notice_label = QLabel("", self)
        self.notice_label.setTextFormat(Qt.PlainText)
        self.notice_label.setWordWrap(True)
        self.notice_label.setStyleSheet(
            "background-color: rgba(240, 179, 71, 34); border: 1px solid rgba(245, 179, 66, 130); "
            "border-radius: 7px; padding: 4px 8px; color: #ffe3a8; font-size: 11.5px;"
        )
        self.notice_label.hide()
        lay.addWidget(self.notice_label)

        self.status_label = QLabel(
            "Нажмите «Проверить обновления» для запроса подписанного манифеста канала Lab.",
            self,
        )
        self.status_label.setTextFormat(Qt.PlainText)
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("color:#9ef5e6;font-size:12px;")
        lay.addWidget(self.status_label)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedHeight(16)
        self.progress_bar.setStyleSheet(
            "QProgressBar {background:#080e15;border:1px solid rgba(136,196,188,68);border-radius:6px;text-align:center;color:#eaf4f2;font-size:10.5px;}"
            "QProgressBar::chunk {background-color:#26b8a0;border-radius:5px;}"
        )
        self.progress_bar.hide()
        lay.addWidget(self.progress_bar)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(7)
        self.btn_check = QPushButton("Проверить обновления", self)
        self.btn_download = QPushButton("Скачать и проверить", self)
        self.btn_download.setObjectName("PrimaryBtn")
        self.btn_cancel = QPushButton("Отмена", self)
        self.btn_install = QPushButton("Установить и перезапустить", self)
        self.btn_install.setObjectName("ApproveBtn")
        self.btn_rollback = QPushButton("Откатить на предыдущую версию", self)
        self.btn_rollback.setObjectName("DangerBtn")
        btn_row.addWidget(self.btn_check)
        btn_row.addWidget(self.btn_download)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_install)
        btn_row.addWidget(self.btn_rollback)
        btn_row.addStretch(1)
        lay.addLayout(btn_row)

        self._link_timer = QTimer(self)
        self._link_timer.setInterval(250)
        self._link_timer.timeout.connect(self.poll_supervisor)

        self.check_finished.connect(self._on_check_finished)
        self.download_progress.connect(self._on_download_progress)
        self.download_finished.connect(self._on_download_finished)

        self.btn_check.clicked.connect(self.start_check)
        self.btn_download.clicked.connect(self.start_download)
        self.btn_cancel.clicked.connect(self.cancel_active)
        self.btn_install.clicked.connect(lambda: self.confirm_and_apply(rollback=False))
        self.btn_rollback.clicked.connect(lambda: self.confirm_and_apply(rollback=True))
        self.refresh_context()

    @property
    def job(self) -> threading.Thread | None:
        return self._job

    def set_client_factory(self, factory) -> None:
        self.client_factory = factory

    def _lab_meta(self):
        try:
            from skynet import lab_release, lab_updates

            return (
                str(lab_release.VERSION),
                str(lab_release.CHANNEL),
                int(lab_release.PORT),
                lab_updates.numeric_version,
            )
        except ImportError:
            return (
                "0.9.0",
                "lab",
                38742,
                lambda v: tuple(int(p) for p in str(v).split(".") if p.isdigit()),
            )

    def _make_client(self):
        if callable(self.client_factory):
            return self.client_factory()
        from skynet import lab_updates

        profile_dir = getattr(self.desktop, "lab_outer_profile", None) or self.desktop.host.profile.path
        install_dir = getattr(self.desktop, "lab_install_dir", None) or Path(sys.executable).parent
        return lab_updates.Client(channel="lab", profile=Path(profile_dir), install=Path(install_dir))

    def _read_link_info(self) -> dict:
        link = getattr(self.desktop, "lab_link", None)
        if link is None or not hasattr(link, "read_info"):
            return {"rollback": False, "notice": ""}
        try:
            info = link.read_info()
            return info if isinstance(info, dict) else {"rollback": False, "notice": ""}
        except Exception:
            return {"rollback": False, "notice": ""}

    def refresh_context(self) -> None:
        ver, _ch, port, _num = self._lab_meta()
        has_link = getattr(self.desktop, "lab_link", None) is not None
        mode_txt = (
            "Установленный слот Lab"
            if has_link
            else "Стендовый / автономный режим (управление слотами через sv.py)"
        )
        self.meta_label.setText(
            f"Текущая версия: {ver}  ·  Канал: Lab · 127.0.0.1:{port}  ·  Режим: {mode_txt}"
        )
        info = self._read_link_info()
        notice = str(info.get("notice") or "").strip()
        self.notice_label.setText(f"Уведомление супервизора: {notice}" if notice else "")
        self.notice_label.setVisible(bool(notice))
        self._sync_buttons(info)

    def _sync_buttons(self, info: dict | None = None) -> None:
        if info is None:
            info = self._read_link_info()
        link = getattr(self.desktop, "lab_link", None)
        busy_job = self._job is not None
        waiting = self._waiting_supervisor or bool(link is not None and getattr(link, "waiting", False))

        self.btn_check.setEnabled(not busy_job and not waiting)
        self.btn_download.setEnabled(
            not busy_job and not waiting and self.offered_release is not None and self.verified_path is None
        )
        self.btn_cancel.setVisible(busy_job)
        self.btn_cancel.setEnabled(busy_job and self._active_client is not None)

        can_install = link is not None and self.verified_release is not None and self.verified_path is not None
        self.btn_install.setVisible(link is not None and self.verified_path is not None)
        self.btn_install.setEnabled(can_install and not busy_job and not waiting)

        can_rollback = link is not None and bool(info.get("rollback"))
        self.btn_rollback.setVisible(can_rollback)
        self.btn_rollback.setEnabled(can_rollback and not busy_job and not waiting)

    def start_check(self) -> None:
        if self._job is not None or self._waiting_supervisor:
            return
        try:
            client = self._make_client()
        except Exception as exc:
            self.status_label.setText(f"Клиент обновлений недоступен: {exc}")
            return
        self.offered_release = None
        self.verified_release = None
        self.verified_path = None
        self.progress_bar.hide()
        self._job_seq += 1
        run_id = self._job_seq
        self._active_client = client
        self._job_kind = "check"
        self.status_label.setText("Проверяю подписанный манифест канала Lab…")

        def _worker() -> None:
            try:
                rel = client.check()
                self.check_finished.emit(run_id, True, rel, "")
            except Exception as exc:
                self.check_finished.emit(run_id, False, None, str(exc) or type(exc).__name__)

        self._job = threading.Thread(target=_worker, daemon=True)
        self._sync_buttons()
        self._job.start()

    def _on_check_finished(self, run_id: int, ok: bool, rel, err_text: str) -> None:
        if self._job is not None:
            self._job.join(timeout=2.0)
        if run_id != self._job_seq:
            return
        client = self._active_client
        self._job = None
        self._job_kind = None
        self._active_client = None
        if not ok or rel is None:
            stopped = bool(client is not None and getattr(client, "stopped", None) is not None and client.stopped.is_set())
            self.status_label.setText(
                "Проверка обновлений отменена."
                if stopped
                else f"Не удалось проверить обновления: {err_text}"
            )
            self._sync_buttons()
            return
        cur_ver, _ch, _port, num_ver = self._lab_meta()
        if num_ver(rel.version) > num_ver(cur_ver):
            self.offered_release = rel
            mib = rel.size / (1024 * 1024)
            self.status_label.setText(
                f"Доступна новая версия {rel.version} · {mib:.2f} МиБ · SHA-256: {rel.digest[:16]}…"
            )
        else:
            self.offered_release = None
            self.status_label.setText(f"Установлена актуальная версия {cur_ver}.")
        self._sync_buttons()

    def start_download(self) -> None:
        if self._job is not None or self._waiting_supervisor or self.offered_release is None:
            return
        try:
            client = self._make_client()
        except Exception as exc:
            self.status_label.setText(f"Клиент обновлений недоступен: {exc}")
            return
        offered = self.offered_release
        self.verified_release = None
        self.verified_path = None
        self._job_seq += 1
        run_id = self._job_seq
        self._active_client = client
        self._job_kind = "download"
        self.progress_bar.setValue(0)
        self.progress_bar.show()
        self.status_label.setText(f"Скачивание и проверка пакета {offered.version}…")

        def _worker() -> None:
            last_pct = [-1]

            def _progress(done, total=None) -> None:
                pct = int(done * 100 // max(1, total)) if total is not None else int(done)
                pct = min(100, max(0, pct))
                if pct != last_pct[0]:
                    last_pct[0] = pct
                    self.download_progress.emit(run_id, pct)

            try:
                pkg = client.download(offered, _progress)
                self.download_finished.emit(run_id, True, pkg, "")
            except Exception as exc:
                self.download_finished.emit(run_id, False, None, str(exc) or type(exc).__name__)

        self._job = threading.Thread(target=_worker, daemon=True)
        self._sync_buttons()
        self._job.start()

    def _on_download_progress(self, run_id: int, pct: int) -> None:
        if run_id == self._job_seq:
            self.progress_bar.setValue(pct)

    def _on_download_finished(self, run_id: int, ok: bool, pkg_path, err_text: str) -> None:
        if self._job is not None:
            self._job.join(timeout=2.0)
        if run_id != self._job_seq:
            return
        client = self._active_client
        self._job = None
        self._job_kind = None
        self._active_client = None
        if not ok or pkg_path is None:
            self.progress_bar.hide()
            stopped = bool(client is not None and getattr(client, "stopped", None) is not None and client.stopped.is_set())
            self.status_label.setText(
                "Скачивание пакета отменено."
                if stopped
                else f"Не удалось скачать или проверить пакет: {err_text}"
            )
            self._sync_buttons()
            return
        p = Path(pkg_path)
        self.verified_release = self.offered_release
        self.verified_path = p
        self.progress_bar.setValue(100)
        rel_sz = int(getattr(self.verified_release, "size", 0))
        file_sz = p.stat().st_size if p.is_file() else 0
        sz = rel_sz if rel_sz > file_sz else file_sz
        mib = sz / (1024 * 1024)
        tail = (
            " Готово к установке через супервизор Lab."
            if getattr(self.desktop, "lab_link", None) is not None
            else " В стендовом режиме переключение слотов выполняется через sv.py."
        )
        self.status_label.setText(
            f"Пакет {self.verified_release.version} проверен (Ed25519 + SHA-256) · {mib:.2f} МиБ · {p}.{tail}"
        )
        self._sync_buttons()

    def cancel_active(self) -> None:
        if self._active_client is not None and hasattr(self._active_client, "stop"):
            self._active_client.stop()
            self.btn_cancel.setEnabled(False)
            self.status_label.setText("Останавливаю загрузку…")

    def confirm_and_apply(self, *, rollback: bool = False, skip_confirm: bool = False) -> bool:
        link = getattr(self.desktop, "lab_link", None)
        if link is None:
            self.status_label.setText(
                "Переключение слотов доступно только в установленном режиме Lab (на стенде используйте sv.py)."
            )
            return False
        if self._job is not None or self._waiting_supervisor or getattr(link, "waiting", False):
            self.status_label.setText("Дождитесь завершения текущей операции обновления.")
            return False
        info = self._read_link_info()
        if rollback:
            if not info.get("rollback"):
                self.status_label.setText("Предыдущая версия для отката недоступна.")
                self._sync_buttons(info)
                return False
        else:
            if self.verified_release is None or self.verified_path is None:
                self.status_label.setText("Сначала скачайте и проверьте пакет обновления.")
                return False

        busy = _preflight_busy_reason(self.desktop)
        if busy:
            self.status_label.setText(busy)
            return False

        if not (self.auto_confirm or skip_confirm):
            box = QMessageBox(self)
            box.setWindowTitle("Подтверждение переключения версии Lab")
            box.setTextFormat(Qt.PlainText)
            if rollback:
                box.setText("Откатить SkynetVS на предыдущую установленную версию и перезапустить помощника?")
            else:
                ver = self.verified_release.version
                dig = self.verified_release.digest[:16]
                box.setText(f"Установить проверенную версию {ver} (SHA-256: {dig}…) и перезапустить SkynetVS?")
            box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            box.setDefaultButton(QMessageBox.No)
            if box.exec() != QMessageBox.Yes:
                self.status_label.setText("Переключение версии отменено владельцем.")
                return False

        try:
            if rollback:
                link.send("rollback", None)
            else:
                link.send("install", self.verified_release.digest)
        except Exception as exc:
            self.status_label.setText(f"Не удалось передать запрос супервизору Lab: {exc}")
            return False

        self._waiting_supervisor = True
        self.status_label.setText(
            "Запрос передан супервизору Lab. Ожидание проверки слота и перезапуска…"
        )
        self._sync_buttons(info)
        if not self._link_timer.isActive():
            self._link_timer.start()
        return True

    def poll_supervisor(self) -> None:
        info = self._read_link_info()
        notice = str(info.get("notice") or "").strip()
        self.notice_label.setText(f"Уведомление супервизора: {notice}" if notice else "")
        self.notice_label.setVisible(bool(notice))
        link = getattr(self.desktop, "lab_link", None)
        if link is not None and hasattr(link, "receive"):
            try:
                reply = link.receive()
            except Exception:
                reply = None
            if reply is not None:
                self._waiting_supervisor = False
                self._link_timer.stop()
                self.status_label.setText(f"Отказ супервизора Lab: {reply}")
        self._sync_buttons(info)

    def shutdown(self) -> None:
        self._link_timer.stop()
        self._job_seq += 1
        if self._active_client is not None and hasattr(self._active_client, "stop"):
            try:
                self._active_client.stop()
            except Exception:
                pass
        if self._job is not None:
            self._job.join(timeout=3.0)
            self._job = None
        self._active_client = None
        self._job_kind = None


class DiagnosticsPage(QWidget):
    """Real VoiceState readout, live mic level meter, Lab updates/rollback, Host.health(), and dispute review."""

    def __init__(self, desktop, orb_backend_fn: Callable[[], str], parent=None):
        super().__init__(parent)
        self.desktop = desktop
        self._orb_backend_fn = orb_backend_fn

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget(scroll)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        root = QVBoxLayout(body)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("Голос и диагностика", body)
        title.setObjectName("PageTitle")
        self.btn_refresh = QPushButton("Обновить", body)
        self.btn_review = QPushButton("Сверить спорную операцию", body)
        self.btn_review.setObjectName("PrimaryBtn")
        head.addWidget(title, 1)
        head.addWidget(self.btn_refresh)
        head.addWidget(self.btn_review)
        root.addLayout(head)

        meta_card, ml = _card(body, spacing=5)
        ml_cap = QLabel("СОСТОЯНИЕ ГОЛОСА И КОМПОНЕНТОВ", meta_card)
        ml_cap.setObjectName("SectionCap")
        self.voice_diag_label = QLabel("", meta_card)
        self.voice_diag_label.setWordWrap(True)
        self.voice_diag_label.setTextFormat(Qt.PlainText)

        meter_row = QHBoxLayout()
        meter_row.setSpacing(10)
        meter_lbl = QLabel("Уровень сигнала микрофона:", meta_card)
        meter_lbl.setObjectName("MutedNote")
        self.mic_meter = MicLevelMeter(meta_card, detailed=True)
        meter_row.addWidget(meter_lbl)
        meter_row.addWidget(self.mic_meter, 1)

        self.version_label = QLabel("", meta_card)
        self.version_label.setObjectName("MutedNote")
        self.version_label.setWordWrap(True)
        self.version_label.setTextFormat(Qt.PlainText)
        ml.addWidget(ml_cap)
        ml.addWidget(self.voice_diag_label)
        ml.addLayout(meter_row)
        ml.addWidget(self.version_label)
        root.addWidget(meta_card)

        self.update_panel = LabUpdatePanel(desktop, body)
        root.addWidget(self.update_panel)

        h_card, hl = _card(body, spacing=6)
        hl_cap = QLabel("СОСТОЯНИЕ ПРОФИЛЯ, ЖУРНАЛОВ И ОПЕРАЦИЙ", h_card)
        hl_cap.setObjectName("SectionCap")
        self.health_note = QLabel("", h_card)
        self.health_note.setObjectName("MutedNote")
        self.health_note.setWordWrap(True)
        self.health_view = QPlainTextEdit(h_card)
        self.health_view.setReadOnly(True)
        self.health_view.setMinimumHeight(140)
        hl.addWidget(hl_cap)
        hl.addWidget(self.health_note)
        hl.addWidget(self.health_view, 1)
        root.addWidget(h_card, 1)

        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_review.clicked.connect(self._run_review)

    def update_from_state(self, state: UIState) -> None:
        vs: VoiceState = state.voice_state
        active_mic = vs.mic in (Mic.ADDRESS, Mic.COMMAND, Mic.INTERRUPT)
        self.mic_meter.set_reading(state.mic_level, state.mic_db, active=active_mic)
        warn = format_voice_warning(vs)
        lines = [
            f"Помощник (ядро): {CORE_LABELS[vs.core]} ({vs.core.value})",
            f"Микрофон (кольцо): {MIC_LABELS[vs.mic]} ({vs.mic.value})",
            f"Дежурство разрешено: {'да' if state.voice_allowed else 'нет'}",
            f"Неподтверждённое закрытие прежнего входа: {'да' if vs.input_release_unconfirmed else 'нет'}",
        ]
        if warn:
            lines.append(f"Предупреждение: {warn}")
        self.voice_diag_label.setText("\n".join(lines))
        py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        profile_name = self.desktop.host.profile.path.name if not self.desktop.host.closed else "закрыт"
        self.version_label.setText(
            f"{APP_VERSION}  ·  Профиль: {profile_name}  ·  Сфера: {self._orb_backend_fn()}  ·  "
            f"Python {py_ver}  ·  PySide6 {PYSIDE_VERSION}"
        )

    def refresh(self) -> None:
        self.update_panel.refresh_context()
        d = self.desktop
        if d.host.closed:
            self.health_view.setPlainText("Сеанс закрыт — требуется перезапуск.")
            return
        try:
            health = d.host.health()
            self.health_note.setText(health.get("summary", ""))
            lines = [health.get("value", "")]
            pending_q = d.host.world.pending()
            uncertain_w = d.port.uncertain()
            if pending_q:
                lines.append("\nСпорная операция напоминания требует ручной сверки.")
            if uncertain_w:
                lines.append(f"\nНепроверенных операций Windows: {len(uncertain_w)}.")
            self.health_view.setPlainText("\n".join(lines))
        except Exception as exc:
            self.health_view.setPlainText(f"Не удалось прочитать диагностику ({type(exc).__name__}).")

    def _run_review(self) -> None:
        self.desktop.review()
        self.refresh()
