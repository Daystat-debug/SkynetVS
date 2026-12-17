"""Qt chat for the isolated Lab Desktop. No imports from the assistant's command path."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
from datetime import datetime

from PySide6.QtCore import QPersistentModelIndex, QProcess, QProcessEnvironment, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton,
                               QTabWidget, QVBoxLayout)

VERSION = "0.53"
IMPLEMENTATION = "ce802a464bc41929b9256efd7c18ab61a9383c1c"
SNAPSHOT = "30516bb093f3775066a381fbace5c5a6544d65f7"
TIMEOUT_MS = 30000
MAX_MESSAGE_CHARS = 8000
ARCHIVE = "chat-089.json"
DRAFT = Qt.UserRole + 1


@dataclass
class DialogDraft:
    text: str = ""
    pending: str | None = None
    unsent: tuple[str, ...] = ()


class ChatSessionState:
    """In-memory per-session, per-profile draft and clarification store. Never writes to disk."""

    def __init__(self, profile_path):
        self.profile_path = Path(profile_path).resolve()
        self.drafts: dict[int, DialogDraft] = {}
        self.current_dialog_id: int | None = None

    @classmethod
    def for_desktop(cls, desktop, profile_path):
        target = Path(profile_path).resolve()
        existing = getattr(desktop, "chat_session", None) if desktop is not None else None
        if isinstance(existing, cls) and existing.profile_path == target:
            return existing
        state = cls(target)
        if desktop is not None:
            try:
                desktop.chat_session = state
            except Exception:
                pass
        return state

    def save(self, dialog_id, text: str, pending: str | None, unsent: tuple[str, ...] = ()) -> None:
        if dialog_id is None or dialog_id < 0:
            return
        clean_unsent = tuple(dict.fromkeys(t for t in unsent if t))
        if not text and pending is None and not clean_unsent:
            self.drafts.pop(dialog_id, None)
        else:
            self.drafts[dialog_id] = DialogDraft(text=text, pending=pending, unsent=clean_unsent)

    def load(self, dialog_id) -> DialogDraft:
        if dialog_id is None:
            return DialogDraft()
        saved = self.drafts.get(dialog_id)
        if saved is None:
            return DialogDraft()
        return DialogDraft(text=saved.text, pending=saved.pending, unsent=tuple(saved.unsent))

    def drop(self, dialog_id) -> None:
        self.drafts.pop(dialog_id, None)
        if self.current_dialog_id == dialog_id:
            self.current_dialog_id = None

    def prune(self, valid_ids) -> None:
        keep = set(valid_ids)
        for key in list(self.drafts):
            if key not in keep:
                self.drafts.pop(key, None)
        if self.current_dialog_id is not None and self.current_dialog_id not in keep:
            self.current_dialog_id = None


def validate_message(text: str) -> str | None:
    if not text.strip():
        return ""
    if len(text) > MAX_MESSAGE_CHARS or "\0" in text:
        return "Допустимо до 8000 символов без нулевого символа."
    return None


def core_command(runtime) -> tuple[str, list[str]]:
    """Build exact interpreter and worker paths strictly inside verified Assets.get('chat')."""
    if runtime is None:
        raise ValueError("Ресурсы Core недоступны.")
    base = Path(runtime)
    if not base.is_absolute():
        base = base.resolve()
    exe = base / "py" / "python.exe"
    worker = base / "worker.py"
    if exe.parent.parent != base or worker.parent != base:
        raise ValueError("Некорректный путь ресурсов Core.")
    return str(exe), ["-I", "-S", "-B", "-X", "utf8", str(worker)]


def core_payload(question: str, reply: str | None) -> bytes:
    """Explicit worker envelope: always includes both 'question' and 'reply' (null on first turn)."""
    return json.dumps({"question": question, "reply": reply}, ensure_ascii=False).encode("utf-8")


def core_environment(folder_name: str) -> QProcessEnvironment:
    """Isolated per-request environment with dedicated temp directory and UTF-8."""
    env = QProcessEnvironment.systemEnvironment()
    for blocked in ("PYTHONPATH", "PYTHONHOME"):
        env.remove(blocked)
    for name in ("TMP", "TEMP", "TMPDIR"):
        env.insert(name, folder_name)
    env.insert("PYTHONUTF8", "1")
    return env


def feed_core_payload(process, payload: bytes) -> bool:
    """Write the complete UTF-8 JSON envelope to worker stdin and close write channel."""
    view = memoryview(payload)
    try:
        while view:
            written = process.write(bytes(view))
            if written is None or written <= 0 or written > len(view):
                return False
            view = view[written:]
        process.closeWriteChannel()
        return True
    except OSError:
        return False


def _core_details(record):
    """Check all objects used by the detail tabs before a new turn is committed."""
    if not isinstance(record, dict) or not isinstance(record.get("reading"), dict):
        raise ValueError("Неверный формат интерпретации Core.")
    proof = record.get("proof")
    if not isinstance(proof, dict):
        raise ValueError("Неверный формат доказательства Core.")
    cert = proof.get("certificate")
    if cert is None:
        cert = {}
    if not isinstance(cert, dict):
        raise ValueError("Неверный формат сертификата Core.")
    public = cert.get("public", {})
    if not isinstance(public, dict) or not isinstance(public.get("application_fact", {}), dict):
        raise ValueError("Неверный формат публичной части ответа Core.")
    fact = public.get("application_fact", {})
    return [record["reading"], proof.get("canonical"), fact.get("premises"), proof or record]


def saved_core_details(raw):
    """An old damaged diagnostic must not break selection or show another answer's proof."""
    try:
        return _core_details(json.loads(raw))
    except (ValueError, TypeError, RecursionError):
        return ["Подробности этого ответа повреждены.", None, None, None]


