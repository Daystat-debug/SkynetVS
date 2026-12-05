"""Show a neutral scene on every monitor while the isolated Desktop takes its test screenshot."""
from pathlib import Path
import sys
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QWidget

root=Path(sys.argv[1])
app=QApplication([])
windows=[]
for screen in app.screens():
    window=QWidget(None,Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
    window.setStyleSheet("background-color: #204060")
    window.setGeometry(screen.geometry())
    window.show()
    windows.append(window)
QTimer.singleShot(400,lambda:(root/"scene-ready").touch())
timer=QTimer()
timer.timeout.connect(lambda:app.quit() if (root/"scene-stop").exists() else None)
timer.start(100)
QTimer.singleShot(90000,app.quit)
app.exec()
