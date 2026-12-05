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

bench, fixtures = map(Path, sys.argv[1:])
exe = bench/"SkynetVS/SkynetVS.exe"
profile = Path(os.environ["LOCALAPPDATA"])/"SkynetVS-Profiles/lab/svetlana"
profile.mkdir(parents=True, exist_ok=False)
captures = bench/"captures"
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
settings("recording.json",dict(folder=str(captures),video=0,audio=128000,microphone=False,system=True))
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
manager=subprocess.Popen([exe,"--profile",profile,"--probe","gui"])
report=dict(exe_sha256=digest(exe),input=device_name,manager_pid=manager.pid,commands=[])
try:
    wait(lambda:any(r["state"]=="Готов к команде" and r["active_input"] for r in events(qa)),50)
    worker=next(p for p in psutil.Process(manager.pid).children() if Path(p.exe())==exe)
    report["worker_pid"]=worker.pid
    def capture_pids():
        return [p.pid for p in worker.children() if p.name().lower()=="recorder.exe"]
    for name,file,speed,volume in [("запусти запись звука","phrase2.wav",90,64),("останови запись","phrase1.wav",115,48)]:
        prefs(speed,volume)
        time.sleep(2)
        start=len(events(log))
        old=len(events(qa))
        feed(fixtures/file)
        wait(lambda:any(q["command"]==name for q in events(qa)[old:]),20)
        wait(lambda:any(e["kind"]=="speech_playback_completed" for e in events(log)[start:]),45)
        wait(lambda:events(qa)[-1]["state"]=="Готов к команде",10)
        timeline=[e for e in events(log)[start:] if e["kind"] in {
            "speech_phase_finished","speech_provider_failed","speech_synthesis_failed","speech_fallback",
            "local_voice_rendered","edge_voice_rendered","speech_playback_completed","command_action_failed"}]
        assert not any(e["kind"]=="command_action_failed" for e in timeline)
        rendered=[e for e in timeline if e["kind"] in ("local_voice_rendered","edge_voice_rendered")]
        assert len(rendered)==1 and (rendered[0]["speed"],rendered[0]["volume"])==(speed,volume)
        if rendered[0]["voice"]!=voice:
            assert rendered[0]["voice"]=="ruslan" and any(e["kind"]=="speech_fallback" for e in timeline)
        pids=capture_pids()
        assert bool(pids)==(file=="phrase2.wav")
        row=dict(command=name,fixture_sha256=digest(fixtures/file),selected=json.loads((profile/"desktop-voice.json").read_bytes()),
                 recorder_pids=pids,result=events(qa)[-1]["result"],timeline=timeline)
        report["commands"].append(row)
        print(name,row["result"],rendered[0],flush=True)
    media=list(captures.glob("*.m4a"))
    assert len(media)==1 and media[0].stat().st_size>1000
    report["m4a_bytes"]=media[0].stat().st_size
finally:
    for marker in (Path(os.environ["LOCALAPPDATA"])/"SkynetVS-Packages/lab").glob("*/run-*/ready"):
        marker.with_name("stop").touch()
    report["manager_exit"]=manager.wait(timeout=45)
    (bench/"exact-voice.json").write_text(json.dumps(report,indent=2,ensure_ascii=False),"utf8")
