"""Visible local capture fixture. Run with the isolated 0.8.7 source and built onedir."""
import argparse
import json
import os
from pathlib import Path
import queue
import sys
import threading
import time
import wave
import winsound

import numpy as np
import psutil
import sounddevice as sd
import vosk
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QSystemTrayIcon, QVBoxLayout, QWidget
from types import SimpleNamespace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("work", "src", "app", "models"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--seconds", type=int, default=120)
    parser.add_argument("--mode", choices=("screen", "audio"), required=True)
    args = parser.parse_args()
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=False)
    sys.path.insert(0, str(args.src.resolve()))
    sys._MEIPASS = str(args.app.resolve()/"_internal")
    from modules.desktop_recording import Recorder, Options, asdict, write_json
    from modules.desktop_style import app_icon

    app = QApplication([])
    home = QWidget()
    home.setWindowTitle("Испытание записи SkynetVS")
    home.setStyleSheet("background:#163738;color:white;font-size:26px")
    scene = QLabel("Испытание записи SkynetVS")
    QVBoxLayout(home).addWidget(scene)
    home.paths = SimpleNamespace(profile=work)
    home.session = SimpleNamespace(result="", stopping=threading.Event())
    home.tray = QSystemTrayIcon(app_icon())
    home.stop_record = QPushButton()
    recorder = Recorder(home)
    write_json(work/"recording.json", asdict(Options(str(work), video=1, audio=192000)))
    if args.mode == "screen":
        home.showFullScreen()
    else:
        home.show()
    app.processEvents()
    model = vosk.Model(str(args.models/"model_small"))
    decoder = vosk.KaldiRecognizer(model, 16000)
    packets = queue.SimpleQueue()
    flags = []
    counts = [0, 0]

    def callback(data, frames, stamp, status):
        packets.put(bytes(data))
        counts[0] += frames
        counts[1] += 1
        if status:
            flags.append(str(status))

    def consume():
        while (item := packets.get()) is not None:
            decoder.AcceptWaveform(item)

    consumer = threading.Thread(target=consume)
    consumer.start()
    tone = work/"tone.wav"
    with wave.open(str(tone), "wb") as out:
        out.setparams((1, 2, 48000, 0, "NONE", ""))
        out.writeframes((3500*np.sin(2*np.pi*613*np.arange(24000)/48000)).astype("<i2").tobytes())

    samples = []
    pulses = 0
    process = None
    last_flash = -1
    try:
        with sd.RawInputStream(samplerate=16000, channels=1, dtype="int16", callback=callback):
            recorder.command(args.mode)
            start = time.monotonic()
            while recorder.proc:
                app.processEvents()
                elapsed = time.monotonic()-start
                scene.setText(f"SkynetVS · {args.mode} · {elapsed:.1f}")
                if recorder.started and process is None:
                    process = psutil.Process(recorder.proc.processId())
                    process.cpu_percent()
                if process and pulses < 3 and elapsed >= 3 + pulses*max(1, (args.seconds-10)/2):
                    home.setStyleSheet("background:white;color:black;font-size:26px")
                    home.repaint()
                    winsound.PlaySound(str(tone), winsound.SND_FILENAME | winsound.SND_ASYNC)
                    last_flash = elapsed
                    pulses += 1
                if last_flash >= 0 and elapsed-last_flash > .6:
                    home.setStyleSheet("background:#163738;color:white;font-size:26px")
                    last_flash = -1
                if process and process.is_running() and (not samples or elapsed-samples[-1][0] >= 1):
                    try:
                        with recorder.path.open("rb") as media:
                            samples.append([elapsed, process.cpu_percent(), process.memory_info().rss,
                                            os.fstat(media.fileno()).st_size])
                    except psutil.NoSuchProcess:
                        pass
                if elapsed >= args.seconds and recorder.proc:
                    recorder.stop()
                if elapsed > args.seconds + 20:
                    raise TimeoutError("Capture did not finalize")
                time.sleep(.02)
    finally:
        packets.put(None)
        consumer.join()
    if not process or not home.session.result.startswith("Запись сохранена"):
        raise RuntimeError(home.session.result)
    (work/"metrics.json").write_text(json.dumps(dict(samples=samples, input_frames=counts[0],
        callbacks=counts[1], callback_flags=flags, output=recorder.path.name), indent=2), "utf8")


if __name__ == "__main__":
    main()
