"""Drive only the separated manager's child window and its own confirmation dialogs."""
import json
from pathlib import Path
import psutil
from pywinauto import Desktop
import time


def exercise(manager, slots, fixture, successor, wait_ready, expected_bytes):
    ui = Desktop(backend="uia")

    def controls(digest):
        wait_ready(digest)
        path = slots.root / digest[:20] / "app/SkynetVS.exe"
        worker = next(p for p in psutil.Process(manager.pid).children() if Path(p.exe()) == path)
        win = ui.window(title="SkynetVS Desktop", process=worker.pid, control_type="Window")
        win.child_window(title="Настройки", control_type="Button").invoke()
        dlg = win.child_window(title="Настройки SkynetVS", control_type="Window")
        dlg.child_window(title="Обновления", control_type="TabItem").select()
        return worker, dlg

    def button(window, title):
        window.child_window(title=title, control_type="Button").invoke()

    def confirm(worker, title):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            for win in ui.windows(process=worker.pid):
                for b in win.descendants(title=title, control_type="Button"):
                    if b.is_visible():
                        b.invoke()
                        return
            time.sleep(.1)
        raise TimeoutError(title)

    worker, dlg = controls(fixture.digest)
    button(dlg, "Проверить обновления")
    dlg.child_window(title_re="Доступна версия .*", control_type="Text").wait("visible", timeout=15)
    button(dlg, "Скачать пакет")
    result = dlg.child_window(title_re="Пакет .* проверен.*", control_type="Text")
    result.wait("visible", timeout=90)
    message = result.window_text().splitlines()[0]
    assert str(expected_bytes) in message, message
    button(dlg, "Установить обновление")
    confirm(worker, "Установить")
    worker, dlg = controls(successor.digest)
    assert slots.state()["previous"] == fixture.digest
    button(dlg, "Откатить обновление")
    confirm(worker, "Откатить")
    link = wait_ready(fixture.digest)
    return link, {"display":message, "successor_activated":successor.digest, "rollback":slots.state()}

