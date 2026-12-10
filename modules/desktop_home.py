import math
import time
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QPainter,QColor,QLinearGradient,QPen
from PySide6.QtWidgets import QFrame,QVBoxLayout,QHBoxLayout,QWidget,QPushButton
from modules.desktop_style import TitleBar,label
from modules.desktop_release import VERSION

class Meter(QWidget):
    def __init__(self):
        super().__init__()
        self.values=()
        self.setFixedHeight(64)
        self.setAccessibleName("Входной сигнал микрофона")

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        mid=self.height()/2
        w=self.width()
        p.setPen(QColor("#2c4548"))
        for x in range(0,w,24):
            p.drawLine(x,5,x,self.height()-5)
        p.drawLine(0,int(mid),w,int(mid))
        gradient=QLinearGradient(0,0,w,0)
        for t,color in ((0,"#568f84"),(.5,"#acfacf"),(1,"#69a69a")):
            gradient.setColorAt(t,QColor(color))
        p.setPen(Qt.NoPen)
        p.setBrush(gradient)
        count=min(len(self.values),max(1,w//4))
        for index,rms in enumerate(self.values[-count:]):
            db=20*math.log10(max(1,rms)/32768)
            height=max(2,min(58,(db+65)*.95))
            x=w-(count-index)*w/96
            p.drawRoundedRect(QRectF(x,mid-height/2,2.4,height),1.2,1.2)
        p.end()


def build(home):
    home.setAttribute(Qt.WA_TranslucentBackground)
    home.setWindowFlag(Qt.FramelessWindowHint)
    home.setFixedSize(520,474)
    root=QVBoxLayout(home)
    root.setContentsMargins(0,0,0,0)
    shell=QFrame(objectName="shell")
    root.addWidget(shell)
    outer=QVBoxLayout(shell)
    outer.setContentsMargins(1,1,1,1)
    outer.setSpacing(0)
    outer.addWidget(TitleBar(home,f"Lab {VERSION}"))
    body=QVBoxLayout()
    body.setContentsMargins(25,18,25,20)
    body.setSpacing(6)
    outer.addLayout(body,1)
    row=QHBoxLayout()
    row.addWidget(label("Голосовой ассистент","minor"))
    row.addStretch()
    home.mic_state=label("","on")
    row.addWidget(home.mic_state)
    body.addLayout(row)
    home.status=label("Запуск","state")
    home.status.setFixedHeight(48)
    body.addWidget(home.status)
    home.hint=label("Подготовка микрофона…","minor")
    home.hint.setFixedHeight(19)
    body.addWidget(home.hint)
    meter=QFrame(objectName="meter")
    inside=QVBoxLayout(meter)
    inside.setSpacing(0)
    inside.setContentsMargins(13,9,13,9)
    line=QHBoxLayout()
    line.addWidget(label("Входной сигнал","minor"))
    line.addStretch()
    home.level=label("—","on")
    line.addWidget(home.level)
    inside.addLayout(line)
    home.wave=Meter()
    inside.addWidget(home.wave)
    home.device=label("","minor")
    inside.addWidget(home.device)
    body.addWidget(meter)
    body.addSpacing(8)
    body.addWidget(label("Последняя команда","minor"))
    home.command=label("Пока нет команд","command")
    home.result=label("","result")
    for item,height in ((home.command,31),(home.result,23)):
        item.setFixedHeight(height)
        body.addWidget(item)
    body.addStretch()
    buttons=QHBoxLayout()
    home.pause=QPushButton("Приостановить",objectName="primary")
    home.pause.clicked.connect(home.session.toggle)
    buttons.addWidget(home.pause,2)
    from modules.desktop_release import CHANNEL
    if CHANNEL == "lab":
        chat = QPushButton("Чат")
        chat.setAccessibleName("Чат")
        chat.clicked.connect(home.open_chat)
        buttons.addWidget(chat,1)
    settings=QPushButton("⚙  Настройки")
    settings.setAccessibleName("Настройки")
    settings.clicked.connect(home.open_settings)
    buttons.addWidget(settings,1)
    body.addLayout(buttons)


def elide(item,text,width):
    item.setText(item.fontMetrics().elidedText(text,Qt.ElideRight,width))
    item.setToolTip(text)


def refresh(home,state):
    s=home.session
    stt=s.stt
    history=tuple(stt.mic_history) if stt else ()
    now=time.monotonic()
    fresh=bool(history and now-history[-1][0]<.5 and not s.paused and
               stt.get_lifecycle_telemetry().stream_active and not stt.get_lifecycle_telemetry().paused)
    home.wave.values=tuple(r for t,r in history if now-t<6.2) if fresh else ()
    home.wave.update()
    rms=history[-1][1] if fresh else 0
    home.level.setText(f"{20*math.log10(rms/32768):.0f} dBFS" if rms else ("−∞ dBFS" if fresh else "—"))
    home.mic_state.setText("●  Микрофон активен" if fresh else "○  Вход приостановлен" if s.paused else "○  Нет входного сигнала")
    elide(home.device,stt.input_name if stt else "Подключение микрофона",425)
    short={"Прослушивание приостановлено":"На паузе","Выполнение команды":"Выполняю команду"}
    elide(home.status,short.get(state,state),460)
    home.hint.setText("Скажите „Скайнет“" if state=="Готов к команде" else
                      "Произнесите команду" if state=="Слушаю команду" else
                      "Подробности в диагностике" if s.problem or state=="Микрофон недоступен" else "")
    elide(home.command,"«"+s.command+"»" if s.command else "Пока нет команд",455)
    elide(home.result,s.result,455)
