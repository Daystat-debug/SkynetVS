"""Qt adapter. Only Host may turn a proposal into a Windows request."""
import json
import math
import os
from pathlib import Path
import sys
import threading
import time

from PySide6.QtCore import Qt,QTimer,Signal,QObject
from PySide6.QtGui import QIcon,QPixmap,QPainter,QColor
from PySide6.QtWidgets import (QApplication,QDialog,QCheckBox,QComboBox,QFormLayout,QFrame,QHBoxLayout,QLabel,
    QLineEdit,QListWidget,QMainWindow,QMessageBox,QPlainTextEdit,QPushButton,QScrollArea,QSizePolicy,QSpinBox,QInputDialog,QFileDialog,
    QStackedWidget,QVBoxLayout,QWidget,QSystemTrayIcon,QMenu)

from . import win32,recording,output,teaching
from .chat import Chat,ChatSessionState
from .native import Plan
from .knowledge import PHRASE_READS,PHRASE_ACTIONS,APPS,phrase_label,phrase_allowed,phrase_key
from .intents import QUESTIONS
from .ducking import AudioDucker
from .indication import Core,Mic,snapshot
from .profile import check,runtime_dir,token,tts_cache_dir
from .sound import Speech,input_devices,AudioRun
from .pack_ui import PackView
from .inbox import Inbox

DEFAULTS = dict(network=False,capture=False,system=False,recycle=False,city="",record_mic=False,loopback=False,
                quality=0,bitrate=128000,voice="irina",gain=25,speed=100,seconds=5,device="",
                model="small",finish_phrase=False,wake=False,spoken=False,spoken_mode="off",headphones="",speakers="",volume_step=10,include_calls=False,tray=False,interrupt=False,
                ui_mode="classic",compact_mode="B",music_target="yandex_music")
RECORDING_OPTIONS = {"capture","record_mic","loopback","quality","bitrate"}
SESSION_OPTIONS = ("network","capture","system","recycle","record_mic","loopback","interrupt","include_calls","finish_phrase")
ERGONOMIC_BOOL_PREF_KEYS = (
    "spoken",
    "network",
    "interrupt",
    "finish_phrase",
    "system",
    "capture",
    "record_mic",
    "loopback",
    "tray",
    "global_hotkey",
    "audio_ducking",
    "command_window",
    "imported_089",
)
ERGONOMIC_PREF_KEYS = (
    "spoken_mode",
    "spoken",
    "voice",
    "gain",
    "speed",
    "network",
    "interrupt",
    "finish_phrase",
    "system",
    "capture",
    "record_mic",
    "loopback",
    "tray",
    "compact_mode",
    "compact_pos",
    "global_hotkey",
    "audio_ducking",
    "command_window",
    "command_window_sec",
    "imported_089",
    "music_target",
)
_UNDUCK_AFTER_REPLY_SKILLS = frozenset({
    "MUSIC_PLAY",
    "VOLUME_UP",
    "VOLUME_DOWN",
    "SET_VOLUME",
    "UNMUTE",
})


def _validate_ergonomic_prefs(raw) -> dict:
    if not isinstance(raw,dict):
        return {}
    loaded = {}
    for key in ERGONOMIC_BOOL_PREF_KEYS:
        if key in raw and type(raw[key]) is bool:
            loaded[key] = raw[key]
    if "spoken_mode" in raw and raw["spoken_mode"] in ("always","voice_only","off"):
        loaded["spoken_mode"] = raw["spoken_mode"]
        loaded["spoken"] = raw["spoken_mode"]!="off"
    if "voice" in raw and raw["voice"] in ("irina","pavel","ruslan","edge"):
        loaded["voice"] = raw["voice"]
    if "gain" in raw and type(raw["gain"]) is int and 0<=raw["gain"]<=100:
        loaded["gain"] = raw["gain"]
    if "speed" in raw and type(raw["speed"]) is int and 70<=raw["speed"]<=150:
        loaded["speed"] = raw["speed"]
    if "compact_mode" in raw and raw["compact_mode"] in ("B","A"):
        loaded["compact_mode"] = raw["compact_mode"]
    if "compact_pos" in raw:
        pos = raw["compact_pos"]
        if isinstance(pos,(list,tuple)) and len(pos)==2 and type(pos[0]) is int and type(pos[1]) is int:
            loaded["compact_pos"] = [pos[0],pos[1]]
    if "music_target" in raw and raw["music_target"] in ("yandex_music","non_browser"):
        loaded["music_target"] = raw["music_target"]
    if "command_window_sec" in raw and type(raw["command_window_sec"]) is int and 4<=raw["command_window_sec"]<=20:
        loaded["command_window_sec"] = raw["command_window_sec"]
    return loaded


def load_ergonomic_prefs(path,options=None) -> dict:
    path = Path(path)
    loaded = {}
    if path.exists():
        saved = json.loads(path.read_bytes())
        if isinstance(saved,dict) and isinstance(saved.get("user_prefs"),dict):
            loaded = _validate_ergonomic_prefs(saved["user_prefs"])
    if "spoken_mode" in loaded:
        loaded["spoken"] = loaded["spoken_mode"]!="off"
    if options is not None:
        options.update(loaded)
        options["recycle"] = False
        if "spoken_mode" in loaded:
            options["spoken"] = loaded["spoken_mode"]!="off"
        elif "spoken" in loaded:
            if not loaded["spoken"]:
                options["spoken_mode"] = "off"
            elif options.get("spoken_mode","off")=="off":
                options["spoken_mode"] = "always"
        options.setdefault("global_hotkey",True)
        options.setdefault("audio_ducking",True)
        options.setdefault("command_window",True)
        options.setdefault("command_window_sec",8)
        options.setdefault("imported_089",False)
        options.setdefault("music_target","yandex_music")
    return loaded


def has_explicit_spoken_mode(path) -> bool:
    path = Path(path)
    if not path.exists():
        return False
    raw = json.loads(path.read_bytes())
    if not isinstance(raw,dict):
        return False
    if isinstance(raw.get("spoken_mode"),str):
        return True
    prefs = raw.get("user_prefs")
    return isinstance(prefs,dict) and isinstance(prefs.get("spoken_mode"),str)


def has_explicit_gain(path) -> bool:
    path = Path(path)
    if not path.exists():
        return False
    raw = json.loads(path.read_bytes())
    if not isinstance(raw,dict):
        return False
    if type(raw.get("gain")) is int and 0<=raw["gain"]<=100:
        return True
    prefs = raw.get("user_prefs")
    return isinstance(prefs,dict) and type(prefs.get("gain")) is int and 0<=prefs["gain"]<=100


def settings(path,*,ergonomic: bool = False):
    path = Path(path)
    d = DEFAULTS.copy()
    has_spoken_mode = False
    if path.exists():
        saved = json.loads(path.read_bytes())
        has_spoken_mode = isinstance(saved.get("spoken_mode"),str)
        for key,value in saved.items():
            if key in d and type(value)==type(d[key]):
                d[key] = value
    d.update(dict.fromkeys(SESSION_OPTIONS,False))
    if not has_spoken_mode and d["spoken"]:
        d["spoken_mode"] = "always"
    check(d["voice"] in ("irina","pavel","ruslan","edge") and d["model"] in ("small","large")
          and d["ui_mode"] in ("classic","modern") and d["compact_mode"] in ("B","A")
          and d["spoken_mode"] in ("always","voice_only","off")
          and d["music_target"] in ("yandex_music","non_browser")
          and 1<=d["volume_step"]<=100 and 0<=d["gain"]<=100 and 70<=d["speed"]<=150 and 2<=d["seconds"]<=9,"settings")
    if has_spoken_mode:
        d["spoken"] = d["spoken_mode"]!="off"
    if ergonomic:
        load_ergonomic_prefs(path,d)
    return d


