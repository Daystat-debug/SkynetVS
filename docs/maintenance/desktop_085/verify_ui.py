"""Verify the display contract against controlled runtime and transport signals."""
import json
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtCore import QTimer
from modules import desktop_home, desktop_input
from modules.desktop_session import Session
from modules.desktop_update_panel import UpdatePanel

def run(root):
    paths=NS(profile=root,data=root)
    session=Session(paths)
    states=[session.state()]
    live=NS(stream_active=True,audio_block_count=1,paused=False)
    stt=NS(get_lifecycle_telemetry=lambda:live,input_warning="",input_name="Test input",
           mic_history=[(time.monotonic(),16384)],desktop_decoder=None)
    session.stt=stt
    session.loop_ready=True
    states.append(session.state())
    session.mode=NS(is_command_window_open=lambda:True,is_dictation_mode=lambda:False)
    states.append(session.state())
    session.begin("Длинная команда "*200)
    states.append(session.state())
    session.tts=NS(get_lifecycle_telemetry=lambda:NS(active=True))
    states.append(session.state())
    session.tts=None
    session.busy=False
    session.paused=True
    states.append(session.state())
    live.stream_active=False
    stt.input_warning="Отключён"
    states.append(session.state())
    assert states==["Запуск","Готов к команде","Слушаю команду","Выполнение команды","Озвучивание","Прослушивание приостановлено","Микрофон недоступен"]
    home=QWidget()
    home.session=session
    home.open_settings=lambda:None
    desktop_home.build(home)
    session.paused=False
    live.stream_active=True
    desktop_home.refresh(home,states[1])
    assert home.level.text()=="-6 dBFS" and home.wave.values==(16384,)
    assert home.command.text().endswith("…") and home.command.toolTip().count("Длинная")==200
    assert home.minimumSize()==home.maximumSize()
    stt.mic_history=[(time.monotonic()-1,16384)]
    desktop_home.refresh(home,states[1])
    assert home.level.text()=="—" and not home.wave.values
    models={}
    for tag in ["loading","ready","absent","small:low_memory","failed:verification"]:
        stt.desktop_decoder=NS(state=tag,using=False)
        models[tag]=desktop_input.model_status(stt)
    stt.desktop_decoder=NS(state="ready",using=True)
    models["active"]=desktop_input.model_status(stt)
    assert len(set(models.values()))==6
    panel=UpdatePanel(paths,True,None)
    gate=threading.Event()
    entered=threading.Event()
    def delayed():
        entered.set()
        if not gate.wait(2):
            raise TimeoutError()
        return NS(version="0.8.5")
    panel.client.check=delayed
    panel.start(False)
    assert entered.wait(.5) and panel.progress.maximum()==0
    ticks=[]
    schedule=QTimer()
    schedule.timeout.connect(lambda:ticks.append(time.monotonic()))
    schedule.start(10)
    deadline=time.monotonic()+.2
    while time.monotonic()<deadline:
        QApplication.processEvents()
        time.sleep(.002)
    assert len(ticks)>=5 and not panel.check_button.isEnabled() and panel.worker.is_alive()
    gate.set()
    panel.worker.join(2)
    QApplication.processEvents()
    assert panel.check_button.isEnabled() and panel.progress.isHidden()
    return dict(states=states,model_display=models,known_pcm_dbfs=-6,stale_signal_hidden=True,
                command_elided_with_full_tooltip=True,qt_heartbeats_during_delayed_check=len(ticks))

if __name__=="__main__":
    app=QApplication([])
    with tempfile.TemporaryDirectory() as root:
        result=run(Path(root))
    Path(sys.argv[2]).write_text(json.dumps(result,ensure_ascii=False,indent=2),"utf8")