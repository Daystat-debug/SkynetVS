"""Shared Desktop identity in logical pixels; the freezer embeds these same drawings in the PE."""
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QComboBox, QStyle


def mark(size):
    pix = QPixmap(size,size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size/40,size/40)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#153e34"))
    p.drawRoundedRect(QRectF(0,0,40,40),10,10)
    p.setBrush(QColor("#a7f2ce"))
    for i,h in enumerate((9,19,28,16,7)):
        p.drawRoundedRect(QRectF(5+i*6,(40-h)/2,4,h),2,2)
    p.end()
    return pix


def app_icon():
    icon = QIcon()
    for n in (16,20,24,32,40,48,64,128,256):
        icon.addPixmap(mark(n))
    return icon


def label(text="", name=None):
    item = QLabel(text)
    item.setTextFormat(Qt.PlainText)
    if name:
        item.setObjectName(name)
    return item


class TitleBar(QFrame):
    def __init__(self, host, version=""):
        super().__init__()
        self.host = host
        self.setObjectName("bar")
        row = QHBoxLayout(self)
        row.setContentsMargins(17,4,8,4)
        logo = label()
        logo.setPixmap(host.windowIcon().pixmap(24,24))
        row.addWidget(logo)
        row.addWidget(label("SkynetVS","brand"))
        if version:
            row.addWidget(label(version,"chip"),0,Qt.AlignVCenter)
        row.addStretch()
        for text, desc, fn in (("−","Свернуть",host.showMinimized),("×","Закрыть",host.close)):
            b = QPushButton(text)
            b.setObjectName("chrome")
            b.setAccessibleName(desc)
            b.clicked.connect(fn)
            row.addWidget(b)
        self.setFixedHeight(46)

    def mousePressEvent(self, event):
        if event.button()==Qt.LeftButton:
            self.host.windowHandle().startSystemMove()


class ChevronCombo(QComboBox):
    def paintEvent(self,event):
        super().paintEvent(event)
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#c6d9d4"),1.4,Qt.SolidLine,Qt.RoundCap))
        x,y=self.width()-15,self.height()//2
        p.drawLine(x-4,y-2,x,y+2)
        p.drawLine(x,y+2,x+4,y-2)
        p.end()


STYLE = """
QWidget {font-family:'Segoe UI';font-size:14px;color:#edf5f2}
QFrame#shell,QDialog,QMessageBox,QMenu,QTabWidget::pane {background:#131b20}
QFrame#shell {border:1px solid #405156;border-radius:16px}
QFrame#bar {border-bottom:1px solid #2b383e}
QLabel {background:transparent}
QLabel#brand {font-size:15px;font-weight:650}
QLabel#chip {background:#253339;color:#bed0cf;border-radius:5px;padding:3px 7px;font-size:11px}
QLabel#minor {color:#b0c1c0;font-size:13px}
QLabel#on {color:#a7f2ce;font-size:12px}
QLabel#state {font-size:36px;font-weight:600;letter-spacing:-1px}
QLabel#heading {font-size:25px;font-weight:600}
QLabel#command {font-size:20px;font-weight:600}
QLabel#result {color:#c3d9d0}
QFrame#meter {background:#1b2d31;border:1px solid #364a4e;border-radius:12px}
QFrame#box {background:#1b252b;border:1px solid #354249;border-radius:10px}
QPushButton,QComboBox {background:#222d33;border:1px solid #405057;border-radius:7px;padding:7px 12px}
QComboBox {padding-right:22px}
QComboBox::down-arrow {width:0;height:0}
QComboBox::drop-down {width:23px;border:0}
QComboBox QAbstractItemView {background:#222d33;selection-background-color:#355448}
QPushButton:hover {background:#304044}
QPushButton:focus,QComboBox:focus,QSlider:focus {border:1px solid #8cebc8}
QPushButton#primary {background:#a7f2ce;color:#163729;border:1px solid #9de7c2;font-weight:650}
QPushButton#chrome {border:0;background:transparent;font-size:19px;padding:0 6px}
QPushButton#chrome:hover {background:#38464a}
QPushButton:disabled {color:#81908f}
QPushButton:checked {color:#cefae1;background:#233b33;border-color:#72baa0}
QTabWidget::pane {border:0}
QTabBar::tab {background:#10181c;color:#b1bfbe;padding:7px 15px}
QTabBar::tab:selected {background:#2b393e;color:white;border-radius:6px}
QSlider::groove:horizontal {height:4px;background:#46575c;border-radius:2px}
QSlider::sub-page:horizontal {background:#9be2bf;border-radius:2px}
QSlider::handle:horizontal {width:14px;background:#a7f2ce;margin:-5px 0;border-radius:7px}
QProgressBar {background:#233039;border:0;text-align:center;border-radius:5px}
QProgressBar::chunk {background:#539f83}
QMenu::item {padding:6px 18px}
QMenu::item:selected {background:#355448}
"""
