"""Windows desktop shell. The Qt thread owns all widgets and the notification icon."""
import ctypes
import json
import os
import subprocess
import threading
import time
import traceback

from PySide6.QtCore import Qt, QTimer, QSize
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QMenu,
                               QPushButton, QSystemTrayIcon, QVBoxLayout, QWidget)

from modules.desktop_session import Session
from modules.desktop_release import VERSION
from modules.desktop_update_panel import UpdatePanel


from modules import desktop_home
from modules.desktop_style import app_icon, STYLE


class Window(QWidget):
    def __init__(self, paths, instance, validate, qa=False, update_lab=False, link=None):
        super().__init__()
        self.paths, self.instance = paths, instance
        self.session = Session(paths)
        self.link = link
        self.qa = qa
        if qa:
            for name in ("desktop-qa-step", "desktop-qa-ack"):
                (paths.profile/name).unlink(missing_ok=True)
        self.qa_step = 0
        self.snapshot = None
        self.setWindowTitle("SkynetVS Desktop")
        self.setWindowIcon(app_icon())
        desktop_home.build(self)
        self.updates = UpdatePanel(paths, update_lab, link)
        from modules.desktop_voice_dialog import VoiceDialog
        from modules.desktop_recording import Recorder
        self.recorder = Recorder(self)
        self.session.record_command = self.recorder.execute_voice
        self.voice_dialog = VoiceDialog(self)

        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip("SkynetVS Desktop")
        self.menu = QMenu()
        self.menu.addAction("Раскрыть", self.reveal)
        self.stop_record = self.menu.addAction("Остановить запись", self.recorder.stop)
        self.stop_record.setEnabled(False)
        self.menu.addAction("Выйти", lambda: self.exit_app(reason="tray_exit"))
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.activated)
        self.tray.show()
        ctypes.windll.user32.SetPropW(int(self.winId()), instance.key, 1)
        self.worker = threading.Thread(target=self.run_runtime, args=(validate,), name="SkynetVS-runtime")
        self.worker.start()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_view)
        self.timer.start(100)

    def run_runtime(self, validate):
        try:
            validate()
            from main import main
            main(desktop=self.session)
        except BaseException as error:
            self.session.error("Ошибка запуска или работы", traceback.format_exc())
            self.session.result = str(error)

    def open_settings(self):
        if not self.voice_dialog.isVisible():
            self.voice_dialog.show()
        self.voice_dialog.raise_()
        self.voice_dialog.activateWindow()

    def open_chat(self):
        from modules.desktop_chat import Chat
        if not hasattr(self, "chat"):
            self.chat = Chat(self, self.paths.profile, self.paths.resources / "cognitive")
        self.chat.showNormal()
        self.chat.raise_()
        self.chat.activateWindow()
        self.chat.input.setFocus()

    def open_logs(self):
        folder = self.paths.data / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        name = "desktop-errors.log" if self.session.problem else "runtime.jsonl"
        path = folder / name
        if path.is_file():
            try:
                editor = os.path.join(os.environ["SystemRoot"], "System32", "notepad.exe")
                subprocess.Popen([editor, str(path)])
                return
            except OSError:
                pass
        os.startfile(str(folder))

    def reveal(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()
        ctypes.windll.user32.SetForegroundWindow(int(self.winId()))

    def activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.reveal()

    def closeEvent(self, event):
        event.ignore()
        if hasattr(self, "chat"):
            self.chat.close()
        if not self.tray.isSystemTrayAvailable():
            self.exit_app(reason="close_without_tray")
            return
        if self.voice_dialog.isVisible() and not self.voice_dialog.close():
            return
        self.hide()
        marker = self.paths.profile / ".tray-notice-shown"
        if not marker.exists():
            self.tray.showMessage("SkynetVS", "Ассистент продолжает работать в трее.",
                                  QSystemTrayIcon.MessageIcon.Information, 3500)
            marker.touch()

    def shutdown_event(self, reason):
        # Keep the initiating reason after the manager disposes of its worker link.
        try:
            with (self.paths.data / "logs/desktop-lifecycle.jsonl").open("a", encoding="utf8") as f:
                f.write(json.dumps(dict(pid=os.getpid(), time=time.time(), reason=reason)) + "\n")
        except OSError:
            pass

    def exit_app(self, *, reason, handoff=False):
        if self.session.stopping.is_set():
            return
        if hasattr(self, "chat"):
            self.chat.close()
        if self.recorder.proc:
            self.recorder.stop()
        self.shutdown_event(reason)
        if self.link:
            (self.link.path/("handoff" if handoff else "closing")).touch()
        self.updates.client.stop()
        self.session.stop()
        self.pause.setEnabled(False)
        self.update_view()

    def update_view(self):
        s = self.session
        if self.instance.poll() and not s.stopping.is_set():
            self.reveal()
        alive = self.worker.is_alive()
        if not alive and (s.stopping.is_set() or not s.problem):
            self.updates.client.stop()
            if ((self.updates.worker and self.updates.worker.is_alive()) or
                    (self.voice_dialog.job and self.voice_dialog.job.is_alive())):
                return
            if self.recorder.proc:
                self.recorder.stop()
                return
            self.tray.hide()
            QApplication.quit()
            return
        state = s.state()
        if self.link and not s.stopping.is_set():
            reason = self.link.stop_reason()
            if reason:
                self.exit_app(reason=reason, handoff=True)
                return
            if s.problem:
                if not (self.link.path/"failed").exists():
                    (self.link.path/"failed").touch()
            elif state in ("Готов к команде", "Прослушивание приостановлено"):
                self.link.ready()
            self.updates.poll_link()
        desktop_home.refresh(self,state)
        self.pause.setText("Возобновить" if s.paused else "Приостановить")
        self.pause.setEnabled(alive and s.loop_ready and not s.problem and not s.stopping.is_set())
        if self.qa:
            self.probe(state)

    def probe(self, state):
        # Explicit lab profile only. The driver can select fixed inputs, never arbitrary commands.
        s = self.session
        row = dict(state=state, command=s.command, result=s.result, visible=self.isVisible(),
                   paused=s.paused, console_attached=bool(ctypes.windll.kernel32.GetConsoleWindow()),
                   active_input=bool(s.stt and s.stt.get_lifecycle_telemetry().stream_active))
        # Delivery probes need the state only. Keep recording locations out of QA traces.
        if row["result"].startswith(("Запись сохранена:", "Ошибка записи:", "Ошибка сохранения")):
            row["result"] = row["result"].split(":", 1)[0]
        decoder = s.stt.desktop_decoder if s.stt else None
        row["large_stt"] = decoder.state if decoder else "off"
        row["large_model_id"] = decoder.model_id if decoder else None
        row["model_choice"] = bool(s.stt and s.stt.desktop_large_enabled)
        row["input_name"] = s.stt.input_name if s.stt else ""
        if row != self.snapshot:
            with (self.paths.profile/"desktop-qa.jsonl").open("a", encoding="utf8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            self.snapshot = row
        trigger = self.paths.profile / "desktop-qa-step"
        if not s.emit or not trigger.exists():
            return
        step = trigger.read_text(encoding="ascii").strip()
        if step != str(self.qa_step + 1):
            return
        phrases = ("скайнет привет", "скайнет напомни через двадцать минут проверить озвучку",
                   "скайнет открой блокнот", "скайнет покажи напоминания")
        if self.qa_step < len(phrases):
            s.emit({"type": "phrase", "text": phrases[self.qa_step]})
            self.qa_step += 1
            (self.paths.profile/"desktop-qa-ack").write_text(step, encoding="ascii")


def run(paths, instance, validate, qa, update_lab=False, link=None):
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SkynetVS.Desktop.Lab")
    app = QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    app.setWindowIcon(app_icon())
    app.setQuitOnLastWindowClosed(False)
    window = Window(paths, instance, validate, qa, update_lab, link)
    window.show()
    app.aboutToQuit.connect(lambda: window.shutdown_event("qt_about_to_quit"))
    app.exec()
    window.session.stop()
    window.worker.join()
    window.updates.client.stop()
    if window.updates.worker:
        window.updates.worker.join()
    # Destroy native GUI objects while Python, Qt plugins and the GUI-thread COM
    # apartment are still live. PySide's atexit hook otherwise runs during Py_FinalizeEx.
    window.timer.stop()
    window.tray.hide()
    window.tray.setContextMenu(None)
    from shiboken6 import delete
    delete(window.menu)
    delete(window)
    app.shutdown()