def verify_core_record(raw: bytes, question: str, reply: str | None) -> tuple[dict, str, str, bool]:
    """Validate Core JSON response strictly against expected mode, question, and reply."""
    if not raw or not raw.strip():
        raise ValueError("Пустой ответ Core.")
    record = json.loads(raw.decode("utf-8"))
    if not isinstance(record, dict):
        raise ValueError("Неверный формат ответа Core.")
    reading = record.get("reading")
    if (
        record.get("mode") != "independent"
        or not isinstance(reading, dict)
        or reading.get("question") != question
        or "reply" not in reading
        or reading["reply"] != reply
    ):
        raise ValueError("Несовпадение ответа и запроса")
    _core_details(record)
    state, answer = describe(record)
    if state == "technical_error":
        raise ValueError(answer)
    pending = state == "missing" and not reading.get("clarification")
    if state == "missing" and not pending:
        answer += " Укажите оставшееся условие в полном вопросе."
    return record, state, answer, pending


def merge_unsent(current_text: str, failed_text: str, existing_unsent: tuple[str, ...]) -> tuple[str, tuple[str, ...]]:
    """Preserve both an interrupted request and newly typed text without concatenating or auto-sending."""
    clean_existing = tuple(dict.fromkeys(t for t in existing_unsent if t))
    if not failed_text:
        return current_text, clean_existing
    if not current_text or current_text == failed_text:
        rest = tuple(t for t in clean_existing if t != failed_text)
        return failed_text, rest
    updated = (failed_text,) + tuple(t for t in clean_existing if t != failed_text and t != current_text)
    return current_text, updated


def swap_unsent(current_text: str, existing_unsent: tuple[str, ...], index: int = 0) -> tuple[str, tuple[str, ...]]:
    """Swap a preserved unsent draft into the input field while keeping current input separately."""
    clean = list(dict.fromkeys(t for t in existing_unsent if t))
    if not (0 <= index < len(clean)):
        return current_text, tuple(clean)
    chosen = clean.pop(index)
    if current_text and current_text != chosen:
        clean = [current_text] + [t for t in clean if t != current_text]
    return chosen, tuple(clean)


def format_unsent_preview(unsent: tuple[str, ...]) -> str:
    if not unsent:
        return ""
    first = " ".join(unsent[0].splitlines()).strip()
    if len(first) > 64:
        first = first[:61] + "…"
    extra = f" (+ ещё {len(unsent) - 1})" if len(unsent) > 1 else ""
    return f"Сохранён неотправленный текст{extra}: «{first}»"


def start_core_request(
    parent,
    runtime,
    question: str,
    reply: str | None,
    *,
    on_started,
    on_finished,
    on_error,
    on_timeout,
    timeout_ms: int = TIMEOUT_MS,
):
    """Prepare one isolated QProcess request to Core 0.53. Caller stores state before calling launch()."""
    exe, args = core_command(runtime)
    folder = tempfile.TemporaryDirectory(prefix="SkynetVS-Core-")
    payload = core_payload(question, reply)
    process = QProcess(parent)
    process.setProcessEnvironment(core_environment(folder.name))
    process.setWorkingDirectory(str(runtime))
    timer = QTimer(process)
    timer.setSingleShot(True)
    process.started.connect(on_started)
    process.finished.connect(on_finished)
    process.errorOccurred.connect(on_error)
    timer.timeout.connect(on_timeout)

    def launch():
        timer.start(timeout_ms)
        process.start(exe, args)

    return process, timer, folder, payload, launch


