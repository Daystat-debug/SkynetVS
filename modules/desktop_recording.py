"""Local-only recording. The GUI thread owns the single capture process and its indicator."""
import ctypes
import json
import os
import shutil
import sys
import tempfile
import time
from concurrent.futures import Future
from modules.action_error import ActionExecutionError
from modules.recording_intents import RECORDING_MODES
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtCore import QProcess, Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QVBoxLayout, QWidget)
from modules.desktop_slots import bounded, write_json
from modules.desktop_style import ChevronCombo


@dataclass(frozen=True)
class Options:
    folder: str = ""
    video: int = 0
    audio: int = 128000
    microphone: bool = True
    system: bool = True

    def __post_init__(self):
        if (not isinstance(self.folder, str) or self.video not in (0, 1)
                or self.audio not in (96000, 128000, 192000)
                or any(type(v) is not bool for v in (self.microphone, self.system))):
            raise ValueError("Недопустимые параметры записи")


def read(profile):
    try:
        return Options(**json.loads(bounded(profile/"recording.json", 32768)))
    except FileNotFoundError:
        return Options()


def local_folder(path):
    resolved = path.resolve(strict=True)
    if not resolved.is_dir() or ctypes.windll.kernel32.GetDriveTypeW(resolved.anchor) not in (2, 3, 6):
        raise ValueError("Выберите папку на локальном диске")
    return resolved


class RecordingTab(QWidget):
    def __init__(self, recorder):
        super().__init__()
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.folder = QLineEdit()
        self.folder.setPlaceholderText("Спрашивать после остановки")
        browse = QPushButton("Обзор…")
        browse.clicked.connect(self.browse)
        line = QHBoxLayout()
        line.addWidget(self.folder)
        line.addWidget(browse)
        form.addRow("Сохранять в", line)
        self.video = ChevronCombo()
        self.video.addItems(["До 720p · 15 кадров/с", "До 1080p · 30 кадров/с"])
        form.addRow("Видео", self.video)
        self.audio = ChevronCombo()
        for rate in (96, 128, 192):
            self.audio.addItem(f"AAC · {rate} кбит/с", rate*1000)
        form.addRow("Звук", self.audio)
        self.mic = QCheckBox("Системный микрофон")
        self.system = QCheckBox("Звук воспроизведения Windows")
        layout.addWidget(self.mic)
        layout.addWidget(self.system)
        for title, mode in (("Запустить запись экрана", "screen"), ("Запустить запись звука", "audio")):
            button = QPushButton(title)
            button.clicked.connect(lambda checked=False, m=mode: recorder.command(m))
            layout.addWidget(button)
        recovery = QPushButton("Открыть папку несохранённых записей")
        recovery.clicked.connect(recorder.open_drafts)
        layout.addWidget(recovery)
        layout.addStretch()

    def browse(self):
        path = QFileDialog.getExistingDirectory(self, "Папка записей", self.folder.text())
        if path:
            self.folder.setText(path)

    def set_options(self, v):
        self.folder.setText(v.folder)
        self.video.setCurrentIndex(v.video)
        self.audio.setCurrentIndex(self.audio.findData(v.audio))
        self.mic.setChecked(v.microphone)
        self.system.setChecked(v.system)

    def choice(self):
        return Options(self.folder.text().strip(), self.video.currentIndex(), self.audio.currentData(),
                       self.mic.isChecked(), self.system.isChecked())


