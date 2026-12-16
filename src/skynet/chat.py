"""Qt chat for the isolated Lab Desktop. No imports from the assistant's command path."""
import hashlib
import json
import sqlite3
import tempfile
from datetime import datetime

from PySide6.QtCore import QPersistentModelIndex, QProcess, QProcessEnvironment, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton,
                               QTabWidget, QVBoxLayout)

VERSION = "0.53"
IMPLEMENTATION = "ce802a464bc41929b9256efd7c18ab61a9383c1c"
SNAPSHOT = "30516bb093f3775066a381fbace5c5a6544d65f7"
TIMEOUT_MS = 30000
ARCHIVE = "chat-089.json"
DRAFT = Qt.UserRole + 1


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
    def __init__(self, parent, profile, runtime):
        super().__init__(parent)
        self.runtime = runtime
        self.pending = self.active = None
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
        self.dialogs.currentIndexChanged.connect(self.select_dialog)
        for ident, (created, _) in self.archive.items():
            self.dialogs.addItem(f"Архив 0.8.9 · {-ident} · {created}", ident)
        for ident, created in self.db.execute("SELECT id, created FROM dialogs ORDER BY id"):
            self.dialogs.addItem(f"Диалог {ident} · {created}", ident)
        if self.dialogs.count()>len(self.archive):
            self.dialogs.setCurrentIndex(self.dialogs.count()-1)
        else:
            self.new_dialog()
        self.input.setFocus()

    def new_dialog(self):
        now = datetime.now().strftime("%d.%m %H:%M")
        with self.db:
            ident = self.db.execute("INSERT INTO dialogs(created) VALUES (?)", (now,)).lastrowid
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
            model.setData(self.dialog, (self.input.toPlainText(), self.pending), DRAFT)
        self.dialog = QPersistentModelIndex(current)
        self.messages.clear()
        saved = current.data(DRAFT)
        text, self.pending = saved or ("", None)
        self.input.setPlainText(text)
        if saved:
            model.setData(current, None, DRAFT)
        self.input.moveCursor(QTextCursor.End)
        self.busy(False)
        if not current.isValid():
            return
        if self.archived():
            for key, question, reply, state, answer, public in self.archive[self.dialogs.currentData()][1]:
                body = "Вы\n"+question+("" if reply is None else "\nУточнение\n"+reply)
                item = QListWidgetItem(body+"\n\nАрхив Core 0.53 · "+state+"\n"+answer)
                item.setData(Qt.UserRole,(key,public))
                self.messages.addItem(item)
            self.messages.setCurrentRow(self.messages.count()-1)
            return
        for row in self.db.execute("SELECT id,question,reply,answer FROM turns WHERE dialog=? ORDER BY id",
                                   (self.dialogs.currentData(),)):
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
            raw, = self.db.execute("SELECT diagnostic FROM turns WHERE id=?", (item.data(Qt.UserRole),)).fetchone()
            record = json.loads(raw)
            proof = record.get("proof", {})
            cert = proof.get("certificate") or {}
            fact = cert.get("public", {}).get("application_fact", {})
            values = [record.get("reading"), proof.get("canonical"), fact.get("premises"),
                      proof or record]
        for page, value in zip(self.pages, values):
            page.setPlainText(value if isinstance(value, str) else
                              "—" if value is None else json.dumps(value, ensure_ascii=False, indent=2))

    def remember(self, question, reply, state, answer, record):
        if self.archived():
            raise ValueError("read-only archive")
        try:
            with self.db:
                row = self.db.execute("INSERT INTO turns(dialog,version,implementation,snapshot,question,"
                                      "reply,state,answer,diagnostic) VALUES (?,?,?,?,?,?,?,?,?)",
                                      (self.dialogs.currentData(), VERSION, IMPLEMENTATION, SNAPSHOT, question,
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

    def submit(self):
        text = self.input.toPlainText()
        if self.active or not self.dialog.isValid() or self.archived() or not text.strip():
            return
        if len(text) > 8000 or "\0" in text:
            self.status.setText("Допустимо до 8000 символов без нулевого символа.")
            return
        question, reply = (self.pending, text) if self.pending is not None else (text, None)
        try:
            folder = tempfile.TemporaryDirectory(prefix="SkynetVS-Core-")
        except OSError as error:
            self.status.setText("Ошибка отправки: " + str(error))
            return
        process = QProcess(self)
        self.active = process, folder, question, reply, self.input.document().revision()
        self.busy(True)
        env = QProcessEnvironment.systemEnvironment()
        for name in ("TMP", "TEMP", "TMPDIR"):
            env.insert(name, folder.name)
        process.setProcessEnvironment(env)
        process.setWorkingDirectory(str(self.runtime))
        payload = json.dumps(dict(question=question, reply=reply), ensure_ascii=False).encode()

        def feed():
            if self.active and self.active[0] is process:
                try:
                    if process.write(payload) == len(payload):
                        process.closeWriteChannel()
                        return
                except OSError:
                    pass
                self.abort(process, "Не удалось передать запрос Core.")

        process.started.connect(feed)
        process.finished.connect(lambda code, status: self.complete(process, code))
        process.errorOccurred.connect(lambda error: self.abort(process, "Ошибка отправки запроса Core."))
        timer = QTimer(process)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self.abort(process, "Время ожидания Core истекло."))
        timer.start(TIMEOUT_MS)
        try:
            process.start(str(self.runtime / "py/python.exe"),
                          ["-I", "-S", "-B", "-X", "utf8", str(self.runtime / "worker.py")])
        except OSError:
            self.abort(process, "Не удалось запустить Core.")

    def complete(self, process, code):
        if not self.active or self.active[0] is not process:
            return
        _, folder, question, reply, revision = self.active
        self.active = None
        out = bytes(process.readAllStandardOutput())
        try:
            if code:
                raise ValueError("Core завершился с ошибкой.")
            record = json.loads(out)
            if (record["mode"] != "independent" or record["reading"]["question"] != question or
                    record["reading"]["reply"] != reply):
                raise ValueError("Несовпадение ответа и запроса")
            state, answer = describe(record)
            if state == "technical_error":
                raise ValueError(answer)
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            self.busy(False)
            self.status.setText("Ошибка отправки: " + str(error))
        else:
            pending = state == "missing" and not record["reading"].get("clarification")
            if state == "missing" and not pending:
                answer += " Укажите оставшееся условие в полном вопросе."
            if self.remember(question, reply, state, answer, record):
                self.pending = question if pending else None
                if self.input.document().revision() == revision:
                    self.input.clear()
            self.busy(False)
        folder.cleanup()
        process.deleteLater()
        self.input.setFocus()

    def abort(self, process, answer):
        if not self.active or self.active[0] is not process:
            return
        folder = self.active[1]
        self.active = None
        # Ignore finished/error signals from the cancelled generation before terminating it.
        process.kill()
        process.waitForFinished(2000)
        folder.cleanup()
        process.deleteLater()
        self.busy(False)
        self.status.setText(answer)

    def stop_worker(self):
        if self.active:
            self.abort(self.active[0], "Запрос отменён.")

    def cancel_request(self):
        self.pending = None
        if self.active:
            self.stop_worker()
        else:
            self.busy(False)

    def reject(self):
        self.stop_worker()
        super().reject()

    def closeEvent(self, event):
        self.stop_worker()
        super().closeEvent(event)