def old_dialogs(profile):
    """Read only the projection made at import. A damaged archive must not block live chat."""
    def read(path,limit):
        st = path.lstat()
        if st.st_file_attributes & 1024 or st.st_nlink!=1 or not path.is_file() or st.st_size>limit:
            raise ValueError("archive file")
        return path.read_bytes()
    receipt = profile / "import-089.json"
    if not receipt.exists():
        return {}
    digest = json.loads(read(receipt,4096)).get("archive")
    if not digest:
        return {}
    data = read(profile/ARCHIVE,32*2**20)
    if hashlib.sha256(data).hexdigest()!=digest:
        raise ValueError("archive checksum")
    return {-ident:(created,rows) for ident,created,rows in json.loads(data)}


def describe(record):
    reading, proof = record["reading"], record["proof"]
    state = reading["state"]
    if state == "missing":
        prefix = "Ответ не заполнил запрошенное поле. " if reading.get("reply_error") else ""
        return state, prefix + reading["prompt"]
    if state == "unknown_concept":
        return state, "Нет подтверждённого определения для «" + reading["term"]["quote"] + "»."
    if state == "ambiguous":
        return state, "Вопрос допускает несколько трактовок. Однозначный ответ не установлен."
    if state == "unsupported":
        return state, "Требование выходит за возможности ядра. " + reading.get("reason", "")
    if state == "unparsed":
        return state, "Не удалось разобрать вопрос. " + reading.get("reason", "")
    if state != "unique":
        raise ValueError(f"Неизвестное состояние интерпретации {state}")
    state = proof["state"]
    if state == "proved":
        public = proof["certificate"]["public"]
        application = public["application_fact"]
        claims = [claim["text"] for claim in public["claims"]]
        if application.get("text"):
            claims.insert(0, application["text"])
        if not claims:
            raise ValueError("Нет публичного доказательного ответа")
        return state, "\n".join(claims)
    labels = {"unproved": "Доказательство не получено.", "inexpressible": "Обязательство невыразимо.",
              "transfer_loss": "При передаче потеряно требование.", "technical_error": "Техническая ошибка."}
    return state, labels[state] + " " + str(proof.get("detail") or proof.get("reason") or
                                           ", ".join(proof.get("fields", proof.get("different_fields", []))))


