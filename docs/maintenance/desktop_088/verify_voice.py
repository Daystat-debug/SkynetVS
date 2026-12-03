"""Exercise the real Desktop command loop, recorder, profile voice renderer and player on Windows."""
import argparse
import audioop
from collections import Counter
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import wave

import psutil
import vosk
from PySide6.QtWidgets import QApplication, QLabel

parser = argparse.ArgumentParser(description=__doc__)
for name in ("src", "app", "work", "fixtures", "ffmpeg"):
    parser.add_argument("--"+name, type=Path, required=True)
a = parser.parse_args()
profile = a.work/"qa"
profile.mkdir(parents=True, exist_ok=False)
os.environ.update(SKYNETVS_DESKTOP_PROFILE=str(profile), SKYNETVS_DIAGNOSTIC_SYNC="0", HOTWORDS="скайнет")
sys.path.insert(0, str(a.src))
sys._MEIPASS = str(a.app/"_internal")
# Source harness delegates the normal --play-wave subprocess to the candidate executable.
sys.executable = str(a.app/"SkynetVS.exe")
from modules.core import config
config.PATHS = config.ApplicationPaths(a.app/"_internal", a.src/"models", profile)
assert (a.src/"models/nlu_intent.joblib").read_bytes() == (a.app/"_internal/models/nlu_intent.joblib").read_bytes()
config.PATHS.data.mkdir()
from modules import desktop_voice as voice, desktop_recording as recmod
from modules.desktop_piper import DesktopVoiceSupervisor
from modules.desktop_session import ProfileInstance
from modules.desktop_window import Window
from modules.recording_intents import RECORDING_REPLIES

def options(system=True):
    recmod.write_json(profile/"recording.json", asdict(recmod.Options(str(profile), microphone=False, system=system)))

options()
voice.save(profile, voice.Voice("ruslan", 85, 40))
app = QApplication([])
instance = ProfileInstance(profile)
home = Window(config.PATHS, instance, lambda: None, update_lab=True)
home.show()
rec = home.recorder
rows, renders, finished = [], [], []
synthesize = DesktopVoiceSupervisor.synthesize
def observed(self, request, path):
    output = dict(text=request["text"], started=rec.proc is not None and rec.started is not None,
                  process_active=rec.proc is not None, local_bytes=rec.path.stat().st_size
                  if getattr(rec, "path", None) and rec.path.exists() else 0)
    value = synthesize(self, request, path)
    with wave.open(str(path), "rb") as wav:
        frames = wav.readframes(wav.getnframes())
        output.update(seconds=round(wav.getnframes()/wav.getframerate(),3), rms=audioop.rms(frames,2))
    renders.append(dict(**output, **asdict(self.choice), provider=self.provider))
    return value
DesktopVoiceSupervisor.synthesize = observed
finish = home.session.finish
def observe_finish(result):
    finish(result)
    finished.append(dict(intent=result.meta.get("intent"), model=result.meta.get("_recording_model", False),
                         reason=result.reason, actual=result.final_text))
home.session.finish = observe_finish

def wait(test, seconds):
    end = time.monotonic()+seconds
    while time.monotonic()<end:
        app.processEvents()
        if test():
            return
        time.sleep(.015)
    raise RuntimeError((home.session.state(),home.session.result,home.session.command,home.session.problem))

