"""F05. Real QProcess pipes, synthetic replies and a disposable chat database."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent, QProcess
from skynet import chat
from skynet.profile import check


WORKER = """
import json, os, sys
data = json.load(sys.stdin)
if data["reply"] == "private-error":
    sys.exit(3)
waiting = data["reply"] is None and data["question"].startswith("ask-")
reading = dict(data, state="missing" if waiting else "unsupported", prompt="?")
print(json.dumps(dict(mode="independent", reading=reading, proof=dict(pid=os.getpid()))))
"""


class Child(QProcess):
    def start(self, program, args):
        super().start(sys.executable, [*args[:-1], "-c", WORKER])


def dispose(view):
    view.close()
    view.db.close()
    # processEvents can return with the last worker's deleteLater still queued.
    # Release its signal callbacks while the Python owner is still in scope.
    for worker in view.findChildren(QProcess):
        QCoreApplication.sendPostedEvents(worker, QEvent.DeferredDelete)
    view.deleteLater()
    QCoreApplication.sendPostedEvents(view, QEvent.DeferredDelete)


def exercise(app, stand):
    with tempfile.TemporaryDirectory(dir=stand) as folder, patch.object(chat, "QProcess", Child):
        path = Path(folder)
        view = chat.Chat(None, path, path)
        try:
            view.show()
            return scenarios(app, view, path)
        finally:
            dispose(view)


def scenarios(app, view, path):
    result = {}
    select = view.dialogs.setCurrentIndex
    draft = view.input.setPlainText

    def send(text=None, *, failure=False):
        if text is not None:
            draft(text)
        count = view.db.execute("SELECT COUNT(*) FROM turns").fetchone()[0]
        view.send.click()
        deadline = time.monotonic() + 6
        while view.active and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.005)
        check(not view.active and view.db.execute("SELECT COUNT(*) FROM turns").fetchone()[0]
              == count + int(not failure), "chat completion")
        if not failure:
            ident, raw = view.db.execute("SELECT dialog,diagnostic FROM turns ORDER BY id DESC LIMIT 1").fetchone()
            reply = json.loads(raw)
            check(ident == view.dialogs.currentData() and reply["proof"]["pid"] != os.getpid(), "chat recipient")
            reading = reply["reading"]
            return [reading["question"], reading["reply"]]

    def waiting(question, text):
        return (view.pending == question and view.input.toPlainText() == text
                and view.cancel.isEnabled() == (question is not None)
                and (question is None or view.status.text() == "Ожидается ответ на уточнение"))

    view.new_dialog()
    select(0)
    send("ask-A")
    draft("answer-A")
    select(1)
    result["other_empty"] = waiting(None, "")
    send("ask-B")
    draft("answer-B")
    select(0)
    result["existing"] = waiting("ask-A", "answer-A")
    result["first_reply"] = send()
    result["completed"] = waiting(None, "")
    select(1)
    result["independent"] = waiting("ask-B", "answer-B")
    result["second_reply"] = send()

    send("ask-C")
    draft("answer-C")
    view.new_dialog()
    result["new_empty"] = waiting(None, "")
    select(1)
    result["after_new"] = waiting("ask-C", "answer-C")
    result["new_reply"] = send()
    send("ask-close")
    draft("answer-close")
    view.close()
    view.showNormal()
    result["reopened"] = view.isVisible() and waiting("ask-close", "answer-close")
    result["after_close"] = send()

    send("ask-cancel")
    draft("private-cancel")
    view.cancel.click()
    select(0)
    select(1)
    result["cancelled"] = waiting(None, "private-cancel")
    result["after_cancel"] = send("standalone")

    send("ask-D")
    send("private-error", failure=True)
    select(0)
    select(1)
    result["failed_draft"] = waiting("ask-D", "private-error")
    result["retry"] = send("answer-D")

    select(2)
    send("ask-E")
    draft("private-E")
    removed = view.dialogs.currentData()
    select(0)
    view.dialogs.removeItem(2)
    with view.db:
        view.db.execute("DELETE FROM turns WHERE dialog=?", (removed,))
        view.db.execute("DELETE FROM dialogs WHERE id=?", (removed,))
    view.new_dialog()
    result["reused_id"] = view.dialogs.currentData() == removed and waiting(None, "")
    send("ask-F")
    select(0)
    select(2)
    result["empty_draft"] = waiting("ask-F", "")
    draft("private-F")
    view.close()
    result["memory_only"] = all(b"private-" not in f.read_bytes() for f in path.rglob("*") if f.is_file())
    fresh = chat.Chat(None, path, path)
    try:
        result["fresh"] = fresh.pending is None and not fresh.input.toPlainText()
    finally:
        dispose(fresh)
    return result


def verify(result):
    expected = {"first_reply": ["ask-A", "answer-A"], "second_reply": ["ask-B", "answer-B"],
                "new_reply": ["ask-C", "answer-C"], "after_close": ["ask-close", "answer-close"],
                "after_cancel": ["standalone", None], "retry": ["ask-D", "answer-D"]}
    for key in ("other_empty", "existing", "completed", "independent", "new_empty", "after_new",
                "reopened", "cancelled", "failed_draft", "reused_id", "empty_draft", "memory_only", "fresh"):
        expected[key] = True
    check(result == expected, "per-dialog clarification")
