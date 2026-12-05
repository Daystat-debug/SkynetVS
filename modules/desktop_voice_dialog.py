"""One modeless preferences window. Values are drafts until Apply."""
import threading
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QMessageBox, QPushButton, QSlider, QTabWidget, QVBoxLayout, QWidget)
from modules import desktop_recording as rec
from dataclasses import asdict
from modules import desktop_input as inputs, desktop_voice as voices
from modules.desktop_style import TitleBar, label, ChevronCombo
from modules.desktop_vosk_store import store, install


class VoiceDialog(QDialog):
    imported = Signal(str)

    def __init__(self,parent):
        super().__init__(parent,Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowIcon(parent.windowIcon())
        self.setWindowTitle("Настройки SkynetVS")
        self.setFixedSize(536,558)
        self.session = parent.session
        self.job = None
        self.saved = None
        self.setModal(False)
        wrap = QVBoxLayout(self)
        wrap.setContentsMargins(0,0,0,0)
        shell = QFrame(objectName="shell")
        wrap.addWidget(shell)
        whole = QVBoxLayout(shell)
        whole.setContentsMargins(1,1,1,1)
        whole.setSpacing(0)
        whole.addWidget(TitleBar(self))
        body = QVBoxLayout()
        body.setContentsMargins(22,11,22,15)
        whole.addLayout(body,1)
        heading = QHBoxLayout()
        back = QPushButton("‹",objectName="chrome")
        back.setAccessibleName("Назад")
        back.setFixedWidth(27)
        back.clicked.connect(self.close)
        heading.addWidget(back)
        heading.addWidget(label("Настройки","heading"))
        heading.addStretch()
        body.addLayout(heading)
        self.tabs = QTabWidget()
        self.tabs.tabBar().setStyleSheet("QTabBar::tab {min-width:86px;}")
        body.addWidget(self.tabs,1)
        page = QWidget()
        form = QVBoxLayout(page)
        form.setContentsMargins(0,12,0,0)
        form.setSpacing(7)
        form.addWidget(label("Голос"))
        box=QFrame(objectName="box")
        group=QVBoxLayout(box)
        group.setContentsMargins(12,10,12,10)
        select=QHBoxLayout()
        self.voice=ChevronCombo()
        self.voice.setAccessibleName("Голос")
        for key,title in voices.voices().items():
            self.voice.addItem(title,key)
        self.preview=QPushButton("▷  Прослушать")
        self.preview.setAccessibleName("Прослушать пример")
        self.preview.clicked.connect(self.listen)
        select.addWidget(self.voice,1)
        select.addWidget(self.preview)
        group.addLayout(select)
        sliders=QHBoxLayout()
        sliders.setSpacing(40)
        self.speed=self.slider(sliders,"Скорость",70,140)
        self.volume=self.slider(sliders,"Громкость",0,100)
        group.addLayout(sliders)
        form.addWidget(box)
        form.addWidget(label("Микрофон"))
        self.mic=ChevronCombo()
        self.mic.setAccessibleName("Микрофон")
        form.addWidget(self.mic)
        form.addWidget(label("Модель распознавания Vosk"))
        row=QHBoxLayout()
        self.small=QPushButton("Малая")
        self.large=QPushButton("Большая")
        for b in (self.small,self.large):
            b.setCheckable(True)
            row.addWidget(b)
        self.small.clicked.connect(lambda:self.set_large(False))
        self.large.clicked.connect(lambda:self.set_large(True))
        form.addLayout(row)
        self.model=label("","minor")
        self.model.setWordWrap(True)
        form.addWidget(self.model)
        self.import_button=QPushButton("Выбрать папку модели…")
        self.import_button.clicked.connect(self.import_model)
        form.addWidget(self.import_button)
        form.addStretch()
        self.tabs.addTab(page,"Голос и ввод")
        self.tabs.addTab(parent.updates,"Обновления")
        diag=QWidget()
        column=QVBoxLayout(diag)
        column.setContentsMargins(0,18,0,0)
        column.addWidget(label("Диагностика","heading"))
        self.diag=label()
        self.diag.setWordWrap(True)
        column.addWidget(self.diag)
        logs=QPushButton("Открыть журнал диагностики")
        logs.clicked.connect(parent.open_logs)
        column.addWidget(logs)
        column.addStretch()
        self.tabs.addTab(diag,"Диагностика")
        self.recording = rec.RecordingTab(parent.recorder)
        self.tabs.addTab(self.recording,"Запись")
        footer=QHBoxLayout()
        self.message=label("","minor")
        self.message.setWordWrap(True)
        footer.addWidget(self.message,1)
        cancel=QPushButton("Отмена")
        cancel.clicked.connect(self.close)
        footer.addWidget(cancel)
        self.apply=QPushButton("Применить",objectName="primary")
        self.apply.clicked.connect(self.store)
        footer.addWidget(self.apply)
        body.addLayout(footer)
        self.imported.connect(self.import_done,Qt.QueuedConnection)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.setInterval(180)

    def slider(self,row,title,low,high):
        col=QVBoxLayout()
        header=QHBoxLayout()
        header.addWidget(label(title,"minor"))
        header.addStretch()
        value=label("","minor")
        header.addWidget(value)
        col.addLayout(header)
        slider=QSlider(Qt.Horizontal)
        slider.setFixedHeight(24)
        slider.setAccessibleName(title)
        slider.setRange(low,high)
        slider.valueChanged.connect(lambda n:value.setText(f"{n} %"))
        col.addWidget(slider)
        row.addLayout(col,1)
        return slider

    def choice(self):
        return (voices.Voice(self.voice.currentData(),self.speed.value(),self.volume.value()),
                inputs.Input(self.mic.currentData(),self.large.isChecked()), self.recording.choice())

    def set_large(self, enabled):
        self.large.setChecked(enabled)
        self.small.setChecked(not enabled)
        self.refresh()

    def showEvent(self,event):
        super().showEvent(event)
        profile=self.session.paths.profile
        try:
            v,i,r=voices.read(profile),inputs.read(profile),rec.read(profile)
        except (ValueError,TypeError,OSError) as exc:
            self.saved=None
            self.message.setText(f"Ошибка чтения настроек: {type(exc).__name__}")
            self.apply.setEnabled(False)
            return
        self.recording.set_options(r)
        self.saved=(v,i,r)
        self.message.clear()
        if self.voice.findData(v.voice)<0:
            self.voice.addItem(v.voice+" · недоступен",v.voice)
        self.voice.setCurrentIndex(self.voice.findData(v.voice))
        self.speed.setValue(v.speed)
        self.volume.setValue(v.volume)
        self.mic.clear()
        self.mic.addItem("Системный микрофон","")
        try:
            for title,_ in inputs.devices():
                self.mic.addItem(title,title)
        except Exception:
            self.message.setText("Список устройств ввода недоступен.")
        if self.mic.findData(i.microphone)<0:
            self.mic.addItem(i.microphone+" · недоступен",i.microphone)
        self.mic.setCurrentIndex(self.mic.findData(i.microphone))
        self.session.sample_result=""
        self.set_large(i.large)
        self.timer.start()

    def hideEvent(self,event):
        self.timer.stop()
        super().hideEvent(event)

    def refresh(self):
        if self.saved is None:
            return
        s=self.session
        ready_pack=(store()/"active.json").is_file()
        wants=self.large.isChecked()
        busy=self.job is not None
        self.apply.setEnabled(s.stt is not None and not busy and (not wants or ready_pack or self.saved[1].large))
        self.import_button.setVisible(wants and (not ready_pack or busy))
        self.import_button.setEnabled(not busy)
        active=inputs.model_status(s.stt)
        if wants and not ready_pack:
            active+=" · нужна папка большой модели (3,69 ГБ)"
        self.model.setText(active)
        self.preview.setEnabled(bool(s.emit and s.loop_ready and not s.stopping.is_set() and not s.sample_pending))
        if s.sample_result:
            self.message.setText(s.sample_result)
        device=s.stt.input_name if s.stt else ""
        warning=s.stt.input_warning if s.stt else ""
        self.diag.setText(f"Состояние: {s.state()}\n\nВход: {device or '—'}\n{warning}\nРаспознавание: {inputs.model_status(s.stt)}")

    def listen(self):
        if self.session.emit and not self.session.sample_pending:
            self.session.sample_pending=True
            self.session.sample_result="Пример в очереди…"
            self.session.emit({"type":"desktop_voice_sample","choice":self.choice()[0]})

    def import_model(self):
        path=QFileDialog.getExistingDirectory(self,"Папка большой модели Vosk")
        if not path or self.job:
            return
        self.session.sample_result=""
        self.message.setText("Копирование и проверка модели…")
        def check():
            if self.session.stopping.is_set():
                raise InterruptedError()
        def work():
            try:
                install(Path(path),check=check)
                msg="Модель проверена. Нажмите «Применить»."
            except Exception as exc:
                msg=f"Импорт не завершён ({type(exc).__name__})."
            self.imported.emit(msg)
        self.job=threading.Thread(target=work,name="SkynetVS-model-import")
        self.job.start()
        self.refresh()

    def import_done(self,msg):
        self.job=None
        self.message.setText(msg)
        self.refresh()

    def store(self):
        if not self.saved:
            return
        profile=self.session.paths.profile
        v,i,r=self.choice()
        try:
            if r.folder:
                rec.local_folder(Path(r.folder))
            if i!=self.saved[1]:
                inputs.save(profile,i)
            try:
                if v!=self.saved[0]:
                    voices.save(profile,v)
                if r!=self.saved[2]:
                    rec.write_json(profile/"recording.json",asdict(r))
            except Exception:
                if v!=self.saved[0]:
                    voices.save(profile,self.saved[0])
                if i!=self.saved[1]:
                    inputs.save(profile,self.saved[1])
                raise
        except (OSError,ValueError):
            self.message.setText("Не удалось сохранить настройки.")
            return
        self.saved=(v,i,r)
        if self.session.stt:
            self.session.stt.configure_input(i)
        self.session.sample_result=""
        self.message.setText("Настройки применены")
        self.refresh()

    def closeEvent(self,event):
        if self.saved and self.choice()!=self.saved and not self.session.stopping.is_set():
            box=QMessageBox(self)
            box.setWindowTitle("Несохранённые настройки")
            box.setText("Закрыть настройки и отменить изменения?")
            discard=box.addButton("Отменить изменения",QMessageBox.DestructiveRole)
            stay=box.addButton("Продолжить настройку",QMessageBox.RejectRole)
            box.setDefaultButton(stay)
            box.exec()
            if box.clickedButton()!=discard:
                event.ignore()
                return
        event.accept()

    def reject(self):
        self.close()
