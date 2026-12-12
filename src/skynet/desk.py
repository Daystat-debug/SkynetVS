"""Qt adapter. Only Host may turn a proposal into a Windows request."""
import json
import os
from pathlib import Path
import threading
import time

from PySide6.QtCore import Qt,QTimer,Signal,QObject
from PySide6.QtGui import QIcon,QPixmap,QPainter,QColor
from PySide6.QtWidgets import (QApplication,QCheckBox,QComboBox,QFormLayout,QFrame,QHBoxLayout,QLabel,
    QLineEdit,QListWidget,QMainWindow,QMessageBox,QPlainTextEdit,QPushButton,QScrollArea,QSpinBox,
    QStackedWidget,QVBoxLayout,QWidget,QSystemTrayIcon,QMenu)

from . import win32
from .chat import Chat
from .native import Plan
from .profile import check,token
from .sound import Speech,input_devices

DEFAULTS = dict(network=False,capture=False,system=False,city="",record_mic=False,loopback=False,
                quality=0,bitrate=128000,voice="irina",gain=25,speed=100,seconds=5,device="",
                model="small",wake=False,spoken=False,headphones="",speakers="",tray=False)


def settings(path):
    d = DEFAULTS.copy()
    if path.exists():
        saved = json.loads(path.read_bytes())
        for key,value in saved.items():
            if key in d and type(value)==type(d[key]):
                d[key] = value
    for name in ("network","capture","system","record_mic","loopback"):
        d[name] = False
    check(d["voice"] in ("irina","pavel","ruslan","edge") and d["model"] in ("small","large")
          and 0<=d["gain"]<=100 and 70<=d["speed"]<=150 and 2<=d["seconds"]<=9,"settings")
    return d


STYLE = """
QWidget {background:#0d1621;color:#e4edf5;font:10pt 'Segoe UI'}
QLabel#brand {font:600 16pt 'Segoe UI';color:#6fe0c0}
QLabel#title {font:600 19pt 'Segoe UI'}
QLabel#note {color:#a7bed0}
QLabel#active {font:600 11pt 'Segoe UI';color:#73e8c9;padding:8px;background:#142b36;border-radius:7px}
QPushButton {background:#20364a;color:#ecf4fd;border:none;border-radius:6px;padding:9px 13px}
QPushButton:hover {background:#34516b}
QPushButton:disabled {color:#8190a3}
QPushButton#primary {background:#6fe0c0;color:#102334;font-weight:600}
QPushButton#primary:hover {background:#97f7dc}
QPushButton#nav {text-align:left;background:transparent;padding:12px}
QPushButton#nav:checked {background:#183c42;color:#8ce5cd}
QLineEdit,QSpinBox,QPlainTextEdit,QComboBox,QListWidget {background:#142333;border:1px solid #2c4156;border-radius:6px;padding:8px}
QListWidget::item {padding:6px}
QListWidget::item:selected {background:#27514e}
QCheckBox {padding:4px}
QToolTip {color:#142333;background:white}
"""


def label(text,name="note"):
    view = QLabel(text,objectName=name)
    view.setWordWrap(True)
    view.setTextFormat(Qt.PlainText)
    return view


def button(text,callback,name=""):
    view = QPushButton(text,objectName=name)
    view.clicked.connect(lambda checked=False:callback())
    return view


def row(*items):
    layout = QHBoxLayout()
    for item in items:
        layout.addWidget(item)
    return layout


class Bridge(QObject):
    done = Signal(object,object,object)


