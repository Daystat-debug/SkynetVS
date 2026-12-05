"""Install the test successor while the exact 0.8.7 package has a suspended recorder."""
import argparse
import os
from pathlib import Path
import site
import sys
import time

import psutil

from verify_timeouts import decoded_seconds
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"desktop_087"))
import verify_update


def exercise(args):
    site.addsitedir(str(args.qa_lib))
    sys.path.extend(str(args.qa_lib/p) for p in ("win32", "win32/lib", "pywin32_system32"))
    from pywinauto import Desktop
    from modules.desktop_slots import write_json

    def before(manager, app, profile):
        folder = args.run/"captures"
        folder.mkdir()
        write_json(profile/"recording.json", dict(folder=str(folder), microphone=False, system=True))
        worker = next(p for p in psutil.Process(manager.pid).children() if Path(p.exe()) == app/"SkynetVS.exe")
        ui = Desktop(backend="uia")
        win = ui.window(title="SkynetVS Desktop", process=worker.pid)
        win.child_window(title="Настройки", control_type="Button").invoke()
        dlg = win.child_window(title="Настройки SkynetVS", control_type="Window")
        dlg.child_window(title="Запись", control_type="TabItem").select()
        dlg.child_window(title="Запустить запись звука", control_type="Button").invoke()
        indicator = ui.window(title="Запись SkynetVS", process=worker.pid)
        indicator.child_window(title_re="●.*", control_type="Text").wait("visible", timeout=15)
        capture = next(p for p in worker.children() if Path(p.exe()) == app/"_internal/recorder.exe")
        time.sleep(2.5)
        capture.suspend()
        stamp = time.monotonic()

        def verify():
            assert not capture.is_running() and not worker.is_running()
            output, = folder.glob("*.m4a")
            return dict(seconds_until_successor_ready=round(time.monotonic()-stamp, 3),
                        encoder_exited=True, worker_exited=True, bytes=output.stat().st_size,
                        decoded_seconds=decoded_seconds(args.ffmpeg, output))
        return verify

    verify_update.run(args, before)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("run","src","prior-src","stand","prior","target","successor","ffmpeg","qa-lib"):
        parser.add_argument("--"+name, type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.src))
    with os.add_dll_directory(str(args.qa_lib/"pywin32_system32")):
        exercise(args)
