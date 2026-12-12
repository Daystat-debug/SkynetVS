"""A local folder import never changes the active speech preference."""
from pathlib import Path
import threading
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFileDialog,QLabel,QPushButton,QVBoxLayout,QWidget

from .decoder import enough_memory
from .vosk_pack import VERSION,TOTAL


class PackView(QWidget):
    changed = Signal(int)
    finished = Signal(str)

    def __init__(self,pack):
        super().__init__()
        self.pack = pack
        self.job = None
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.action = QPushButton()
        self.action.clicked.connect(self.choose)
        area = QVBoxLayout(self)
        area.setContentsMargins(0,0,0,0)
        area.addWidget(self.note)
        area.addWidget(self.action)
        self.changed.connect(self.progress)
        self.finished.connect(self.done)
        self.refresh()

    def progress(self,n):
        self.note.setText(f"Vosk 0.42   ·   копирование и проверка   {n}%")

    def refresh(self):
        if self.job:
            return
        found = self.pack.present()
        message = ("Пакет найден" if found else "Пакет не установлен") + "   ·   Vosk 0.42   ·   3,69 ГБ"
        if not enough_memory():
            message += "\nДля большой модели нужно 9,5 ГиБ свободной памяти. Сейчас доступна малая."
        self.action.setText("Проверить пакет" if found else "Импортировать большую модель…")
        self.note.setText(message)

    def choose(self):
        if self.job:
            self.stop.set()
            self.action.setEnabled(False)
            return
        if self.pack.present():
            self.begin(None)
        else:
            location = QFileDialog.getExistingDirectory(self,"Папка Vosk ru-0.42",options=QFileDialog.DontResolveSymlinks)
            if location:
                self.begin(Path(location))

    def begin(self,source):
        if self.job:
            return
        self.stop = threading.Event()
        self.action.setText("Отменить")
        self.note.setText("Проверяю файлы…")
        def copy():
            last = -1
            def progress(value):
                nonlocal last
                if value!=last:
                    last = value
                    self.changed.emit(value)
            try:
                if source is None:
                    self.pack.verify(self.stop,lambda n:progress(n*100//TOTAL))
                else:
                    self.pack.install(source,self.stop,progress)
                status = "ready"
            except InterruptedError:
                status = "cancelled"
            except Exception as exc:
                status = "space" if str(exc)=="pack_space" else "failed"
            self.finished.emit(status)
        self.job = threading.Thread(target=copy)
        self.job.start()

    def done(self,status):
        self.job.join()
        self.job = None
        self.action.setEnabled(True)
        self.refresh()
        note = {"ready":"Пакет проверен · "+VERSION[:12]+". Выберите модель и сохраните настройки.",
                "cancelled":"Импорт отменён.","space":"Недостаточно места на D.",
                "failed":"Проверьте папку, состав файлов и версию Vosk ru-0.42."}[status]
        self.note.setText(note+"\n"+self.note.text())

    def shutdown(self):
        if self.job:
            self.stop.set()
            self.job.join()