def command(phrase, intent, reason):
    until = time.monotonic()+1.3
    wait(lambda: time.monotonic()>=until, 3)
    count, speech = len(finished), len(renders)
    home.session.emit(dict(type="phrase",text=phrase))
    wait(lambda: len(finished)>count, 35)
    row = dict(input=phrase, **finished[-1], renders=renders[speech:])
    rows.append(row)
    (a.work/"results.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2),"utf8")
    print(row, flush=True)
    assert row["reason"]==reason and (intent is None or row["intent"]==intent), row
    if intent:
        assert row["model"] and len(row["renders"])==1
        speech = row["renders"][0]
        if reason=="executed":
            assert speech["text"]==RECORDING_REPLIES[intent]
            if intent=="STOP_RECORDING":
                assert not speech["process_active"] and speech["local_bytes"]>0
            else:
                assert speech["started"]
        else:
            assert speech["text"] not in RECORDING_REPLIES.values()
        assert speech["seconds"]>0 and speech["rms"]>0
        assert all(speech[k]==v for k,v in asdict(voice.read(profile)).items())
    return row

def decode(name):
    with wave.open(str(a.fixtures/name)) as wav:
        decoder = vosk.KaldiRecognizer(model,wav.getframerate())
        decoder.AcceptWaveform(wav.readframes(wav.getnframes()))
        return json.loads(decoder.FinalResult())["text"]

scene = None
try:
    wait(lambda:home.session.state()=="Готов к команде",40)
    model = vosk.Model(str(config.PATHS.small_model))
    command("скайнет не начинай записывать наш разговор",None,"not_accepted")
    assert rec.proc is None
    command(decode("phrase2.wav"),"START_AUDIO_RECORDING","executed")
    proc = rec.proc
    command("скайнет запиши только звук нашей беседы","START_AUDIO_RECORDING","action_failed")
    assert rec.proc is proc
    voice.save(profile, voice.Voice("irina",120,72))
    command(decode("phrase1.wav"),"STOP_RECORDING","executed")
    command("скайнет пожалуйста закончи текущую запись","STOP_RECORDING","action_failed")
    baseline = rows[-1]["renders"][0]
    voice.save(profile, voice.Voice("irina",120,36))
    quieter = command("скайнет пожалуйста закончи текущую запись","STOP_RECORDING","action_failed")["renders"][0]
    assert 0.47 < quieter["rms"]/baseline["rms"] < 0.53
    voice.save(profile, voice.Voice("irina",80,36))
    slower = command("скайнет пожалуйста закончи текущую запись","STOP_RECORDING","action_failed")["renders"][0]
    assert slower["seconds"] > quieter["seconds"]*1.1
    options(False)
    command("скайнет начинай записывать наш разговор","START_AUDIO_RECORDING","action_failed")
    scene=QLabel("Desktop Lab 0.8.8")
    scene.setStyleSheet("background:#163738;color:white;font-size:26px")
    scene.showFullScreen()
    app.processEvents()
    command("скайнет начни записывать весь экран сейчас","START_SCREEN_RECORDING","executed")
    command("скайнет останови запись прямо сейчас","STOP_RECORDING","executed")
    options()
    command("скайнет начинай записывать наш разговор","START_AUDIO_RECORDING","executed")
    psutil.Process(rec.proc.processId()).suspend()
    interrupted = command("скайнет останови запись прямо сейчас","STOP_RECORDING","action_failed")
    assert not rec.proc and rec.path.stat().st_size and "принудительно" in interrupted["renders"][0]["text"]
finally:
    if scene: scene.close()
    home.exit_app(reason="test_cleanup")
    wait(lambda:rec.proc is None and not home.worker.is_alive(),25)
    from shiboken6 import delete
    home.worker.join()
    home.timer.stop()
    home.tray.hide()
    home.tray.setContextMenu(None)
    delete(home.menu)
    delete(rec)
    delete(home)
    app.shutdown()
    instance.close()

events = [json.loads(line) for line in (profile/"data/logs/runtime.jsonl").read_text("utf8").splitlines()]
failed = [e for e in events if e["kind"] == "command_action_failed"]
completed = Counter(e["provider"] for e in events if e["kind"] == "speech_playback_completed")
assert sum(completed.values()) == len(rows)
assert len(failed) == sum(row["reason"] == "action_failed" for row in rows)
assert all(e["success_reply_spoken"] is False for e in failed)
media = []
for path in sorted(profile.glob("SkynetVS-*")):
    if path.suffix not in (".m4a", ".mp4"):
        continue
    video = path.suffix == ".mp4"
    args = (["-map","0:v:0","-f","framemd5"] if video else
            ["-map","0:a:0","-ac","1","-ar","16000","-f","s16le"])
    data = subprocess.check_output([a.ffmpeg,"-v","error","-i",path,*args,"-"], timeout=30)
    measure = ({"video_frames": sum(line.startswith(b"0,") for line in data.splitlines())} if video
               else {"audio_seconds": round(len(data)/32000,3)})
    assert all(value > 0 for value in measure.values())
    media.append(dict(container=path.suffix, bytes=path.stat().st_size, **measure))
assert len(media) == 3
report = dict(commands=rows, playbacks=completed, action_failures=len(failed),
              success_reply_on_failure=False, decoded=media)
(a.work/"voice.json").write_text(json.dumps(report,ensure_ascii=False,indent=2), "utf8")