def _discard_settings_temp(path, owner):
    """Check and delete through the same Windows handle, even if the name was reused."""
    import _winapi
    import ctypes
    import msvcrt

    if owner is None or not owner.st_ino:
        return False
    try:
        # DELETE | FILE_READ_ATTRIBUTES, exclusive, OPEN_EXISTING, OPEN_REPARSE_POINT.
        handle = _winapi.CreateFile(str(path),0x10080,0,0,_winapi.OPEN_EXISTING,0x00200000,0)
        try:
            fd = msvcrt.open_osfhandle(handle,os.O_RDONLY)
        except OSError:
            _winapi.CloseHandle(handle)
            raise
        try:
            current = os.fstat(fd)
            if (not os.path.samestat(owner,current) or current.st_birthtime_ns!=owner.st_birthtime_ns
                    or current.st_nlink!=1):
                return False
            delete = ctypes.c_int(1)
            return bool(ctypes.windll.kernel32.SetFileInformationByHandle(
                ctypes.c_void_p(handle),4,ctypes.byref(delete),ctypes.sizeof(delete)))  # FileDispositionInfo
        finally:
            os.close(fd)  # owns handle
    except FileNotFoundError:
        return True
    except OSError:
        return False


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
QPushButton#nav {text-align:left;background:transparent;padding:6px 10px}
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
    background_ready = Signal()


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
        self.bridge.background_ready.connect(self._on_background_ready)
        self.port.on_background_done = self._signal_background_ready
        self.worker = self.ticket = self.stop_event = self.audio_id = None
        self.confirming = self.uncertain_input = False
        self.indicator = QTimer(self)
        self.last_indication = None
        self.indicator.timeout.connect(self.refresh_audio)
        self.chat = None
        self.chat_session = ChatSessionState(self.host.profile.path)
        self.modern_shell = None
        self.modern_active = False
        self.options_pending_ui = None
        self._pending_ptt = False
        self._ptt_cancelled = False
        self.ducker = AudioDucker(state_path=runtime_dir(self.host.profile.path)/"duck_state.json")
        self._voice_duck_turn = False
        self._processing_voice_turn = False
        self._direct_decision_nonce = None
        self._consumed_decision_nonce = None
        self._direct_clarify_nonce = None
        self._consumed_clarify_nonce = None
        self._command_window_open = False
        self._command_window_paused = False
        self._command_window_remaining = 0.0
        self._command_window_last_ts = 0.0
        self._command_window_listening = False
        self._command_window_suppress_duck = False
        self._unduck_after_reply = False
        self._cw_slice_seconds = 0.0
        self._cw_slice_started = 0.0
        self._cw_clock = time.monotonic
        self._command_window_timer = QTimer(self)
        self._command_window_timer.setInterval(200)
        self._command_window_timer.timeout.connect(self._tick_command_window)
        self.listening_generation = 0
        self.shown = set()
        self.announcements = []
        self.deferred_reply = None
        self.yield_to_alert = False
        self.exiting = self.restart = self.standby = False
        self.lab_installed = False
        self.lab_link = None
        self.lab_outer_profile = None
        self.lab_install_dir = Path(sys.executable).parent
        self.handoff_exit = False
        self.restart_exe = None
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
        menu.addAction("Переключить интерфейс (Новый / Прежний)",self.toggle_ui_mode)
        menu.addAction("Выключить микрофон и озвучивание",self.stop_audio)
        self.stop_capture = menu.addAction("Остановить запись",self.stop_recording)
        self.stop_capture.setEnabled(False)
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
        side.setSpacing(4)
        layout.addLayout(side)
        side.addWidget(label("SkynetVS","brand"))
        side.addWidget(label("DESKTOP    /    LAB"))
        side.addSpacing(6)
        self.stack = QStackedWidget()
        self.buttons = []
        pages = []
        for i,name in enumerate(("Помощник","Окна и запись","Память","Настройки","Диагностика","Напоминания")):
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
        modern_btn = button("Новый интерфейс (3.2)",self.open_modern_ui,"primary")
        modern_btn.setToolTip("Переключает окно на текущий сеанс без сохранения настроек. Режим запуска сохраняется в «Настройки».")
        side.addWidget(modern_btn)
        side.addStretch()
        self.capture_badge = button("●  Остановить запись",self.stop_recording)
        self.capture_badge.setStyleSheet("background:#8c263d;color:white")
        self.capture_badge.hide()
        side.addWidget(self.capture_badge)
        self.background_epoch = None
        self.stop_request = button("Не ждать ответ",self.cancel_background)
        self.stop_request.hide()
        side.addWidget(self.stop_request)
        # Only refresh_audio writes the voice status, including between workers.
        self.input_warning = label("Не удалось получить список микрофонов")
        self.host_note = label("")
        for warning in (self.input_warning,self.host_note):
            warning.setFixedWidth(185)
            warning.hide()
            side.addWidget(warning)
        self.state = label("Готов","active")
        self.state.setFixedWidth(185)
        side.addWidget(self.state)
        self.monitor = button("Дежурный режим",self.toggle_standby)
        side.addWidget(self.monitor)
        self.skip_reply = button("Прервать реплику",self.interrupt_reply)
        self.skip_reply.hide()
        side.addWidget(self.skip_reply)
        side.addWidget(button("Остановить звук",self.stop_audio))
        side.addWidget(button("Завершить",self.exit))
        layout.addWidget(self.stack,1)
        home,devices,memory,config,health,inbox = pages
        self.brief = label("","active")
        home.addWidget(self.brief)
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setMaximumBlockCount(400)
        home.addWidget(self.log,1)
        self.hint = label("")
        self.draft = None
        self.use_draft = button("Перенести в поле ввода",self.copy_draft)
        self.use_draft.hide()
        self.correction = None
        self.learn_input = button("Обучить на этой фразе",self.transfer_lesson)
        self.learn_input.hide()
        home.addWidget(self.hint)
        home.addLayout(row(self.use_draft,self.learn_input))
        self.text = QLineEdit(placeholderText="Введите команду…")
        self.text.returnPressed.connect(self.submit)
        self.talk = button("Микрофон",self.listen)
        home.addLayout(row(self.text,self.talk,button("Отправить",self.submit,"primary")))
        self.read_all = button("Нет новых",self.ack)
        self.read_all.pressed.connect(self.freeze_visible)
        self.visible_at_press = None
        self.read_all.setEnabled(False)
        home.addLayout(row(button("Сбросить вопрос",self.dismiss_question),self.read_all,
                           button("Привязать окно",lambda:self.select(1))))
        self.inbox = Inbox(self,inbox)
        window_scroll = QScrollArea()
        window_scroll.setWidgetResizable(True)
        window_panel = QWidget()
        window_scroll.setWidget(window_panel)
        devices.addWidget(window_scroll)
        # Keep feedback below the viewport, just like the general settings page.
        self.recording_saved = label("")
        devices.addWidget(self.recording_saved)
        devices = QVBoxLayout(window_panel)
        devices.addWidget(label("Выберите окно для снимка окна, закрытия или ввода. Для диктовки выберите поле Edit или RichEdit. «Буквально» перед фразой позволяет напечатать команду."))
        self.targets = QComboBox()
        self.targets.setMinimumContentsLength(25)
        self.targets.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.targets.currentIndexChanged.connect(self.choose_target)
        devices.addLayout(row(self.targets,button("Обновить окна",self.refresh_targets)))
        self.program_note = label("Дополнительная программа не выбрана. Можно связать одно имя с программой выбранного окна до выхода.")
        devices.addWidget(self.program_note)
        devices.addLayout(row(button("Дать имя программе…",self.pin_program),
                              button("Забыть программу",self.forget_program)))
        self.fields = QComboBox()
        self.fields.currentIndexChanged.connect(self.choose_field)
        devices.addWidget(self.fields)
        devices.addLayout(row(button("Снимок окна",lambda:self.send("сделай снимок выбранного окна")),
                              button("Включить диктовку",lambda:self.send("включи диктовку")),
                              button("Выключить диктовку",lambda:self.send("выключи диктовку"))))
        self.screens = QCheckBox("Разрешить снимки экранов до выхода из помощника")
        self.screens.toggled.connect(self.screen_access)
        devices.addWidget(self.screens)
        devices.addLayout(row(button("Основной экран",lambda:self.send("сделай снимок основного экрана")),
                              button("Все экраны",lambda:self.send("сделай снимок всех экранов"))))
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
            self.widgets[key].toggled.connect(lambda checked,k=key:self.capture_access(k,checked))
        devices.addWidget(label("Снятие разрешения сразу останавливает запись с этим источником. Для включения нажмите «Применить»."))
        def combo(key,pairs):
            obj = QComboBox()
            for title,value in pairs:
                obj.addItem(title,value)
            obj.setCurrentIndex(max(0,obj.findData(self.options[key])))
            self.widgets[key] = obj
            return obj
        devices.addLayout(row(combo("quality",[("720p · 15 FPS",0),("1080p · 30 FPS",1)]),
                              combo("bitrate",[(str(v)+" kbps",v*1000) for v in (96,128,192)]),
                              button("Применить",lambda:self.save(recording=True))))
        for key in RECORDING_OPTIONS:
            control = self.widgets[key]
            changed = control.toggled if isinstance(control,QCheckBox) else control.currentIndexChanged
            changed.connect(self.recording_saved.clear)
        devices.addLayout(row(button("Запись экрана",lambda:self.send("начни запись экрана")),
                              button("Запись звука",lambda:self.send("начни запись звука")),
                              button("Остановить запись",self.stop_recording)))
        devices.addLayout(row(button("Папка профиля",lambda:self.send("открой папку стенда")),
                              button("Копия на стенде…",self.export_recording),
                              button("Сохранить как…",lambda:self.export_recording(True))))
        devices.addStretch()
        self.context = QComboBox()
        self.context.addItem("Дома","home")
        self.context.addItem("На работе","work")
        self.context.currentIndexChanged.connect(lambda:self.client.invoke("context",self.context.currentData()))
        memory.addLayout(row(label("Контекст обучения и команд"),self.context))
        self.kind = QComboBox()
        self.kind.addItem("Приложение","alias")
        self.kind.addItem("Длительность","duration")
        self.word = QLineEdit(placeholderText="Короткое имя")
        self.app_choice = QComboBox()
        for title,code in APPS.items():
            self.app_choice.addItem(title.capitalize(),code)
        self.seconds = QSpinBox()
        self.seconds.setRange(1,86400)
        self.seconds.setSuffix(" с")
        self.seconds.setValue(180)
        values = QStackedWidget()
        values.addWidget(self.app_choice)
        values.addWidget(self.seconds)
        values.setMaximumHeight(46)
        self.kind.currentIndexChanged.connect(values.setCurrentIndex)
        memory.addWidget(label("Короткие имена","active"))
        memory.addWidget(label("Например, «открой моё приложение заметки» или «поставь таймер режим чай»."))
        memory.addLayout(row(self.kind,self.word,values,button("Запомнить",self.teach,"primary")))
        memory.addSpacing(8)
        self.add_example = button("Произнести приветствие",lambda:teaching.listen(self))
        self.examples = button("Очередь примеров",lambda:teaching.review(self))
        memory.addLayout(row(label("Обучение","active"),self.add_example,self.examples))
        memory.addWidget(label("Личные фразы","active"))
        memory.addWidget(label("Введите или произнесите 2–16 русских слов без обращения, знаков и других команд."))
        self.phrase = QLineEdit(placeholderText="Например, «пора заваривать чай»")
        self.phrase.setMaxLength(120)
        self.meaning = QComboBox()
        self.meaning.addItem("Выберите смысл",None)
        for key,title in PHRASE_READS.items():
            self.meaning.addItem(title,key)
        self.meaning.addItem("Запустить таймер","SET_TIMER")
        for key,title in PHRASE_ACTIONS.items():
            self.meaning.addItem(title,key)
        self.duration = QSpinBox()
        self.duration.setRange(1,86400)
        self.duration.setSuffix(" с")
        self.duration.setValue(180)
        self.duration.hide()
        self.meaning.currentIndexChanged.connect(
            lambda:self.duration.setVisible(self.meaning.currentData()=="SET_TIMER"))
        self.phrase.textChanged.connect(self.reset_meaning)
        self.lesson_note = label("")
        memory.addLayout(row(self.phrase,button("Произнести фразу",self.listen_sample)))
        memory.addLayout(row(self.meaning,self.duration,button("Привязать",self.teach_phrase,"primary")))
        memory.addWidget(self.lesson_note)
        memory.addWidget(label("Сохранённые привязки","active"))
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
        form.addRow("Интерфейс при запуске",combo("ui_mode",[("Прежний интерфейс","classic"),
                                                              ("Новый интерфейс (3.2)","modern")]))
        form.addRow("Озвучивание",combo("voice",[("Ирина · Windows","irina"),("Павел · Windows","pavel"),
                                                ("Руслан · Piper","ruslan"),("Светлана · Edge, сеть","edge")]))
        form.addRow("Модель Vosk",combo("model",[("Малая","small"),("Большая · при наличии","large")]))
        self.pack = PackView(self.port.assets.pack)
        form.addRow("Пакет речи",self.pack)
        self.microphones = combo("device",[("Системный вход","")])
        self.microphones.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.microphones.setMinimumContentsLength(24)
        self.enumerate_inputs()
        form.addRow("Микрофон",self.microphones)
        enum_inputs_btn = button("Перечислить входы",self.enumerate_inputs)
        enum_inputs_btn.setSizePolicy(QSizePolicy.Maximum,QSizePolicy.Fixed)
        form.addRow(enum_inputs_btn)
        for key,text,lo,hi in (("gain","Громкость речи, %",0,100),("volume_step","Шаг громкости Windows, п. п.",1,100),
                                ("speed","Темп, %",70,150),("seconds","Одиночный ввод и ответ, с",2,9)):
            spin = QSpinBox()
            spin.setRange(lo,hi)
            spin.setValue(self.options[key])
            self.widgets[key] = spin
            form.addRow(text,spin)
        for key,text in zip(output.OPTIONS,("Наушники","Колонки")):
            box = QComboBox()
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(24)
            self.widgets[key] = box
            form.addRow(text,box)
        self.outputs_note = label("")
        form.addRow(self.outputs_note)
        enum_outputs_btn = button("Обновить выходы",self.enumerate_outputs)
        enum_outputs_btn.setSizePolicy(QSizePolicy.Maximum,QSizePolicy.Fixed)
        form.addRow(enum_outputs_btn)
        self.enumerate_outputs()
        self.widgets["city"] = QLineEdit(self.options["city"])
        form.addRow("Город для погоды",self.widgets["city"])
        self.sites = QLineEdit()
        self.sites.setPlaceholderText("Например, example.com docs.example.com")
        form.addRow("Дополнительные сайты",self.sites)
        form.addRow(label("Только для этого сеанса. До 16 точных доменных имён через пробел, без пути и протокола. Разрешение сети и подтверждение открытия нужны отдельно."))
        for key,text in (("spoken","Озвучивать ответы"),("wake","Ожидать «Скайнет» в начале голосовой команды"),
                         ("finish_phrase","При звуке продлевать одиночный ввод и ответ до 9 с на сеанс"),
                         ("interrupt","В дежурном режиме слушать «Скайнет, замолчи» даже при озвучивании"),
                         ("include_calls","Переключать также выход связи до конца сеанса"),
                         ("tray","Сворачивать в трей при закрытии"),("network","Разрешить веб и погоду на сеанс"),
                         ("system","Разрешить блокировку компьютера на сеанс"),
                         ("recycle","Разрешить просмотр состава и очистку корзины на сеанс")):
            b = QCheckBox(text)
            b.setChecked(self.options[key])
            self.widgets[key] = b
            form.addRow(b)
        import_btn = button("Перенести копию Desktop 0.8.9 в новый профиль",self.import_copy)
        import_btn.setSizePolicy(QSizePolicy.Maximum,QSizePolicy.Fixed)
        form.addRow(import_btn)
        self.saved = label("")
        config.addWidget(self.saved)
        self.preview_button = button("Проверить голос",self.preview_voice)
        config.addLayout(row(self.preview_button,
                             button("Сохранить",self.save,"primary")))
        health.addWidget(label("Тестовая сборка B · автообновление отключено. Поставку и возврат проверяйте через sv.py verify и restore."))
        self.health_note = label("")
        health.addWidget(self.health_note)
        self.queue_note = label("")
        health.addWidget(self.queue_note)
        self.info = QPlainTextEdit(readOnly=True)
        health.addWidget(self.info)
        health.addLayout(row(button("Обновить",self.diagnostics),button("Сверить спорную операцию",self.review)))
        self.select(0)
        self.refresh_facts()
        self.write("Скайнет","Попробуйте «Поставь таймер на пять минут» или «Состояние системы». "
                   "Микрофон включается по кнопке. Действия Windows потребуют вашего решения.")
        if self.host.timer_hold():
            self.write("Скайнет",self.host.health()["summary"])
        if self.host.world.pending():
            self.write("Скайнет","Спорная операция с напоминанием блокирует действия. "
                       "Откройте «Диагностика» и нажмите «Сверить спорную операцию».")
        self.poller = QTimer(self)
        self.poller.timeout.connect(self.poll)
        self.poller.start(600)
        self.poll()

    def select(self,i):
        if i!=0:
            self.show_correction()
        if i!=2 and self.client.voice.sample:
            self.stop_audio()
        self.stack.setCurrentIndex(i)
        for j,b in enumerate(self.buttons):
            b.setChecked(i==j)
        if i==3:
            self.pack.refresh()
        if i==4:
            self.diagnostics()
        if i==5 and not self.host.closed:
            self.inbox.refresh(self.host.world.notices())

    def open_chat(self):
        try:
            if self.modern_shell is not None:
                self.modern_shell.chat_page.shutdown()
            if self.chat is None:
                self.chat = Chat(self,self.host.profile.path,self.port.assets.get("chat"),
                                 session=self.chat_session)
            self.stop_audio()
            self.chat.showNormal()
            self.chat.raise_()
            self.chat.input.setFocus()
        except Exception as exc:
            self.write("Чат",type(exc).__name__)

    def pin_program(self):
        from .applications import Pin
        self.cancel()
        try:
            target = self.port.window()
            name,ok = QInputDialog.getText(self,"Программа на этот сеанс",
                                          "Одно русское слово от 3 до 24 букв, например «маяк»")
            if not ok:
                return
            pin = Pin.from_window(name.strip().lower().replace("ё","е"),target)
            if not self.confirm(f"Связать «{pin.name}» с этой программой до выхода?\n"
                                f"{pin.path}\nSHA-256 · {pin.version[-1]}\n"
                                "Запуск без аргументов. Доверяйте только знакомой программе. "
                                "Для каждого действия потребуется отдельное согласие."):
                return
            check(self.port.window()==target,"changed")
            self.client.invoke("program",pin)
            self.targets.setCurrentIndex(0)
            self.program_note.setText(f"{pin.path.name} · «Открой программу по имени {pin.name}». "
                                      f"Для закрытия её нового окна — «Закрой программу по имени {pin.name}».")
        except Exception:
            self.program_note.setText("Привязка не изменена. Проверьте имя и окно локальной программы вне Windows.")

    def forget_program(self):
        self.cancel()
        self.client.invoke("program",None)
        self.program_note.setText("Дополнительная программа не выбрана.")

    def refresh_targets(self):
        self.targets.clear()
        self.targets.addItem("Не выбрано",None)
        for t in win32.windows():
            self.targets.addItem(self.port.caption(t)[:100],t)

    def screen_access(self,enabled):
        self.cancel()
        self.port.generation += 1
        self.port.screens = enabled

    def choose_target(self):
        self.cancel()
        self.port.target = self.targets.currentData()
        self.fields.clear()
        self.fields.addItem("Выберите поле для ввода",None)
        if self.port.target:
            try:
                for field in win32.editors(self.port.target):
                    self.fields.addItem(win32.field_name(field),field)
                if self.fields.count()==2:
                    self.fields.setCurrentIndex(1)
            except Exception:
                self.fields.clear()
                self.write("Скайнет","Окно изменилось. Обновите список.")

    def choose_field(self):
        self.cancel()
        self.port.choose_field(self.fields.currentData())

    def enumerate_inputs(self):
        self.microphones.clear()
        self.microphones.addItem("Системный вход","")
        try:
            for index,name in input_devices():
                self.microphones.addItem(str(index)+" · "+name,name)
        except Exception:
            self.input_warning.show()
        else:
            self.input_warning.hide()
        value = self.options["device"]
        index = self.microphones.findData(value)
        if index==-1:
            self.microphones.addItem("Недоступен · "+value,value)
            index = self.microphones.count()-1
        self.microphones.setCurrentIndex(index)

    def enumerate_outputs(self):
        try:
            view = output.snapshot()
            self.outputs_note.setText("\n".join(f"{role} · {value}" for role,value in view.describe().items()))
        except Exception:
            view = None
            self.outputs_note.setText("Не удалось прочитать все назначения Windows. Проверьте подключения.")
        for key in output.OPTIONS:
            box = self.widgets[key]
            selected = box.currentData() if box.count() else self.options[key]
            box.clear()
            box.addItem("Не выбрано","")
            if view:
                for device in view.active:
                    box.addItem(device.label(),device.id)
            index = box.findData(selected)
            if index<0:
                box.addItem("Недоступен · выберите выход заново",selected)
                index = box.count()-1
            box.setCurrentIndex(index)

    def preview_voice(self):
        if self.worker or self.standby or self.host.pending:
            self.saved.setText("Завершите текущий запрос и выключите микрофон перед проверкой.")
            return
        text = "Скайнет на связи."
        opts = dict(self.options,voice=self.widgets["voice"].currentData(),gain=self.widgets["gain"].value(),
                    speed=self.widgets["speed"].value(),interrupt=False)
        if opts["voice"]=="edge":
            if self.modern_active or getattr(self.host,"policy","strict_lab")=="ergonomic":
                opts["online_once"] = True
                opts["edge_direct"] = True
                opts["tts_cache_dir"] = tts_cache_dir(self.host.profile.path)
            else:
                if not (opts["network"] and self.widgets["network"].isChecked()):
                    self.saved.setText("Для Светланы сначала разрешите сеть и сохраните настройки.")
                    return
                if not self.confirm("Передать в Edge TTS только эту фразу?\n"+text):
                    return
                opts["online_once"] = True
        self.saved.setText("Проверяю выбранный голос…")
        output = self.speech.online if opts["voice"]=="edge" else self.speech.speak
        self.audio("preview",lambda cancel:output(text,opts,cancel))

    def import_copy(self):
        from .transfer import review,failure
        if self.worker or self.standby or self.host.pending or self.host.dictating() or self.port.recorder.proc or self.starting_capture():
            self.saved.setText("Завершите запись, диктовку, прослушивание и текущий вопрос перед переносом.")
            return
        name,ok = QInputDialog.getText(self,"Копия Desktop 0.8.9",
            "Имя папки с копией внутри "+str(self.port.assets.pack.root.parent/"imports"))
        if not ok:
            return
        try:
            result = review(self.port.assets,name,self)
        except Exception as exc:
            self.saved.setText(failure(exc))
            return
        self.saved.setText("Перенос отменён." if result is None else
                           "Создан профиль "+result+". Для запуска используйте sv.py start --profile "+result)

    def _atomic_write_settings(self,payload: dict) -> tuple[bool,bool]:
        path = self.host.profile.path/"settings.json"
        tmp = path.with_suffix("."+token()+".tmp")
        f = owner = None
        try:
            with tmp.open("x",encoding="utf-8") as f:
                owner = os.fstat(f.fileno())
                json.dump(payload,f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp,path)
            return True,True
        except (OSError,TypeError,ValueError):
            cleaned = True if f is None else _discard_settings_temp(tmp,owner)
            return False,cleaned

    def _sync_widgets_from_options(self,keys=None):
        target_keys = self.widgets.keys() if keys is None else keys
        for key in target_keys:
            w = self.widgets.get(key)
            if w is None or key not in self.options:
                continue
            val = self.options[key]
            w.blockSignals(True)
            try:
                if isinstance(w,QCheckBox):
                    w.setChecked(bool(val))
                elif isinstance(w,QSpinBox):
                    w.setValue(int(val))
                elif isinstance(w,QComboBox):
                    idx = w.findData(val)
                    if idx>=0:
                        w.setCurrentIndex(idx)
                elif isinstance(w,QLineEdit):
                    w.setText(str(val or ""))
            finally:
                w.blockSignals(False)

    def save_user_prefs(self,updates: dict) -> bool:
        if self.host.closed or not isinstance(updates,dict):
            return False
        if not (self.modern_active or self.lab_installed or self.options.get("ui_mode")=="modern"):
            return False
        clean = _validate_ergonomic_prefs(updates)
        if not clean:
            return False
        path = self.host.profile.path/"settings.json"
        doc = None
        if path.exists():
            try:
                loaded = json.loads(path.read_bytes())
                if isinstance(loaded,dict):
                    doc = dict(loaded)
            except OSError:
                return False
            except ValueError:
                doc = None
        if doc is None:
            doc = {k:self.options.get(k,DEFAULTS[k]) for k in DEFAULTS}
        for k in SESSION_OPTIONS:
            doc[k] = False
        existing_prefs = _validate_ergonomic_prefs(doc.get("user_prefs")) if isinstance(doc.get("user_prefs"),dict) else {}
        existing_prefs.update(clean)
        if "spoken_mode" in clean:
            existing_prefs["spoken"] = clean["spoken_mode"]!="off"
        elif "spoken" in clean:
            if not clean["spoken"]:
                existing_prefs["spoken_mode"] = "off"
            elif existing_prefs.get("spoken_mode","off")=="off":
                existing_prefs["spoken_mode"] = "always"
        existing_prefs.pop("recycle",None)
        doc["user_prefs"] = existing_prefs
        for k in ("spoken_mode","spoken","voice","gain","speed","compact_mode","tray","music_target"):
            if k in clean and k in DEFAULTS:
                doc[k] = existing_prefs[k]
        if "spoken_mode" in clean and "spoken" in DEFAULTS:
            doc["spoken"] = existing_prefs["spoken"]
        ok,_ = self._atomic_write_settings(doc)
        if not ok:
            return False
        self.options.update(clean)
        if "spoken_mode" in clean:
            self.options["spoken"] = clean["spoken_mode"]!="off"
        elif "spoken" in clean:
            if not clean["spoken"]:
                self.options["spoken_mode"] = "off"
            elif self.options.get("spoken_mode","off")=="off":
                self.options["spoken_mode"] = "always"
        return True

    def save(self,recording=False):
        # The other page may contain unconfirmed grants or invalid drafts.
        updated = self.options.copy()
        for key,w in self.widgets.items():
            if (key in RECORDING_OPTIONS)!=recording:
                continue
            if isinstance(w,QCheckBox):
                v = w.isChecked()
            elif isinstance(w,QSpinBox):
                v = w.value()
            elif isinstance(w,QComboBox):
                v = w.currentData()
            else:
                v = w.text().strip()
            updated[key] = v
        pending_spoken_mode = False
        pending_global_hotkey = None
        pending_audio_ducking = None
        pending_command_window = None
        pending_command_window_sec = None
        if not recording and self.options_pending_ui:
            for k,v in self.options_pending_ui.items():
                if k=="ui_mode" and v in ("classic","modern"):
                    updated[k] = v
                elif k=="compact_mode" and v in ("B","A"):
                    updated[k] = v
                elif k=="spoken_mode" and v in ("always","voice_only","off"):
                    updated["spoken_mode"] = v
                    updated["spoken"] = v!="off"
                    pending_spoken_mode = True
                elif k=="global_hotkey":
                    pending_global_hotkey = bool(v)
                elif k=="audio_ducking":
                    pending_audio_ducking = bool(v)
                elif k=="command_window":
                    pending_command_window = bool(v)
                elif k=="command_window_sec" and type(v) is int and 4<=v<=20:
                    pending_command_window_sec = int(v)
                elif k=="music_target" and v in ("yandex_music","non_browser"):
                    updated["music_target"] = v
            self.options_pending_ui = None
        if not recording and not pending_spoken_mode:
            if not updated["spoken"]:
                updated["spoken_mode"] = "off"
            elif updated.get("spoken_mode","off")=="off":
                updated["spoken_mode"] = "always"
        if recording:
            if updated["quality"] not in (0,1) or updated["bitrate"] not in (96000,128000,192000):
                self.recording_saved.setText("Проверьте качество и битрейт записи. Настройки не изменены.")
                return
        else:
            if updated["headphones"] and updated["headphones"]==updated["speakers"]:
                self.saved.setText("Выберите разные выходы для наушников и колонок. Настройки не изменены.")
                return
            from .targets import sites
            try:
                allowed = sites(self.sites.text())
            except ValueError:
                self.saved.setText("Проверьте список доменов. Настройки не изменены.")
                return
            if updated["model"]=="large" and not self.port.assets.pack.present():
                self.saved.setText("Сначала импортируйте большую модель. Настройки не изменены.")
                return
        path = self.host.profile.path/"settings.json"
        existing_has_prefs = False
        existing_prefs = {}
        if path.exists():
            try:
                raw_disk = json.loads(path.read_bytes())
                if isinstance(raw_disk,dict) and isinstance(raw_disk.get("user_prefs"),dict):
                    existing_has_prefs = True
                    existing_prefs = _validate_ergonomic_prefs(raw_disk["user_prefs"])
            except (OSError,ValueError):
                pass
        payload = {k:updated.get(k,DEFAULTS[k]) for k in DEFAULTS} | dict.fromkeys(SESSION_OPTIONS,False)
        if self.modern_active or self.lab_installed or updated.get("ui_mode")=="modern" or existing_has_prefs:
            user_prefs = dict(existing_prefs)
            if recording:
                for k in ("capture","record_mic","loopback"):
                    user_prefs[k] = bool(updated.get(k,False))
            else:
                for k in ("spoken","network","interrupt","finish_phrase","system","tray"):
                    user_prefs[k] = bool(updated.get(k,False))
                if updated.get("spoken_mode") in ("always","voice_only","off"):
                    user_prefs["spoken_mode"] = updated["spoken_mode"]
                    user_prefs["spoken"] = updated["spoken_mode"]!="off"
                if updated.get("voice") in ("irina","pavel","ruslan","edge"):
                    user_prefs["voice"] = updated["voice"]
                if type(updated.get("gain")) is int and 0<=updated["gain"]<=100:
                    user_prefs["gain"] = updated["gain"]
                if type(updated.get("speed")) is int and 70<=updated["speed"]<=150:
                    user_prefs["speed"] = updated["speed"]
                if updated.get("compact_mode") in ("B","A"):
                    user_prefs["compact_mode"] = updated["compact_mode"]
                if updated.get("music_target") in ("yandex_music","non_browser"):
                    user_prefs["music_target"] = updated["music_target"]
                if pending_global_hotkey is not None:
                    user_prefs["global_hotkey"] = bool(pending_global_hotkey)
                elif "global_hotkey" in self.options and type(self.options["global_hotkey"]) is bool:
                    user_prefs["global_hotkey"] = self.options["global_hotkey"]
                if pending_audio_ducking is not None:
                    user_prefs["audio_ducking"] = bool(pending_audio_ducking)
                elif "audio_ducking" in self.options and type(self.options["audio_ducking"]) is bool:
                    user_prefs["audio_ducking"] = self.options["audio_ducking"]
                if pending_command_window is not None:
                    user_prefs["command_window"] = bool(pending_command_window)
                elif "command_window" in self.options and type(self.options["command_window"]) is bool:
                    user_prefs["command_window"] = self.options["command_window"]
                if pending_command_window_sec is not None:
                    user_prefs["command_window_sec"] = int(pending_command_window_sec)
                elif ("command_window_sec" in self.options and type(self.options["command_window_sec"]) is int
                      and 4<=self.options["command_window_sec"]<=20):
                    user_prefs["command_window_sec"] = int(self.options["command_window_sec"])
            user_prefs.pop("recycle",None)
            payload["user_prefs"] = user_prefs
        ok,cleaned = self._atomic_write_settings(payload)
        if not ok:
            message = "Ошибка сохранения. Настройки не изменены."
            if not cleaned:
                message += " Не удалось подтвердить удаление временного файла."
            (self.recording_saved if recording else self.saved).setText(message)
            return
        if recording:
            if updated!=self.options:
                if self.host.pending:
                    self.host.cancel()
                if self.starting_capture():
                    self.cancel_background()
                self.options.update(updated)
            self.recording_saved.setText("Настройки записи применены")
            return
        if self.starting_capture():
            # Reset voice approvals without cancelling the recorder's independent start.
            self.quiet()
            self.client.voice.reset()
        else:
            self.cancel()
        model_changed = updated["model"]!=self.options["model"]
        self.options.update(updated)
        if pending_global_hotkey is not None:
            self.options["global_hotkey"] = bool(pending_global_hotkey)
        if pending_audio_ducking is not None:
            self.options["audio_ducking"] = bool(pending_audio_ducking)
        if pending_command_window is not None:
            self.options["command_window"] = bool(pending_command_window)
            if not self.options["command_window"] and self._command_window_open:
                self.close_command_window(reset_duck=True)
        if pending_command_window_sec is not None:
            self.options["command_window_sec"] = int(pending_command_window_sec)
            if self._command_window_open:
                self._command_window_remaining = min(
                    self._command_window_remaining,
                    float(self.options["command_window_sec"]),
                )
        if not self.options.get("audio_ducking",False):
            self._voice_duck_turn = False
            self.ducker.restore(instant=True)
        spoken_w = self.widgets.get("spoken")
        if isinstance(spoken_w,QCheckBox) and spoken_w.isChecked()!=bool(self.options["spoken"]):
            spoken_w.blockSignals(True)
            try:
                spoken_w.setChecked(bool(self.options["spoken"]))
            finally:
                spoken_w.blockSignals(False)
        if self.modern_shell is not None:
            self.modern_shell.sync_spoken_mode_from_desktop()
        self.port.sites = allowed if updated["network"] else frozenset()
        if not updated["network"]:
            self.sites.clear()
        if model_changed and not self.worker and (updated["model"]!="large" or self.speech.secondary.state!="ready"):
            self.speech.secondary.close()
            self.speech.name = "small" if self.speech.model else None
        self.sync_edge_prewarm()
        if self.modern_active or getattr(self.host,"policy","strict_lab")=="ergonomic":
            self.saved.setText("Сохранено. Ваши настройки запомнены (очистка корзины сбрасывается при перезапуске).")
        else:
            self.saved.setText("Сохранено. Чувствительные разрешения сбросятся при перезапуске.")

    def refresh_facts(self):
        self.facts.clear()
        for fact in self.host.memory.records():
            value = phrase_label(fact["value"]) if fact["kind"]=="phrase" else fact["value"]
            context = self.context.itemText(self.context.findData(fact["context"]))
            if fact["kind"]=="alias":
                value = self.app_choice.itemText(self.app_choice.findData(value))
            elif fact["kind"]=="duration":
                value += " с"
            self.facts.addItem(f"{context}    ·    {fact['name']}   →   {value}")
            self.facts.item(self.facts.count()-1).setToolTip(fact["id"])
            self.facts.item(self.facts.count()-1).setData(Qt.UserRole,fact["id"])

    def reset_meaning(self):
        self.meaning.setCurrentIndex(0)
        self.lesson_note.setText("")

    def listen_sample(self):
        if self.worker or self.host.dictating() or self.phrase.text():
            self.lesson_note.setText("Освободите поле, завершите диктовку и отключите дежурство.")
            return
        self.cancel()
        opts = self.options.copy()
        opts["finish_phrase"] = False
        self.audio("sample",lambda cancel:self.speech.hear(opts,cancel))

    def teach_phrase(self):
        key = self.meaning.currentData()
        if self.worker or not key or self.host.dictating():
            self.lesson_note.setText("Завершите ввод и выберите смысл фразы.")
            return
        value = str(self.duration.value()) if key=="SET_TIMER" else key
        self.cancel()
        try:
            proposal = self.client.invoke("teach","phrase",self.phrase.text(),value)
        except ValueError as exc:
            self.lesson_note.setText({"already_bound":"Фраза уже занята. Сначала отзовите прежнюю привязку.",
                "reserved_phrase":"Это уже команда. Выберите другую фразу."}.get(str(exc),
                "Выберите другую короткую фразу без команд, чисел и отрицания."))
            return
        result = self.handle(proposal)
        if result and result["status"]=="LEARNED":
            self.phrase.clear()
            self.lesson_note.setText("Фраза сохранена в текущем контексте.")
        else:
            self.lesson_note.setText("Фраза не сохранена.")

    def memory(self,command):
        self.client.invoke(command)
        self.refresh_facts()

    def teach(self):
        try:
            kind = self.kind.currentData()
            value = self.app_choice.currentData() if kind=="alias" else str(self.seconds.value())
            self.cancel()
            result = self.handle(self.client.invoke("teach",kind,self.word.text().strip(),value))
            if result and result["status"]=="LEARNED":
                self.word.clear()
        except ValueError:
            QMessageBox.warning(self,"Привязка","Проверьте тип, русское имя и значение.")

    def erase(self):
        item = self.facts.currentItem()
        if item and self.confirm("Удалить выбранную привязку и отозвать разрешение?\n"+item.text()):
            self.client.invoke("erase",item.data(Qt.UserRole))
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
        return self.decision(dialog)==QMessageBox.Yes

    def decision(self,dialog):
        previous,self.confirming = self.confirming,True
        try:
            return dialog.exec()
        finally:
            self.confirming = previous
            # The worker may have finished inside the nested Qt event loop.
            if self.last_indication and self.last_indication.core==Core.CONFIRMING:
                self.refresh_audio()

    def show_correction(self,text=""):
        from .search import protected
        self.correction = None
        if (text and not protected(text) and len(text)<=120 and phrase_allowed(phrase_key(text))
                and not self.host.dictating() and not self.host.pending):
            self.correction = (text,self.host.context,self.host.epoch)
        self.learn_input.setVisible(bool(self.correction))

    def transfer_lesson(self):
        item = self.correction
        if not item:
            return
        text,context,epoch = item
        if (context!=self.host.context or epoch!=self.host.epoch or self.host.pending or
                self.host.dictating() or self.phrase.text() or self.worker and not self.client.voice.output):
            self.show_correction()
            self.write("Память","Проверьте контекст и поле в разделе памяти. Ничего не перенесено.")
            return
        self.cancel()
        self.select(2)
        self.fill_lesson(text)
        self.phrase.setFocus()

    def fill_lesson(self,text):
        self.phrase.setText(phrase_key(text))
        self.reset_meaning()
        self.lesson_note.setText("Проверьте фразу и выберите смысл. Пока ничего не сохранено.")
        language = self.port.language
        suggestion = language.choice(text)
        if suggestion in PHRASE_ACTIONS and not language.suggestion(text):
            return
        index = self.meaning.findData(suggestion)
        if index>0:
            self.lesson_note.setText("Возможный смысл по оценке NLU · "+self.meaning.itemText(index))

    def offer(self,phrase=None):
        self.show_correction()
        self.draft = phrase
        self.use_draft.setVisible(bool(phrase))
        self.hint.setText("Предложение · "+phrase if phrase else "")

    def copy_draft(self):
        if self.draft and not self.text.text():
            phrase = self.draft
            self.cancel()
            self.text.setText(phrase)
            self.text.setFocus()

    def submit(self):
        text = self.text.text().strip()
        self.text.clear()
        if text:
            self.send(text,typed=True)

    def send(self,text,typed=False):
        if not typed and self.host.dictating() and text not in ("выключи диктовку","останови запись"):
            self.write("Скайнет","Сначала завершите диктовку.")
            self.select(0)
            return
        from .language import parse
        # A proposed stop must not do the work of the confirmed command.
        control = not self.host.pending and parse(text).skill in ("STOP_LISTEN","STOP_TALKING")
        if not control or not self.client.voice.sample:
            self.select(0)
        reply = ""
        if not control:
            self.quiet()
            reply = self.client.voice.enter_text()
        self.offer()
        self.write("Вы",text)
        result = self.client.invoke("text",text,reply)
        self.handle(result,control=control)
        if typed and not reply and result.get("code")=="unsupported":
            self.show_correction(text)

    def handle(self,result,*,voice=False,control=False):
        control = control or (result.get("code")=="windows" and
                               result["preview"]["skill"] in ("STOP_LISTEN","STOP_TALKING"))
        teach = (voice and result.get("code")=="windows" and result["preview"]["skill"]=="START_LEARNING"
                 and not result["preview"].get("evidence"))
        while result.get("status")=="ASK" and result["code"] not in QUESTIONS:
            from .responses import preview
            if not self.confirm(preview(result)):
                if control or (result.get("code")=="windows" and result["preview"]["skill"]=="STOP_RECORDING"):
                    self.host.cancel()
                else:
                    self.cancel()
                self.write("Скайнет","Отменено.")
                return
            if result["code"]=="windows" and result["preview"]["skill"]=="LOCK_SCREEN":
                self.stop_audio()
            result = self.client.invoke("approve",result["nonce"])
        if result["status"]=="WAITING":
            self.warm_edge_socket_if_ready()
            if result.get("code")=="recording_busy":
                self.write("Скайнет",result["message"])
                self.capture_state()
                return result
            self.background_epoch = self.host.epoch
            if result.get("code")=="audio_busy":
                self.stop_request.hide()
                self.write("Скайнет",result["message"])
                return result
            if result.get("code")=="capture_start":
                self.capture_state()
            label = {"capture_start":"Отменить запуск записи","close_busy":"Отменить до закрытия",
                     "window_lookup":"Отменить проверку окна","close_lookup":"Отменить проверку программы",
                     "launch_lookup":"Отменить подготовку запуска","launch_busy":"Отменить до запуска",
                     "copy_busy":"Отменить копию","media_lookup":"Отменить поиск плеера",
                     "yandex_music_launch":"Запускаю Яндекс Музыку…",
                     "media_busy":"Отменить до отправки"}.get(result.get("code"),"Не ждать ответ")
            self.stop_request.setText(label)
            self.stop_request.setEnabled(True)
            self.stop_request.show()
            self.write("Скайнет",result["message"])
            return result
        answer = result["message"]
        self.offer(result.get("suggestion"))
        if self.draft:
            answer += "  Проверьте предложенный черновик."
        if result.get("status")=="LEARNED":
            self.refresh_facts()
        self.write("Скайнет",answer)
        if teach and result["status"]=="SUCCEEDED" and result.get("skill")=="START_LEARNING":
            teaching.listen(self)
            return result
        if result.get("skill","").startswith("AUDIO_OUTPUT_"):
            self.enumerate_outputs()
            if result["status"]=="UNKNOWN":
                return result
        question = result.get("code") in QUESTIONS or result.get("followup",{}).get("code") in QUESTIONS
        if (not control and self.should_speak_result(result,source="voice" if voice else "text")
                and (question or not self.host.pending)):
            from .responses import spoken_reply
            ergo = bool(self.modern_active or getattr(self.host,"policy","strict_lab")=="ergonomic")
            phrase = spoken_reply(result,answer,ergonomic=ergo)
            self.speak_reply(phrase,skill=result.get("skill") or result.get("action"))
        return result

    def get_spoken_mode(self) -> str:
        mode = self.options.get("spoken_mode","off")
        if mode not in ("always","voice_only","off"):
            mode = "off"
        if not self.options.get("spoken",False):
            return "off"
        return "always" if mode=="off" else mode

    def set_spoken_mode(self,mode: str,*,persist: bool = True) -> str:
        check(mode in ("always","voice_only","off"),"spoken_mode")
        self.options["spoken_mode"] = mode
        self.options["spoken"] = mode!="off"
        if persist and (self.modern_active or self.lab_installed):
            self.save_user_prefs({"spoken_mode":mode,"spoken":mode!="off"})
        spoken_w = self.widgets.get("spoken")
        if isinstance(spoken_w,QCheckBox) and spoken_w.isChecked()!=(mode!="off"):
            spoken_w.blockSignals(True)
            try:
                spoken_w.setChecked(mode!="off")
            finally:
                spoken_w.blockSignals(False)
        if self.modern_shell is not None:
            self.modern_shell.sync_spoken_mode_from_desktop()
            sp = getattr(self.modern_shell,"settings_page",None)
            controls = getattr(sp,"_controls",None)
            if sp is not None and isinstance(controls,dict) and "spoken_mode" in controls:
                prev_sync = getattr(sp,"_syncing",False)
                sp._syncing = True
                try:
                    cb = controls["spoken_mode"]
                    idx = cb.findData(mode)
                    if idx>=0:
                        cb.setCurrentIndex(idx)
                    chk = controls.get("spoken")
                    if isinstance(chk,QCheckBox):
                        chk.setChecked(mode!="off")
                finally:
                    sp._syncing = prev_sync
        self.sync_edge_prewarm()
        return mode

    def set_compact_mode(self,mode: str,*,persist: bool = True) -> str:
        check(mode in ("B","A"),"compact_mode")
        self.options["compact_mode"] = mode
        if persist and (self.modern_active or self.lab_installed or self.options.get("ui_mode")=="modern"):
            self.save_user_prefs({"compact_mode":mode})
        if self.modern_shell is not None:
            sp = getattr(self.modern_shell,"settings_page",None)
            controls = getattr(sp,"_controls",None)
            if sp is not None and isinstance(controls,dict) and "compact_mode" in controls:
                cb = controls["compact_mode"]
                if isinstance(cb,QComboBox):
                    idx = cb.findData(mode)
                    if idx>=0 and cb.currentIndex()!=idx:
                        prev_sync = getattr(sp,"_syncing",False)
                        sp._syncing = True
                        try:
                            cb.setCurrentIndex(idx)
                        finally:
                            sp._syncing = prev_sync
        return mode

    def save_compact_pos(self,x: int,y: int) -> None:
        if type(x) is bool or type(y) is bool:
            return
        try:
            pos = [int(x),int(y)]
        except (TypeError,ValueError):
            return
        self.options["compact_pos"] = pos
        if self.modern_active or self.lab_installed or self.options.get("ui_mode")=="modern":
            self.save_user_prefs({"compact_pos":pos})

    def set_global_hotkey(self,enabled: bool,*,persist: bool = False) -> bool:
        val = bool(enabled)
        self.options["global_hotkey"] = val
        if persist and (self.modern_active or self.lab_installed or self.options.get("ui_mode")=="modern"):
            self.save_user_prefs({"global_hotkey":val})
        if self.modern_shell is not None:
            sp = getattr(self.modern_shell,"settings_page",None)
            controls = getattr(sp,"_controls",None)
            if sp is not None and isinstance(controls,dict) and "global_hotkey" in controls:
                chk = controls["global_hotkey"]
                if isinstance(chk,QCheckBox) and chk.isChecked()!=val:
                    prev_sync = getattr(sp,"_syncing",False)
                    sp._syncing = True
                    try:
                        chk.setChecked(val)
                    finally:
                        sp._syncing = prev_sync
            if hasattr(self.modern_shell,"set_global_hotkey_enabled") and getattr(
                getattr(self.modern_shell,"state",None),"global_hotkey",None
            )!=val:
                self.modern_shell.set_global_hotkey_enabled(val)
        return val

    def set_audio_ducking(self,enabled: bool,*,persist: bool = False) -> bool:
        val = bool(enabled)
        self.options["audio_ducking"] = val
        if persist and (self.modern_active or self.lab_installed or self.options.get("ui_mode")=="modern"):
            self.save_user_prefs({"audio_ducking":val})
        if self.modern_shell is not None:
            sp = getattr(self.modern_shell,"settings_page",None)
            controls = getattr(sp,"_controls",None)
            if sp is not None and isinstance(controls,dict) and "audio_ducking" in controls:
                chk = controls["audio_ducking"]
                if isinstance(chk,QCheckBox) and chk.isChecked()!=val:
                    prev_sync = getattr(sp,"_syncing",False)
                    sp._syncing = True
                    try:
                        chk.setChecked(val)
                    finally:
                        sp._syncing = prev_sync
        if not val:
            self._voice_duck_turn = False
            self.ducker.restore(instant=True)
        else:
            self._sync_audio_ducking()
        return val

    def is_command_window_enabled(self) -> bool:
        if self.exiting or self.host.closed:
            return False
        if not (self.modern_active or getattr(self.host,"policy","strict_lab")=="ergonomic"):
            return False
        return bool(self.options.get("command_window",True))

    def command_window_seconds(self) -> int:
        raw = self.options.get("command_window_sec",8)
        if type(raw) is int and 4<=raw<=20:
            return raw
        return 8

    def is_command_window_open(self) -> bool:
        return bool(
            self._command_window_open
            and self.standby
            and not self.exiting
            and not self.host.closed
            and not self.host.dictating()
        )

    def set_command_window(self,enabled: bool,seconds: int | None = None,*,persist: bool = False) -> tuple[bool,int]:
        val = bool(enabled)
        self.options["command_window"] = val
        updates = {"command_window":val}
        if seconds is not None and type(seconds) is int and 4<=seconds<=20:
            self.options["command_window_sec"] = int(seconds)
            updates["command_window_sec"] = int(seconds)
        if persist and (self.modern_active or self.lab_installed or self.options.get("ui_mode")=="modern"):
            self.save_user_prefs(updates)
        if not val and self._command_window_open:
            self.close_command_window(reset_duck=True)
        elif val and self._command_window_open:
            self._command_window_remaining = min(
                self._command_window_remaining,
                float(self.command_window_seconds()),
            )
        if self.modern_shell is not None:
            sp = getattr(self.modern_shell,"settings_page",None)
            controls = getattr(sp,"_controls",None)
            if sp is not None and isinstance(controls,dict):
                prev_sync = getattr(sp,"_syncing",False)
                sp._syncing = True
                try:
                    chk = controls.get("command_window")
                    if isinstance(chk,QCheckBox) and chk.isChecked()!=val:
                        chk.setChecked(val)
                    spin = controls.get("command_window_sec")
                    if isinstance(spin,QSpinBox) and spin.value()!=self.command_window_seconds():
                        spin.setValue(self.command_window_seconds())
                finally:
                    sp._syncing = prev_sync
        return (val,self.command_window_seconds())

    def _is_user_speaking_in_cw(self) -> bool:
        if not (self._command_window_listening and self.worker is not None and self.stop_event is not None):
            return False
        if self.stop_event.kind!="listen" or not self.stop_event.available():
            return False
        if bool(getattr(self.stop_event,"user_speaking",False)):
            return True
        return float(getattr(self.stop_event,"level",0.0))>=0.05

    def _command_window_has_blocking_state(self) -> bool:
        if QApplication.activeModalWidget() is not None:
            return True
        if self.host.pending is not None:
            return True
        bg = self.port.background
        if bg is not None and not getattr(bg,"capture",None) and not bg.cancelled.is_set():
            return True
        if self.modern_shell is not None:
            st = getattr(self.modern_shell,"state",None)
            if st is not None and (
                st.has_active_decision()
                or st.has_active_clarification()
                or bool(getattr(st,"waiting_label",""))
                or getattr(st,"pending_dictation",None) is not None
            ):
                return True
        return False

    def _command_window_should_pause(self) -> bool:
        if not self._command_window_open:
            return False
        if self._command_window_paused or self._processing_voice_turn:
            return True
        if self.deferred_reply is not None and self.get_spoken_mode()!="off":
            return True
        if (self.worker is not None and self.stop_event is not None
                and self.stop_event.kind in ("speak","preview","prepare","sample","example")):
            return True
        if self._command_window_has_blocking_state():
            return True
        if self._is_user_speaking_in_cw():
            return True
        return False

    def _advance_command_window_clock(self) -> None:
        if not self._command_window_open:
            return
        now = float(self._cw_clock())
        if self._command_window_should_pause():
            self._command_window_last_ts = now
            return
        dt = max(0.0,now-self._command_window_last_ts)
        self._command_window_last_ts = now
        self._command_window_remaining = max(0.0,self._command_window_remaining-dt)

    def command_window_status(self) -> tuple[bool,int,bool]:
        if not self.is_command_window_open():
            return (False,0,False)
        self._advance_command_window_clock()
        paused = self._command_window_should_pause()
        rem = min(self.command_window_seconds(),max(0,int(math.ceil(self._command_window_remaining))))
        return (True,rem,paused)

    def open_command_window(self,*,paused: bool = True) -> bool:
        if (not self.is_command_window_enabled() or not self.standby
                or self.exiting or self.host.closed or self.host.dictating()):
            return False
        self._command_window_open = True
        self._command_window_paused = bool(paused)
        self._command_window_remaining = float(self.command_window_seconds())
        self._command_window_last_ts = float(self._cw_clock())
        if not paused and not self._command_window_timer.isActive():
            self._command_window_timer.start()
        return True

    def pause_command_window(self) -> None:
        if not self._command_window_open:
            return
        self._advance_command_window_clock()
        self._command_window_paused = True
        self._command_window_last_ts = float(self._cw_clock())

    def reset_command_window_timer(self) -> bool:
        if (not self._command_window_open or not self.is_command_window_enabled()
                or not self.standby or self.exiting or self.host.closed or self.host.dictating()):
            return False
        self._command_window_paused = False
        self._command_window_remaining = float(self.command_window_seconds())
        self._command_window_last_ts = float(self._cw_clock())
        if not self._command_window_timer.isActive():
            self._command_window_timer.start()
        return True

    def close_command_window(self,*,reset_duck: bool = True) -> None:
        self._command_window_open = False
        self._command_window_paused = False
        self._command_window_remaining = 0.0
        self._command_window_last_ts = 0.0
        self._command_window_listening = False
        self._cw_slice_seconds = 0.0
        self._cw_slice_started = 0.0
        self._command_window_suppress_duck = False
        self._unduck_after_reply = False
        if self._command_window_timer.isActive():
            self._command_window_timer.stop()
        if reset_duck:
            self._voice_duck_turn = False
            self._sync_audio_ducking()

    def mark_unduck_after_reply(self,skill: str | None) -> bool:
        if str(skill or "") in _UNDUCK_AFTER_REPLY_SKILLS:
            self._unduck_after_reply = True
            return True
        return False

    def _open_command_window_listen(self) -> bool:
        if (not self.is_command_window_open() or self.stopping() or self.worker is not None):
            return False
        self._advance_command_window_clock()
        if self._command_window_should_pause():
            return False
        if self._command_window_remaining<=0.25:
            self.close_command_window(reset_duck=True)
            return False
        slice_sec = max(1,min(9,int(math.ceil(self._command_window_remaining))))
        opts = dict(self.options,seconds=slice_sec,finish_phrase=True,ergonomic_chain=True)
        self.warm_edge_socket_if_ready()
        self.client.voice.awaiting = None
        self._cw_slice_seconds = float(slice_sec)
        self._cw_slice_started = float(self._cw_clock())
        self._command_window_listening = True
        choices = not self.host.pending and not self.host.dictating()
        self.audio("listen",lambda cancel:self.speech.hear(opts,cancel,choices=choices),wake=False)
        if self.worker is None:
            self._command_window_listening = False
            self._cw_slice_seconds = 0.0
            self._cw_slice_started = 0.0
            return False
        return True

    def _tick_command_window(self) -> None:
        if not self.is_command_window_open():
            if self._command_window_open or self._command_window_timer.isActive():
                self.close_command_window(reset_duck=False)
            return
        self._advance_command_window_clock()
        if self._command_window_should_pause():
            return
        if self._command_window_remaining<=0.0:
            was_listening = bool(
                self._command_window_listening
                and self.worker is not None
                and self.stop_event is not None
                and self.stop_event.kind=="listen"
            )
            self.close_command_window(reset_duck=True)
            if was_listening:
                self.ticket = None
                self.client.voice.window = None
                self.stop_event.set()
                self.refresh_audio()
            elif self.worker is None and self.standby:
                self.schedule_resume(40)

    def _audio_ducking_allowed(self) -> bool:
        if self.exiting or self.host.closed:
            return False
        if not (self.modern_active or getattr(self.host,"policy","strict_lab")=="ergonomic"):
            return False
        if not bool(self.options.get("audio_ducking",False)):
            return False
        if not self.ducker.has_custom_provider:
            if self.smoke:
                return False
            app = QApplication.instance()
            if app is not None and app.platformName().lower()=="offscreen":
                return False
        return True

    def maybe_recover_audio_ducking(self) -> int:
        if self.exiting or self.host.closed:
            return 0
        if not (self.modern_active or getattr(self.host,"policy","strict_lab")=="ergonomic"):
            return 0
        if not self.ducker.has_custom_provider:
            if self.smoke:
                return 0
            app = QApplication.instance()
            if app is not None and app.platformName().lower()=="offscreen":
                return 0
        return self.ducker.recover_from_disk()

    def maybe_heal_own_audio_session(self) -> bool:
        if self.exiting or self.host.closed:
            return False
        if not self.ducker.has_custom_provider:
            if self.smoke:
                return False
            app = QApplication.instance()
            if app is not None and app.platformName().lower()=="offscreen":
                return False
        return self.ducker.heal_own_session_volume()

    def _has_unconsumed_decision_direct_listen(self) -> bool:
        if not self._direct_decision_nonce or self.host.closed:
            return False
        if getattr(self.host,"policy","strict_lab")!="ergonomic":
            return False
        p = self.host.pending
        return bool(
            p
            and p[0]==self._direct_decision_nonce
            and p[2] in ("windows","action","replace")
            and self.host.clock()<p[1]
        )

    def arm_decision_direct_listen(self,nonce: str,*,allow_rearm: bool = False) -> bool:
        if not nonce or self.host.closed or getattr(self.host,"policy","strict_lab")!="ergonomic":
            return False
        p = self.host.pending
        if not (p and p[0]==nonce and p[2] in ("windows","action","replace") and self.host.clock()<p[1]):
            return False
        if not allow_rearm and self._consumed_decision_nonce==nonce:
            return False
        if allow_rearm and self._consumed_decision_nonce==nonce:
            self._consumed_decision_nonce = None
        self._direct_decision_nonce = nonce
        return True

    def pause_standby_address(self,*,join_timeout: float = 1.0) -> bool:
        if self.worker is None or self.stop_event is None or self.stop_event.kind!="address":
            return False
        worker = self.worker
        self.ticket = None
        self.client.voice.listener = None
        self.stop_event.set()
        if isinstance(worker,threading.Thread):
            if worker.is_alive() and worker is not threading.current_thread():
                worker.join(timeout=max(0.0,float(join_timeout)))
            if not worker.is_alive():
                self.worker = None
                self.audio_id = None
                self.indicator.stop()
        else:
            self.worker = None
            self.audio_id = None
            self.indicator.stop()
        self.refresh_audio()
        return True

    def pause_audio_for_lock(self,*,join_timeout: float = 0.6) -> bool:
        """Pause active audio/standby worker synchronously before LOCK_SCREEN while keeping standby=True."""
        self.deferred_reply = None
        self._pending_ptt = False
        self._ptt_cancelled = False
        self._direct_decision_nonce = None
        self._direct_clarify_nonce = None
        if self._command_window_open:
            self.close_command_window(reset_duck=False)
        worker = self.worker
        stop_evt = self.stop_event
        if worker is not None:
            self.ticket = None
            if stop_evt is not None:
                if stop_evt.kind=="address":
                    self.client.voice.listener = None
                elif stop_evt.kind=="listen":
                    self.client.voice.window = None
                    if hasattr(self.client.voice,"discard_preview"):
                        self.client.voice.discard_preview()
                elif stop_evt.kind in ("speak","preview"):
                    self.client.voice.output = None
                    self.skip_reply.setEnabled(False)
                stop_evt.set()
            if isinstance(worker,threading.Thread):
                if worker.is_alive() and worker is not threading.current_thread():
                    worker.join(timeout=max(0.0,float(join_timeout)))
                if not worker.is_alive():
                    self.worker = None
                    self.audio_id = None
                    self.indicator.stop()
            else:
                self.worker = None
                self.audio_id = None
                self.indicator.stop()
        self.refresh_audio()
        self._sync_audio_ducking(instant_restore=True)
        return self.worker is None

    def open_decision_direct_listen(self,*,seconds: int = 7) -> bool:
        if self.exiting or self.stopping() or self.host.closed or not self._has_unconsumed_decision_direct_listen():
            return False
        if self.worker is not None:
            if self.stop_event is not None and self.stop_event.kind=="address":
                self.pause_standby_address()
            if self.worker is not None:
                return False
        nonce = self._direct_decision_nonce
        self._direct_decision_nonce = None
        self._consumed_decision_nonce = nonce
        opts = dict(self.options,seconds=max(2,min(9,int(seconds))))
        if self.speech.name!=opts["model"]:
            self._direct_decision_nonce = nonce
            self._consumed_decision_nonce = None
            def load(cancel):
                self.speech.load(opts["model"])
                return not cancel.is_set()
            self.audio("prepare",load)
            return bool(self.worker is not None)
        self.warm_edge_socket_if_ready()
        self._voice_duck_turn = True
        self.audio("listen",lambda cancel:self.speech.hear(opts,cancel,choices=False),wake=False)
        return bool(self.worker is not None)

    def _has_unconsumed_clarify_direct_listen(self) -> bool:
        if not self._direct_clarify_nonce or self.host.closed:
            return False
        if getattr(self.host,"policy","strict_lab")!="ergonomic":
            return False
        if self.modern_shell is None:
            return False
        clar = getattr(getattr(self.modern_shell,"state",None),"pending_clarification",None)
        return bool(
            clar is not None
            and clar.nonce==self._direct_clarify_nonce
            and clar.code in ("reminders_speak","voice_update_confirm")
            and self.host.clock()<clar.until
        )

    def arm_clarify_direct_listen(self,nonce: str) -> bool:
        if not nonce or self.host.closed or getattr(self.host,"policy","strict_lab")!="ergonomic":
            return False
        if self._consumed_clarify_nonce==nonce:
            return False
        self._direct_clarify_nonce = nonce
        return True

    def open_clarify_direct_listen(self,*,seconds: int = 7) -> bool:
        if self.exiting or self.stopping() or self.host.closed or not self._has_unconsumed_clarify_direct_listen():
            return False
        if self.worker is not None:
            if self.stop_event is not None and self.stop_event.kind=="address":
                self.pause_standby_address()
            if self.worker is not None:
                return False
        nonce = self._direct_clarify_nonce
        self._direct_clarify_nonce = None
        self._consumed_clarify_nonce = nonce
        opts = dict(self.options,seconds=max(2,min(9,int(seconds))))
        if self.speech.name!=opts["model"]:
            self._direct_clarify_nonce = nonce
            self._consumed_clarify_nonce = None
            def load(cancel):
                self.speech.load(opts["model"])
                return not cancel.is_set()
            self.audio("prepare",load)
            return bool(self.worker is not None)
        self.warm_edge_socket_if_ready()
        self._voice_duck_turn = True
        self.audio("listen",lambda cancel:self.speech.hear(opts,cancel,choices=False),wake=False)
        return bool(self.worker is not None)

    def _should_hold_ducking(self) -> bool:
        if not self._audio_ducking_allowed():
            return False
        active_kind = self.stop_event.kind if (self.worker is not None and self.stop_event is not None) else ""
        if active_kind in ("speak","preview","sample","example"):
            return True
        if active_kind=="listen":
            if self._command_window_listening and self._command_window_suppress_duck:
                return False
            return True
        if active_kind=="prepare" and (
            self._voice_duck_turn or self._pending_ptt
            or self._has_unconsumed_decision_direct_listen()
            or self._has_unconsumed_clarify_direct_listen()
        ):
            return True
        if self.deferred_reply is not None and self.get_spoken_mode()!="off":
            return True
        if self._pending_ptt or self._processing_voice_turn:
            return True
        if self._has_unconsumed_decision_direct_listen() or self._has_unconsumed_clarify_direct_listen():
            return True
        follow = self.client.voice.awaiting
        if follow and follow[0]==self.host.epoch and self.host.clock()<follow[1]:
            return True
        if self._voice_duck_turn:
            if (
                self.modern_shell is not None
                and hasattr(self.modern_shell,"is_command_queue_active")
                and self.modern_shell.is_command_queue_active()
            ):
                return True
            bg = self.port.background
            if bg is not None and not getattr(bg,"capture",None) and not bg.cancelled.is_set():
                return True
            p = self.host.pending
            if self.standby and p and p[2] in QUESTIONS and self.host.clock()<p[1]:
                return True
        return False

    def _sync_audio_ducking(self,*,engage_turn: bool = False,instant_restore: bool = False) -> None:
        if engage_turn:
            self._voice_duck_turn = True
        if self._should_hold_ducking():
            self.ducker.duck()
        else:
            self._voice_duck_turn = False
            if self.ducker.is_active:
                if instant_restore:
                    self.ducker.restore(instant=True)
                else:
                    self.ducker.restore_async()

    def cycle_spoken_mode(self) -> str:
        cur = self.get_spoken_mode()
        nxt = {"always":"voice_only","voice_only":"off","off":"always"}.get(cur,"always")
        return self.set_spoken_mode(nxt)

    def should_speak_result(self,result: dict,*,source: str = "text") -> bool:
        if self.exiting or not isinstance(result,dict):
            return False
        if result.get("status")=="WAITING":
            return False
        if result.get("skill") in {"STOP_TALKING","STOP_LISTEN","LOCK_SCREEN","EXIT_SKYNETVS","RESTART_SKYNETVS","MUTE"}:
            return False
        if (
            getattr(self.host,"policy","strict_lab")=="ergonomic"
            and self.host.dictating()
            and getattr(self.port,"dictation",None)==("ergonomic_free",)
            and result.get("status")=="SUCCEEDED"
            and result.get("skill") in {"APPEND_DRAFT","PRESS_ENTER","PRESS_TAB","PRESS_BACKSPACE"}
        ):
            return False
        if result.get("code") in {"no_listener","no_playback","audio_busy","no_audio","ambiguous_stop"}:
            return False
        pending = self.host.pending
        if pending:
            kind = pending[2]
            if kind in QUESTIONS:
                pass
            elif getattr(self.host,"policy","strict_lab")=="ergonomic" and kind in ("windows","action","replace"):
                pass
            else:
                return False
        mode = self.get_spoken_mode()
        if mode=="off":
            return False
        if mode=="voice_only":
            return source=="voice"
        return True

    def speak_reply(self,phrase: str,*,skill: str | None = None):
        if not phrase or self.exiting:
            return
        if self.worker and self.ticket is None:
            # Only text for playback, never a command, review or approval.
            self.deferred_reply = (phrase,self.reply_binding(),self.host.clock()+15,skill)
        elif self.modern_active and self.worker is not None and self.stop_event is not None:
            kind = self.stop_event.kind
            if kind in ("speak","preview","address","listen"):
                # Preempt active playback or listener cleanly so the latest reply is never dropped.
                self.deferred_reply = (phrase,self.reply_binding(),self.host.clock()+15,skill)
                self.ticket = None
                if kind=="address":
                    self.client.voice.listener = None
                elif kind=="listen":
                    self.client.voice.window = None
                    if hasattr(self.client.voice,"discard_preview"):
                        self.client.voice.discard_preview()
                elif kind in ("speak","preview"):
                    self.skip_reply.setEnabled(False)
                self.stop_event.set()
                self.refresh_audio()
            elif kind=="prepare":
                # Keep Vosk model load running; completed("prepare") will drain deferred_reply first.
                self.deferred_reply = (phrase,self.reply_binding(),self.host.clock()+15,skill)
            else:
                self.say(phrase,skill=skill)
        else:
            self.say(phrase,skill=skill)

    def reply_binding(self):
        h = self.host
        return (h.context,h.epoch,h.pending[0] if h.pending else None,self.port.generation)

    def finish_handoff(self):
        item,self.deferred_reply = self.deferred_reply,None
        if not item or self.host.closed or self.get_spoken_mode()=="off" or QApplication.activeModalWidget():
            return
        if len(item)==4:
            text,binding,until,skill = item
        else:
            text,binding,until = item
            skill = None
        now = self.host.clock()
        pending = self.host.pending
        pending_ok = (
            not pending
            or (pending[2] in QUESTIONS and now<pending[1])
            or (getattr(self.host,"policy","strict_lab")=="ergonomic"
                and pending[2] in ("windows","action","replace") and now<pending[1])
        )
        if binding==self.reply_binding() and now<until and pending_ok:
            self.say(text,skill=skill)

    def cancel_background(self):
        if self.port.background and not self.port.background.cancelled.is_set():
            accepted = self.host.stop_background()
            self.stop_request.setEnabled(False)
            if self.starting_capture():
                self.write("Запись","Отменяю запуск. Проверю завершение процесса.")
                self.capture_state()
                return
            if self.port.background.audio:
                self.write("Скайнет","Запрос отменён." if accepted else "Ожидаю завершения проверки звука.")
                return
            if getattr(self.port.background,"observing",False):
                self.write("Скайнет","Отменяю проверку окна.")
                return
            if self.port.background.closing:
                self.write("Скайнет","Отменяю запрос на закрытие." if accepted else
                           "Остановить отправку уже нельзя. Проверяю закрытие окна.")
                return
            if self.port.background.launch:
                self.write("Скайнет","Отменяю запуск." if accepted else
                           "Запрос уже передан на запуск. Проверяю появление окна.")
                return
            if self.port.background.media:
                self.write("Скайнет","Отменяю запрос к плееру." if accepted else
                           "Остановить отправку уже нельзя. Проверяю результат.")
                return
            if self.port.background.transfer:
                self.write("Скайнет","Останавливаю копирование." if accepted else
                           "Завершаю сохранение. Отменить переименование уже нельзя.")
                return
            self.write("Скайнет","Ответ не будет показан. Отправленный запрос нельзя отозвать. "
                       "Дождитесь завершения для сверки в диагностике.")

    def starting_capture(self):
        return getattr(self.port.background,"capture",None) is not None

    def capture_access(self,key,checked):
        # Grant only on Apply. Revoke immediately, including while READY is pending.
        if checked or not self.options[key]:
            return
        self.options[key] = False
        try:
            self.host.cancel()
            if self.starting_capture():
                self.cancel_background()
            rec = self.port.recorder
            if rec.proc and rec.sources and not rec.closing:
                _,mic,loop = rec.sources
                if key=="capture" or (key=="record_mic" and mic) or (key=="loopback" and loop):
                    # Revocation cannot depend on a queued command retaining its grant.
                    # Reserve the pipe for shutdown unless the stop already owns it.
                    job = self.port.finalizing
                    if job and not job.stop() and (not job.done.is_set() or job.finalization.sent):
                        return
                    rec.shutdown()
                    self.write("Запись","Разрешение отозвано. Завершаю запись.")
                    self.capture_state()
        finally:
            if (self.modern_active or self.lab_installed) and (self.host.profile.path/"settings.json").exists():
                self.save_user_prefs({key:False})

    def receive_recording(self):
        if self.port.finalizing and not self.host.closed:
            result = self.client.invoke("collect_recording")
            if result:
                self.write("Запись",result["message"])
                if self.modern_active and self.modern_shell is not None:
                    self.modern_shell.on_recording_result(result)
                return result

    def capture_state(self):
        rec = self.port.recorder
        if self.starting_capture():
            stopping = self.port.background.cancelled.is_set()
            self.stop_capture.setEnabled(not stopping)
            self.capture_badge.show()
            self.capture_badge.setEnabled(not stopping)
            self.capture_badge.setText("Отменяю запуск…" if stopping else "Стоп · подготовка записи")
            self.tray.setToolTip("SkynetVS · "+self.capture_badge.text())
            return
        if rec.closing and rec.closing.done.is_set():
            self.settle_shutdown(rec)
        pending = self.port.finalizing or rec.closing
        if not pending and rec.proc and rec.proc.poll() is not None:
            try:
                rec.stop()
            except Exception:
                pass
            self.write("Запись","Процесс завершился самостоятельно. Проверьте файл в папке профиля.")
        active = bool(rec.proc)
        self.stop_capture.setEnabled(active and not pending)
        self.capture_badge.setVisible(active)
        self.capture_badge.setEnabled(not pending)
        if pending:
            self.capture_badge.setText("Проверяю запись…" if rec.proc and rec.proc.poll() is not None
                                       else "Завершаю запись…")
            self.tray.setToolTip("SkynetVS · "+self.capture_badge.text())
        elif active and rec.started:
            elapsed = int(time.monotonic()-rec.started)
            self.capture_badge.setText(f"●  Стоп   {elapsed//60:02}:{elapsed%60:02}")
            self.tray.setToolTip("SkynetVS · запись "+self.capture_badge.text())
        else:
            self.tray.setToolTip("SkynetVS")

    def receive_background(self):
        if not self.port.background:
            return
        job = self.port.background
        if getattr(job,"preparing",False) and QApplication.activeModalWidget() and not self.exiting:
            return
        copy = job.transfer
        result = self.client.invoke("collect_background")
        if self.modern_active and self.modern_shell is not None:
            if not result:
                self.modern_shell.update_background_progress(job)
                return
            epoch,self.background_epoch = self.background_epoch,None
            self.stop_request.hide()
            self.stop_request.setToolTip("")
            if result.get("status")=="WAITING":
                self.background_epoch = self.host.epoch
                self.modern_shell.on_background_result(result,epoch_matches=True)
                return
            epoch_matches = (epoch==self.host.epoch)
            if result.get("status")=="ASK" and (self.exiting or not epoch_matches):
                self.client.invoke("cancel")
                self.modern_shell.clear_waiting()
                self._sync_audio_ducking()
                return
            if result.get("status")=="ANSWER" and (self.exiting or not epoch_matches):
                self.modern_shell.clear_waiting()
                self._sync_audio_ducking()
                return
            self.modern_shell.on_background_result(result,epoch_matches=epoch_matches)
            if job.audio and result.get("status")=="UNKNOWN" and self.standby:
                self.end_listening()
            self._sync_audio_ducking()
            return
        if not result:
            if self.starting_capture():
                return
            if job.audio:
                return
            if job.guarded:
                if job.cancelled.is_set() or getattr(job,"claimed",False):
                    self.stop_request.setEnabled(False)
                    self.stop_request.setText("Отменяю…" if job.cancelled.is_set() else
                                              "Проверяю окно…" if job.window else "Проверяю плеер…")
                return
            if copy:
                if copy.cancelled.is_set() or copy.sealed:
                    self.stop_request.setEnabled(False)
                percent = int(100*copy.copied/copy.before[2][1])
                self.stop_request.setText("Останавливаю…" if copy.cancelled.is_set() else
                    "Сверяю копию…" if copy.sealed else f"Отменить копию · {percent}%")
                self.stop_request.setToolTip(copy.stage)
                return
            if self.port.background.cancelled.is_set() and self.stop_request.isEnabled():
                self.stop_request.setEnabled(False)
                self.write("Скайнет","Ответ больше не принимается. Ожидаю завершения запроса для сверки.")
            return
        epoch,self.background_epoch = self.background_epoch,None
        self.stop_request.hide()
        self.stop_request.setToolTip("")
        if result["status"]=="ANSWER":
            if not self.exiting and epoch==self.host.epoch:
                self.handle(result)
            return
        if result["status"]=="ASK":
            if self.exiting or epoch!=self.host.epoch:
                self.client.invoke("cancel")
                return
            self.handle(result)
            return
        answer = result["message"]
        self.write("Скайнет",answer)
        if job.audio:
            if result["status"]=="UNKNOWN" and self.standby:
                self.end_listening()
            return
        if (result["status"]=="SUCCEEDED" and not self.exiting and self.options["spoken"]
                and epoch==self.host.epoch and not self.worker and not self.host.pending
                and not self.client.voice.window and not self.client.voice.listener
                and not QApplication.activeModalWidget()):
            from .responses import spoken_reply
            ergo = bool(self.modern_active or getattr(self.host,"policy","strict_lab")=="ergonomic")
            self.say(spoken_reply(result,answer,ergonomic=ergo),skill=result.get("skill") or result.get("action"))

    def dismiss_question(self):
        self.cancel_background()
        self.offer()
        self.quiet()
        self.client.invoke("cancel")

    def cancel(self):
        self.announcements.clear()
        self.dismiss_question()

    def poll(self):
        self.receive_recording()
        if not self.host.closed:
            self.receive_background()
        if self.host.closed:
            self.stop_request.hide()
            if self.modern_active and self.modern_shell is not None:
                self.modern_shell.clear_waiting()
            self.poller.stop()
            self.stop_audio()
            self.host_note.setText("Требуется перезапуск")
            self.host_note.show()
            if self.port.recorder.proc or self.port.finalizing or self.starting_capture():
                self.exit()
            return
        try:
            notices = self.host.world.notices()
            self.inbox.refresh(notices)
            due = [(r.uid,r.body) for r in notices if r.status=="due"]
            self.capture_state()
            seconds = self.host.read("TIMER_STATUS")["value"]
            count = sum(not r.timer and r.status!="read" for r in notices)
            self.brief.setText(f"Таймер   {seconds} с     ·     "+("Диктовка" if self.host.dictating() else "Команды")
                               +("     ·     ПОДГОТОВКА ЗАПИСИ" if self.starting_capture() else
                                 "     ·     ЗАВЕРШЕНИЕ ЗАПИСИ" if self.port.finalizing or self.port.recorder.closing else
                                 "     ·     ИДЁТ ЗАПИСЬ" if self.port.recorder.proc else "")
                               +("     ·     Напоминаний " + str(count) if count else ""))
            for uid,body in due:
                if uid not in self.shown:
                    self.shown.add(uid)
                    self.write("Уведомление",body)
                    if self.tray.isVisible():
                        self.tray.showMessage("SkynetVS",body)
                    if self.get_spoken_mode()!="off":
                        self.announcements.append(uid)
            self.announce()
        except Exception:
            self.host_note.setText("Ошибка чтения")
            self.host_note.show()
        else:
            self.host_note.hide()

    def announce(self):
        if not self.announcements or self.exiting or self.stopping() or QApplication.activeModalWidget():
            return
        pending = self.host.pending
        # An expired question still binds late input, but no longer silences alerts.
        if pending and (pending[2] not in QUESTIONS or self.host.clock()<pending[1]):
            return
        if self.get_spoken_mode()=="off":
            self.announcements.clear()
            return
        if self.worker:
            if self.client.voice.listener and not self.yield_to_alert:
                # The previous capture must actually finish before any playback.
                self.yield_to_alert = True
                self.stop_event.set()
                self.client.voice.reset()
            return
        due = dict(self.host.world.alerts())
        while self.announcements:
            uid = self.announcements.pop(0)
            if uid in due:
                self.say(due[uid])
                return

    def freeze_visible(self):
        self.visible_at_press = tuple(r for r in self.inbox.rows or () if r.status=="due" and r.uid in self.shown)

    def ack(self):
        if self.visible_at_press is None:
            self.freeze_visible()
        rows,self.visible_at_press = self.visible_at_press,None
        self.inbox.mark(rows)

    def diagnostics(self):
        if self.host.closed:
            self.info.clear()
            self.health_note.clear()
            self.queue_note.setText("Профиль закрыт после сбоя. Перезапустите помощника для сверки журнала.")
            return
        try:
            report = self.host.health()
            data = self.client.invoke("inspect")
        except Exception:
            self.health_note.setText("Не удалось проверить журналы. Перезапустите помощника для сверки.")
            self.info.clear()
            return
        self.health_note.setText(report["summary"])
        data.pop("workspace")
        data = {"Службы":report["services"],**data}
        try:
            data["Выходы Windows"] = output.snapshot().describe()
        except Exception:
            data["Выходы Windows"] = "Проверьте подключения"
        data["Очередь напоминаний"] = [list(r) for r in self.host.profile.db.execute(
            "SELECT skill,status,id FROM certainty ORDER BY rowid DESC LIMIT 10")]
        data["uncertain"] = [list(r) for r in self.port.uncertain()]
        data["actions"] = [list(r) for r in self.host.profile.db.execute(
            "SELECT skill,state,at FROM external ORDER BY rowid DESC LIMIT 25")]
        self.info.setPlainText(json.dumps(data,ensure_ascii=False,indent=2))

    def review_reminder(self):
        from PySide6.QtWidgets import QDialog,QDialogButtonBox
        if self.worker or self.standby or self.host.pending or self.host.dictating():
            return "Завершите ввод и остановите дежурство перед сверкой."
        try:
            proposal = self.host.review_queue()
            dialog = QDialog(self)
            dialog.setWindowTitle("Сверка напоминаний")
            dialog.resize(640,420)
            layout = QVBoxLayout(dialog)
            operation = "Добавление" if proposal["skill"]=="CREATE_REMINDER" else "Отмена"
            layout.addWidget(label(f"{operation} напоминания · {proposal['operation']}\n"
                                   f"Версия очереди {proposal['revision']} совпадает с проверенным состоянием.\n"
                                   "Проверьте текущий список. Заявка останется в журнале без отметки об успехе. "
                                   "Программа не повторит её. Решение действительно одну минуту."))
            contents = QPlainTextEdit(readOnly=True)
            lines = [time.strftime("%d.%m.%Y %H:%M:%S",time.localtime(at))+"  ·  "+body
                     for at,body in sorted(proposal["entries"])]
            contents.setPlainText("\n".join(lines) or "Напоминаний нет.")
            layout.addWidget(contents)
            consent = QCheckBox("Список проверен. Разрешаю закрыть спор без повторного исполнения.")
            layout.addWidget(consent)
            buttons = QDialogButtonBox(QDialogButtonBox.Cancel|QDialogButtonBox.Ok)
            accept = buttons.button(QDialogButtonBox.Ok)
            accept.setText("Закрыть спор")
            accept.setEnabled(False)
            accept.setAutoDefault(False)
            cancel = buttons.button(QDialogButtonBox.Cancel)
            cancel.setText("Оставить блокировку")
            cancel.setDefault(True)
            consent.toggled.connect(accept.setEnabled)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            if dialog.exec()!=QDialog.Accepted or not consent.isChecked():
                self.host.cancel()
                return "Сверка отменена. Блокировка сохранена."
            if self.host.close_queue_review(proposal["key"]):
                return "Спор по напоминанию закрыт. Очередь не менялась. Заявка не повторялась."
            return "Срок истёк или состояние изменилось. Повторите сверку."
        except Exception:
            self.host.cancel()
            return "Закрытие спора не подтверждено. Перезапустите помощника и проверьте журнал."

    def review(self):
        if self.host.closed:
            self.diagnostics()
            return
        if self.host.world.pending():
            self.queue_note.setText(self.review_reminder())
            self.diagnostics()
            return
        for uid,skill in self.port.uncertain():
            if self.confirm(f"{skill}\nПроверьте результат вручную. Снять блокировку без признания успеха и без повтора?"):
                self.host.admin("reviewed",uid)
        self.diagnostics()

    def interrupt_reply(self):
        if self.worker and self.ticket and self.ticket==self.client.voice.output:
            self.stop_event.set()
            self.skip_reply.setEnabled(False)
            self.refresh_audio()

    def voice_state(self):
        follow = self.client.voice.awaiting
        waking = bool(follow and follow[0]==self.host.epoch and self.host.clock()<follow[1])
        return snapshot(self.stop_event,active=bool(self.worker),standby=self.standby,
                        waking=waking,confirming=self.confirming,uncertain=self.uncertain_input)

    def mic_level(self) -> tuple[float, float]:
        """Strict R40 gate: non-zero microphone level ONLY while worker is active in ADDRESS/COMMAND/INTERRUPT."""
        if self.worker is None or self.stop_event is None:
            return (0.0, -60.0)
        vs = self.voice_state()
        if vs.mic not in (Mic.ADDRESS, Mic.COMMAND, Mic.INTERRUPT):
            return (0.0, -60.0)
        run = self.stop_event
        target = run.monitor if (vs.mic == Mic.INTERRUPT and run.monitor is not None) else run
        if not target.available():
            return (0.0, -60.0)
        lvl = min(1.0, max(0.0, float(getattr(target, "level", 0.0))))
        db = min(0.0, max(-60.0, float(getattr(target, "db_fs", -60.0))))
        return (lvl, db) if lvl > 0.0 else (0.0, -60.0)

    def speech_level(self) -> tuple[float, float]:
        """Non-zero assistant speech amplitude ONLY while worker is active and Core.SPEAKING."""
        if self.worker is None or self.stop_event is None:
            return (0.0, -60.0)
        vs = self.voice_state()
        if vs.core != Core.SPEAKING:
            return (0.0, -60.0)
        run = self.stop_event
        if not run.available():
            return (0.0, -60.0)
        lvl = min(1.0, max(0.0, float(getattr(run, "speech_level", 0.0))))
        db = min(0.0, max(-60.0, float(getattr(run, "speech_db_fs", -60.0))))
        return (lvl, db) if lvl > 0.0 else (0.0, -60.0)

    def _signal_background_ready(self):
        if self.exiting or self.host.closed:
            return
        try:
            self.bridge.background_ready.emit()
        except RuntimeError:
            pass

    def _on_background_ready(self):
        if not self.exiting and not self.host.closed and self.poller.isActive():
            self.poll()

    def warm_edge_socket_if_ready(self) -> None:
        if (
            self.exiting
            or self.smoke
            or self.host.closed
            or self.options.get("voice")!="edge"
            or self.get_spoken_mode()=="off"
            or not (self.modern_active or getattr(self.host,"policy","strict_lab")=="ergonomic")
        ):
            return
        self.speech.warm_edge_session()

    def sync_edge_prewarm(self):
        if (
            self.exiting
            or self.host.closed
            or self.options.get("voice")!="edge"
            or self.get_spoken_mode()=="off"
        ):
            self.speech.stop_edge_prewarm()
            self.speech.drop_edge_warm()
            return
        if self.smoke or not self.modern_active:
            self.speech.stop_edge_prewarm()
            return
        from .sound import EDGE_PREWARM_PHRASES
        from .voice import format_local_time_date
        today_phrase = format_local_time_date("date")
        phrases = (EDGE_PREWARM_PHRASES[0], today_phrase, *EDGE_PREWARM_PHRASES[1:])
        self.speech.start_edge_prewarm(
            speed=int(self.options.get("speed",100)),
            cache_dir=tts_cache_dir(self.host.profile.path),
            phrases=phrases,
        )

    def refresh_audio(self):
        # Sample only the current run. A delayed Qt tick cannot replay an old start.
        state = self.voice_state()
        self.last_indication = state
        mic,core = state.mic,state.core
        text = {Mic.OPENING:"Открываю микрофон…",Mic.CLOSING:"Закрываю микрофон…",
                Mic.REVOKING:"Отключаю микрофон…",Mic.UNKNOWN:"Микрофон · статус неизвестен",
                Mic.ERROR:"Ошибка микрофона",Mic.ADDRESS:"Микрофон · жду «Скайнет»",
                Mic.INTERRUPT:"Озвучивание и микрофон" if core==Core.SPEAKING else "Микрофон · прерывание"}.get(mic)
        if mic==Mic.COMMAND:
            text = {"example":"Микрофон · пример","sample":"Микрофон · обучение"}.get(
                self.stop_event.kind,"Микрофон включён")
        if not text and core==Core.PROCESSING and self.stop_event.kind=="prepare":
            text = "Загрузка модели"
        if not text and core==Core.WAKING and not self.worker and not self.standby:
            text = "Нажмите микрофон для команды"
        if not text:
            text = {Core.STOPPING:"Останавливаю звук…",Core.ERROR:"Ошибка аудио",
                    Core.PROCESSING:"Обработка…",Core.SPEAKING:"Озвучивание",
                    Core.WAKING:"Пробуждение…",Core.CONFIRMING:"Ожидаю решения",
                    Core.STANDBY:"Дежурный режим"}.get(core,"Готов")
        if state.input_release_unconfirmed and mic!=Mic.UNKNOWN:
            text += "\nПрежний вход · закрытие не подтверждено"
        if self.state.text()!=text:
            self.state.setText(text)

    def audio(self,kind,fn,*,wake=False,ack=False,monitor=False):
        if self.exiting or self.worker or self.stopping():
            return
        self.stop_event = AudioRun(kind,monitor)
        cancel = self.stop_event
        cancel.activity.ack = ack
        if kind=="prepare":
            self.ticket = token()
        elif kind in ("sample","example"):
            self.ticket = self.client.voice.begin_sample(example=kind=="example")
        elif kind=="address":
            self.ticket = self.client.voice.arm()
        elif kind=="listen":
            self.ticket = self.client.voice.open(wake=wake).id
        else:
            self.ticket = self.client.voice.speaking(ack=ack)
        ticket = self.audio_id = self.ticket
        self.skip_reply.setEnabled(True)
        self.skip_reply.setVisible(kind in ("speak","preview"))
        def run():
            stopped = False
            try:
                result = fn(cancel)
                stopped = result is False
                cancel.activity.failed = stopped and not cancel.is_set()
            except Exception as exc:
                result = None
                cancelled = isinstance(exc,ValueError) and str(exc)=="cancelled"
                stopped = kind in ("listen","address") and cancelled
                cancel.activity.failed = not (cancel.is_set() and cancelled)
            finally:
                cancel.finish(stopped)
            self.bridge.done.emit(kind,ticket,result)
        self.worker = threading.Thread(target=run,daemon=True)
        self.last_indication = None
        self.refresh_audio()
        engage_duck = kind in ("listen","sample","example") and not (
            kind=="listen" and self._command_window_listening and self._command_window_suppress_duck
        )
        self._sync_audio_ducking(engage_turn=engage_duck)
        self.indicator.start(40)
        self.worker.start()

    def toggle_standby(self):
        if self.standby:
            current = self.stop_event if self.worker and self.ticket else None
            if current and current.kind=="speak":
                # Local privacy control. Only the monitor owns a microphone during speech.
                self.end_listening()
                if current.monitor:
                    current.monitor.set()
                self.refresh_audio()
                return
            self.stop_audio()
        elif not self.worker and not self.stopping():
            ergonomic = self.modern_active or getattr(self.host,"policy","strict_lab")=="ergonomic"
            if ergonomic or self.confirm("Непрерывно слушать микрофон до отключения с паузой на проверку и ответ? Начните со слова «Скайнет». "
                    "Можно дождаться ответа и сказать команду отдельно. Во время диктовки обращение не требуется."
                    +(" Во время озвучивания микрофон слушает только просьбу замолчать."
                      if self.options["interrupt"] else "")):
                self.listening_generation += 1
                self.standby = True
                self.monitor.setText("Отключить микрофон")
                self.resume_audio()

    def trigger_push_to_talk(self):
        if self.exiting or self.stopping() or self.host.closed:
            return
        if self.worker is not None and self.stop_event is not None:
            kind = self.stop_event.kind
            if kind=="listen":
                self._pending_ptt = False
                self._ptt_cancelled = True
                self._voice_duck_turn = False
                if self._command_window_open:
                    self.close_command_window(reset_duck=False)
                self.ticket = None
                self.stop_event.set()
                self.client.voice.window = None
                if hasattr(self.client.voice,"discard_preview"):
                    self.client.voice.discard_preview()
                self.refresh_audio()
            elif kind=="address":
                self.warm_edge_socket_if_ready()
                self.deferred_reply = None
                self._pending_ptt = True
                self._ptt_cancelled = False
                self._sync_audio_ducking(engage_turn=True)
                self.ticket = None
                self.stop_event.set()
                self.client.voice.listener = None
                self.refresh_audio()
            elif kind in ("speak","preview"):
                self.warm_edge_socket_if_ready()
                self.deferred_reply = None
                self._pending_ptt = True
                self._ptt_cancelled = False
                self._sync_audio_ducking(engage_turn=True)
                self.ticket = None
                self.skip_reply.setEnabled(False)
                self.stop_event.set()
                self.refresh_audio()
            elif kind=="prepare":
                self.warm_edge_socket_if_ready()
                self.deferred_reply = None
                self._pending_ptt = True
                self._sync_audio_ducking(engage_turn=True)
            return
        self.warm_edge_socket_if_ready()
        self.deferred_reply = None
        self._start_ptt_listen()

    def _start_ptt_listen(self):
        if self.exiting or self.worker or self.stopping() or self.host.closed:
            return
        self.warm_edge_socket_if_ready()
        opts = self.options.copy()
        if self.speech.name!=opts["model"]:
            self._pending_ptt = True
            self._sync_audio_ducking(engage_turn=True)
            def load(cancel):
                self.speech.load(opts["model"])
                return not cancel.is_set()
            self.audio("prepare",load)
            return
        choices = not self.host.pending and not self.host.dictating()
        self.audio("listen",lambda cancel:self.speech.hear(opts,cancel,choices=choices),wake=False)

    def schedule_resume(self,ms):
        generation = self.listening_generation
        def resume():
            if self.listening_generation==generation:
                self.resume_audio()
        QTimer.singleShot(ms,resume)

    def resume_audio(self):
        if not self.standby or self.exiting or self.worker or self.host.closed:
            return
        if self.host.pending and self.host.pending[1]<=self.host.clock():
            self.host.cancel()
        pending = self.host.pending
        ergonomic_decision = bool(
            getattr(self.host,"policy","strict_lab")=="ergonomic"
            and pending
            and pending[2] in ("windows","action","replace")
        )
        if (QApplication.activeModalWidget()
                or (pending and pending[2] not in QUESTIONS and not ergonomic_decision)
                or self.port.background and not self.port.background.cancelled.is_set()):
            self.schedule_resume(500)
            return
        self.announce()
        if not self.worker:
            self.listen()

    def listen(self):
        if self.stopping():
            return
        if self.worker:
            self.stop_audio()
            return
        opts = self.options.copy()
        if self.speech.name!=opts["model"]:
            def load(cancel):
                self.speech.load(opts["model"])
                return not cancel.is_set()
            self.audio("prepare",load)
            return
        ergonomic_decision = bool(
            getattr(self.host,"policy","strict_lab")=="ergonomic"
            and self.host.pending
            and self.host.pending[2] in ("windows","action","replace")
        )
        if ergonomic_decision and self._has_unconsumed_decision_direct_listen():
            self.open_decision_direct_listen()
            return
        if self._has_unconsumed_clarify_direct_listen():
            self.open_clarify_direct_listen()
            return
        if (self.standby and self._command_window_open and not self.host.dictating()
                and not self.host.pending and not ergonomic_decision
                and not self._command_window_has_blocking_state()):
            if self._open_command_window_listen():
                return
        if (self.standby and not self.host.dictating() and not self.client.voice.awaiting
                and (not self.host.pending or ergonomic_decision)):
            self.audio("address",lambda cancel:self.speech.wait_address(opts,cancel))
        else:
            self.warm_edge_socket_if_ready()
            choices = not self.host.pending and not self.host.dictating()
            self.audio("listen",lambda cancel:self.speech.hear(opts,cancel,choices=choices),
                       wake=self.standby or opts["wake"])

    def say(self,text,ack=False,*,skill=None):
        if self.worker or self.stopping():
            return
        opts = self.options.copy()
        app = QApplication.instance()
        opts["live_audio_heal"] = bool(
            not self.smoke and not (app is not None and app.platformName().lower()=="offscreen")
        )
        opts["interrupt"] = self.standby and opts["interrupt"] and not ack
        if opts["voice"]=="edge":
            if self.modern_active or getattr(self.host,"policy","strict_lab")=="ergonomic":
                from .sound import sanitize_for_cloud_tts
                text = sanitize_for_cloud_tts(text,skill)
                opts["online_once"] = True
                opts["edge_direct"] = True
                opts["speech_skill"] = skill
                opts["tts_cache_dir"] = tts_cache_dir(self.host.profile.path)
            elif opts["network"]:
                opts["online_once"] = self.confirm("Передать в Edge TTS только эту фразу? При отказе доступен Руслан.\n"+text)
        self.audio("speak",lambda cancel:self.speech.speak(text,opts,cancel),ack=ack,monitor=opts["interrupt"])

    def correct_transcript(self,proposal):
        dialog = QMessageBox(self)
        dialog.setTextFormat(Qt.PlainText)
        dialog.setWindowTitle("Уточните распознанный текст")
        dialog.setText(f"Исходный текст\n{proposal['text']}\n\nДругой вариант\n{proposal['suggestion']}")
        dialog.setInformativeText("Что перенести для редактирования? Отправить команду можно будет вручную."
                                  if not self.text.text() else "Поле ввода занято. Текст сохранён.")
        raw = dialog.addButton("Исходный текст",QMessageBox.ActionRole)
        other = dialog.addButton("Другой вариант",QMessageBox.ActionRole)
        for button in (raw,other):
            button.setEnabled(not self.text.text())
        refuse = dialog.addButton("Отмена",QMessageBox.RejectRole)
        dialog.setDefaultButton(refuse)
        dialog.setEscapeButton(refuse)
        self.decision(dialog)
        picked = dialog.clickedButton()
        value = self.client.voice.take_correction(proposal["edit"])
        if picked not in (raw,other):
            return
        if not value or value!=proposal["suggestion"] or self.text.text():
            self.write("Скайнет","Условия изменились или время вышло. Текст не перенесён.")
            return
        self.cancel()
        self.select(0)
        self.text.setText(value if picked==other else proposal["text"])
        self.text.setFocus()
        self.write("Скайнет","Проверьте текст перед отправкой. Команда не выполнялась.")

    def edit_answer(self,uid,text,question):
        from .responses import answer_hint
        from .dialogue import PROMPTS
        kind,slot = question
        if kind=="ask_provider":
            from .search import PROVIDERS
            title = "Выберите сервис · "+" или ".join(PROVIDERS[k] for k in slot.allowed)
        elif kind=="ask_target":
            title = PROMPTS[slot.skill]
        else:
            title = {"ask_search":"Начните ответ со слова «запрос»",
                     "ask_unit":f"В каких единицах задано число {slot}?" if kind=="ask_unit" else "",
                     "ask_duration":"На какое время установить таймер?",
                     "ask_reminder":"Какое напоминание отменить?",
                     "ask_window":"Какое окно закрыть?"}[kind]
        dialog = QDialog(self)
        dialog.setWindowTitle("Уточнение ответа")
        dialog.setMinimumWidth(440)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(22,20,22,20)
        layout.setSpacing(12)
        layout.addWidget(label(title,"brand"))
        layout.addWidget(label("Распознано · "+text))
        field = QLineEdit(text)
        field.setAccessibleName("Ответ на текущий вопрос")
        layout.addWidget(field)
        meaning = label("","active")
        layout.addWidget(meaning)
        layout.addWidget(label("Правка относится только к этому вопросу. Срок ответа не продлевается."))
        accept = button("Принять ответ",dialog.accept)
        cancel = button("Отмена",dialog.reject)
        accept.setAutoDefault(False)
        cancel.setDefault(True)
        layout.addLayout(row(accept,cancel))
        def update():
            hint = answer_hint(question,field.text())
            meaning.setText(hint or "Ответ не подходит. Исправьте текст или отмените запрос.")
            accept.setEnabled(bool(hint))
        field.textChanged.connect(update)
        update()
        field.selectAll()
        expired = [False]
        def expire():
            if not self.client.voice.inspect_review(uid):
                expired[0] = True
                dialog.reject()
        timer = QTimer(dialog)
        timer.timeout.connect(expire)
        timer.start(500)
        approved = self.decision(dialog)==QDialog.Accepted
        timer.stop()
        reply = field.text()
        dialog.deleteLater()
        if not approved or not answer_hint(question,reply):
            self.cancel()
            if expired[0]:
                self.write("Скайнет","Вопрос устарел. Повторите команду целиком.")
            return
        self.write("Голос" if text==reply else "Вы",reply)
        self.handle(self.client.invoke("review_answer",uid,reply))

    def edit_dictation(self,uid,text,intent):
        from .language import FIELD_ACTIONS
        dialog = QDialog(self)
        dialog.setWindowTitle("Проверка диктовки")
        dialog.setMinimumWidth(470)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(22,20,22,20)
        layout.setSpacing(12)
        layout.addWidget(label("Диктовка","brand"))
        layout.addWidget(label("Распознано · "+text))
        action = QComboBox()
        action.setAccessibleName("Действие в выбранном поле")
        for skill,title in FIELD_ACTIONS.items():
            action.addItem(title,skill)
        action.setCurrentIndex(action.findData(intent.skill))
        layout.addWidget(action)
        field = QLineEdit(intent.value if intent.skill=="APPEND_DRAFT" else text)
        field.setAccessibleName("Текст для буквальной вставки")
        layout.addWidget(field)
        note = label("","active")
        layout.addWidget(note)
        layout.addWidget(label("Перед изменением проверьте поле и подтвердите действие отдельно."))
        accept = button("Проверить действие",dialog.accept,"primary")
        cancel = button("Отмена",dialog.reject)
        accept.setAutoDefault(False)
        cancel.setDefault(True)
        layout.addLayout(row(accept,cancel))
        def update():
            writing = action.currentData()=="APPEND_DRAFT"
            field.setEnabled(writing)
            value = field.text()
            valid = not writing or bool(value.strip() and value.isprintable() and len(value)<=256)
            accept.setEnabled(valid)
            note.setText(("Текст будет вставлен буквально. Команды в нём не выполняются." if valid else
                          "Введите от 1 до 256 печатных символов.") if writing else
                         action.currentText()+". Расшифровка не будет напечатана.")
        action.currentIndexChanged.connect(update)
        field.textChanged.connect(update)
        update()
        expired = [False]
        def expire():
            if not self.client.voice.inspect_review(uid):
                expired[0] = True
                dialog.reject()
        timer = QTimer(dialog)
        timer.timeout.connect(expire)
        timer.start(300)
        approved = self.decision(dialog)==QDialog.Accepted and accept.isEnabled()
        timer.stop()
        skill = action.currentData()
        value = field.text() if skill=="APPEND_DRAFT" else ""
        dialog.deleteLater()
        if not approved:
            self.cancel()
            if expired[0]:
                self.write("Скайнет","Проверка диктовки устарела. Повторите фразу.")
            return
        self.handle(self.client.invoke("review_field",uid,skill,value),voice=True)

    def accept_transcript(self,proposal):
        from .language import interpret_request
        from .responses import argument_hint
        uid = proposal["review"]
        current = self.client.voice.inspect_review(uid)
        if not current:
            self.write("Скайнет","Проверка устарела. Повторите команду.")
            return
        text,question = current
        if question:
            return self.edit_answer(uid,text,question)
        if self.host.dictating():
            from .language import FIELD_ACTIONS,dictated
            intent = dictated(text)
            if intent.skill in FIELD_ACTIONS:
                return self.edit_dictation(uid,text,intent)
        dialog = QMessageBox(self)
        dialog.setTextFormat(Qt.PlainText)
        dialog.setWindowTitle("Проверка распознавания")
        dialog.setText("Принять распознанный текст?\n"+text)
        if not self.host.dictating():
            dialog.setInformativeText(argument_hint(interpret_request(text,self.host.ready())))
        accept = dialog.addButton("Принять",QMessageBox.AcceptRole)
        edit = dialog.addButton("Исправить",QMessageBox.ActionRole)
        edit.setEnabled(not self.host.dictating() and not self.text.text())
        refuse = dialog.addButton("Отмена",QMessageBox.RejectRole)
        dialog.setDefaultButton(refuse)
        dialog.setEscapeButton(refuse)
        self.decision(dialog)
        picked = dialog.clickedButton()
        dialog.deleteLater()
        if picked==accept:
            self.write("Голос",text)
            self.handle(self.client.invoke("review",uid),voice=True)
            return
        valid = self.client.voice.inspect_review(uid)
        self.cancel()
        if picked==edit and valid and not self.host.dictating() and not self.text.text():
            self.select(0)
            self.text.setText(text)
            self.text.setFocus()
            self.write("Скайнет","Проверьте текст и отправьте заново. Предыдущий запрос отменён.")
        elif picked==edit:
            self.write("Скайнет","Время вышло или поле занято. Текст не перенесён.")

    def completed(self,kind,ticket,result):
        if not ticket or ticket!=(self.audio_id or self.ticket):
            return
        was_cw_listen = bool(kind=="listen" and self._command_window_listening)
        cw_slice_secs = self._cw_slice_seconds
        cw_slice_started = self._cw_slice_started
        if kind=="listen":
            self._command_window_listening = False
            self._cw_slice_seconds = 0.0
            self._cw_slice_started = 0.0
        self.worker = self.audio_id = None
        self.indicator.stop()
        if self.stop_event and self.stop_event.activity.mic==Mic.UNKNOWN:
            self.uncertain_input = True
        self.skip_reply.hide()
        self.refresh_audio()
        if self.exiting:
            self.close()
            return
        # A natural endpoint may arrive after owner consent but before A2 can
        # reserve cancellation. Retire only the bound input, including a monitor.
        current = self.stop_event
        if kind=="speak" and current and current.monitor and current.monitor.retire_input and self.standby:
            self.end_listening(current.monitor)
        if (kind in ("listen","address","prepare") and current
                and (current.requested or current.retire_input)):
            self.ticket = None
            self._pending_ptt = False
            self._ptt_cancelled = False
            self._voice_duck_turn = False
            self._direct_decision_nonce = None
            self._direct_clarify_nonce = None
            if self.standby or self.client.voice.window or self.client.voice.listener:
                self.end_listening(self.stop_event)
            self._sync_audio_ducking()
            return
        if ticket!=self.ticket:
            if kind in ("speak","preview"):
                self.client.voice.finished(ticket)
            if self.options["model"]=="small" and self.speech.name=="large":
                self.speech.secondary.close()
                self.speech.name = "small"
            ptt_cancelled,self._ptt_cancelled = self._ptt_cancelled,False
            if self._pending_ptt and not self.exiting and not self.stopping():
                self._pending_ptt = False
                self._start_ptt_listen()
                return
            self.finish_handoff()
            if self.standby and not self.worker and not self.exiting and (ptt_cancelled or self.modern_active):
                self.schedule_resume(80)
            self._sync_audio_ducking()
            return
        self.ticket = None
        if self.yield_to_alert:
            self.yield_to_alert = False
            self.announce()
            if self.standby and not self.worker:
                self.schedule_resume(80)
            self._sync_audio_ducking()
            return
        if kind=="prepare":
            if self.speech.name=="large":
                self.write("Vosk",self.speech.status())
            pending_ptt,self._pending_ptt = self._pending_ptt,False
            if not result:
                self.stop_audio()
                self.write("Микрофон","Не удалось загрузить модель.")
                if self.modern_active and self.modern_shell is not None:
                    self.modern_shell.notify_voice_status("Не удалось загрузить модель распознавания речи.")
            else:
                self.finish_handoff()
                if self.worker:
                    self._sync_audio_ducking()
                    return
                if pending_ptt:
                    self._start_ptt_listen()
                elif self._has_unconsumed_decision_direct_listen():
                    self.open_decision_direct_listen()
                elif self._has_unconsumed_clarify_direct_listen():
                    self.open_clarify_direct_listen()
                elif self.standby:
                    self.resume_audio()
                elif not QApplication.activeModalWidget():
                    self.listen()
            self._sync_audio_ducking()
            return
        if kind=="example":
            teaching.complete(self,ticket,result)
            self._sync_audio_ducking()
            return
        if kind=="sample":
            text = self.client.voice.finish_sample(ticket,result)
            if not text or self.phrase.text() or self.stack.currentIndex()!=2:
                self.lesson_note.setText("Фраза не принята. Повторите ввод.")
                self._sync_audio_ducking()
                return
            self.fill_lesson(text)
            self._sync_audio_ducking()
            return
        if kind=="preview":
            self.client.voice.finished(ticket)
            self.saved.setText("Проверка завершена. Настройки не сохранены." if result else
                               "Проверка прервана." if self.stop_event.is_set() else
                               "Проверьте голос и устройство вывода.")
            self._sync_audio_ducking()
            return
        if kind=="speak":
            self.client.voice.finished(ticket)
            if result is None:
                self.stop_audio()
                fault = current.monitor.fault if current and current.monitor else None
                if fault=="input_stalled":
                    msg = "Данные микрофона перестали поступать. Дежурный режим отключён."
                    self.write("Микрофон",msg)
                else:
                    msg = "Ошибка голоса или микрофона. Дежурный режим отключён."
                    self.write("Аудио",msg)
                if self.modern_active and self.modern_shell is not None:
                    self.modern_shell.notify_voice_status(msg)
            elif self._pending_ptt and not self.exiting and not self.stopping():
                self._pending_ptt = False
                self._start_ptt_listen()
                return
            elif not self.exiting and not self.stopping() and self._has_unconsumed_decision_direct_listen():
                if result:
                    self.warm_edge_socket_if_ready()
                self.open_decision_direct_listen()
                self._sync_audio_ducking()
                return
            elif not self.exiting and not self.stopping() and self._has_unconsumed_clarify_direct_listen():
                if result:
                    self.warm_edge_socket_if_ready()
                self.open_clarify_direct_listen()
                self._sync_audio_ducking()
                return
            elif result:
                self.warm_edge_socket_if_ready()
            if result is not None and self._unduck_after_reply:
                self._command_window_suppress_duck = True
                self._unduck_after_reply = False
                self._voice_duck_turn = False
            if (result is not None and self.standby and self._command_window_open
                    and not self.exiting and not self.stopping()
                    and not self.host.closed and not self.host.dictating()
                    and not self._command_window_has_blocking_state()):
                self.client.voice.awaiting = None
                self.reset_command_window_timer()
        else:
            if kind=="address":
                if result:
                    self.warm_edge_socket_if_ready()
                r = self.client.voice.endpoint(ticket,result) or dict(status="IGNORED")
                if (
                    r.get("status")=="WAKE"
                    or "review" in r
                    or r.get("status") in (
                        "CORRECTION","DISAGREEMENT","DRAFT","DECISION_IGNORED",
                        "VOICE_UPDATE_CHECK","VOICE_SHELL_COMMAND","VOICE_COMMAND_CHAIN"
                    )
                ):
                    self._sync_audio_ducking(engage_turn=True)
            else:
                if was_cw_listen and self._command_window_open:
                    self._advance_command_window_clock()
                    if result=="" and not (current and current.is_set()):
                        elapsed = max(0.0,float(self._cw_clock())-cw_slice_started)
                        if cw_slice_secs>0.0 and not self._command_window_should_pause() and elapsed<cw_slice_secs:
                            self._command_window_remaining = max(
                                0.0,self._command_window_remaining-(cw_slice_secs-elapsed)
                            )
                        if self._command_window_remaining<=0.25:
                            self.close_command_window(reset_duck=True)
                r = self.client.invoke("final",ticket,result or "")
            if self.modern_active and self.modern_shell is not None:
                self._processing_voice_turn = True
                try:
                    self.modern_shell.handle_voice_result(r,raw_result=result,from_command_window=was_cw_listen)
                finally:
                    self._processing_voice_turn = False
            elif r.get("status")=="WAKE":
                self.warm_edge_socket_if_ready()
                self.write("Скайнет","Слушаю.")
                if self.options["spoken"]:
                    self.say("Слушаю.",ack=True)
                if not self.worker:
                    self.refresh_audio()
            elif r.get("status")=="CORRECTION":
                self.offer()
                self.correct_transcript(r)
            elif r.get("status")=="DISAGREEMENT":
                self.write("Малая модель",r["text"])
                self.write("Большая модель",r["suggestion"])
                self.offer(r["suggestion"])
                self.hint.setText("Модели разошлись. Проверьте вариант перед отправкой.")
            elif r.get("status")=="DRAFT":
                self.write("Голос",r["text"])
                self.offer(r["suggestion"])
                self.show_correction(r["text"])
                if self.modern_shell is not None:
                    self.modern_shell.notify_voice_draft(r["text"],r.get("suggestion"))
            elif "review" not in r:
                if result is None:
                    self.stop_audio()
                    self.write("Микрофон","Ошибка устройства или модели.")
                elif not self.standby:
                    self.write("Микрофон","Нет подтверждённой команды. Повторите фразу целиком и сделайте паузу в конце.")
            else:
                self.accept_transcript(r)

        if self.standby:
            self.schedule_resume(80)
        self._sync_audio_ducking()

    def stop_audio(self):
        self.announcements.clear()
        self.quiet()
        if self.worker:
            self.client.voice.reset()

    def quiet(self):
        listening = self.standby or self.client.voice.awaiting
        if self.client.voice.sample and self.worker:
            self.lesson_note.setText("Ввод остановлен. Новая фраза не сохранена.")
        self.deferred_reply = None
        self.background_epoch = None
        self._pending_ptt = False
        self._ptt_cancelled = False
        self._voice_duck_turn = False
        self._direct_decision_nonce = None
        self._direct_clarify_nonce = None
        self.close_command_window(reset_duck=False)
        self.listening_generation += 1
        self.standby = False
        self.yield_to_alert = False
        self.client.voice.awaiting = None
        self.monitor.setText("Дежурный режим")
        if self.worker:
            self.skip_reply.setEnabled(False)
            self.stop_event.set()
            self.ticket = None
        if self.worker or listening:
            self.refresh_audio()
        self._sync_audio_ducking()

    def export_recording(self,choose=False):
        if self.port.background:
            self.write("Запись","Дождитесь завершения текущей операции.")
            self.select(0)
            return
        self.cancel()
        profile = self.host.profile
        items = recording.recordings(profile)
        if self.port.recorder.proc or not items:
            self.write("Запись","Сначала завершите запись. Файлы без подтверждения остаются в папке профиля.")
            self.select(0)
            return
        choices = {}
        for item in items:
            try:
                info = (profile.path/item).stat()
                stamp = time.strftime("%d.%m.%Y %H:%M:%S",time.localtime(info.st_mtime))
                choices[f"{stamp}  ·  {info.st_size/1048576:.2f} МиБ  ·  {item}"] = item
            except (OSError,ValueError,OverflowError):
                continue
        if not choices:
            self.write("Запись","Проверьте наличие файлов в папке профиля.")
            self.select(0)
            return
        selected,ok = QInputDialog.getItem(self,"Завершённые записи","Сначала новые",list(choices),0,False)
        if not ok or selected not in choices:
            return
        item = choices[selected]
        root = profile.path.parent/("exports-"+profile.path.name)
        suffix = Path(item).suffix
        if choose:
            name,_ = QFileDialog.getSaveFileName(self,"Выберите локальную папку вне стенда и новое имя",str(profile.path/item),
                                                 f"{suffix[1:].upper()} (*{suffix})",
                                                 options=QFileDialog.DontConfirmOverwrite|QFileDialog.DontResolveSymlinks)
            if not name:
                return
            dest = Path(name)
            folder = dest.parent
        else:
            name,ok = QInputDialog.getText(self,"Копия на стенде","Имя без расширения в "+str(root),
                                           text=Path(item).stem)
            if not ok or not name.strip():
                return
            dest,folder = root/(name.strip()+suffix),None
        self.port.export_item,self.port.export_destination,self.port.export_folder = item,dest,folder
        try:
            self.send("сохрани копию записи")
        finally:
            self.port.export_item = self.port.export_destination = self.port.export_folder = None

    def stop_recording(self):
        if self.starting_capture():
            self.cancel_background()
            return
        if self.port.recorder.proc and not self.port.finalizing and not self.port.recorder.closing:
            self.reveal()
            # This explicit button is not an answer to a pending question.
            self.host.cancel()
            self.send("останови запись")

    def stopping(self):
        return bool(self.port.background and self.port.background.audio)

    def end_listening(self,run=None):
        current = self.stop_event
        if run and (not current or run not in (current,current.monitor)):
            return False
        self.listening_generation += 1
        self.standby = False
        self._pending_ptt = False
        self._ptt_cancelled = False
        self.close_command_window(reset_duck=False)
        voice = self.client.voice
        voice.awaiting = voice.listener = voice.window = None
        self.monitor.setText("Дежурный режим")
        self.refresh_audio()
        return not self.standby and not (voice.awaiting or voice.listener or voice.window)

    def stop_target(self):
        """Resolve the short stop only before a proposal. Approval never retargets it."""
        voice = self.client.voice
        run = self.stop_event if self.worker and self.ticket else None
        speaking = run is not None and run.kind in ("speak","preview")
        follow = voice.awaiting
        listening = (self.standby or run is not None and run.kind in ("listen","address","prepare")
                     or follow and follow[0]+1==self.host.epoch and self.host.clock()<follow[1])
        check(not (speaking and listening),"ambiguous_stop")
        check(speaking or listening,"no_audio")
        return "STOP_LISTEN" if listening else "STOP_TALKING"

    def audio_plan(self,skill):
        voice = self.client.voice
        talking = skill=="STOP_TALKING"
        current = self.stop_event if self.worker and self.ticket else None
        if talking:
            check(current and current.kind in ("speak","preview") and self.ticket==voice.output,"no_playback")
            run = current
            caption = "Прервать только текущую реплику"
        else:
            run = current if current and current.kind in ("prepare","listen","address") else None
            if current and current.monitor:
                run = current.monitor
            # Host consumed this event and advanced the epoch once. Older wake
            # windows cannot become a new target by surviving in the view.
            follow = voice.awaiting
            check(run or self.standby or (follow and follow[0]+1==self.host.epoch
                  and self.host.clock()<follow[1]),"no_listener")
            caption = "Прекратить приём команд и отключить дежурный режим"
        def state():
            return [self.audio_id,self.ticket,self.listening_generation,self.standby,voice.awaiting]
        before = state()
        def fresh():
            return (not self.exiting and before==state()
                    and (not current or current.available())
                    and (not run or run.available())
                    and (talking or run is not None or self.standby or voice.awaiting and self.host.clock()<voice.awaiting[1]))
        if run:
            check(run.available(),"no_playback" if talking else "no_listener")
            return Plan(skill,caption,before,fresh,run.request,run.verify,audio=run)
        return Plan(skill,caption,before,fresh,self.end_listening,
                    lambda:self.listening_generation==before[2]+1 and not self.standby and not voice.awaiting)

    def restart_state_path(self) -> Path:
        return runtime_dir(self.host.profile.path)/"restart_state.json"

    def save_restart_state(self,*,resume_standby_once: bool = True) -> Path | None:
        if self.host.closed:
            return None
        path = self.restart_state_path()
        tmp: Path | None = None
        try:
            path.parent.mkdir(parents=True,exist_ok=True)
            payload = {
                "resume_standby_once": bool(resume_standby_once),
                "ts": round(time.time(),3),
            }
            tmp = path.with_name(f".restart_state.{token()[:12]}.tmp")
            with tmp.open("x",encoding="utf-8") as fh:
                json.dump(payload,fh,ensure_ascii=False)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp,path)
            return path
        except OSError:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
            return None

    def clear_restart_state(self) -> None:
        if self.host.closed:
            return
        try:
            self.restart_state_path().unlink(missing_ok=True)
        except OSError:
            pass

    def consume_restart_state(self,*,max_age_s: float = 180.0) -> bool:
        if self.host.closed:
            return False
        path = self.restart_state_path()
        if not path.is_file():
            return False
        data = None
        try:
            raw = path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError,ValueError,TypeError):
            data = None
        finally:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        if not isinstance(data,dict) or data.get("resume_standby_once") is not True:
            return False
        ts = data.get("ts")
        if type(ts) not in (int,float):
            return False
        age = time.time()-float(ts)
        return -5.0<=age<=float(max_age_s)

    def _maybe_schedule_restart_standby_resume(self) -> bool:
        if self.smoke or self.exiting or self.host.closed:
            return False
        app = QApplication.instance()
        if app is not None and app.platformName().lower()=="offscreen":
            return False
        if not self.consume_restart_state(max_age_s=180.0):
            return False
        if self.standby:
            return False
        def _resume():
            if (
                self.modern_active
                and not self.exiting
                and not self.host.closed
                and not self.standby
                and self.worker is None
                and not self.stopping()
            ):
                self.toggle_standby()
        QTimer.singleShot(900,_resume)
        return True

    def plan(self,skill):
        if skill=="OPEN_DEVELOPER_TASK":
            raise ValueError("developer_ui_unavailable")
        if skill=="START_LEARNING":
            if self.modern_active and self.modern_shell is not None:
                return Plan(skill,"Обучение",["modern","learning"],lambda:self.modern_active,
                            lambda:self.modern_shell.open_expanded("learning"),lambda:self.modern_active)
            page = 2
            previous = self.stack.currentIndex()
            check(previous!=page,"unchanged")
            return Plan(skill,"Память",[previous,page],lambda:self.stack.currentIndex()==previous,
                        lambda:self.select(page),lambda:self.stack.currentIndex()==page)
        if skill in ("STOP_TALKING","STOP_LISTEN"):
            return self.audio_plan(skill)
        def schedule():
            self.restart = skill=="RESTART_SKYNETVS"
            if (
                self.restart
                and self.standby
                and (self.modern_active or getattr(self.host,"policy","strict_lab")=="ergonomic")
            ):
                self.save_restart_state(resume_standby_once=True)
            QTimer.singleShot(0,self.exit)
        return Plan(skill,skill,skill,lambda:True,schedule,lambda:False,handoff=True)

    def open_modern_ui(self,*,orb_backend="auto",animated=True):
        """Switch explicitly into the Desktop 3.2 shell using the same Host/Console/profile."""
        if self.exiting or self.host.closed:
            return False
        if self.chat is not None:
            try:
                self.chat.close()
                self.chat.db.close()
            except Exception:
                pass
            self.chat = None
        prev_options = self.options.copy()
        try:
            if hasattr(self.host,"set_policy"):
                self.host.set_policy("ergonomic")
            loaded = {}
            cfg_file = self.host.profile.path/"settings.json"
            if cfg_file.exists():
                loaded = load_ergonomic_prefs(cfg_file,self.options)
                if loaded:
                    self._sync_widgets_from_options(loaded.keys())
            if not self.smoke:
                rec_defaults = []
                for rec_key in ("capture","record_mic","loopback"):
                    if rec_key not in loaded:
                        self.options[rec_key] = True
                        rec_defaults.append(rec_key)
                if rec_defaults:
                    self._sync_widgets_from_options(rec_defaults)
            self.port.screens = True
            self.screens.blockSignals(True)
            try:
                self.screens.setChecked(True)
            finally:
                self.screens.blockSignals(False)
            self.options["recycle"] = False
            self.options["ergonomic_chain"] = True
            self.options.setdefault("global_hotkey",True)
            self.options.setdefault("audio_ducking",True)
            self.options.setdefault("command_window",True)
            self.options.setdefault("command_window_sec",8)
            self.options.setdefault("imported_089",False)
            self.options.setdefault("music_target","yandex_music")
            if self.options.get("spoken") and self.options.get("spoken_mode","off")=="off":
                self.options["spoken_mode"] = "always"
            if self.modern_shell is None:
                from .ui.desktop_shell import ProductionDesktopShell
                self.modern_shell = ProductionDesktopShell(self,orb_backend=orb_backend,animated=animated)
            self.modern_active = True
            from .voice import get_voice_trace
            get_voice_trace().configure(
                runtime_dir(self.host.profile.path)/"voice_nlu_trace.log",
                disk_enabled=(not self.smoke),
                owner=self,
            )
            self.maybe_recover_audio_ducking()
            self.maybe_heal_own_audio_session()
            self.hide()
            self.modern_shell.activate()
            self.sync_edge_prewarm()
            self._maybe_schedule_restart_standby_resume()
            return True
        except Exception as exc:
            self.modern_active = False
            if hasattr(self.host,"set_policy"):
                self.host.set_policy("strict_lab")
            if self.modern_shell is not None:
                try:
                    self.modern_shell.shutdown()
                except Exception:
                    pass
                self.modern_shell = None
            self.options.clear()
            self.options.update(prev_options)
            self.options.pop("ergonomic_chain",None)
            self.options["ui_mode"] = "classic"
            self.port.screens = False
            self.screens.blockSignals(True)
            try:
                self.screens.setChecked(False)
            finally:
                self.screens.blockSignals(False)
            self._sync_widgets_from_options()
            self.showNormal()
            self.raise_()
            self.write("Интерфейс",f"Не удалось открыть новый интерфейс ({type(exc).__name__}). Возврат к прежнему окну.")
            return False

    def open_classic_ui(self):
        """Return to the verified classic Desktop window without closing Host or losing data."""
        self.modern_active = False
        from .voice import get_voice_trace
        get_voice_trace().configure(None,disk_enabled=False,owner=self)
        self._voice_duck_turn = False
        self._direct_decision_nonce = None
        self._direct_clarify_nonce = None
        self.close_command_window(reset_duck=False)
        self.ducker.restore(instant=True)
        self.speech.stop_edge_prewarm()
        if hasattr(self.host,"set_policy"):
            self.host.set_policy("strict_lab")
        self.options.pop("ergonomic_chain",None)
        self.port.screens = False
        self.screens.blockSignals(True)
        try:
            self.screens.setChecked(False)
        finally:
            self.screens.blockSignals(False)
        if self.modern_shell is not None:
            self.modern_shell.deactivate_to_classic()
        if not self.host.closed:
            self.refresh_facts()
            try:
                self.inbox.refresh(self.host.world.notices())
            except Exception:
                pass
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def toggle_ui_mode(self):
        if self.modern_active:
            self.open_classic_ui()
        else:
            self.open_modern_ui()

    def configure_lab_context(self,*,installed: bool,link=None,outer_profile=None,install_dir=None):
        self.lab_installed = bool(installed)
        self.lab_link = link
        self.lab_outer_profile = Path(outer_profile) if outer_profile is not None else None
        if install_dir is not None:
            self.lab_install_dir = Path(install_dir)
        ui_cb = self.widgets.get("ui_mode")
        if isinstance(ui_cb,QComboBox):
            idx = ui_cb.findData(self.options.get("ui_mode","classic"))
            if idx>=0:
                ui_cb.setCurrentIndex(idx)
        if self.modern_shell is not None:
            self.modern_shell.refresh_lab_context()

    def reveal_active_ui(self):
        if self.modern_shell is not None and (
            self.modern_active
            or self.modern_shell.expanded.isVisible()
            or self.modern_shell.compact.isVisible()
            or (not self.isVisible() and self.options.get("ui_mode")=="modern")
        ):
            self.modern_active = True
            self.modern_shell.reveal()
            return
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def reveal(self):
        self.reveal_active_ui()

    def exit(self):
        self.exiting = True
        self.close()

    def finish_capture_on_exit(self):
        job = self.port.finalizing
        if job:
            if not job.done.is_set():
                return False
            if self.host.closed:
                job.finalization.release()
                job.finalization.settle(False)
                self.port.finalizing = None
            else:
                self.receive_recording()
        rec = self.port.recorder
        if rec.proc and not rec.closing:
            if rec.proc.poll() is not None:
                self.capture_state()
                return True
            rec.shutdown()
        return self.settle_shutdown(rec)

    def settle_shutdown(self,rec):
        end = rec.closing
        if not end:
            return True
        if not end.done.is_set():
            return False
        rec.closing = None
        try:
            ok = end.settle(not self.host.closed)
            if not self.host.closed:
                check(ok,"incomplete")
                recording.remember(self.host.profile,rec)
                if not self.exiting:
                    self.write("Запись","Проверенный файл добавлен в библиотеку.")
        except Exception:
            message = "Не удалось подтвердить сохранение. Проверьте папку профиля."
            if self.exiting:
                QMessageBox.warning(self,"Запись",message)
            else:
                self.write("Запись",message)
        finally:
            end.release()
        return True

    def closeEvent(self,event):
        if (not self.exiting and self.options["tray"] and self.tray.isVisible()
                and not self.port.recorder.proc and not self.starting_capture()):
            if self.client.voice.sample:
                self.stop_audio()
            self.hide()
            event.ignore()
            return
        self.exiting = True
        self.poller.stop()
        self.host.stop_background()
        self.speech.stop_edge_prewarm()
        self.speech.close_edge_warm()
        self.stop_audio()
        self._voice_duck_turn = False
        self._direct_decision_nonce = None
        self._direct_clarify_nonce = None
        self.ducker.restore(instant=True)
        if not self.finish_capture_on_exit():
            self.setEnabled(False)
            event.ignore()
            QTimer.singleShot(60,self.close)
            return
        job = self.port.background
        if job and (job.transfer or job.guarded):
            if not job.done.is_set() and (self.starting_capture() or not (job.guarded and time.monotonic()>=job.deadline)):
                self.setEnabled(False)
                event.ignore()
                QTimer.singleShot(60,self.close)
                return
            if not self.host.closed and job.done.is_set():
                self.receive_background()
            # A stalled system call cannot hold exit forever. An unfinished ARMED
            # operation will be recovered as UNKNOWN without another dispatch.
        if self.worker:
            if isinstance(self.worker,threading.Thread) and not self.worker.is_alive():
                self.worker = None
            else:
                self.setEnabled(False)
                self.tray.hide()
                event.ignore()
                QTimer.singleShot(60,self.close)
                return
        if self.modern_shell is not None:
            self.modern_shell.shutdown()
            self.modern_shell = None
            self.modern_active = False
        from .voice import get_voice_trace
        get_voice_trace().configure(None,disk_enabled=False,owner=self)
        self.pack.shutdown()
        self.speech.secondary.shutdown()
        if self.chat:
            self.chat.close()
            self.chat.db.close()
        self.tray.hide()
        self.port.screens = False
        self.port.on_background_done = None
        self.port.ui = None
        event.accept()
        if self.exiting:
            def _quit_if_last_owner():
                app = QApplication.instance()
                if app is not None and self.exiting and not any(
                    w is not self and isinstance(w,Desktop) and not w.exiting
                    for w in app.topLevelWidgets()
                ):
                    app.quit()
            QTimer.singleShot(0,_quit_if_last_owner)