class Recorder(QWidget):
    requested = Signal(str, object)
    START_TIMEOUT_MS = 10000
    STOP_TIMEOUT_MS = 5000

    def __init__(self, window):
        super().__init__(None, Qt.Tool | Qt.WindowStaysOnTopHint | Qt.CustomizeWindowHint | Qt.WindowTitleHint)
        self.setWindowTitle("Запись SkynetVS")
        self.window = window
        self.drafts = window.paths.profile/"Записи"
        self.proc = None
        self.voice_result = None
        icon = QPixmap(32, 32)
        icon.fill(Qt.transparent)
        painter = QPainter(icon)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor("#e54848"))
        painter.setPen(Qt.white)
        painter.drawEllipse(3, 3, 26, 26)
        painter.end()
        self.record_icon = QIcon(icon)
        self.setWindowIcon(self.record_icon)
        self.started = None
        self.finishing = False
        self.saving = False
        self.notice = QLabel()
        self.button = QPushButton("Остановить")
        self.button.clicked.connect(self.stop)
        row = QHBoxLayout(self)
        row.addWidget(self.notice)
        row.addWidget(self.button)
        self.requested.connect(self.command, Qt.QueuedConnection)
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.setTimerType(Qt.PreciseTimer)
        self.deadline.timeout.connect(self.timed_out)
        self.clock = QTimer(self)
        self.clock.setInterval(250)
        self.clock.timeout.connect(self.tick)

    def open_drafts(self):
        try:
            self.drafts.mkdir(exist_ok=True)
            os.startfile(self.drafts)
        except OSError as exc:
            self.report(str(exc))

    def report(self, text):
        self.window.session.result = text
        if not self.window.isVisible():
            self.window.tray.showMessage("Запись SkynetVS", text)

    def execute_voice(self, intent):
        # Called on the command thread. Qt owns all recorder and widget state.
        result = Future()
        self.requested.emit(RECORDING_MODES[intent], result)
        try:
            error = result.result(timeout=(self.START_TIMEOUT_MS + self.STOP_TIMEOUT_MS)/1000 + 2)
        except TimeoutError:
            result.cancel()
            error = "Не удалось подтвердить состояние записи."
        if error:
            raise ActionExecutionError(intent=intent, operation="recording", detail="not_confirmed",
                                       user_message=error)

    def complete_voice(self, error=None):
        result, self.voice_result = self.voice_result, None
        if result is not None:
            result.set_result(error)

    def command(self, mode, result=None):
        if result is not None and not result.set_running_or_notify_cancel():
            return
        if self.window.session.stopping.is_set() or self.saving:
            if result is not None:
                self.report("Управление записью сейчас недоступно.")
                result.set_result("Управление записью сейчас недоступно.")
            return
        if mode == "stop":
            if result is not None:
                if not self.proc or self.finishing:
                    message = "Запись уже завершается." if self.proc else "Активной записи нет."
                    self.report(message)
                    result.set_result(message)
                    return
                self.complete_voice("Запуск записи прерван.")
                self.voice_result = result
            self.stop()
            return
        if self.proc:
            message = "Уже идёт запись" if self.started and not self.finishing else "Запись готовится или завершается"
            if result is not None:
                result.set_result(message)
            self.report(message)
            return
        self.voice_result = result
        try:
            options = read(self.window.paths.profile)
            if mode == "audio" and not (options.microphone or options.system):
                raise ValueError("Включите микрофон или системный звук в настройках записи")
            if options.folder:
                folder = local_folder(Path(options.folder))
            else:
                self.drafts.mkdir(exist_ok=True)
                folder = local_folder(self.drafts)
            if shutil.disk_usage(folder).free < 128*1024**2:
                raise ValueError("Для начала записи требуется 128 МиБ свободного места")
            suffix = ".mp4" if mode == "screen" else ".m4a"
            self.path = folder/(datetime.now().strftime("SkynetVS-%Y%m%d-%H%M%S-")+uuid4().hex[:8]+suffix)
            self.ask = not options.folder
            helper = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))/"recorder.exe"
            self.proc = QProcess(self)
            self.proc.setProgram(str(helper))
            self.proc.setArguments([str(self.path), str(int(mode == "screen")), str(int(options.microphone)),
                                    str(int(options.system)), str(options.video), str(options.audio)])
            self.proc.readyReadStandardOutput.connect(self.ready)
            self.proc.finished.connect(self.finished)
            self.proc.errorOccurred.connect(self.error)
            self.timeout_error = ""
            self.finishing = False
            self.started = None
            self.button.setEnabled(True)
            self.notice.setText("Подготовка записи…")
            self.adjustSize()
            self.show()
            self.raise_()
            self.window.stop_record.setEnabled(True)
            self.deadline.start(self.START_TIMEOUT_MS)
            self.proc.start()
        except (OSError, ValueError, TypeError) as exc:
            self.complete_voice(str(exc) if isinstance(exc, ValueError) else "Не удалось начать запись.")
            self.report(str(exc))

    def ready(self):
        if (self.proc and not self.finishing and self.proc.canReadLine()
                and bytes(self.proc.readLine()).strip() == b"READY"):
            self.deadline.stop()
            self.started = time.monotonic()
            self.window.tray.setIcon(self.record_icon)
            self.tick()
            self.clock.start()
            self.complete_voice()

    def tick(self):
        if self.started is None or self.finishing:
            return
        elapsed = int(time.monotonic()-self.started)
        text = f"●  Запись  {elapsed//3600:02}:{elapsed//60%60:02}:{elapsed%60:02}"
        self.notice.setText(text)
        self.window.tray.setToolTip(text)

    def stop(self):
        if self.proc and not self.finishing:
            self.finishing = True
            self.notice.setText("Завершение записи…")
            self.button.setEnabled(False)
            self.deadline.start(self.STOP_TIMEOUT_MS)
            self.proc.closeWriteChannel()
        elif not self.proc:
            self.report("Активной записи нет")

    def timed_out(self):
        if not self.proc:
            return
        if not self.finishing:
            self.timeout_error = "Модуль захвата не подтвердил запуск вовремя."
            self.stop()
            return
        if not self.timeout_error:
            self.timeout_error = "Модуль захвата не завершил запись вовремя."
        self.timeout_error += " Процесс остановлен принудительно."
        self.proc.kill()

    def closeEvent(self, event):
        if self.proc:
            self.stop()
            event.ignore()
        else:
            event.accept()

    def error(self, code):
        if code == QProcess.FailedToStart:
            self.finished(1)

    def finished(self, code, *_):
        proc, self.proc = self.proc, None
        if not proc:
            return
        self.deadline.stop()
        detail = self.timeout_error or bytes(proc.readAllStandardError()).decode("ascii", "replace").strip()
        proc.deleteLater()
        self.clock.stop()
        self.hide()
        self.window.stop_record.setEnabled(False)
        self.window.tray.setIcon(self.window.windowIcon())
        self.window.tray.setToolTip("SkynetVS Desktop")
        if self.timeout_error or code or not self.path.is_file() or not self.path.stat().st_size:
            retained = f" · Материал: {self.path}" if self.path.is_file() and self.path.stat().st_size else ""
            self.complete_voice(self.timeout_error or "Ошибка модуля записи.")
            self.report("Ошибка записи: "+(detail or "модуль захвата недоступен")+retained)
            return
        # Finalization is confirmed and the local file already exists, even if Save As is canceled.
        self.complete_voice(None if self.started is not None else "Запуск записи прерван.")
        if self.ask and not self.window.session.stopping.is_set():
            self.saving = True
            try:
                self.choose_destination()
            except (OSError, ValueError) as exc:
                self.report(f"Ошибка сохранения ({exc}). Исходная запись: {self.path}")
                return
            finally:
                self.saving = False
        self.report(f"Запись сохранена: {self.path}")

    def choose_destination(self):
        suffix = self.path.suffix
        name, _ = QFileDialog.getSaveFileName(self.window, "Сохранить как", self.path.name,
                                               f"{suffix[1:].upper()} (*{suffix})")
        if not name:
            return
        dest = Path(name)
        local_folder(dest.parent)
        if dest.resolve() == self.path.resolve():
            return
        if dest.drive.lower() == self.path.drive.lower():
            os.replace(self.path, dest)
        else:
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as out:
                temp = Path(out.name)
            try:
                shutil.copyfile(self.path, temp)
                os.replace(temp, dest)
                self.path.unlink()
            finally:
                temp.unlink(missing_ok=True)
        self.path = dest
