"""Exercise the shipped manager and worker using PCM through a paired virtual microphone."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import wave

import numpy as np
import psutil
import sounddevice as sd

bench, fixtures, appdir = map(Path, sys.argv[1:4])
receipt = json.loads(Path(__file__).with_name("delivery.json").read_bytes())
bench.mkdir(exist_ok=False)
exe = appdir/"SkynetVS.exe"
profile = Path(os.environ["LOCALAPPDATA"])/"SkynetVS-Profiles/lab"/("candidate-"+bench.name)
profile.mkdir(parents=True, exist_ok=False)
captures = bench/"candidate-captures"
captures.mkdir(exist_ok=False)
voice = "ru-RU-SvetlanaNeural"
def settings(name, value):
    (profile/name).write_text(json.dumps(value,ensure_ascii=False), "utf8")
def prefs(speed,volume):
    settings("desktop-voice.json",dict(voice=voice,speed=speed,volume=volume))
def events(file):
    if not file.exists(): return []
    return [json.loads(row) for row in file.read_bytes().split(b"\n")[:-1] if row]
def wait(fn,timeout):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        v=fn()
        if v:return v
        if manager.poll() is not None:raise RuntimeError(f"manager exit {manager.returncode}")
        time.sleep(.12)
    raise TimeoutError(str(events(qa)[-1:]))
devices=sd.query_devices()
def endpoint(name, field):
    matches=[i for i,d in enumerate(devices) if name in d["name"] and d[field] and sd.query_hostapis(d["hostapi"])["name"]=="Windows WDM-KS"]
    assert len(matches)==1, matches
    return matches[0]
inp=endpoint("Steam Streaming Microphone Wave","max_input_channels")
out=endpoint("Steam Streaming Microphone Wave","max_output_channels")
device_name=devices[inp]["name"]+" · Windows WDM-KS"
settings("desktop-input.json",dict(microphone=device_name,large=False))
settings("recording.json",dict(folder=str(captures),video=0,audio=128000,microphone=True,system=True))
prefs(90,64)
qa=profile/"desktop-qa.jsonl"
log=profile/"data/logs/runtime.jsonl"
def feed(path):
    with wave.open(str(path)) as f:
        assert (f.getframerate(),f.getsampwidth(),f.getnchannels())==(16000,2,1)
        pcm=np.frombuffer(f.readframes(f.getnframes()),dtype="<i2")
    pcm=np.pad(pcm,(6000,18000))
    pos=0
    done=threading.Event()
    def write(data,n,*_):
        nonlocal pos
        part=pcm[pos:pos+n]
        data.fill(0)
        data[:len(part),0]=part
        pos+=n
        if len(part)<n:raise sd.CallbackStop
    with sd.OutputStream(device=out,channels=1,samplerate=16000,dtype="int16",callback=write,finished_callback=done.set):
        if not done.wait(15):raise TimeoutError("PCM playback")
def digest(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
# Keep a deterministic low-level source on the system loopback while testing the
# system-only recording setting. WASAPI may deliver no packets on an idle endpoint.
tone_sample=0
def tone(data,n,*_):
    global tone_sample
    values=0.04*np.sin((tone_sample+np.arange(n))*2*np.pi*440/48000)
    data[:]=values[:,None]
    tone_sample+=n
loopback_source=sd.OutputStream(channels=2,samplerate=48000,callback=tone)
assert digest(exe) == receipt["exe_sha256"]
manager = subprocess.Popen([exe,"--profile",profile,"--probe","gui"])
report = dict(exe=str(exe), exe_sha256=digest(exe), profile=str(profile), manager=manager.pid,
              input=device_name, commands=[])
cases = [
    ("пока не делай скриншот экрана", "negative.wav", "deny"),
    ("не вздумай делать скриншот", "forbid-MicrosoftIrinaDesktop-0.wav", "deny"),
    ("сделай скриншот", "positive-MicrosoftPavel-0.wav", "png"),
    ("сделай скриншот сейчас", "now-MicrosoftPavel-0.wav", "png"),
    ("запусти запись звука", "phrase2.wav", "audio"),
    ("останови запись", "phrase1.wav", "stop_audio"),
    ("начни записывать весь экран сейчас", "full-MicrosoftPavel-0.wav", "screen"),
    ("останови запись", "phrase1.wav", "stop_screen"),
]
def pngs():
    return set((profile/"data/screenshots").glob("*.png"))

def saved():
    return set(captures.glob("*.m4a")) | set(captures.glob("*.mp4"))

def stop_scene():
    if scene is not None:
        (scene_dir/"scene-stop").touch()
        scene.wait(10)

scene = None
open_media = None
try:
    loopback_source.start()
    report["ready"] = wait(lambda:next((q for q in events(qa) if q["state"]=="Готов к команде" and q["active_input"]),None),60)
    worker = next(p for p in psutil.Process(manager.pid).children() if Path(p.exe()) == exe)
    report["worker"] = worker.pid
    for i,(command,wav,action) in enumerate(cases):
        wait(lambda:events(qa)[-1]["state"]=="Готов к команде",45)
        speed,volume = (90,64) if i % 2 == 0 else (115,48)
        prefs(speed,volume)
        if action in ("png","screen"):
            scene_dir = bench/("scene-"+str(i))
            scene_dir.mkdir()
            scene = subprocess.Popen([sys.executable,"-B",Path(__file__).resolve().parents[1]/"screenshot_review/test_scene.py",scene_dir])
            wait(lambda:(scene_dir/"scene-ready").is_file(),10)
        time.sleep(2.5)
        first, old = len(events(log)), len(events(qa))
        before, media_before = pngs(), saved()
        feed(fixtures/wav)
        wait(lambda:any(q["command"]==command for q in events(qa)[old:]),24)
        def result():
            return next((q["result"] for q in reversed(events(qa)[old:])
                         if q["command"]==command and q["result"]!="Выполняется…"),None)
        outcome = wait(result,60)
        def finished_speech():
            recent = events(log)[first:]
            anchor = next((j for j,e in enumerate(recent) if e["kind"]=="nlu" and e["text"]==command),None)
            if anchor is not None and any(e["kind"]=="speech_playback_completed" for e in recent[anchor:]):
                return recent[anchor:]
        timeline = wait(finished_speech,40)
        activity = [p.pid for p in worker.children() if p.name().lower()=="recorder.exe"]
        added = sorted(pngs()-before)
        new_media = sorted(saved()-media_before)
        row = dict(command=command, wav=wav, input_sha256=digest(fixtures/wav), result=outcome,
                   selected=json.loads((profile/"desktop-voice.json").read_bytes()),
                   recorder_pids=activity, png_delta=len(added), new_media=[str(p) for p in new_media],
                   timeline=[e for e in timeline if e["kind"] not in ("runtime_observation_trace","stt_diagnostic")])
        report["commands"].append(row)
        rendered = [e for e in timeline if e["kind"] in ("local_voice_rendered","edge_voice_rendered")]
        assert len(rendered)==1 and (rendered[0]["speed"],rendered[0]["volume"])==(speed,volume),row
        if rendered[0]["voice"] != voice:
            assert rendered[0]["voice"]=="ruslan" and any(e["kind"]=="speech_fallback" for e in timeline), row
        assert not any(e["kind"]=="command_action_failed" for e in timeline),row
        assert bool(activity)==(action in ("audio","screen")),row
        assert len(added)==int(action=="png"),row
        if action=="deny":
            assert outcome=="Команда не распознана",row
        if added:
            from PySide6.QtGui import QImage
            image=QImage(str(added[0]))
            assert not image.isNull()
            row["image"] = dict(width=image.width(),height=image.height(),sha256=digest(added[0]),
                                center=image.pixelColor(image.width()//2,image.height()//2).name())
            assert row["image"]["center"]=="#204060"
        # With a default folder, the recorder writes directly to its reserved
        # destination. Stop closes that same file and reports the save result.
        assert [p.suffix for p in new_media] == {"screen":[".mp4"],"audio":[".m4a"]}.get(action,[]),row
        if action in ("audio","screen"):
            assert outcome == {"audio":"Запись звука началась.","screen":"Запись экрана началась."}[action], row
            open_media = new_media[0]
        if action.startswith("stop_"):
            assert outcome == "Запись сохранена" and open_media in saved() and open_media.stat().st_size>1000,row
            row["closed_media"] = dict(path=str(open_media),bytes=open_media.stat().st_size,sha256=digest(open_media))
            open_media = None
        if action in ("png","stop_screen"):
            stop_scene()
            scene=None
        print(command,outcome,rendered[0]["voice"],flush=True)
    report["pass"] = True
finally:
    loopback_source.close()
    stop_scene()
    for marker in (Path(os.environ["LOCALAPPDATA"])/"SkynetVS-Packages/lab").glob("*/run-*/ready"):
        marker.with_name("stop").touch()
    report["manager_exit"] = manager.wait(timeout=45)
    (bench/"exact.json").write_text(json.dumps(report,indent=2,ensure_ascii=False),"utf8")
