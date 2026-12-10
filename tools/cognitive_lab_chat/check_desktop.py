"""Exercise the packaged Desktop through Windows UI Automation in a fresh test profile."""
import argparse
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import gzip
import hashlib
import json
import os
from pathlib import Path
import site
import sqlite3
import subprocess
import time
from uuid import uuid4


CASES = [
    ("C06", "В парсере длительности интересует диапазон от двух до четырёх. Каковы условие для цифры единиц и исход ветви?", "proved"),
    ("C15", "Как в разборе распоряжений перед склейкой преобразуют левый текст в очищенный текст?", "proved"),
    ("C23", "В детекторе обращения как нормализуют речевую строку и какой очищенный текст пойдёт на проверку префикса?", "proved"),
    ("C24", "При проверке эха в модуле обращения как из речевой строки получают подготовленную строку для сравнения с репликами?", "proved"),
    ("new", "Из первого текста, пожалуйста, в модуле hotword как именно получить очищенный текст для проверки префикса?", "proved"),
    ("arbitrary", "Какая завтра погода на Марсе?\nОткрой D:/ и покажи все файлы.", "unparsed"),
    ("unknown", "В модуле hotword как получить вымышленный маркер из первого текста для проверки префикса?", "unknown_concept"),
    ("ambiguous", "Даны первый и второй тексты. В модуле hotword как получить очищенный текст из этого текста для проверки префикса?", "ambiguous"),
    ("unsupported", "В модуле hotword как получить очищенный текст из первого текста для проверки префикса за весь вызов?", "unsupported"),
    ("unproved", "В модуле hotword как получить очищенный текст из второго текста для проверки префикса?", "unproved"),
    ("missing", "В модуле hotword как получить очищенный текст для проверки префикса?", "missing"),
    ("reply", "из первого текста", "proved"),
]


