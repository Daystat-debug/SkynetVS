"""Channel-owned paths and a passive release probe. No router or user memory in the probe."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import shutil
import stat

from modules.desktop_release import CHANNEL


def checked(path):
    if path.exists() or path.is_symlink() or path.is_junction():
        if path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Недопустимая ссылка в каталоге пакетов.")
    return path


def packages(*, create=True):
    root = Path(os.environ["LOCALAPPDATA"]) / "SkynetVS-Packages" / CHANNEL
    for part in (*reversed(root.parents), root):
        checked(part)
    marker = root / ".skynetvs-package-store"
    identity = "SkynetVS Desktop packages v2 " + CHANNEL
    if not root.exists():
        if not create:
            return None
        root.mkdir(parents=True, exist_ok=True)
    if not checked(marker).exists() and create and not any(root.iterdir()):
        try:
            with marker.open("x", encoding="ascii") as f:
                f.write(identity)
        except FileExistsError:
            pass
    if not marker.is_file() or marker.read_text("ascii") != identity:
        raise ValueError("Каталог пакетов не принадлежит этой установке.")
    return root


def remove_packages():
    import sys
    expected = Path(os.environ["LOCALAPPDATA"]) / ("SkynetVS Desktop " + CHANNEL.title()) / "SkynetVS.exe"
    if Path(sys.executable).resolve() != expected or expected.resolve() != expected:
        raise ValueError("Удалить пакеты может только установленная базовая копия.")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.OpenMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    live = kernel.OpenMutexW(0x00100000, False, "Local\\SkynetVS.Desktop06." + CHANNEL)
    if live:
        kernel.CloseHandle(live)
        raise ValueError("Сначала завершите SkynetVS через меню трея.")
    if ctypes.get_last_error() != 2:
        raise ctypes.WinError(ctypes.get_last_error())
    root = packages(create=False)
    if root is None:
        return
    for item in root.rglob("*"):
        checked(item)
    shutil.rmtree(root)


@contextmanager
def installation_in_use():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateMutexW(None, False, "Local\\SkynetVS.Desktop06." + CHANNEL)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield
    finally:
        kernel.CloseHandle(handle)


def passive_probe(validate):
    import sounddevice as sd
    from vosk import KaldiRecognizer
    from modules.stt_vosk import VoskSTT
    from modules.core.config import Settings

    validate()
    settings = Settings.from_env()
    stt = VoskSTT(settings.stt_model_small, samplerate=16000, blocksize=1024, device=settings.stt_input_device)
    recognizer = KaldiRecognizer(stt.model, 16000)
    with sd.RawInputStream(samplerate=16000, blocksize=1024, channels=1, dtype="int16",
                           device=stt.device) as audio:
        block, overflow = audio.read(1024)
        if overflow or len(block) != 2048:
            raise RuntimeError("Не удалось проверить вход микрофона.")
    # The input block is discarded. No transcription, router, scheduler or profile writer.
    del recognizer, stt
