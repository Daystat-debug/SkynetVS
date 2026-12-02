"""Windows CPU / audio-endpoint benchmark. No microphone or loopback audio is saved."""
import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import sysconfig
import sys
import time

import numpy as np
import psutil
import pyaudiowpatch as pa

PHRASES = ["Привет. На связи.", "Напомню через двадцать минут проверить микрофон.",
           "В списке 12 напоминаний. Следующее — в 18:45. Показать остальные?"]


def run_process(args, data, output, timeout, cwd=None):
    before = time.perf_counter()
    with open(output, "wb") as out, tempfile.TemporaryFile() as inp, tempfile.TemporaryFile() as err:
        inp.write(data)
        inp.seek(0)
        proc = subprocess.Popen(args, stdin=inp, stdout=out, stderr=err, cwd=cwd,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        ps = psutil.Process(proc.pid)
        peak = 0
        timed_out = False
        while proc.poll() is None:
            try:
                peak = max(peak, ps.memory_info().rss)
            except psutil.NoSuchProcess:
                pass
            if time.perf_counter() - before > timeout:
                proc.kill()
                timed_out = True
                break
            time.sleep(.015)
        proc.wait(timeout=2)
        wall = time.perf_counter() - before
        times = [ctypes.c_ulonglong() for _ in range(4)]
        ok = ctypes.windll.kernel32.GetProcessTimes(wintypes.HANDLE(int(proc._handle)),
                                                   *(ctypes.byref(t) for t in times))
        if not ok:
            raise OSError("GetProcessTimes")
        err.seek(0)
        error = err.read().decode("utf8", "replace").strip().splitlines()[-1:] if proc.returncode else []
        return dict(wall_s=round(wall, 3), cpu_s=round((times[2].value + times[3].value)/1e7, 3),
                    peak_rss_mib=round(peak/2**20, 1), code=proc.returncode, timeout=timed_out,
                    error=error)


def measure(cfg):
    sys.path.insert(0, str(cfg.baseline_src))
    from modules.tts_edge import EdgeTTS
    tts = EdgeTTS()
    frozen = cfg.candidate.parent / "_internal/voice"
    audio = pa.PyAudio()
    device = audio.get_default_wasapi_loopback()
    levels = []
    def block(data, frames, timing, flags):
        values = np.frombuffer(data, dtype=np.int16).astype(np.float32)
        rms = float(np.sqrt(np.mean(values**2))) if values.size else 0
        levels.append((time.perf_counter(), rms))
        return (None, pa.paContinue)
    stream = audio.open(format=pa.paInt16, channels=device["maxInputChannels"],
                        rate=int(device["defaultSampleRate"]), input=True,
                        input_device_index=device["index"], frames_per_buffer=480, stream_callback=block)
    cfg.out.mkdir(parents=True, exist_ok=True)
    records = []
    try:
        # Balanced ordering. Each cell starts a fresh renderer, as the supervised candidate does.
        for rep in range(cfg.repeats):
            for i, phrase in enumerate(PHRASES):
                order = cfg.voices
                rot = (rep+i) % len(order)
                for voice in (order[rot:] + order[:rot]):
                    suffix = ".mp3" if voice == "edge" else ".wav"
                    sample = cfg.out / f"{voice}-{i+1}-{rep+1}{suffix}"
                    dest = os.devnull
                    payload = (phrase + "\n").encode()
                    cwd = None
                    if voice in ("piper", "irina"):
                        model = frozen/"ruslan.onnx" if voice == "piper" else cfg.irina
                        cwd = frozen
                        args = [frozen/"piper.exe", "-q", "-m", model, "--espeak_data",
                                frozen/"espeak-ng-data", "-f", sample]
                    elif voice != "edge":
                        # Windows venv python.exe redirects to a child. Start the actual interpreter
                        # so the sampled PID owns Torch, its CPU time and its working set.
                        boot = ("import sys,site,runpy;site.addsitedir(sys.argv.pop(1));"
                                "sys.argv=sys.argv[1:];runpy.run_path(sys.argv[0],run_name='__main__')")
                        args = [sys._base_executable, "-I", "-B", "-c", boot, sysconfig.get_path("purelib"),
                                Path(__file__).with_name("silero_worker.py"), cfg.silero, sample,
                                "xenia" if voice=="silero" else voice]
                    else:
                        args = [cfg.baseline, "--speech-render"]
                        payload = json.dumps(dict(text=phrase, voice="ru-RU-SvetlanaNeural", rate="+0%",
                                                  volume="+20%", pitch="+0Hz")).encode()
                        dest = sample
                    levels.clear()
                    time.sleep(.3)
                    start = time.perf_counter()
                    synth = run_process(args, payload, dest, 12, cwd)
                    row = dict(engine=voice, phrase=i+1, repeat=rep+1, synthesis=synth)
                    if synth["code"] == 0 and sample.is_file() and sample.stat().st_size:
                        if voice == "edge":
                            player = [Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe",
                                      "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", tts._build_player_script(str(sample))]
                            data = b""
                        else:
                            player, data = [cfg.candidate, "--play-wave"], sample.read_bytes()
                        play = time.perf_counter()
                        row["playback"] = run_process(player, data, os.devnull, 25)
                        prior = [r for t,r in levels if start-.25 <= t < play]
                        active = [t for t,r in levels if t >= play and r >= 96]
                        row["preplay_max_rms"] = round(max(prior, default=0), 2)
                        row["endpoint_onset_s"] = round(active[0]-start, 3) if active and row["preplay_max_rms"] < 96 else None
                        row["sample_sha256"] = hashlib.sha256(sample.read_bytes()).hexdigest()
                    records.append(row)
                    (cfg.out/"measurements.json").write_text(json.dumps(records,indent=2)+"\n","utf8")
                    print(voice, i+1, synth["code"], row.get("endpoint_onset_s"), flush=True)
    finally:
        stream.stop_stream()
        stream.close()
        audio.terminate()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for arg in ("baseline", "baseline-src", "candidate", "silero", "out"):
        p.add_argument("--"+arg, required=True, type=Path)
    p.add_argument("--voices", nargs="+", choices=("piper","irina","silero","baya","eugene","aidar","edge"),
                   default=["piper","silero","edge"])
    p.add_argument("--irina", type=Path)
    p.add_argument("--repeats", type=int, default=2)
    measure(p.parse_args())
