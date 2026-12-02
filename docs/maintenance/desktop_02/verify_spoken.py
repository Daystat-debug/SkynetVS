"""Check the frozen product in an interactive Windows session, with actual SAPI/Edge audio."""
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import psutil


def notepad_windows():
    windows = set()
    user32 = ctypes.windll.user32

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, unused):
        if user32.IsWindowVisible(hwnd):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            try:
                proc = psutil.Process(pid.value)
                if proc.name().lower() == "notepad.exe":
                    windows.add((hwnd, pid.value, proc.create_time()))
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        return True

    if not user32.EnumWindows(visit, 0):
        raise ctypes.WinError()
    return windows


def tab_count(hwnd):
    # Count tab controls only. Never read a window title, document name or text.
    script = """
        Add-Type -AssemblyName UIAutomationClient
        $root = [Windows.Automation.AutomationElement]::FromHandle([IntPtr]HANDLE)
        $filter = [Windows.Automation.PropertyCondition]::new(
            [Windows.Automation.AutomationElement]::ControlTypeProperty,
            [Windows.Automation.ControlType]::TabItem)
        $root.FindAll([Windows.Automation.TreeScope]::Descendants, $filter).Count
    """.replace("HANDLE", str(int(hwnd)))
    result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                            capture_output=True, timeout=5)
    value = result.stdout.strip()
    return int(value) if result.returncode == 0 and value.isdigit() else None


def verify(exe, tmp):
    receipt = json.loads((exe.parent / "_internal/desktop-build.json").read_bytes())
    before = notepad_windows()
    tabs_before = {key:tab_count(key[0]) for key in before}
    observed = None
    profile = tmp / "profile"
    started = time.time()
    with (tmp/"console.txt").open("wb") as console:
        with subprocess.Popen([exe, "--profile", profile, "--probe", "spoken-sequence"],
                              cwd=exe.parent, stdout=console, stderr=subprocess.STDOUT) as proc:
            try:
                deadline = time.monotonic() + 180
                log = profile/"data/logs/runtime.jsonl"
                while proc.poll() is None:
                    if time.monotonic() > deadline:
                        raise subprocess.TimeoutExpired(exe, 180)
                    if observed is None and log.exists() and b'"app": "notepad"' in log.read_bytes():
                        visible = notepad_windows()
                        if visible - before:
                            observed = "new visible Notepad window"
                        for key in visible & before:
                            if observed is not None or tabs_before[key] is None:
                                continue
                            count = tab_count(key[0])
                            if count is not None and count > tabs_before[key]:
                                observed = "new tab in existing visible Notepad window"
                    time.sleep(.15)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise
            assert proc.returncode == 0, proc.returncode
    assert observed is not None, "No new visible Notepad window or tab observed during the commands"
    logs = [json.loads(row) for row in (profile/"data/logs/runtime.jsonl").read_bytes().splitlines()]
    trace = [row for row in logs if row["kind"] == "runtime_observation_trace"]
    assert len({row["session_id"] for row in trace}) == 1
    assert sum(row["event"] == "LOOP_READY" for row in trace) == 1
    assert not any(row["event"].endswith("_RAISED") for row in trace)
    assert [row["phrase_sequence"] for row in trace if row["event"] == "COMMAND_RETURNED"] == [1, 2, 3]
    assert trace[-1]["event"] == "LOOP_EXITED"
    decisions = [row["final_meta"] for row in logs if row["kind"] == "stt_diagnostic"]
    intents = [meta["intent"] for meta in decisions]
    assert intents == ["CREATE_REMINDER", "OPEN_APP", "LIST_REMINDERS"], intents
    assert decisions[1]["slots"] == {"app": "notepad"}
    reminders = json.loads((profile/"data/reminders.json").read_bytes())["reminders"]
    assert len(reminders) == 1 and reminders[0]["text"] == "проверить озвучку"
    assert abs(reminders[0]["due_at_epoch"] - started - 1200) < 30
    sequence = []
    current = None
    for row in logs:
        if row.get("event") == "COMMAND_ENTERED":
            current = row["phrase_sequence"]
        if row["kind"] in {"speech_synthesis_failed", "speech_playback_completed"}:
            sequence.append(dict(phrase=current, kind=row["kind"], provider=row["provider"],
                                 **({"cause":row["cause"]} if "cause" in row else {})))
        if row.get("event") == "COMMAND_RETURNED":
            current = None
    completed = [item["phrase"] for item in sequence if item["kind"] == "speech_playback_completed"]
    assert completed == [1, 2, 3], (completed, sequence)
    return dict(exe_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(), source=receipt["commit"],
                tree=receipt["tree"], command_intents=intents, reminders_saved=len(reminders),
                due_20_minutes_checked=True, observed_notepad_open=observed,
                sessions=1, commands_returned=3, audio=sequence, exit_code=0,
                input="fixed post-STT events", physical_microphone_test=False)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(verify(Path(sys.argv[1]).resolve(), Path(tmp)), indent=2))
