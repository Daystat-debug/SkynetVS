"""Real production Desktop 3.2 pages wired to a single Desktop/Host/Console owner.

No mock timers, no synthetic VoiceState, no verification imports, and zero duplicate
SQLite writers or background listeners.
"""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import sqlite3
import sys
import time
from typing import Callable

from PySide6 import __version__ as PYSIDE_VERSION
from PySide6.QtCore import QPersistentModelIndex, QProcess, Qt, Signal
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
from skynet.indication import VoiceState
from skynet.knowledge import APPS, PHRASE_ACTIONS, PHRASE_READS, phrase_label
from skynet.pack_ui import PackView
from skynet.sound import input_devices
from .state import CORE_LABELS, MIC_LABELS, UIState, format_voice_warning

APP_VERSION = "SkynetVS Desktop RC 3.2.1"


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
        self.btn_rec_screen.clicked.connect(lambda: self.command_requested.emit("начни запись экрана"))
        self.btn_rec_audio.clicked.connect(lambda: self.command_requested.emit("начни запись звука"))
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


class SettingsPage(QWidget):
    """Real Desktop settings page with dirty-state notice, atomic R39 save, and UI switch."""

    switch_to_classic_requested = Signal()
    compact_mode_changed = Signal(str)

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
        self.btn_classic = QPushButton("Переключиться в прежний интерфейс", self)
        self.btn_classic.setToolTip(
            "Переключает окно на текущий сеанс без сохранения настроек и прав записи. "
            "Режим при запуске сохраняется кнопкой «Сохранить»."
        )
        self.btn_classic.clicked.connect(self.switch_to_classic_requested)
        head.addWidget(title, 1)
        head.addWidget(self.dirty_badge)
        head.addWidget(self.btn_classic)
        root.addLayout(head)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        opts_widget = QWidget(scroll)
        form = QFormLayout(opts_widget)
        form.setContentsMargins(6, 6, 10, 6)
        form.setSpacing(8)
        scroll.setWidget(opts_widget)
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

        for key, text in (
            ("spoken", "Озвучивать ответы"),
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
            for key, w in self._controls.items():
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
        d.sites.setText(self.sites_edit.text())

    def save_settings(self) -> None:
        """Atomic R39 save via Desktop.save(recording=False). Header VoiceState is never overwritten."""
        self._push_to_desktop_widgets()
        d = self.desktop
        d.options_pending_ui = {
            "ui_mode": self._controls["ui_mode"].currentData(),
            "compact_mode": self._controls["compact_mode"].currentData(),
        }
        d.save(recording=False)
        msg = d.saved.text()
        self.show_feedback(msg)
        if msg.startswith("Сохранено."):
            self.dirty_badge.hide()
            self.compact_mode_changed.emit(str(d.options.get("compact_mode", "B")))

    def _preview_voice(self) -> None:
        self._push_to_desktop_widgets()
        self.desktop.preview_voice()
        self.show_feedback(self.desktop.saved.text())


class DiagnosticsPage(QWidget):
    """Real VoiceState readout, component versions, Host.health(), and dispute review."""

    def __init__(self, desktop, orb_backend_fn: Callable[[], str], parent=None):
        super().__init__(parent)
        self.desktop = desktop
        self._orb_backend_fn = orb_backend_fn

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("Голос и диагностика", self)
        title.setObjectName("PageTitle")
        self.btn_refresh = QPushButton("Обновить", self)
        self.btn_review = QPushButton("Сверить спорную операцию", self)
        self.btn_review.setObjectName("PrimaryBtn")
        head.addWidget(title, 1)
        head.addWidget(self.btn_refresh)
        head.addWidget(self.btn_review)
        root.addLayout(head)

        meta_card, ml = _card(self, spacing=4)
        ml_cap = QLabel("СОСТОЯНИЕ ГОЛОСА И КОМПОНЕНТОВ", meta_card)
        ml_cap.setObjectName("SectionCap")
        self.voice_diag_label = QLabel("", meta_card)
        self.voice_diag_label.setWordWrap(True)
        self.voice_diag_label.setTextFormat(Qt.PlainText)
        self.version_label = QLabel("", meta_card)
        self.version_label.setObjectName("MutedNote")
        self.version_label.setWordWrap(True)
        self.version_label.setTextFormat(Qt.PlainText)
        ml.addWidget(ml_cap)
        ml.addWidget(self.voice_diag_label)
        ml.addWidget(self.version_label)
        root.addWidget(meta_card)

        h_card, hl = _card(self, spacing=6)
        hl_cap = QLabel("СОСТОЯНИЕ ПРОФИЛЯ, ЖУРНАЛОВ И ОПЕРАЦИЙ", h_card)
        hl_cap.setObjectName("SectionCap")
        self.health_note = QLabel("", h_card)
        self.health_note.setObjectName("MutedNote")
        self.health_note.setWordWrap(True)
        self.health_view = QPlainTextEdit(h_card)
        self.health_view.setReadOnly(True)
        hl.addWidget(hl_cap)
        hl.addWidget(self.health_note)
        hl.addWidget(self.health_view, 1)
        root.addWidget(h_card, 1)

        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_review.clicked.connect(self._run_review)

    def update_from_state(self, state: UIState) -> None:
        vs: VoiceState = state.voice_state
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