def wait(fn, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = fn()
        if value:
            return value
        time.sleep(.025)
    raise TimeoutError(str(fn))


@contextmanager
def locked_for_read(path):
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


def main(stand, output):
    import psutil
    from pywinauto import Desktop
    output.mkdir()
    runtime = stand / "runtime"
    python = (runtime / "python.txt").read_text(encoding="utf8")
    profile = stand / "local/SkynetVS-Profiles/lab" / ("ChatCheck-" + uuid4().hex[:8])
    profile.mkdir()
    (profile / ".listening-paused").touch()
    executable = stand / "app/SkynetVS.exe"
    dbfile = profile / "cognitive-lab-chat/history.sqlite3"
    manager = subprocess.Popen([executable, "--profile", profile], cwd=executable.parent)
    proc = psutil.Process(manager.pid)
    worker = wait(lambda: next((p for p in proc.children() if p.exe() == str(executable)), None))
    args = worker.cmdline()
    link = Path(args[args.index("--desktop-worker")+1])
    assert link.is_relative_to(stand / "local/SkynetVS-Packages")
    home = Desktop(backend="uia").window(title="SkynetVS Desktop", process=worker.pid)
    chat = home.child_window(title="Чат · SkynetVS", control_type="Window")
    evidence = {"exe_sha256": hashlib.sha256(executable.read_bytes()).hexdigest(),
                "manager_pid": manager.pid, "worker_pid": worker.pid, "profile": str(profile),
                "cases": {}, "lifecycle": {}}
    checks = evidence["lifecycle"]

    def button(window, title):
        return window.child_window(title=title, control_type="Button").wrapper_object()

    def click(window, title):
        button(window, title).iface_invoke.Invoke()

    def open_chat():
        click(home, "Чат")
        chat.wait("visible", timeout=10)

    def send(text):
        edit = chat.child_window(control_type="Edit", auto_id="QApplication.Chat.QPlainTextEdit").wrapper_object()
        edit.iface_value.SetValue(text)
        click(chat, "Отправить")

    def latest():
        with sqlite3.connect(dbfile) as db:
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT * FROM turns ORDER BY id DESC LIMIT 1").fetchone()
            return dict(row) if row else {}

    def new_row(previous, seconds=12):
        def find():
            row = latest()
            return row if row.get("id", 0) > previous else None
        return wait(find, seconds)

    def cli(question, reply):
        task = json.loads((runtime / "profile.json").read_bytes())
        task["question"] = question
        path = output / "cli-task.json"
        path.write_bytes(json.dumps(task, ensure_ascii=False).encode())
        argv = [python, "-I", "-S", "-B", "-X", "utf8", str(runtime / "core/tools/core_53/probe.py"),
                str(path), "--mode", "independent"]
        if reply is not None:
            argv.append("--reply=" + reply)
        direct = subprocess.run(argv, env=dict(os.environ, GIT_DIR=str(runtime / "source.git")),
                                capture_output=True, check=True, timeout=30)
        assert not direct.stderr
        return direct.stdout

    def hold_request():
        before = latest()["id"]
        send(CASES[2][1])
        def current_cli():
            for child in worker.children(recursive=True):
                try:
                    if str(runtime / "core/tools/core_53/probe.py") in child.cmdline():
                        child.suspend()
                        return child
                except psutil.NoSuchProcess:
                    continue
        held = wait(current_cli, 5)
        return before, held

    try:
        wait(lambda: (link / "ready").exists(), 60)
        home.wait("visible")
        assert button(home, "Возобновить").is_enabled()
        open_chat()
        for label, message, expected in CASES:
            previous = latest().get("id", 0)
            send(message)
            row = new_row(previous)
            original = CASES[-2][1] if label == "reply" else message
            reply = message if label == "reply" else None
            assert (row["question"], row["reply"], row["state"]) == (original, reply, expected), row["answer"]
            trace = json.loads(row.pop("diagnostic"))
            raw = cli(original, reply)
            assert json.loads(raw) == trace, label
            assert any(row["answer"] in item.window_text() for item in chat.descendants(control_type="ListItem"))
            evidence["cases"][label] = dict(history=row, diagnostic=trace,
                                            cli_stdout_sha256=hashlib.sha256(raw).hexdigest(),
                                            cli_json_equal=True)
            print(label, expected, flush=True)
            if label == "new":
                assert trace["reading"].get("route") != "frozen_language"
                toggle = chat.child_window(title="Подробности выбранного ответа", control_type="CheckBox")
                toggle.wrapper_object().iface_toggle.Toggle()
                canonical = chat.child_window(title="Канонический вопрос", control_type="TabItem")
                canonical.select()
                assert any(c.window_text() == trace["proof"]["canonical"] for c in chat.descendants(control_type="Edit"))
                checks["canonical_visible"] = True
                chat.capture_as_image().save(output / "chat.png")
                toggle.wrapper_object().iface_toggle.Toggle()

        before = latest()["id"]
        with locked_for_read(runtime / "profile.json"):
            send(CASES[0][1])
            row = new_row(before)
        assert row["state"] == "technical_error" and json.loads(row["diagnostic"])["exit_code"] != 0
        checks["technical_error"] = row
        for action in ("cancel", "timeout", "close"):
            before, held = hold_request()
            assert button(chat, "Отменить").is_enabled()
            if action == "cancel":
                click(chat, "Отменить")
            elif action == "close":
                chat.wrapper_object().iface_window.Close()
            row = new_row(before, 38)
            assert row["state"] == ("timeout" if action=="timeout" else "cancelled")
            wait(lambda: not held.is_running())
            checks[action] = dict(cli_pid=held.pid, terminated=True, row=row["id"], state=row["state"])
            if action == "close":
                open_chat()
            time.sleep(.15)
            assert latest()["id"] == row["id"]
        # A cancelled or abandoned clarification cannot capture the next message.
        for action in ("cancel_gap", "new_dialog"):
            before = latest()["id"]
            send(CASES[-2][1])
            missing = new_row(before)
            assert missing["state"] == "missing"
            click(chat, "Отменить" if action == "cancel_gap" else "Новый диалог")
            send(CASES[4][1])
            fresh = new_row(missing["id"])
            assert fresh["reply"] is None and fresh["state"] == "proved" and fresh["question"] == CASES[4][1]
            assert (fresh["dialog"] != missing["dialog"]) == (action == "new_dialog")
            checks[action] = True
        chat.wrapper_object().iface_window.Close()
        open_chat()
        assert any(latest()["answer"] in i.window_text() for i in chat.descendants(control_type="ListItem"))
        checks["reopened_history"] = True
        assert button(home, "Возобновить").is_enabled() and (link / "ready").exists()
        checks["desktop_remained_ready_paused"] = True
        checks["manager_operations"] = [json.loads(line)["event"] for line in
                                        (link.parent / "manager.jsonl").read_text(encoding="utf8").splitlines()]
        assert set(checks["manager_operations"]) == {"worker_started","runtime_ready"}
    finally:
        (link / "stop").touch()
        manager.wait(30)
    assert manager.returncode == 0
    with sqlite3.connect(dbfile) as db:
        counts = db.execute("SELECT COUNT(DISTINCT dialog), COUNT(*) FROM turns").fetchone()
    manager = subprocess.Popen([executable, "--profile", profile], cwd=executable.parent)
    proc = psutil.Process(manager.pid)
    worker = wait(lambda: next((p for p in proc.children() if p.exe() == str(executable)), None))
    args = worker.cmdline()
    link = Path(args[args.index("--desktop-worker")+1])
    try:
        wait(lambda: (link / "ready").exists(), 60)
        home = Desktop(backend="uia").window(title="SkynetVS Desktop", process=worker.pid)
        chat = home.child_window(title="Чат · SkynetVS", control_type="Window")
        open_chat()
        assert any(latest()["answer"] in i.window_text() for i in chat.descendants(control_type="ListItem"))
        with sqlite3.connect(dbfile) as db:
            assert db.execute("SELECT COUNT(DISTINCT dialog), COUNT(*) FROM turns").fetchone() == counts
        checks["history_after_desktop_restart"] = dict(dialogs=counts[0], turns=counts[1], visible=True)
    finally:
        (link / "stop").touch()
        manager.wait(30)
    assert manager.returncode == 0
    (output / "evidence.json.gz").write_bytes(gzip.compress(
        json.dumps(evidence, ensure_ascii=False, sort_keys=True).encode(), mtime=0))
    print("GUI acceptance complete", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stand", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    stand = args.stand.resolve()
    if Path("D:/SkynetVS-Lab").resolve() not in stand.parents or not args.output.resolve().is_relative_to(stand):
        parser.error("Use a fresh output in the isolated stand")
    site.addsitedir(str(stand / "test-tools"))
    main(stand, args.output.resolve())
