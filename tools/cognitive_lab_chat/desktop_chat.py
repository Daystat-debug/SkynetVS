"""Qt chat for the isolated Lab Desktop. No imports from the assistant's command path."""
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from datetime import datetime

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton,
                               QTabWidget, QVBoxLayout)

VERSION = "0.53"
IMPLEMENTATION = "ce802a464bc41929b9256efd7c18ab61a9383c1c"
SNAPSHOT = "30516bb093f3775066a381fbace5c5a6544d65f7"
TIMEOUT_MS = 30000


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
    def __init__(self, parent, profile, stand):
        super().__init__(parent)
        self.stand = stand
        self.pending = self.active = None
        store = profile / "cognitive-lab-chat"
        store.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(store / "history.sqlite3")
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
        for ident, created in self.db.execute("SELECT id, created FROM dialogs ORDER BY id"):
            self.dialogs.addItem(f"Диалог {ident} · {created}", ident)
        if self.dialogs.count():
            self.dialogs.setCurrentIndex(self.dialogs.count()-1)
        else:
            self.new_dialog()
        self.input.setFocus()

    def new_dialog(self):
        self.cancel_request()
        now = datetime.now().strftime("%d.%m %H:%M")
        with self.db:
            ident = self.db.execute("INSERT INTO dialogs(created) VALUES (?)", (now,)).lastrowid
        self.dialogs.addItem(f"Диалог {ident} · {now}", ident)
        self.dialogs.setCurrentIndex(self.dialogs.count()-1)
        self.input.setFocus()

    def select_dialog(self):
        self.cancel_request()
        self.messages.clear()
        self.input.clear()
        self.status.setText("Готов к вопросу")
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
        if item:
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
        try:
            with self.db:
                row = self.db.execute("INSERT INTO turns(dialog,version,implementation,snapshot,question,"
                                      "reply,state,answer,diagnostic) VALUES (?,?,?,?,?,?,?,?,?)",
                                      (self.dialogs.currentData(), VERSION, IMPLEMENTATION, SNAPSHOT, question,
                                       reply, state, answer, json.dumps(record, ensure_ascii=False)))
            self.add_message(row.lastrowid, question, reply, answer)
        except sqlite3.Error as error:
            QMessageBox.warning(self, "История", f"{answer}\n\nНе удалось сохранить ответ: {error}")

    def busy(self, active):
        self.send.setEnabled(not active)
        self.cancel.setEnabled(active or self.pending is not None)
        self.dialogs.setEnabled(not active)
        self.status.setText("Core обрабатывает вопрос…" if active else
                            "Ожидается ответ на уточнение" if self.pending else "Готов к вопросу")

    def submit(self):
        text = self.input.toPlainText()
        if self.active or not text.strip():
            return
        if len(text) > 8000 or "\0" in text:
            self.status.setText("Допустимо до 8000 символов без нулевого символа.")
            return
        question, reply = (self.pending, text) if self.pending is not None else (text, None)
        self.input.clear()
        self.pending = None
        process = QProcess(self)
        try:
            python = (self.stand / "runtime/python.txt").read_text(encoding="utf8")
            folder = tempfile.TemporaryDirectory(dir=self.stand / "tmp")
        except OSError as error:
            self.remember(question, reply, "technical_error", "Техническая ошибка. " + str(error),
                          {"error": str(error)})
            self.busy(False)
            return
        self.active = process, folder, question, reply
        self.busy(True)
        env = QProcessEnvironment.systemEnvironment()
        for name in ("TMP", "TEMP", "TMPDIR"):
            env.insert(name, folder.name)
        process.setProcessEnvironment(env)
        process.setWorkingDirectory(str(self.stand / "runtime"))
        payload = json.dumps(dict(question=question, reply=reply), ensure_ascii=False).encode()

        def feed():
            if self.active and self.active[0] is process:
                process.write(payload)
                process.closeWriteChannel()

        process.started.connect(feed)
        process.finished.connect(lambda code, status: self.complete(process, code))
        process.errorOccurred.connect(lambda error: self.complete(process, -1) if
                                      error == QProcess.FailedToStart else None)
        timer = QTimer(process)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self.abort(process, "timeout", "Время ожидания Core истекло."))
        timer.start(TIMEOUT_MS)
        process.start(python,
                      ["-I", "-S", "-B", "-X", "utf8", str(self.stand / "runtime/worker.py")])

    def complete(self, process, code):
        if not self.active or self.active[0] is not process:
            return
        _, folder, question, reply = self.active
        self.active = None
        out = bytes(process.readAllStandardOutput())
        err = bytes(process.readAllStandardError()).decode("utf8", "replace")
        try:
            if code:
                raise ValueError(err.strip() or process.errorString())
            record = json.loads(out)
            if (record["mode"] != "independent" or record["reading"]["question"] != question or
                    record["reading"]["reply"] != reply):
                raise ValueError("Несовпадение ответа и запроса")
            state, answer = describe(record)
            if state == "missing" and not record["reading"].get("clarification"):
                self.pending = question
            elif state == "missing":
                answer += " Укажите оставшееся условие в полном вопросе."
        except (ValueError, KeyError, TypeError) as error:
            state, answer = "technical_error", "Техническая ошибка. " + str(error)
            record = dict(error=str(error), exit_code=code, stderr=err, stdout=out.decode("utf8", "replace"))
        folder.cleanup()
        process.deleteLater()
        self.remember(question, reply, state, answer, record)
        self.busy(False)
        self.input.setFocus()

    def abort(self, process, state, answer):
        if not self.active or self.active[0] is not process:
            return
        _, folder, question, reply = self.active
        self.active = self.pending = None
        # Ignore finished/error signals from the cancelled generation before terminating it.
        process.kill()
        process.waitForFinished(2000)
        folder.cleanup()
        process.deleteLater()
        self.remember(question, reply, state, answer, dict(state=state, detail=answer))
        self.busy(False)

    def cancel_request(self):
        self.pending = None
        if self.active:
            self.abort(self.active[0], "cancelled", "Запрос отменён.")
        else:
            self.busy(False)

    def reject(self):
        self.cancel_request()
        super().reject()

    def closeEvent(self, event):
        self.cancel_request()
        super().closeEvent(event)