class Desktop(QMainWindow):
    def __init__(self,client,smoke=False):
        super().__init__()
        self.client,self.host = client,client.host
        self.port = self.host.platform
        self.port.ui = self
        self.options = self.port.options
        self.speech = Speech(self.port.assets)
        self.bridge = Bridge()
        self.bridge.done.connect(self.completed)
        self.worker = self.ticket = self.stop_event = None
        self.chat = None
        self.shown = set()
        self.exiting = self.restart = self.standby = False
        self.smoke = smoke
        self.setWindowTitle("SkynetVS  ·  Desktop Lab")
        self.resize(1060,730)
        self.setMinimumSize(900,620)
        self.setStyleSheet(STYLE)
        pix = QPixmap(64,64)
        pix.fill(QColor("#163747"))
        pen = QPainter(pix)
        pen.setPen(QColor("#74e6c6"))
        font = pen.font()
        font.setPixelSize(40)
        font.setBold(True)
        pen.setFont(font)
        pen.drawText(pix.rect(),Qt.AlignCenter,"S")
        pen.end()
        self.setWindowIcon(QIcon(pix))
        self.tray = QSystemTrayIcon(self.windowIcon(),self)
        menu = QMenu(self)
        menu.addAction("Открыть",self.reveal)
        menu.addAction("Завершить",self.exit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason:self.reveal())
        if not smoke and self.tray.isSystemTrayAvailable():
            self.tray.show()
        frame = QWidget()
        self.setCentralWidget(frame)
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(22,22,22,22)
        layout.setSpacing(22)
        side = QVBoxLayout()
        layout.addLayout(side)
        side.addWidget(label("SkynetVS","brand"))
        side.addWidget(label("DESKTOP    /    LAB"))
        side.addSpacing(20)
        self.stack = QStackedWidget()
        self.buttons = []
        pages = []
        for i,name in enumerate(("Помощник","Окна и запись","Память","Настройки","Диагностика")):
            b = button(name,lambda i=i:self.select(i),"nav")
            b.setCheckable(True)
            b.setMinimumWidth(168)
            self.buttons.append(b)
            side.addWidget(b)
            page = QWidget()
            box = QVBoxLayout(page)
            box.addWidget(label(name,"title"))
            pages.append(box)
            self.stack.addWidget(page)
        side.addWidget(button("Чат Core  ↗",self.open_chat))
        side.addStretch()
        self.state = label("Готов","active")
        self.state.setFixedWidth(185)
        side.addWidget(self.state)
        self.monitor = button("Дежурный режим",self.toggle_standby)
        side.addWidget(self.monitor)
        side.addWidget(button("Остановить звук",self.stop_audio))
        side.addWidget(button("Завершить",self.exit))
        layout.addWidget(self.stack,1)
        home,devices,memory,config,health = pages
        self.brief = label("","active")
        home.addWidget(self.brief)
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setMaximumBlockCount(400)
        home.addWidget(self.log,1)
        self.hint = label("")
        home.addWidget(self.hint)
        self.text = QLineEdit(placeholderText="Введите команду…")
        self.text.returnPressed.connect(self.submit)
        self.talk = button("Микрофон",self.listen)
        home.addLayout(row(self.text,self.talk,button("Отправить",self.submit,"primary")))
        home.addLayout(row(button("Сбросить вопрос",self.cancel),button("Прочитано",self.ack),
                           button("Привязать окно",lambda:self.select(1))))
        devices.addWidget(label("Выберите конкретное окно перед снимком, закрытием или вводом. Для диктовки нужен один стандартный Edit."))
        self.targets = QComboBox()
        self.targets.setMinimumContentsLength(25)
        self.targets.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.targets.currentIndexChanged.connect(self.choose_target)
        devices.addLayout(row(self.targets,button("Обновить окна",self.refresh_targets)))
        devices.addLayout(row(button("Снимок окна",lambda:self.send("сделай скриншот")),
                              button("Включить диктовку",lambda:self.send("включи диктовку")),
                              button("Выключить диктовку",lambda:self.send("выключи диктовку"))))
        devices.addWidget(label("Запись экрана захватывает рабочий стол целиком. Запись отключена при запуске. Файлы остаются в профиле стенда."))
        self.widgets = {}
        def toggle(box,key,text):
            b = QCheckBox(text)
            b.setChecked(self.options[key])
            self.widgets[key] = b
            box.addWidget(b)
        for key,name in (("capture","Разрешить запись в этом сеансе"),("record_mic","Включить микрофон записи"),
                         ("loopback","Включить системный звук")):
            toggle(devices,key,name)
        def combo(key,pairs):
            obj = QComboBox()
            for title,value in pairs:
                obj.addItem(title,value)
            obj.setCurrentIndex(max(0,obj.findData(self.options[key])))
            self.widgets[key] = obj
            return obj
        devices.addLayout(row(combo("quality",[("720p · 15 FPS",0),("1080p · 30 FPS",1)]),
                              combo("bitrate",[(str(v)+" kbps",v*1000) for v in (96,128,192)]),
                              button("Применить",self.save)))
        devices.addLayout(row(button("Запись экрана",lambda:self.send("начни запись экрана")),
                              button("Запись звука",lambda:self.send("начни запись звука")),
                              button("Остановить запись",self.stop_recording)))
        devices.addWidget(button("Открыть каталог профиля",lambda:self.send("открой папку стенда")))
        devices.addStretch()
        self.context = QComboBox()
        self.context.addItems(["home","work"])
        self.context.currentTextChanged.connect(lambda value:self.client.invoke("context",value))
        self.kind = QComboBox()
        self.kind.addItems(["alias","duration"])
        self.word = QLineEdit(placeholderText="Имя")
        self.value = QLineEdit(placeholderText="Значение")
        memory.addWidget(label("Привязка alias для notepad, calc, editor, browser или duration в секундах. Команды «открой моё заметки», «поставь таймер режим чай»."))
        memory.addLayout(row(self.context,self.kind,self.word,self.value,button("Запомнить",self.teach,"primary")))
        self.facts = QListWidget()
        memory.addWidget(self.facts)
        memory.addLayout(row(button("Отозвать и удалить",self.erase),button("Сохранить копию",lambda:self.memory("save")),
                             button("Восстановить",lambda:self.memory("restore"))))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        opts = QWidget()
        form = QFormLayout(opts)
        scroll.setWidget(opts)
        config.addWidget(scroll)
        form.addRow("Озвучивание",combo("voice",[("Ирина · Windows","irina"),("Павел · Windows","pavel"),
                                                ("Руслан · Piper","ruslan"),("Светлана · Edge, сеть","edge")]))
        form.addRow("Модель Vosk",combo("model",[("Малая","small"),("Большая · при наличии","large")]))
        self.microphones = combo("device",[("Системный вход","")])
        self.enumerate_inputs()
        form.addRow("Микрофон",self.microphones)
        form.addRow(button("Перечислить входы",self.enumerate_inputs))
        for key,text,lo,hi in (("gain","Громкость речи, %",0,100),("speed","Темп, %",70,150),("seconds","Окно ввода, с",2,9)):
            spin = QSpinBox()
            spin.setRange(lo,hi)
            spin.setValue(self.options[key])
            self.widgets[key] = spin
            form.addRow(text,spin)
        for key,text in (("headphones","Имя наушников"),("speakers","Имя колонок"),("city","Город для погоды")):
            field = QLineEdit(self.options[key])
            self.widgets[key] = field
            form.addRow(text,field)
        for key,text in (("spoken","Озвучивать ответы"),("wake","Ожидать «Скайнет» в начале голосовой команды"),
                         ("tray","Сворачивать в трей при закрытии"),("network","Разрешить веб и погоду на сеанс"),
                         ("system","Разрешить блокировку и очистку корзины на сеанс")):
            b = QCheckBox(text)
            b.setChecked(self.options[key])
            self.widgets[key] = b
            form.addRow(b)
        self.saved = label("")
        config.addWidget(self.saved)
        config.addLayout(row(button("Проверить голос",lambda:self.say("Скайнет на связи.")),
                             button("Сохранить",self.save,"primary")))
        health.addWidget(label("Тестовая сборка B · автообновление отключено. Поставку и возврат проверяйте через sv.py verify и restore."))
        self.info = QPlainTextEdit(readOnly=True)
        health.addWidget(self.info)
        health.addLayout(row(button("Обновить",self.diagnostics),button("Сверить спорную операцию",self.review)))
        self.select(0)
        self.refresh_facts()
        self.write("Скайнет","Попробуйте «Поставь таймер на пять минут» или «Состояние системы». "
                   "Микрофон включается по кнопке. Действия Windows потребуют вашего решения.")
        self.poller = QTimer(self)
        self.poller.timeout.connect(self.poll)
        self.poller.start(600)
        self.poll()

    def select(self,i):
        self.stack.setCurrentIndex(i)
        for j,b in enumerate(self.buttons):
            b.setChecked(i==j)
        if i==4:
            self.diagnostics()

    def open_chat(self):
        try:
            if self.chat is None:
                self.chat = Chat(self,self.host.profile.path,self.port.assets.get("chat"))
            self.stop_audio()
            self.chat.showNormal()
            self.chat.raise_()
            self.chat.input.setFocus()
        except Exception as exc:
            self.write("Чат",type(exc).__name__)

    def refresh_targets(self):
        self.targets.clear()
        self.targets.addItem("Не выбрано",None)
        for t in win32.windows():
            self.targets.addItem(t[4]+" · "+win32.title(t[0])[:60],t)

    def choose_target(self):
        self.cancel()
        self.port.target = self.targets.currentData()

    def enumerate_inputs(self):
        self.microphones.clear()
        self.microphones.addItem("Системный вход","")
        try:
            for index,name in input_devices():
                self.microphones.addItem(str(index)+" · "+name,name)
        except Exception:
            self.state.setText("Микрофон недоступен")
        value = self.options["device"]
        index = self.microphones.findData(value)
        if index==-1:
            self.microphones.addItem("Недоступен · "+value,value)
            index = self.microphones.count()-1
        self.microphones.setCurrentIndex(index)

    def save(self):
        self.cancel()
        for key,w in self.widgets.items():
            if isinstance(w,QCheckBox):
                v = w.isChecked()
            elif isinstance(w,QSpinBox):
                v = w.value()
            elif isinstance(w,QComboBox):
                v = w.currentData()
            else:
                v = w.text().strip()
            self.options[key] = v
        path = self.host.profile.path/"settings.json"
        tmp = path.with_suffix("."+token()+".tmp")
        with tmp.open("x",encoding="utf-8") as f:
            json.dump(self.options,f)
        os.replace(tmp,path)
        self.saved.setText("Сохранено. Чувствительные разрешения сбросятся при перезапуске.")
        self.state.setText("Настройки сохранены")

    def refresh_facts(self):
        self.facts.clear()
        for fact in self.host.memory.records():
            self.facts.addItem(f"{fact['context']}   {fact['name']}   →   {fact['value']}   ·   {fact['id']}")

    def memory(self,command):
        self.client.invoke(command)
        self.refresh_facts()

    def teach(self):
        try:
            self.handle(self.client.invoke("teach",self.kind.currentText(),self.word.text().strip(),self.value.text().strip()))
        except ValueError:
            QMessageBox.warning(self,"Привязка","Проверьте тип, русское имя и значение.")

    def erase(self):
        index = self.facts.currentRow()
        if index>=0 and self.confirm("Удалить выбранную привязку и отозвать разрешение?"):
            self.client.invoke("erase",self.host.memory.records()[index]["id"])
            self.refresh_facts()

    def write(self,who,text):
        self.log.appendPlainText(who+"    "+str(text)+"\n")

    def confirm(self,text):
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Решение владельца")
        dialog.setTextFormat(Qt.PlainText)
        dialog.setText(text)
        dialog.setStandardButtons(QMessageBox.Yes|QMessageBox.No)
        dialog.setDefaultButton(QMessageBox.No)
        return dialog.exec()==QMessageBox.Yes

    def submit(self):
        text = self.text.text().strip()
        self.text.clear()
        if text:
            self.send(text)

    def send(self,text):
        self.select(0)
        self.stop_audio()
        self.write("Вы",text)
        pending = self.host.pending
        reply = pending[0] if pending and pending[2] in ("ask_unit","ask_duration") else ""
        self.handle(self.client.invoke("text",text,reply))

    def handle(self,result):
        while result.get("status")=="ASK" and result["code"] not in ("ask_unit","ask_duration"):
            preview = result.get("preview",{})
            detail = json.dumps(preview,ensure_ascii=False,indent=2)
            if not self.confirm(result["message"]+"\n"+detail):
                self.cancel()
                self.write("Скайнет","Отменено.")
                return
            result = self.client.invoke("approve",result["nonce"])
        answer = result["message"]
        if result.get("suggestion"):
            answer += "  Возможно, вы имели в виду «"+result["suggestion"]+"»? Введите команду явно."
        if result.get("status")=="LEARNED":
            self.refresh_facts()
        self.write("Скайнет",answer)
        top = self.port.language.last
        self.hint.setText("Предложение NLU    "+top[0][0]+f"   {top[0][1]:.0%}" if top else "")
        question = result.get("code") in ("ask_unit","ask_duration")
        if (self.options["spoken"] and not self.exiting and (question or not self.host.pending)
                and result.get("skill") not in {"STOP_LISTEN","STOP_TALKING","EXIT_SKYNETVS","RESTART_SKYNETVS"}):
            self.say(answer)

    def cancel(self):
        self.stop_audio()
        self.client.invoke("cancel")

    def poll(self):
        if self.host.closed:
            self.poller.stop()
            self.state.setText("Требуется перезапуск")
            return
        try:
            reminders = self.host.world.alerts()
            seconds = self.host.read("TIMER_STATUS")["value"]
            state = self.host.world.snapshot()[2]
            self.brief.setText(f"Таймер   {seconds} с     ·     "+("Диктовка" if state["dictation"] else "Команды")
                               +("     ·     ИДЁТ ЗАПИСЬ" if self.port.recorder.proc else "")
                               +("     ·     Напоминание задано" if state["reminder"] else ""))
            for uid,body in reminders:
                if uid not in self.shown:
                    self.shown.add(uid)
                    self.write("Уведомление",body)
                    if self.tray.isVisible():
                        self.tray.showMessage("SkynetVS",body)
                    if self.options["spoken"] and not self.worker and not self.host.pending:
                        self.say(body)
        except Exception:
            self.state.setText("Ошибка чтения")

    def ack(self):
        for uid,_ in self.host.world.alerts():
            if uid in self.shown:
                self.host.admin("ack",uid)

    def diagnostics(self):
        data = self.client.invoke("inspect")
        data.pop("workspace")
        data["uncertain"] = [list(r) for r in self.port.uncertain()]
        data["actions"] = [list(r) for r in self.host.profile.db.execute(
            "SELECT skill,state,at FROM external ORDER BY rowid DESC LIMIT 25")]
        self.info.setPlainText(json.dumps(data,ensure_ascii=False,indent=2))

    def review(self):
        for uid,skill in self.port.uncertain():
            if self.confirm(f"{skill}\nПроверьте результат вручную. Снять блокировку без признания успеха и без повтора?"):
                self.host.admin("reviewed",uid)
        self.diagnostics()

    def audio(self,kind,fn):
        if self.worker:
            return
        self.stop_event = threading.Event()
        cancel = self.stop_event
        self.ticket = self.client.voice.open().id if kind=="listen" else self.client.voice.speaking()
        ticket = self.ticket
        def run():
            try:
                result = fn(cancel)
            except Exception:
                result = None
            self.bridge.done.emit(kind,ticket,result)
        self.state.setText("Микрофон включён" if kind=="listen" else "Озвучивание")
        self.worker = threading.Thread(target=run,daemon=True)
        self.worker.start()

    def toggle_standby(self):
        if self.standby:
            self.stop_audio()
        elif not self.worker and self.confirm("Слушать микрофон повторными интервалами до отключения? "
                                            "Каждую команду начинайте со слова Скайнет."):
            self.standby = True
            self.monitor.setText("Отключить микрофон")
            self.resume_audio()

    def resume_audio(self):
        if not self.standby or self.exiting or self.worker:
            return
        if self.host.pending and self.host.pending[1]<=self.host.clock():
            self.host.cancel()
        pending = self.host.pending
        if QApplication.activeModalWidget() or (pending and pending[2] not in ("ask_unit","ask_duration")):
            QTimer.singleShot(500,self.resume_audio)
            return
        self.listen()

    def listen(self):
        if self.worker:
            self.stop_audio()
            return
        opts = self.options.copy()
        if self.standby:
            pending = self.host.pending
            opts["wake"] = not (pending and pending[2] in ("ask_unit","ask_duration"))
        self.audio("listen",lambda cancel:self.speech.hear(opts,cancel))

    def say(self,text):
        opts = self.options.copy()
        if opts["voice"]=="edge" and opts["network"]:
            opts["online_once"] = self.confirm("Передать в Edge TTS только эту фразу? При отказе доступен Руслан.\n"+text)
        self.audio("speak",lambda cancel:self.speech.play(text,opts,cancel))

    def completed(self,kind,ticket,result):
        self.worker = None
        self.state.setText("Готов")
        if self.exiting or ticket!=self.ticket:
            return
        self.ticket = None
        if kind=="speak":
            self.client.voice.finished(ticket)
            if result is None:
                self.write("Аудио","Голос недоступен.")
        else:
            r = self.client.invoke("final",ticket,result or "")
            if "review" not in r:
                if result is None:
                    self.stop_audio()
                    self.write("Микрофон","Ошибка устройства или модели.")
                elif not self.standby:
                    self.write("Микрофон","Нет подтверждённой команды.")
            elif self.confirm("Принять распознанный текст?\n"+r["text"]):
                self.write("Голос",r["text"])
                self.handle(self.client.invoke("review",r["review"]))
            else:
                self.cancel()

        if self.standby:
            QTimer.singleShot(400,self.resume_audio)

    def stop_audio(self):
        self.standby = False
        self.monitor.setText("Дежурный режим")
        if self.worker:
            self.stop_event.set()
            self.ticket = None
            self.client.voice.reset()

    def stop_recording(self):
        if self.port.recorder.proc:
            self.send("останови запись")

    def plan(self,skill):
        if skill=="OPEN_DEVELOPER_TASK":
            raise ValueError("developer_ui_unavailable")
        if skill=="START_LEARNING":
            page = 2
            return Plan(skill,"Память",page,lambda:True,
                        lambda:self.select(page),lambda:self.stack.currentIndex()==page)
        if skill in ("STOP_TALKING","STOP_LISTEN"):
            return Plan(skill,"Прекратить аудиоввод и вывод",skill,lambda:True,self.stop_audio,
                        lambda:not self.standby and self.worker is None,handoff=True)
        def schedule():
            self.restart = skill=="RESTART_SKYNETVS"
            QTimer.singleShot(0,self.exit)
        return Plan(skill,skill,skill,lambda:True,schedule,lambda:False,handoff=True)

    def reveal(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def exit(self):
        self.exiting = True
        self.close()

    def closeEvent(self,event):
        if not self.exiting and self.options["tray"] and self.tray.isVisible() and not self.port.recorder.proc:
            self.hide()
            event.ignore()
            return
        self.exiting = True
        self.poller.stop()
        self.stop_audio()
        if self.chat:
            self.chat.close()
            self.chat.db.close()
        if self.port.recorder.proc:
            self.port.recorder.stop()
        self.tray.hide()
        event.accept()