class Chat(QDialog):
    def __init__(self, parent, profile, runtime, *, session=None):
        super().__init__(parent)
        self.profile_path = Path(profile).resolve()
        self.runtime = runtime
        self._session = (
            session
            if isinstance(session, ChatSessionState) and session.profile_path == self.profile_path
            else ChatSessionState(self.profile_path)
        )
        self.pending = self.active = None
        self._req_seq = 0
        self._reloading_dialogs = False
        self.unsent_texts: tuple[str, ...] = ()
        self.dialog = QPersistentModelIndex()
        damaged = False
        try:
            self.archive = old_dialogs(profile)
        except (OSError,ValueError,TypeError,AttributeError,RecursionError):
            self.archive = {}
            damaged = True
        self.db = sqlite3.connect(profile / "chat.sqlite3")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS dialogs (id INTEGER PRIMARY KEY, created TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS turns (id INTEGER PRIMARY KEY, dialog INTEGER NOT NULL,
                version TEXT, implementation TEXT, snapshot TEXT, question TEXT, reply TEXT,
                state TEXT, answer TEXT, diagnostic TEXT);
        """)
        self.setWindowTitle("Чат · SkynetVS")
        self.resize(760, 650)
        self.setMinimumSize(520, 450)
        self.setStyleSheet("QPlainTextEdit,QListWidget {background:#1b252b;color:#edf5f2;"
                           "border:1px solid #405156;border-radius:6px;padding:6px}"
                           "QListWidget::item:selected {background:#29443f;color:white}")
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Core 0.53 · Собственное ядро", objectName="heading"))
        top.addStretch()
        self.dialogs = QComboBox()
        self.dialogs.setAccessibleName("История диалогов")
        top.addWidget(self.dialogs)
        new = QPushButton("Новый диалог")
        new.clicked.connect(self.new_dialog)
        top.addWidget(new)
        layout.addLayout(top)
        if damaged:
            layout.addWidget(QLabel("Архив 0.8.9 недоступен. Проверьте копию и контрольную сумму."))
        profile_label = QLabel("Исследовательский профиль · SkynetVS 30516bb · арифметика и строки",
                               objectName="minor")
        profile_label.setToolTip("C06, C15, C23, C24. Урок open-text — исследовательское определение.")
        layout.addWidget(profile_label)
        self.messages = QListWidget()
        self.messages.setAccessibleName("Сообщения")
        self.messages.setWordWrap(True)
        self.messages.setSpacing(5)
        self.messages.currentItemChanged.connect(self.show_details)
        layout.addWidget(self.messages, 3)
        self.toggle = QPushButton("Подробности выбранного ответа")
        self.toggle.setCheckable(True)
        layout.addWidget(self.toggle)
        self.tabs = QTabWidget()
        self.pages = []
        for title in ("Интерпретация", "Канонический вопрос", "Предпосылки", "Доказательство"):
            page = QPlainTextEdit()
            page.setReadOnly(True)
            page.setAccessibleName(title)
            self.tabs.addTab(page, title)
            self.pages.append(page)
        self.tabs.hide()
        self.toggle.toggled.connect(self.tabs.setVisible)
        layout.addWidget(self.tabs, 2)
        self.unsent_bar = QFrame(self)
        self.unsent_bar.setStyleSheet("QFrame {background:#27241a;border:1px solid #6e5928;border-radius:6px;padding:4px}")
        unsent_lay = QHBoxLayout(self.unsent_bar)
        unsent_lay.setContentsMargins(8, 4, 8, 4)
        self.unsent_label = QLabel("", self.unsent_bar)
        self.unsent_label.setTextFormat(Qt.PlainText)
        self.unsent_label.setWordWrap(True)
        self.btn_swap_unsent = QPushButton("Поменять с полем ввода", self.unsent_bar)
        self.btn_swap_unsent.clicked.connect(self.swap_unsent_draft)
        self.btn_discard_unsent = QPushButton("Убрать", self.unsent_bar)
        self.btn_discard_unsent.clicked.connect(self.discard_unsent_draft)
        unsent_lay.addWidget(self.unsent_label, 1)
        unsent_lay.addWidget(self.btn_swap_unsent)
        unsent_lay.addWidget(self.btn_discard_unsent)
        self.unsent_bar.hide()
        layout.addWidget(self.unsent_bar)
        self.input = QPlainTextEdit()
        self.input.setAccessibleName("Сообщение")
        self.input.setPlaceholderText("Введите вопрос о коде…")
        self.input.setMaximumHeight(92)
        layout.addWidget(self.input)
        bottom = QHBoxLayout()
        self.status = QLabel("Готов к вопросу", objectName="minor")
        bottom.addWidget(self.status, 1)
        self.cancel = QPushButton("Отменить")
        self.cancel.clicked.connect(self.cancel_request)
        self.cancel.setEnabled(False)
        bottom.addWidget(self.cancel)
        self.send = QPushButton("Отправить", objectName="primary")
        self.send.clicked.connect(self.submit)
        bottom.addWidget(self.send)
        layout.addLayout(bottom)
        self.shortcut = QShortcut(QKeySequence("Ctrl+Return"), self)
        self.shortcut.activated.connect(self.submit)
        self.dialogs.model().rowsAboutToBeRemoved.connect(self._on_rows_removed)
        self.dialogs.currentIndexChanged.connect(self.select_dialog)
        self._load_dialogs()
        self.input.setFocus()

    def _on_rows_removed(self, _parent, first, last):
        if self._reloading_dialogs:
            return
        for row in range(first, last + 1):
            ident = self.dialogs.itemData(row)
            if isinstance(ident, int) and ident >= 0:
                self._session.drop(ident)

    def _load_dialogs(self):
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
        if self.dialogs.count() > len(self.archive):
            target = self.dialogs.count() - 1
            if self._session.current_dialog_id is not None:
                idx = self.dialogs.findData(self._session.current_dialog_id)
                if idx >= 0:
                    target = idx
            self.dialogs.setCurrentIndex(target)
            self.select_dialog()
        else:
            self.new_dialog()

    def _refresh_unsent_bar(self):
        if self.unsent_texts and not self.archived():
            self.unsent_label.setText(format_unsent_preview(self.unsent_texts))
            self.unsent_label.setToolTip(self.unsent_texts[0])
            self.unsent_bar.show()
        else:
            self.unsent_label.clear()
            self.unsent_label.setToolTip("")
            self.unsent_bar.hide()

    def _preserve_failed_text(self, failed_text: str):
        new_input, new_unsent = merge_unsent(self.input.toPlainText(), failed_text, self.unsent_texts)
        self.unsent_texts = new_unsent
        if new_input != self.input.toPlainText():
            self.input.setPlainText(new_input)
            self.input.moveCursor(QTextCursor.End)
        self._refresh_unsent_bar()

    def swap_unsent_draft(self):
        if not self.unsent_texts or self.archived():
            return
        new_input, new_unsent = swap_unsent(self.input.toPlainText(), self.unsent_texts)
        self.unsent_texts = new_unsent
        self.input.setPlainText(new_input)
        self.input.moveCursor(QTextCursor.End)
        self._refresh_unsent_bar()
        self.input.setFocus()

    def discard_unsent_draft(self):
        if not self.unsent_texts:
            return
        self.unsent_texts = self.unsent_texts[1:]
        self._refresh_unsent_bar()

    def save_session_state(self):
        if self.dialog.isValid():
            ident = self.dialog.data(Qt.UserRole)
            if isinstance(ident, int) and ident not in self.archive:
                self._session.save(ident, self.input.toPlainText(), self.pending, self.unsent_texts)
            if isinstance(ident, int):
                self._session.current_dialog_id = ident

    def new_dialog(self):
        now = datetime.now().strftime("%d.%m %H:%M")
        try:
            with self.db:
                ident = self.db.execute("INSERT INTO dialogs(created) VALUES (?)", (now,)).lastrowid
        except sqlite3.Error as error:
            self.status.setText("Не удалось создать диалог: " + str(error))
            return
        self._session.drop(ident)
        self.dialogs.addItem(f"Диалог {ident} · {now}", ident)
        self.dialogs.setCurrentIndex(self.dialogs.count()-1)
        self.input.setFocus()

    def select_dialog(self):
        model = self.dialogs.model()
        current = model.index(self.dialogs.currentIndex(), 0)
        if self.dialog.isValid() and self.dialog == current:
            return
        self.stop_worker()
        # Keep the question even with an empty draft. Removing this row invalidates both.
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
        self.busy(False)
        if not current.isValid():
            return
        cur_id = self.dialogs.currentData()
        if isinstance(cur_id, int):
            self._session.current_dialog_id = cur_id
        if self.archived():
            for key, question, reply, state, answer, public in self.archive[cur_id][1]:
                body = "Вы\n"+question+("" if reply is None else "\nУточнение\n"+reply)
                item = QListWidgetItem(body+"\n\nАрхив Core 0.53 · "+state+"\n"+answer)
                item.setData(Qt.UserRole,(key,public))
                self.messages.addItem(item)
            self.messages.setCurrentRow(self.messages.count()-1)
            return
        for row in self.db.execute("SELECT id,question,reply,answer FROM turns WHERE dialog=? ORDER BY id",
                                   (cur_id,)):
            self.add_message(*row)

    def add_message(self, ident, question, reply, answer):
        item = QListWidgetItem("Вы\n" + (question if reply is None else reply) + "\n\nCore 0.53\n" + answer)
        item.setData(Qt.UserRole, ident)
        self.messages.addItem(item)
        self.messages.setCurrentItem(item)
        self.messages.scrollToBottom()

    def show_details(self, item, previous=None):
        values = [None] * 4
        if item and self.archived():
            key, public = item.data(Qt.UserRole)
            values = [f"Архив 0.8.9 · сообщение {key}. Ответ не проверялся повторно.",None,None,public]
        elif item:
            row = self.db.execute("SELECT diagnostic FROM turns WHERE id=?", (item.data(Qt.UserRole),)).fetchone()
            values = saved_core_details(row[0]) if row else [None] * 4
        for page, value in zip(self.pages, values):
            page.setPlainText(value if isinstance(value, str) else
                              "—" if value is None else json.dumps(value, ensure_ascii=False, indent=2))

    def remember(self, dialog_id, question, reply, state, answer, record):
        if self.archived() or self.dialogs.currentData() != dialog_id:
            raise ValueError("read-only archive")
        try:
            with self.db:
                row = self.db.execute("INSERT INTO turns(dialog,version,implementation,snapshot,question,"
                                      "reply,state,answer,diagnostic) VALUES (?,?,?,?,?,?,?,?,?)",
                                      (dialog_id, VERSION, IMPLEMENTATION, SNAPSHOT, question,
                                       reply, state, answer, json.dumps(record, ensure_ascii=False)))
            self.add_message(row.lastrowid, question, reply, answer)
            return True
        except sqlite3.Error as error:
            QMessageBox.warning(self, "История", f"{answer}\n\nНе удалось сохранить ответ: {error}")
            return False

    def archived(self):
        return self.dialogs.currentData() in self.archive

    def busy(self, active):
        writable = self.dialogs.currentIndex() >= 0 and not self.archived()
        self.input.setEnabled(writable)
        self.send.setEnabled(not active and writable)
        self.cancel.setEnabled(active or self.pending is not None)
        self.dialogs.setEnabled(not active)
        self.status.setText("Архив только для чтения. Ответы не проверялись повторно." if self.archived() else
                            "Core обрабатывает вопрос…" if active else
                            "Ожидается ответ на уточнение" if self.pending else "Готов к вопросу")

    def _matches_active(self, process, req_id=None):
        if not self.active or self.active[0] is not process:
            return False
        meta = self.active[5]
        if req_id is not None and meta["req_id"] != req_id:
            return False
        return meta["profile"] == self.profile_path and meta["dialog_id"] == self.dialogs.currentData()

    def submit(self):
        text = self.input.toPlainText()
        if self.active or not self.dialog.isValid() or self.archived():
            return
        err = validate_message(text)
        if err is not None:
            if err:
                self.status.setText(err)
            return
        question, reply = (self.pending, text) if self.pending is not None else (text, None)
        self._req_seq += 1
        req_id = self._req_seq
        dialog_id = self.dialogs.currentData()
        revision = self.input.document().revision()
        box = [None]

        def on_started():
            proc = box[0]
            if self._matches_active(proc, req_id):
                if not feed_core_payload(proc, payload):
                    self.abort(proc, "Не удалось передать запрос Core.", req_id=req_id)

        def on_finished(code, status):
            self.complete(box[0], code, status, req_id=req_id)

        def on_error(_error):
            self.abort(box[0], "Ошибка отправки запроса Core.", req_id=req_id)

        def on_timeout():
            self.abort(box[0], "Время ожидания Core истекло.", req_id=req_id)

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
        except (OSError, ValueError) as error:
            self.status.setText("Ошибка отправки: " + str(error))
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
        self.busy(True)
        try:
            launch()
        except OSError:
            self.abort(process, "Не удалось запустить Core.", req_id=req_id)

    def complete(self, process, code, status=QProcess.NormalExit, req_id=None):
        if not self._matches_active(process, req_id):
            return
        _, folder, question, reply, revision, meta = self.active
        self.active = None
        meta["timer"].stop()
        out = bytes(process.readAllStandardOutput())
        try:
            if status != QProcess.NormalExit or code:
                raise ValueError("Core завершился с ошибкой.")
            record, state, answer, pending = verify_core_record(out, question, reply)
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
            self._preserve_failed_text(meta["sent_text"])
            self.busy(False)
            self.status.setText("Ошибка отправки: " + str(error))
        else:
            if self.remember(meta["dialog_id"], question, reply, state, answer, record):
                self.pending = question if pending else None
                if self.input.document().revision() == revision:
                    self.input.clear()
                self.busy(False)
            else:
                self._preserve_failed_text(meta["sent_text"])
                self.busy(False)
                self.status.setText("Ответ получен, но запись в историю не состоялась. Текст сохранён.")
        self.save_session_state()
        folder.cleanup()
        process.deleteLater()
        self.input.setFocus()

    def abort(self, process, answer, req_id=None):
        if not self.active or self.active[0] is not process:
            return
        meta = self.active[5]
        if req_id is not None and meta["req_id"] != req_id:
            return
        folder = self.active[1]
        self.active = None
        meta["timer"].stop()
        # Ignore finished/error signals from the cancelled generation before terminating it.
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
        self.busy(False)
        self.status.setText(answer)

    def stop_worker(self):
        if self.active:
            self.abort(self.active[0], "Запрос отменён.")

    def cancel_request(self):
        if self.active:
            self.stop_worker()
        else:
            self.pending = None
            self.save_session_state()
            self.busy(False)

    def reject(self):
        self.stop_worker()
        self.save_session_state()
        super().reject()

    def closeEvent(self, event):
        self.stop_worker()
        self.save_session_state()
        super().closeEvent(event)
