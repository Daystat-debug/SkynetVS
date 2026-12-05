"""Exercise the real recorder and Desktop exit handler on an isolated Windows profile."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch

import psutil
from PySide6.QtCore import QProcess
from PySide6.QtWidgets import QApplication, QLabel


def decoded_seconds(ffmpeg, path):
    pcm = subprocess.check_output([ffmpeg, "-v", "error", "-i", path, "-map", "0:a:0",
                                   "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], timeout=20)
    assert len(pcm) > 32000
    return round(len(pcm)/32000, 3)


def run(args):
    sys.path.insert(0, str(args.src))
    sys._MEIPASS = str(args.app/"_internal")
    profile = args.work/"qa"
    profile.mkdir(parents=True, exist_ok=False)
    os.environ.update(SKYNETVS_DESKTOP_PROFILE=str(profile), SKYNETVS_DIAGNOSTIC_SYNC="0")
    from modules.core import config
    config.PATHS = config.ApplicationPaths(args.src, args.models, profile)
    config.PATHS.data.mkdir()
    from modules import desktop_recording as recording
    from modules.desktop_session import ProfileInstance
    from modules.desktop_window import Window
    recording.write_json(profile/"recording.json", recording.asdict(recording.Options(
        str(profile), microphone=False)))
    app = QApplication([])
    instance = ProfileInstance(profile)
    home = Window(config.PATHS, instance, lambda: None, update_lab=True)
    home.show()
    rec = home.recorder
    results = {}

    def wait(predicate, limit):
        deadline = time.monotonic()+limit
        while time.monotonic() < deadline:
            app.processEvents()
            if predicate():
                return
            time.sleep(.01)
        raise TimeoutError(home.session.result)

    def start(mode):
        rec.command(mode)
        wait(lambda: rec.proc and rec.started is not None, 12)
        seconds = 12 if mode == "screen" else 2
        until = time.monotonic()+seconds
        wait(lambda: time.monotonic() >= until, seconds+1)
        return psutil.Process(rec.proc.processId())

    def stop_case(label, hang=False, exit_app=False, mode="audio"):
        process = start(mode)
        output = rec.path
        if hang:
            process.suspend()
        stamp = time.monotonic()
        if exit_app:
            home.exit_app(reason="tray_exit")
        else:
            rec.stop()
        wait(lambda: rec.proc is None, 8)
        elapsed = time.monotonic()-stamp
        assert not process.is_running()
        message = home.session.result
        if hang:
            assert 4.9 <= elapsed < 8 and "принудительно" in message and str(output) in message
        else:
            assert elapsed < 5 and message.startswith("Запись сохранена")
        results[label] = dict(stop_seconds=round(elapsed, 3), decoded_seconds=decoded_seconds(args.ffmpeg, output),
                              bytes=output.stat().st_size, result=message.replace(str(output), "<local file>"))

        if mode == "screen":
            frames = subprocess.check_output([args.ffmpeg, "-v", "error", "-i", output, "-map", "0:v:0",
                                              "-f", "framemd5", "-"], timeout=20)
            count = sum(line.startswith(b"0,") for line in frames.splitlines())
            assert count > 100 and results[label]["decoded_seconds"] > 10
            results[label]["decoded_video_frames"] = count

    class FrozenAtStart(QProcess):
        def __init__(self, parent):
            super().__init__(parent)
            self.started.connect(lambda: psutil.Process(self.processId()).suspend())

    try:
        wait(lambda: home.session.state()=="Готов к команде", 40)
        stop_case("normal")
        with patch.object(recording, "QProcess", FrozenAtStart):
            stamp = time.monotonic()
            rec.command("audio")
            process = psutil.Process(rec.proc.processId())
            wait(lambda: rec.finishing, 13)
            grace = time.monotonic()-stamp
            assert rec.started is None
            wait(lambda: rec.proc is None, 8)
            elapsed = time.monotonic()-stamp
            assert 9.9 <= grace <= 12 and 14.9 <= elapsed < 18 and not process.is_running()
            assert "не подтвердил запуск" in home.session.result and "принудительно" in home.session.result
            results["frozen_start"] = dict(grace_started_seconds=round(grace, 3), total_seconds=round(elapsed, 3),
                                           result=home.session.result)
        stop_case("frozen_stop", hang=True)
        scene = QLabel("Проверка восстановления записи")
        scene.setStyleSheet("background:#163738;color:white;font-size:26px")
        scene.showFullScreen()
        app.processEvents()
        try:
            stop_case("frozen_screen_stop", hang=True, mode="screen")
        finally:
            scene.close()
        stop_case("restart_after_timeout")
        stop_case("exit_with_frozen_encoder", hang=True, exit_app=True)
        wait(lambda: not home.worker.is_alive() and not home.tray.isVisible(), 15)
        results["exit_with_frozen_encoder"]["runtime_and_tray_closed"] = True
        (args.work/"results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), "utf8")
    finally:
        home.exit_app(reason="test_cleanup")
        wait(lambda: rec.proc is None and not home.worker.is_alive(), 20)
        # Match desktop_window.run: dispose native Qt objects before Python finalization.
        from shiboken6 import delete
        home.worker.join()
        home.timer.stop()
        home.tray.hide()
        home.tray.setContextMenu(None)
        delete(home.menu)
        delete(rec)
        delete(home)
        app.shutdown()
        instance.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("work","src","app","models","ffmpeg"):
        parser.add_argument("--"+name, type=Path, required=True)
    run(parser.parse_args())
