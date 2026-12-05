"""Acceptance on the extracted shipping EXE; audio enters an isolated Windows capture device."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from zipfile import ZipFile

import numpy as np
from scipy.signal import resample_poly
import psutil
import sounddevice as sd
import win32api
import win32gui
from screen_test import UI, wait


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def run(exe, local, profile_name, output):
    here = Path(__file__).resolve().parent
    receipt = json.loads((here / "delivery.json").read_bytes())
    assert digest(exe) == receipt["exe_sha256"]
    assert (local / "SkynetVS-Models/lab/active.json").is_file()
    profile = local / "SkynetVS-Profiles/lab" / profile_name
    assert profile.parent.resolve() == (local / "SkynetVS-Profiles/lab").resolve()
    profile.mkdir(exist_ok=False)
    devices = sd.query_devices()
    mme = next(i for i, api in enumerate(sd.query_hostapis()) if api["name"] == "MME")
    wasapi = next(i for i, api in enumerate(sd.query_hostapis()) if api["name"] == "Windows WASAPI")
    def endpoint(field, hostapi):
        matches = [i for i, dev in enumerate(devices) if dev[field] and dev["hostapi"] == hostapi
                   and "Steam Streaming Micro" in dev["name"]]
        assert len(matches) == 1, matches
        return matches[0]
    mic, speaker = endpoint("max_input_channels", mme), endpoint("max_output_channels", wasapi)
    choice = profile / "desktop-input.json"
    choice.write_text(json.dumps(dict(microphone=devices[mic]["name"]+" · MME", large=False)), "utf8")
    # Keep audible replies local and quiet on the test profile.
    (profile/"desktop-voice.json").write_text(json.dumps(dict(voice="pavel", speed=100, volume=15)), "utf8")
    fixture = here.parent / "desktop_08b/commands.zip"
    def play(member):
        with ZipFile(fixture) as z:
            pcm = z.read(member)
        # Match the virtual capture endpoint. Shared-mode stereo at 48 kHz distorted the tone.
        mono = resample_poly(np.frombuffer(pcm, dtype="<i2").astype(float), 441, 160)
        padded = np.concatenate((np.zeros(22050), mono, np.zeros(44100))).clip(-32768,32767).astype("<i2")
        stereo = np.repeat(padded[:, None], 2, axis=1)
        with sd.RawOutputStream(device=speaker, samplerate=44100, channels=2, dtype="int16",
                                extra_settings=sd.WasapiSettings(exclusive=True)) as stream:
            stream.write(stereo.tobytes())
        return hashlib.sha256(pcm).hexdigest()
    receipt_out = dict(exe_sha256=digest(exe), zip_sha256=receipt["sha256"], measurements=[])
    def save():
        output.write_text(json.dumps(receipt_out, ensure_ascii=False, indent=2), "utf8")
    def logs(name):
        p = profile / name
        if not p.exists(): return []
        return [json.loads(line) for line in p.read_bytes().splitlines(keepends=True) if line.endswith(b"\n")]
    def latest():
        return logs("desktop-qa.jsonl")[-1]
    manager = subprocess.Popen([exe,"--profile",profile,"--probe","gui"],
                               env=dict(os.environ, LOCALAPPDATA=str(local), SKYNETVS_DIAGNOSTIC_SYNC="0"))
    host = psutil.Process(manager.pid)
    worker = None
    clock = time.monotonic()
    def measure(stage):
        procs = [host,worker,*worker.children(recursive=True)]
        samples = []
        for proc in procs:
            mem = proc.memory_info()
            samples.append(dict(pid=proc.pid, private=mem.private, rss=mem.rss))
        receipt_out["measurements"].append(dict(stage=stage, seconds=round(time.monotonic()-clock,3),
            available=psutil.virtual_memory().available, total_private=sum(p["private"] for p in samples),
            total_rss=sum(p["rss"] for p in samples), processes=samples))
        print(stage, samples, flush=True)
        save()
    try:
        worker=wait(lambda:next(iter(host.children()),None),20)
        assert Path(worker.exe()).samefile(exe)
        home=UI.window(process=worker.pid,title="SkynetVS Desktop")
        home.child_window(title="Готов к команде").wait("visible",timeout=40)
        assert latest()["large_stt"]=="off" and latest()["active_input"] and not worker.children()
        home.child_window(title="Настройки",control_type="Button").invoke()
        dlg=home.child_window(title="Настройки SkynetVS",control_type="Window")
        def click(name):
            button=dlg.child_window(title=name).wrapper_object()
            point=button.rectangle().mid_point()
            pos=win32gui.ScreenToClient(dlg.handle,(point.x,point.y))
            param=win32api.MAKELONG(*pos)
            win32gui.SendMessage(dlg.handle,0x201,1,param)
            win32gui.SendMessage(dlg.handle,0x202,0,param)
        def select(large):
            click("Большая" if large else "Малая")
            def toggled():
                return all(dlg.child_window(title=n).wrapper_object().iface_toggle.CurrentToggleState==v
                           for n,v in (("Большая",int(large)),("Малая",int(not large))))
            wait(toggled,6)
            click("Применить")
            wait(lambda:json.loads(choice.read_bytes())["large"]==large,6)
        measure("small_before")
        select(True)
        wait(lambda: latest()["large_stt"]!="off",10)
        state=latest()["large_stt"]
        assert state=="loading", state
        dec=wait(lambda:next((p for p in worker.children() if "--multiprocessing-fork" in p.cmdline()),None),5)
        measure("loading")
        wait(lambda: latest()["large_stt"]!="loading",135)
        assert latest()["large_stt"]=="ready" and latest()["large_model_id"]
        receipt_out["model_id"]=latest()["large_model_id"]
        measure("ready")
        label="Большая активна · малая в резерве"
        if not dlg.child_window(title=label).exists(timeout=.7):
            play("irina-03.pcm")  # endpoint for the current segment; no activation word
        dlg.child_window(title=label).wait("visible",timeout=12)
        receipt_out["active_model_label"]=label
        measure("large_active")
        before=receipt_out["measurements"][-1]
        child_private=next(p["private"] for p in before["processes"] if p["pid"]==dec.pid)
        assert child_private>2**30
        select(False)
        wait(lambda:not dec.is_running() and not worker.children() and latest()["large_stt"]=="off"
             and not latest()["model_choice"] and latest()["active_input"],12)
        dlg.child_window(title="Малая активна").wait("visible",timeout=5)
        measure("small_after")
        after=receipt_out["measurements"][-1]
        released=before["total_private"]-after["total_private"]
        assert released>=child_private*.9,(released,child_private)
        receipt_out.update(released_private_bytes=released, decoder_pid=dec.pid, decoder_exited=True)
        offset=len(logs("data/logs/runtime.jsonl"))
        receipt_out["input_pcm_sha256"]=play("irina-02.pcm")
        def tail(): return logs("data/logs/runtime.jsonl")[offset:]
        wait(lambda:any(r.get("event")=="COMMAND_RETURNED" for r in tail()),35)
        wait(lambda: latest()["command"]=="привет" and latest()["state"]=="Готов к команде",15)
        rows=tail()
        assert sum(r.get("event")=="COMMAND_ENTERED" for r in rows)==1
        assert sum(r.get("event")=="COMMAND_RETURNED" for r in rows)==1
        diag=next(r["stt"] for r in rows if r.get("kind")=="stt_diagnostic")
        assert diag["last_utterance_audio_bytes"]>0 and diag["last_utterance_text"]=="скайнет привет",diag["last_utterance_text"]
        assert diag["desktop_large_state"]=="off" and not diag["desktop_large_segment"]
        assert not (profile/"desktop-qa-step").exists() and not (profile/"desktop-qa-ack").exists()
        assert latest()["result"]=="Команда обработана" and not worker.children()
        receipt_out["next_command"]=dict(route="PCM -> MME virtual microphone -> small Vosk -> runtime",
            stt_model=Path(diag["active_model_path"]).name, large_state=diag["desktop_large_state"],
            injected_text=False, recognized=diag["last_utterance_text"],captured_bytes=diag["last_utterance_audio_bytes"],
            result=latest()["result"],command_entered=1,command_returned=1,worker_pid=worker.pid)
        measure("next_command_returned")
        receipt_out["passed"]=True
    except Exception as error:
        receipt_out.update(passed=False,error=f"{type(error).__name__}: {error}")
        raise
    finally:
        if worker and worker.is_running():
            args=worker.cmdline()
            link=Path(args[args.index("--desktop-worker")+1])
            assert link.resolve().is_relative_to((local/"SkynetVS-Packages/lab").resolve())
            (link/"stop").touch()
        receipt_out["manager_exit"]=manager.wait(15)
        save()
        assert receipt_out["manager_exit"]==0

def verify_package(archive, exe, output):
    receipt = json.loads(Path(__file__).with_name("delivery.json").read_bytes())
    zip_sha = digest(archive)
    assert zip_sha == receipt["sha256"]
    root = exe.parent
    actual = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    with ZipFile(archive) as z:
        prefix = "SkynetVS/"
        members = [i for i in z.infolist() if not i.is_dir()]
        assert all(i.filename.startswith(prefix) for i in members)
        assert len(members) == len(actual) == receipt["files"]
        assert {i.filename[len(prefix):] for i in members} == actual
        for member in members:
            with z.open(member) as stream:
                expected = hashlib.file_digest(stream, "sha256").hexdigest()
            assert digest(root/member.filename[len(prefix):]) == expected
    assert digest(exe) == receipt["exe_sha256"]
    output.write_text(json.dumps(dict(zip_sha256=zip_sha, exe_sha256=digest(exe),
        files_verified=len(actual), source_tree=receipt["source_tree"]),indent=2),"utf8")

if __name__=="__main__":
    if sys.argv[1]=="--verify-package":
        verify_package(*[Path(p).resolve() for p in sys.argv[2:]])
    else:
        run(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3], Path(sys.argv[4]).resolve())
