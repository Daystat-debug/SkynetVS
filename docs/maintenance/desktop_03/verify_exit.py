"""Exercise no-argument startup and request tray shutdown while a real SAPI child is alive."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import psutil

from verify_desktop import UI, finish, rows, submit, tray_item, wait, window


def run(exe, tmp):
    local = tmp/"local"
    local.mkdir()
    env = dict(os.environ, LOCALAPPDATA=str(local))
    env.pop("SKYNETVS_DESKTOP_PROFILE", None)
    default = local/"SkynetVS/DesktopPreview"
    proc = subprocess.Popen([exe], cwd=exe.parent, env=env)
    try:
        w = window(proc)
        w.child_window(title="Готов к команде",control_type="Text").wait("visible",timeout=60)
        assert any(r.get("event")=="LOOP_READY" for r in rows(default/"data/logs/runtime.jsonl"))
        assert not (default/"sync").exists()
    finally:
        finish(proc)
    lab = tmp/"busy"
    proc = subprocess.Popen([exe,"--profile",lab,"--probe","gui"],cwd=exe.parent,
                            env=dict(env,TTS_VOICE="ru-RU-UnavailableNeural"))
    try:
        window(proc).child_window(title="Готов к команде",control_type="Text").wait("visible",timeout=60)
        tray_item().click_input(button="right")
        exit_item = UI.window(process=proc.pid,class_name="QMenu").child_window(title="Выйти",control_type="MenuItem")
        exit_item.wait("visible",timeout=6)
        submit(lab,1)
        def player():
            for child in psutil.Process(proc.pid).children():
                try:
                    if child.name().lower()=="powershell.exe" and any("SAPI.SpVoice" in arg for arg in child.cmdline()):
                        return child
                except psutil.NoSuchProcess:
                    continue
        child = wait(player,60)
        exit_item.invoke()
        assert proc.wait(timeout=150)==0 and not child.is_running()
        records = rows(lab/"data/logs/runtime.jsonl")
        assert any(r.get("event")=="LOOP_EXITED" for r in records)
        assert any(r.get("kind")=="speech_playback_completed" for r in records)
    finally:
        finish(proc)
    return dict(default_location="LOCALAPPDATA/SkynetVS/DesktopPreview",
                no_arguments_ready=True, sync_queue_created=False,
                exit_requested_with_live_sapi_child=True, player_gone=True, runtime_loop_exited=True)


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as tmp:
        result=run(Path(sys.argv[1]).resolve(), Path(tmp))
    Path(sys.argv[2]).write_text(json.dumps(result,indent=2)+"\n", encoding="utf8")
