"""Exercise the actual slot worker through UIA and the paired Windows audio endpoint."""
import ctypes
from ctypes import wintypes
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
import time
import wave
from contextlib import contextmanager

import numpy as np
import psutil
import sounddevice as sd
from pywinauto import Desktop

QUESTION = "В модуле hotword как получить очищенный текст из первого текста для проверки префикса?"
MISSING = "В модуле hotword как получить очищенный текст для проверки префикса?"


def wait(fn, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = fn()
        if value:
            return value
        time.sleep(.04)
    raise TimeoutError(str(fn))


def history(profile):
    with sqlite3.connect(profile / "cognitive-lab-chat/history.sqlite3") as db:
        return db.execute("SELECT id,question,reply,state,answer,diagnostic FROM turns ORDER BY id").fetchall()


def open_chat(worker):
    home = Desktop(backend="uia").window(title="SkynetVS Desktop", process=worker.pid)
    home.child_window(title="Чат", control_type="Button").wrapper_object().iface_invoke.Invoke()
    chat = home.child_window(title="Чат · SkynetVS", control_type="Window")
    chat.wait("visible", timeout=10)
    return chat


def send(chat, text):
    edit = chat.child_window(control_type="Edit", auto_id="QApplication.Chat.QPlainTextEdit").wrapper_object()
    edit.iface_value.SetValue(text)
    chat.child_window(title="Отправить", control_type="Button").wrapper_object().iface_invoke.Invoke()


def feed(wav, output):
    with wave.open(str(wav)) as f:
        assert (f.getframerate(), f.getsampwidth(), f.getnchannels()) == (16000, 2, 1)
        pcm = np.frombuffer(f.readframes(f.getnframes()), dtype="<i2")
    pcm = np.pad(pcm, (6000, 18000))
    pos = 0
    done = threading.Event()
    def write(data, count, *_):
        nonlocal pos
        part = pcm[pos:pos+count]
        data.fill(0)
        data[:len(part), 0] = part
        pos += count
        if len(part) < count:
            raise sd.CallbackStop
    with sd.OutputStream(device=output, channels=1, samplerate=16000, dtype="int16",
                         callback=write, finished_callback=done.set):
        if not done.wait(15):
            raise TimeoutError("audio endpoint")


def events(path):
    if not path.exists():
        return []
    return [json.loads(row) for row in path.read_bytes().split(b"\n")[:-1] if row]


@contextmanager
def locked(path):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                   wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateFileW(str(path), 0x80000000, 0, None, 3, 0, None)
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield
    finally:
        kernel.CloseHandle(handle)


def exercise(worker, profile, appdir, run, wav):
    chat = open_chat(worker)
    rt = appdir / "_internal/cognitive"
    qa = profile / "desktop-qa.jsonl"
    log = profile / "data/logs/runtime.jsonl"
    screenshot_dir = profile / "data/screenshots"
    out, = (i for i, d in enumerate(sd.query_devices()) if "Steam Streaming Microphone Wave" in d["name"]
            and d["max_output_channels"] and sd.query_hostapis(d["hostapi"])["name"] == "Windows WDM-KS")
    results = {}
    def submit(text, state):
        n = len(history(profile))
        send(chat, text)
        wait(lambda: len(history(profile)) == n+1)
        row = history(profile)[-1]
        assert row[3] == state, row[4]
        assert any(row[4] in item.window_text() for item in chat.descendants(control_type="ListItem"))
        return row

    def voice(label):
        ready = lambda: any(e["state"] == "Готов к команде" and e["active_input"]
                            and "Steam Streaming Microphone" in e["input_name"] for e in events(qa)[-1:])
        wait(ready, 35)
        folder = run / ("scene-" + label)
        folder.mkdir()
        scene_py = Path(__file__).resolve().parents[1] / "desktop_088/screenshot_review/test_scene.py"
        scene = subprocess.Popen([sys.executable, "-B", scene_py, folder])
        try:
            wait(lambda: (folder/"scene-ready").is_file())
            time.sleep(1.5)
            first = len(events(log))
            qa_start = len(events(qa))
            before = set(screenshot_dir.glob("*.png"))
            feed(wav, out)
            outcome = wait(lambda: next((e["result"] for e in events(qa)[qa_start:]
                               if e["command"] == "сделай скриншот" and e["result"] not in ("", "Выполняется…")), None), 30)
            wait(lambda: any(e["kind"] == "speech_playback_completed" for e in events(log)[first:]), 30)
            rows = events(log)[first:]
            assert any(e["kind"] == "nlu" and e["text"] == "сделай скриншот" for e in rows)
            new, = wait(lambda: set(screenshot_dir.glob("*.png"))-before)
            from PySide6.QtGui import QImage
            image = QImage(str(new))
            assert image.pixelColor(image.width()//2, image.height()//2).name() == "#204060"
            assert not any(e["kind"] == "command_action_failed" for e in rows)
            results[label] = dict(png_delta=1, scene="#204060", result=outcome, wav_sha256=hashlib.sha256(wav.read_bytes()).hexdigest(),
                                  events=[e for e in rows if e["kind"] in ("nlu","local_voice_rendered","speech_playback_completed")])
        finally:
            (folder/"scene-stop").touch()
            scene.wait(10)

    r = submit(MISSING, "missing")
    r = submit("из первого текста", "proved")
    assert r[1:3] == (MISSING, "из первого текста")
    results["proof_with_reply"] = json.loads(r[-1])
    r = submit("Какая завтра погода на Марсе?", "unparsed")
    results["refusal"] = json.loads(r[-1])
    voice("after_refusal")
    for action in ("cancelled", "timeout"):
        n = len(history(profile))
        send(chat, QUESTION)
        def suspend():
            for child in worker.children(recursive=True):
                try:
                    if str(rt/"core/tools/core_53/probe.py") in child.cmdline():
                        assert Path(child.exe()) == rt/"py/python.exe"
                        child.suspend()
                        return child
                except psutil.NoSuchProcess:
                    continue
        held = wait(suspend, 5)
        voice("during_" + action)
        assert held.is_running() and len(history(profile)) == n
        if action == "cancelled":
            chat.child_window(title="Отменить", control_type="Button").wrapper_object().iface_invoke.Invoke()
        wait(lambda: len(history(profile)) == n+1, 35)
        assert history(profile)[-1][3] == action
        wait(lambda: not held.is_running())
        results[action] = dict(cli_pid=held.pid, terminated=True)
    with locked(rt/"profile.json"):
        row = submit(QUESTION, "technical_error")
    results["technical_error"] = json.loads(row[-1])
    voice("after_technical_error")
    n = len(history(profile))
    row = submit(QUESTION, "proved")
    assert len(history(profile)) == n+1
    results["recovered_proof"] = json.loads(row[-1])
    return results
