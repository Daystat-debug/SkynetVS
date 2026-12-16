"""R40. Read visible labels across pages while a synthetic stream holds close()."""
from threading import Event
import time
from unittest.mock import patch

from PySide6.QtWidgets import QApplication,QLabel,QPushButton,QScrollArea
from skynet import desk,sound
from skynet.profile import check


def exercise(v):
    app = QApplication.instance()
    v.poller.stop()
    ticks,rows = [],{}
    def visible(w):
        return (w.isVisible() and w.visibleRegion().boundingRect().contains(w.contentsRect())
                and w.height()>=w.heightForWidth(w.width()))
    def tick():
        ticks.append(True)
    def pump(ready):
        end = time.monotonic()+3
        while not ready() and time.monotonic()<end:
            app.processEvents()
            time.sleep(.002)
        check(ready(),"indicator deadline")
    def page(i):
        v.buttons[i].click()
        app.processEvents()
        check(v.stack.currentIndex()==i and visible(v.state),"visible voice status")
    def observe(name,i,button,feedback):
        page(i)
        if button:
            control = next(b for b in v.findChildren(QPushButton) if b.text()==button and b.isVisible())
            for scroll in v.stack.currentWidget().findChildren(QScrollArea):
                if scroll.widget() and scroll.widget().isAncestorOf(control):
                    scroll.ensureWidgetVisible(control)
            app.processEvents()
            check(visible(control),"button outside viewport")
            control.click()
        immediate = v.state.text()
        app.processEvents()
        def message():
            return any(w is not v.state and visible(w) and feedback in w.text()
                       for w in v.findChildren(QLabel))
        separate = message()
        if i==1:
            v.stack.currentWidget().findChild(QScrollArea).verticalScrollBar().setValue(0)
        page(0)
        if v.indicator.isActive():
            count = len(ticks)
            pump(lambda:len(ticks)>=count+2)
        check(visible(v.state),"hidden on home page")
        home = v.state.text()
        page(i)
        state = v.voice_state()
        rows[name] = [state.core,state.mic,v.state.text(),separate and message(),
                      immediate==home==v.state.text()]
    class Input:
        def start(self):
            pass
        def close(self,ignore_errors):
            closing.set()
            check(release.wait(6) and not ignore_errors,"close gate")
            if fail:
                raise OSError("no receipt")
    def listen(cancel):
        with sound.device_stream(Input(),cancel=cancel):
            check(finish.wait(6),"input gate")
        return ""
    def begin(kind):
        finish.clear()
        closing.clear()
        release.clear()
        v.standby = kind=="address"
        v.audio(kind,listen)
        target = "address" if v.standby else "command"
        pump(lambda:v.last_indication.mic==target)
    def apply(name):
        observe(name,1,"Применить","Настройки записи применены")

    finish,closing,release = Event(),Event(),Event()
    fail = False
    v.indicator.timeout.connect(tick)
    try:
        begin("address")
        apply("address")
        v.widgets["quality"].setCurrentIndex(-1)
        observe("invalid",1,"Применить","Проверьте качество")
        v.widgets["quality"].setCurrentIndex(0)
        with patch.object(desk.os,"replace",side_effect=OSError("replace")):
            observe("write",1,"Применить","Ошибка сохранения")
        with patch.object(desk,"input_devices",side_effect=OSError("inputs")):
            observe("devices",3,"Перечислить входы","список микрофонов")
        with patch.object(v.host.world,"notices",side_effect=OSError("poll")):
            v.poll()
            observe("poll",1,None,"Ошибка чтения")
        v.enumerate_inputs()
        v.poll()
        v.monitor.click()
        finish.set()
        pump(closing.is_set)
        apply("revoking")
        observe("stop_save",3,"Сохранить","Сохранено.")
        release.set()
        pump(lambda:not v.worker)
        fail = True
        begin("listen")
        apply("command")
        finish.set()
        pump(lambda:closing.is_set() and v.last_indication.mic=="closing")
        apply("closing")
        release.set()
        pump(lambda:not v.worker)
        check(v.voice_state().mic=="unknown" and not v.indicator.isActive(),"unconfirmed release")
        apply("unknown_apply")
        observe("unknown_save",3,"Сохранить","Сохранено.")
        # A later load and a different stream cannot acknowledge the failed close.
        finish.clear()
        v.audio("prepare",lambda cancel:finish.wait(6))
        apply("prepare")
        v.stop_audio()
        finish.set()
        pump(lambda:not v.worker)
        fail = False
        begin("listen")
        apply("later_input")
        finish.set()
        release.set()
        pump(lambda:not v.worker)
        apply("later_close")
        with patch.object(v.host,"closed",True):
            v.poll()
            observe("restart",1,None,"Требуется перезапуск")
        return rows
    finally:
        v.indicator.timeout.disconnect(tick)
        finish.set()
        release.set()
        v.stop_audio()
        pump(lambda:not v.worker)
