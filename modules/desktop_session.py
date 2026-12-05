"""Desktop ownership of one runtime and its input gate. No recognition or actions here."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import hashlib
import os
import threading
from datetime import datetime

from modules.recording_intents import RECORDING_MODES


class ProfileInstance:
    """An auto-reset Windows event elects the owner and queues a reveal during startup."""
    def __init__(self, path, namespace="SkynetVS.Desktop."):
        digest = hashlib.sha256(os.path.normcase(str(path.resolve())).encode("utf8")).hexdigest()
        self.key = namespace + digest
        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        create = self.api.CreateEventW
        create.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        create.restype = wintypes.HANDLE
        self.api.SetEvent.argtypes = self.api.CloseHandle.argtypes = [wintypes.HANDLE]
        self.api.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        ctypes.set_last_error(0)
        self.handle = create(None, False, False, "Local\\" + self.key)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        self.owner = ctypes.get_last_error() != 183

    def request_show(self):
        ui = ctypes.windll.user32
        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def grant(hwnd, _):
            if ui.GetPropW(hwnd, self.key):
                pid = wintypes.DWORD()
                ui.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                ui.AllowSetForegroundWindow(pid)
                return False
            return True
        ui.EnumWindows(grant, 0)
        if not self.api.SetEvent(self.handle):
            raise ctypes.WinError(ctypes.get_last_error())

    def poll(self):
        return self.api.WaitForSingleObject(self.handle, 0) == 0

    def close(self):
        self.api.CloseHandle(self.handle)


class Session:
    def __init__(self, paths):
        self.paths = paths
        self.stt = self.emit = self.tts = self.mode = None
        self.stopping = threading.Event()
        self.sample_pending = False
        self.sample_result = ""
        self.record_command = None
        self.pause_marker = paths.profile / ".listening-paused"
        self.paused = self.pause_marker.exists()
        self.loop_ready = self.busy = False
        self.epoch = 0
        self.command = self.result = self.reply = self.problem = ""

    def attach(self, stt, emit):
        stt.set_user_paused(self.paused)
        self.stt, self.emit = stt, emit

    def toggle(self):
        if self.stt is None or self.stopping.is_set():
            return
        try:
            if self.paused:
                self.pause_marker.unlink(missing_ok=True)
            else:
                self.pause_marker.touch()
        except OSError as error:
            self.result = f"Не удалось сохранить режим прослушивания: {error.strerror}"
            return
        self.epoch += 1
        self.paused = not self.paused
        self.stt.set_user_paused(self.paused)

    def stop(self):
        self.stopping.set()
        if self.emit:
            self.emit({"type": "desktop_stop"})

    def begin(self, command):
        self.command, self.reply, self.result = command, "", "Выполняется…"
        self.busy = True

    def finish(self, result):
        messages = {
            "action_failed": "Действие завершилось ошибкой. Подробности в журнале.",
            "executed_reply_failed": "Действие выполнено. Озвучить результат не удалось.",
            "confirmation_required": "Ожидает подтверждения",
            "missing_required_slots": "Требуется уточнение",
            "not_accepted": "Команда не распознана",
            "dictation_on": "Диктовка включена",
            "dictation_off": "Диктовка выключена",
            "interruptible_reply": "Озвучивание начато",
        }
        if result.meta.get("intent") in RECORDING_MODES and result.reason in {
            "executed", "action_failed", "executed_reply_failed"
        }:
            if self.result == "Выполняется…":
                self.result = self.reply or messages.get(result.reason, "Команда обработана")
            self.busy = False
            return
        if result.reason == "executed":
            intent = result.meta.get("intent")
            self.result = {"OPEN_APP": "Запрос запуска передан Windows",
                           "CREATE_REMINDER": "Напоминание создано",
                           "LIST_REMINDERS": self.reply}.get(intent) or "Команда обработана"
        else:
            self.result = messages.get(result.reason, "Выполнение не подтверждено")
            if result.reason == "executed_reply_failed" and result.meta.get("intent") == "OPEN_APP":
                self.result = "Запрос запуска передан Windows. Озвучить ответ не удалось."
        self.busy = False

    def voice_failed(self):
        self.busy = False
        self.result = "Голосовой ответ недоступен. Результат действия не подтверждён."

    def error(self, summary, details):
        folder = self.paths.data / "logs"
        self.problem, self.busy = summary, False
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / "desktop-errors.log").open("a", encoding="utf8") as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')} {summary}\n{details}\n")

    def state(self):
        if self.stopping.is_set():
            return "Завершение"
        if self.problem:
            return self.problem
        if self.stt and self.stt.input_warning and not self.stt.get_lifecycle_telemetry().stream_active:
            return "Микрофон недоступен"
        if self.tts and self.tts.get_lifecycle_telemetry().active:
            return "Озвучивание"
        if self.busy:
            return "Выполнение команды"
        if self.loop_ready and self.stt:
            live = self.stt.get_lifecycle_telemetry()
            if live.stream_active and live.audio_block_count:
                if self.paused:
                    return "Прослушивание приостановлено"
                if self.mode and (self.mode.is_command_window_open() or self.mode.is_dictation_mode()):
                    return "Слушаю команду"
                return "Готов к команде"
        return "Запуск"
