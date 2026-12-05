"""On-demand update controls. All network and archive I/O stays off the Qt thread."""
from pathlib import Path
import sys
import threading
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout, QPushButton, QLabel, QMessageBox, QProgressBar, QGridLayout

from modules.desktop_release import VERSION
from modules.desktop_updates import Client, Refused, numeric_version


class UpdatePanel(QWidget):
    completed = Signal(object, str)
    progressed = Signal(int, int)

    def __init__(self, paths, lab, link):
        super().__init__()
        self.client = Client("lab" if lab else "preview", paths.profile, Path(sys.executable).parent)
        self.link = link
        self.verified = self.downloading = None
        self.worker = None
        self.offered = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.setContentsMargins(0,18,0,0)
        layout.addWidget(QLabel("Обновления Lab",objectName="heading"))
        layout.addWidget(QLabel(f"Установленная версия · {VERSION}",objectName="minor"))
        buttons = QGridLayout()
        self.check_button = QPushButton("Проверить обновления")
        self.download_button = QPushButton("Скачать пакет")
        buttons.addWidget(self.check_button,0,0)
        buttons.addWidget(self.download_button,0,1)
        self.install_button = QPushButton("Установить обновление")
        self.rollback_button = QPushButton("Откатить обновление")
        buttons.addWidget(self.install_button,1,0)
        buttons.addWidget(self.rollback_button,1,1)
        self.install_button.hide()
        self.rollback_button.hide()
        self.install_button.clicked.connect(lambda: self.confirm(False))
        self.rollback_button.clicked.connect(lambda: self.confirm(True))

        layout.addLayout(buttons)
        self.message = QLabel("Тестовый канал обновлений" if lab else "")
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.PlainText)
        self.message.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.message)
        self.progress = QProgressBar()
        self.progress.hide()
        self.progressed.connect(self.show_bytes,Qt.QueuedConnection)
        layout.addWidget(self.progress)
        layout.addStretch()
        self.download_button.hide()
        self.check_button.clicked.connect(lambda: self.start(False))
        self.download_button.clicked.connect(lambda: self.start(True))
        self.completed.connect(self.finish, Qt.QueuedConnection)
        self.info = None

    def show_bytes(self, done, total):
        self.progress.setValue(done * 100 // total)
        self.message.setText(f"Получено {done:,} из {total:,} байт".replace(",", " "))

    def poll_link(self):
        from modules.desktop_slots import read_json
        # The supervisor writes this atomically only on startup and successful activation.
        stamp=(self.link.path/"info.json").stat().st_mtime_ns
        if self.info != stamp:
            info=read_json(self.link.path/"info.json")
            self.rollback_button.setVisible(info["rollback"])
            if info["notice"]:
                self.message.setText(info["notice"])
            self.info=stamp
        if self.link.waiting:
            message=self.link.receive()
            if message:
                self.progress.hide()
                self.message.setText(message)
                self.check_button.setEnabled(True)
                self.rollback_button.setEnabled(True)

    def confirm(self, rollback):
        if not self.link or self.link.waiting or (not rollback and not self.verified):
            return
        box=QMessageBox(self)
        box.setWindowTitle("Откат версии" if rollback else "Установка обновления")
        box.setText("Вернуться к предыдущей рабочей версии с этим профилем?" if rollback else
                    f"Установить версию {self.verified.version} и перезапустить SkynetVS с этим профилем?")
        accept=box.addButton("Откатить" if rollback else "Установить", QMessageBox.AcceptRole)
        cancel=box.addButton("Отмена", QMessageBox.RejectRole)
        box.setDefaultButton(cancel)
        box.exec()
        if box.clickedButton() != accept:
            return
        self.progress.setRange(0,0)
        self.progress.show()
        self.link.send("rollback" if rollback else "install",None if rollback else self.verified.digest)
        self.message.setText("Проверка предыдущей версии…" if rollback else "Подготовка проверенной версии…")
        self.install_button.hide()
        self.download_button.hide()
        self.check_button.setEnabled(False)
        self.rollback_button.setEnabled(False)

    def start(self, download):
        if self.client.stopped.is_set() or (self.worker and self.worker.is_alive()):
            return
        self.install_button.hide()
        self.verified = None
        offered = self.offered
        self.downloading = offered if download else None
        self.progress.setRange(0,100 if download else 0)
        self.progress.setValue(0)
        self.progress.show()
        self.rollback_button.setEnabled(False)
        self.offered = None
        self.download_button.hide()
        self.check_button.setEnabled(False)
        self.message.setText("Загрузка и проверка пакета…" if download else "Проверка локального каталога…")

        def run():
            result = None
            try:
                if download:
                    received = 0
                    last = -1
                    def advance(done, total):
                        nonlocal received, last
                        received = done
                        percent = done * 100 // total
                        if percent != last or done == total:
                            self.progressed.emit(done, total)
                            last = percent
                    path = self.client.download(offered,advance)
                    result = path
                    text = f"Пакет {offered.version} проверен · получено {received} байт:\n{path}"
                else:
                    release = self.client.check()
                    if numeric_version(release.version) > numeric_version(VERSION):
                        result = release
                        text = f"Доступна версия {release.version} · Windows x64 · полный пакет {release.size/1048576:.1f} МиБ"
                    else:
                        text = f"Более новой версии нет. Установлена {VERSION}."
            except Refused as error:
                text = str(error)
            except OSError:
                text = "Не удалось сохранить пакет. Проверьте место на диске и права записи."
            except Exception:
                text = "Проверка обновления не завершена."
            self.completed.emit(result,text)

        self.worker = threading.Thread(target=run,name="SkynetVS-updates")
        self.worker.start()

    def finish(self, release, message):
        self.progress.hide()
        self.rollback_button.setEnabled(True)
        if isinstance(release, Path):
            self.verified = self.downloading
            self.install_button.setVisible(self.link is not None)
            release = None
        self.offered = release
        self.message.setText(message)
        self.download_button.setVisible(release is not None)
        self.check_button.setEnabled(not self.client.stopped.is_set())
