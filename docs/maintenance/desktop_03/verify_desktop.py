"""Run in an unlocked interactive Windows session with one SkynetVS tray icon."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import struct
import subprocess
import tempfile
import time

import psutil
from pywinauto import Desktop

UI = Desktop(backend="uia")
WINDOWS = ctypes.windll.user32
VERIFY02 = runpy.run_path(str(Path(__file__).resolve().parents[1]/"desktop_02/verify_spoken.py"))


def wait(check, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(.12)
    raise AssertionError(f"timeout: {check}")


def rows(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_bytes().splitlines(keepends=True)
            if line.endswith(b"\n")]


def window(proc):
    return UI.window(title="SkynetVS Desktop", process=proc.pid, control_type="Window")


def tray_item():
    taskbar = UI.window(class_name="Shell_TrayWnd")
    def icons():
        result = []
        for cls in ("Shell_TrayWnd", "TopLevelWindowForOverflowXamlIsland", "NotifyIconOverflowWindow"):
            host = UI.window(class_name=cls)
            if host.exists(timeout=.15) and host.is_visible():
                result.extend(i for i in host.descendants(title="SkynetVS Desktop", control_type="Button")
                              if i.is_visible())
        assert len(result) <= 1, "Separate other Desktop profiles before tray acceptance"
        return result[0] if result else None
    item = icons()
    if not item:
        taskbar.child_window(title_re="Показать скрытые значки|Show hidden icons",
                             control_type="Button").click_input()
        item = wait(icons, 7)
    return item


def tray_menu(proc, name):
    menu = UI.window(process=proc.pid, class_name="QMenu")
    for attempt in range(3):
        if menu.exists(timeout=.2) and menu.is_visible():
            break
        tray_item().click_input(button="right")
        if menu.exists(timeout=2) and menu.is_visible():
            break
    menu.wait("visible", timeout=5)
    assert [i.window_text() for i in menu.descendants(control_type="MenuItem")] == ["Раскрыть", "Выйти"]
    menu.child_window(title=name, control_type="MenuItem").click_input()


def finish(proc):
    if proc.poll() is None:
        tray_menu(proc, "Выйти")
        assert proc.wait(timeout=150) == 0


def submit(profile, n):
    token = profile/"desktop-qa-step"
    scratch = token.with_suffix(".tmp")
    scratch.write_text(str(n), encoding="ascii")
    scratch.replace(token)
    ack = profile/"desktop-qa-ack"
    wait(lambda: ack.exists() and ack.read_text("ascii") == str(n))


def run(exe, root, screenshot):
    assert not list(p for p in psutil.process_iter(["name"]) if p.info["name"] == "SkynetVS.exe"), "Close other SkynetVS before UI automation"
    with exe.open("rb") as file:
        file.seek(0x3c)
        pe = struct.unpack("<I", file.read(4))[0]
        file.seek(pe + 24 + 68)
        assert struct.unpack("<H", file.read(2))[0] == 2  # IMAGE_SUBSYSTEM_WINDOWS_GUI
    receipt = json.loads((exe.parent/"_internal/desktop-build.json").read_bytes())
    profile = root/"gui"
    log = profile/"data/logs/runtime.jsonl"
    evidence = dict(source=receipt["commit"], tree=receipt["tree"],
                    exe_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(), pe_subsystem=2)
    def start(program=exe, args=(), folder=profile, env=None):
        return subprocess.Popen([program, "--profile", folder, *args], cwd=program.parent, env=env)
    def ready(proc):
        w = window(proc)
        w.wait("visible",timeout=35)
        w.child_window(title="Готов к команде",control_type="Text").wait("visible",timeout=55)
        return w
    def returned(n):
        records = rows(log)
        entered = [r["phrase_sequence"] for r in records if r.get("event")=="COMMAND_ENTERED"]
        completed = [r["phrase_sequence"] for r in records if r.get("event")=="COMMAND_RETURNED"]
        return len(completed) == n and entered == completed and len(set(completed)) == n
    # Start with a genuine live microphone stream. Feed only the four fixed commands after STT.
    p = start(args=("--probe","gui"), env=dict(os.environ,TTS_VOICE="ru-RU-UnavailableNeural"))
    owned = set()
    try:
        w = ready(p)
        hwnd = w.handle
        def state():
            return rows(profile/"desktop-qa.jsonl")[-1]
        wait(lambda: state()["state"] == "Готов к команде")
        assert state()["active_input"] and not state()["console_attached"]
        evidence["live_stream_ready"] = True
        w.child_window(title="Приостановить",control_type="Button").invoke()
        wait(lambda: state()["paused"])
        submit(profile, 1)
        time.sleep(.4)
        assert not any(r.get("kind") == "stt_diagnostic" for r in rows(log))
        w.child_window(title="Возобновить",control_type="Button").invoke()
        wait(lambda: not state()["paused"])
        w.child_window(title="Закрыть",control_type="Button").invoke()
        wait(lambda: not WINDOWS.IsWindowVisible(hwnd))
        assert (profile/".tray-notice-shown").is_file()
        notice_time = (profile/".tray-notice-shown").stat().st_mtime_ns
        submit(profile, 2)
        wait(lambda: returned(1))
        assert not WINDOWS.IsWindowVisible(hwnd)
        rems = json.loads((profile/"data/reminders.json").read_bytes())["reminders"]
        assert len(rems)==1 and rems[0]["text"] == "проверить озвучку"
        evidence["reminder_while_hidden"] = True
        tray_item().double_click_input()
        w.wait("visible",timeout=5)
        assert w.handle == hwnd
        w.child_window(title="Закрыть",control_type="Button").invoke()
        wait(lambda: not WINDOWS.IsWindowVisible(hwnd))
        tray_menu(p, "Раскрыть")
        wait(lambda: WINDOWS.GetForegroundWindow() == hwnd)
        w.child_window(title="Закрыть",control_type="Button").invoke()
        wait(lambda: not WINDOWS.IsWindowVisible(hwnd))
        other = start()
        assert other.wait(timeout=15)==0
        wait(lambda: WINDOWS.IsWindowVisible(hwnd) and WINDOWS.GetForegroundWindow() == hwnd)
        assert sum(r.get("event") == "SESSION_STARTED" for r in rows(log)) == 1
        assert (profile/".tray-notice-shown").stat().st_mtime_ns == notice_time
        evidence["same_window_double_click_menu_second_launch"] = True
        before = VERIFY02["notepad_windows"]()
        tabs = {key:VERIFY02["tab_count"](key[0]) for key in before}
        submit(profile, 3)
        wait(lambda: state()["state"] == "Выполнение команды")
        w.child_window(title="Приостановить",control_type="Button").invoke()
        def opened():
            visible = VERIFY02["notepad_windows"]()
            if visible - before:
                return "new visible Notepad window"
            for key in before & visible:
                current = VERIFY02["tab_count"](key[0])
                if current is not None and tabs[key] is not None and current > tabs[key]:
                    return "new tab in visible Notepad"
        evidence["opened"] = wait(opened)
        wait(lambda: returned(2) and state()["state"] == "Прослушивание приостановлено")
        evidence["pause_survived_real_tts_resume"] = True
        w.child_window(title="Возобновить",control_type="Button").invoke()
        wait(lambda: state()["state"] == "Готов к команде")
        submit(profile, 4)
        wait(lambda: returned(3) and state()["state"] == "Готов к команде")
        assert "проверить озвучку" in state()["result"].lower(), state()
        evidence["result_in_window"] = state()["result"]
        if screenshot:
            w.set_focus()
            w.capture_as_image().save(screenshot)
        records = rows(log)
        evidence["intents"] = [r["final_meta"]["intent"] for r in records if r["kind"]=="stt_diagnostic"]
        assert evidence["intents"] == ["CREATE_REMINDER","OPEN_APP","LIST_REMINDERS"]
        evidence["tts_failures"] = [r["cause"] for r in records if r["kind"]=="speech_synthesis_failed"]
        evidence["played"] = [r["provider"] for r in records if r["kind"]=="speech_playback_completed"]
        assert evidence["tts_failures"] == ["NoAudioReceived"]*3 and evidence["played"] == ["windows_sapi"]*3
        assert not any(r.get("event","").endswith("_RAISED") for r in records)
        w.child_window(title="Приостановить",control_type="Button").invoke()
        wait(lambda: state()["state"]=="Прослушивание приостановлено" and (profile/".listening-paused").exists())
        owned.update(k for k in psutil.Process(p.pid).children(recursive=True) if k.name().lower()!="notepad.exe")
    finally:
        finish(p)
    assert not any(proc.is_running() for proc in owned)
    assert any(r.get("event")=="LOOP_EXITED" for r in rows(log))
    evidence["clean_tray_exit"] = True
    p=start()  # ordinary GUI with the same profile, without QA or an input injection
    try:
        w = window(p)
        w.child_window(title="Прослушивание приостановлено",control_type="Text").wait("visible",timeout=55)
        w.child_window(title="Возобновить",control_type="Button").invoke()
        ready(p)
        assert not (profile/".listening-paused").exists()
        evidence["pause_persisted_through_restart"] = True
        assert json.loads((profile/"data/reminders.json").read_bytes())["reminders"] == rems
        assert sum(r.get("event")=="SESSION_STARTED" for r in rows(log)) == 2
        evidence["ordinary_restart_retained_reminder"] = True
    finally:
        finish(p)
    model = root/"model"
    assert start(folder=model,args=("--probe","model")).wait(timeout=45)==0
    evidence["model"] = json.loads((model/"desktop-probe.json").read_bytes())
    assert evidence["model"]["predict_returns"]==["OPEN_APP"] and evidence["model"]["rule"] is None
    # Fresh directory. Original distribution remains intact.
    broken = root/"incomplete"
    shutil.copytree(exe.parent, broken, copy_function=os.link,
                    ignore=lambda d,n: {"say_templates.json"} if Path(d)==exe.parent/"_internal/data" else set())
    bad = root/"error-profile"
    p=start(program=broken/exe.name,folder=bad)
    try:
        w=window(p)
        w.child_window(title="Ошибка запуска или работы",control_type="Text").wait("visible",timeout=25)
        assert any("say_templates.json" in t.window_text() for t in w.descendants(control_type="Text"))
        assert "say_templates.json" in (bad/"data/logs/desktop-errors.log").read_text("utf8")
        assert not (bad/"data/logs/runtime.jsonl").exists()
        evidence["missing_asset_message_and_profile_log"] = True
    finally:
        finish(p)
    evidence.update(physical_microphone_voice_commands=False, actual_audio_output=True,
                    input="live input stream, fixed post-STT utterances in explicit QA profile")
    return evidence


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("exe",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--screenshot",type=Path)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        result=run(args.exe.resolve(),Path(tmp),args.screenshot)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n", encoding="utf8")
