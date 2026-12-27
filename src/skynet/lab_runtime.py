"""Installed Lab supervisor, Win32 channel mutex/events, WorkerLink IPC, and isolated B profile container."""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

import psutil

from . import profile as _profile
from .lab_release import CHANNEL, KEYS
from .lab_updates import (
    Client,
    Refused,
    Slots,
    checked,
    packages,
    plain,
    read_json,
    write_json,
)

DEFAULT_B_PROFILE = "desk-default"
B_PROFILE_PATTERN = re.compile(r"desk-[A-Za-z0-9_-]{1,48}")
_SYNCHRONIZE = 0x00100000


@contextmanager
def installation_in_use(channel: str = CHANNEL):
    """Hold the per-channel Win32 installation mutex across supervisor lifetime and slot handoffs."""
    if channel not in KEYS:
        raise ValueError("Недопустимый канал установки.")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.CreateMutexW(None, False, "Local\\SkynetVS.Desktop06." + channel)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield handle
    finally:
        kernel.CloseHandle(handle)


def remove_packages(channel: str = CHANNEL) -> None:
    """Clean up side-by-side packages during MSI uninstall (--msi-cleanup)."""
    if channel not in KEYS:
        raise ValueError("Недопустимый канал установки.")
    local_appdata = os.environ.get("LOCALAPPDATA")
    if not local_appdata:
        raise ValueError("Не задан каталог LOCALAPPDATA.")
    expected = Path(local_appdata) / ("SkynetVS Desktop " + channel.title()) / "SkynetVS.exe"
    if Path(sys.executable).resolve() != expected.resolve() or expected.resolve() != expected:
        raise ValueError("Удалить пакеты может только установленная базовая копия.")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.OpenMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    ctypes.set_last_error(0)
    live = kernel.OpenMutexW(_SYNCHRONIZE, False, "Local\\SkynetVS.Desktop06." + channel)
    if live:
        kernel.CloseHandle(live)
        raise ValueError("Сначала завершите SkynetVS через меню трея.")
    err = ctypes.get_last_error()
    if err != 2:
        raise ctypes.WinError(err)
    root = packages(create=False, channel=channel)
    if root is None:
        return
    for item in root.rglob("*"):
        checked(item)
    shutil.rmtree(root)


class ProfileInstance:
    """Win32 auto-reset Event electing a single profile owner and queueing window reveal requests."""

    def __init__(self, path: Path, namespace: str = "SkynetVS.Desktop."):
        digest = hashlib.sha256(os.path.normcase(str(Path(path).resolve())).encode("utf8")).hexdigest()
        self.key = namespace + digest
        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        self.api.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        self.api.CreateEventW.restype = wintypes.HANDLE
        self.api.SetEvent.argtypes = [wintypes.HANDLE]
        self.api.SetEvent.restype = wintypes.BOOL
        self.api.CloseHandle.argtypes = [wintypes.HANDLE]
        self.api.CloseHandle.restype = wintypes.BOOL
        self.api.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self.api.WaitForSingleObject.restype = wintypes.DWORD

        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._user32.GetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
        self._user32.GetPropW.restype = wintypes.HANDLE
        self._user32.SetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.HANDLE]
        self._user32.SetPropW.restype = wintypes.BOOL
        self._user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self._user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        self._user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
        self._user32.AllowSetForegroundWindow.restype = wintypes.BOOL
        self._enum_cb_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        self._user32.EnumWindows.argtypes = [self._enum_cb_type, wintypes.LPARAM]
        self._user32.EnumWindows.restype = wintypes.BOOL

        ctypes.set_last_error(0)
        self.handle = self.api.CreateEventW(None, False, False, "Local\\" + self.key)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        self.owner = ctypes.get_last_error() != 183

    def bind_hwnd(self, hwnd) -> bool:
        if not hwnd:
            return False
        return bool(self._user32.SetPropW(wintypes.HWND(int(hwnd)), self.key, wintypes.HANDLE(1)))

    def request_show(self) -> None:
        if not self.handle:
            return
        ui = self._user32

        @self._enum_cb_type
        def grant(hwnd, _):
            if ui.GetPropW(hwnd, self.key):
                pid = wintypes.DWORD()
                ui.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                ui.AllowSetForegroundWindow(pid.value)
                return False
            return True

        ui.EnumWindows(grant, 0)
        if not self.api.SetEvent(self.handle):
            raise ctypes.WinError(ctypes.get_last_error())

    def poll(self) -> bool:
        if not self.handle:
            return False
        return self.api.WaitForSingleObject(self.handle, 0) == 0

    def close(self) -> None:
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None


class WorkerLink:
    """Filesystem IPC channel between the persistent slot supervisor and the active worker."""

    def __init__(self, path: Path, *, parent=None):
        self.path = Path(path)
        self.parent = parent if parent is not None else psutil.Process(os.getppid())
        self.informed = False
        self.waiting = False
        self.exited = False

    def send(self, operation: str, digest: str | None = None) -> None:
        if operation not in ("install", "rollback"):
            raise ValueError("Недопустимая операция менеджера слотов.")
        write_json(self.path / "request.json", {"operation": operation, "digest": digest})
        self.waiting = True

    def receive(self) -> str | None:
        message = self.path / "reply.json"
        if not message.exists():
            return None
        obj = read_json(message)
        message.unlink(missing_ok=True)
        self.waiting = False
        return str(obj["message"]) if isinstance(obj, dict) and "message" in obj else ""

    def read_info(self) -> dict[str, object]:
        info_path = self.path / "info.json"
        if not info_path.is_file():
            return {"rollback": False, "notice": ""}
        try:
            obj = read_json(info_path)
            if not isinstance(obj, dict):
                return {"rollback": False, "notice": ""}
            return {
                "rollback": bool(obj.get("rollback", False)),
                "notice": str(obj.get("notice", "") or ""),
            }
        except (OSError, ValueError, TypeError):
            return {"rollback": False, "notice": ""}

    def stop_reason(self) -> str | None:
        if (self.path / "stop").exists():
            return "manager_stop_marker"
        try:
            if not self.parent.is_running():
                return "manager_gone"
        except psutil.Error:
            return "manager_gone"
        return None

    def should_stop(self) -> bool:
        return self.stop_reason() is not None

    def ready(self) -> None:
        if not self.informed:
            (self.path / "ready").touch()
            self.informed = True

    def mark_exit(self, *, handoff: bool) -> None:
        """Record worker termination reason; never create 'closing' when handoff=True."""
        if self.exited:
            return
        self.exited = True
        marker = "handoff" if handoff else "closing"
        try:
            if self.path.is_dir():
                (self.path / marker).touch()
        except OSError:
            pass


def record(slots: Slots, event: str, **details) -> None:
    with (slots.root / "manager.jsonl").open("a", encoding="utf8") as f:
        f.write(json.dumps({"event": event, **details}, ensure_ascii=True) + "\n")


def reveal(profile: Path) -> bool:
    live = ProfileInstance(profile)
    try:
        if not live.owner:
            live.request_show()
            return True
        return False
    finally:
        live.close()


def wait_and_relaunch(
    parent_pid: int,
    relaunch_exe: Path,
    profile: Path | str | None = None,
    *,
    relaunch_args: list[str] | tuple[str, ...] | None = None,
    timeout_ms: int = 15000,
) -> None:
    """Wait for the exiting supervisor PID up to timeout_ms, then relaunch the base launcher."""
    if parent_pid > 0:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        handle = kernel.OpenProcess(_SYNCHRONIZE, False, int(parent_pid))
        if handle:
            try:
                kernel.WaitForSingleObject(handle, int(timeout_ms))
            finally:
                kernel.CloseHandle(handle)
    exe = plain(Path(relaunch_exe)).resolve(strict=True)
    if not exe.is_file() or exe.name.lower() != "skynetvs.exe":
        raise ValueError("Недопустимый исполняемый файл перезапуска.")
    cmd = [str(exe)]
    if relaunch_args is not None:
        cmd.extend(str(a) for a in relaunch_args)
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    if profile is not None and str(profile) and str(profile) != "desk-b":
        env["SKYNETVS_DESKTOP_PROFILE"] = str(profile)
    subprocess.Popen(
        cmd,
        cwd=exe.parent,
        env=env,
    )


def run_manager(
    profile: Path,
    channel: str = CHANNEL,
    qa: bool = False,
    recover: bool = False,
    *,
    base_exe: Path | None = None,
    port: int | None = None,
    public_key: str | None = None,
    endpoint: str | None = None,
    ssl_context=None,
) -> None:
    """Persistent slot supervisor compatible with 0.8.9:modules/desktop_manager.py."""
    profile = Path(profile).resolve()
    os.environ["SKYNETVS_DESKTOP_PROFILE"] = str(profile)
    owner = ProfileInstance(profile, "SkynetVS.Desktop.Manager.")
    try:
        if not owner.owner:
            owner.request_show()
            reveal(profile)
            return
        slots = Slots(base_exe or Path(sys.executable), profile, channel, public_key=public_key)
        try:
            state = slots.state()
        except (ValueError, KeyError, TypeError, OSError):
            slots.commit("base", None)
            state = slots.state()
            record(slots, "invalid_pointer_base")
        current = state["active"]
        assert current is not None
        trial: str | None = None
        notice = ""
        if recover and current != "base":
            choice = ctypes.windll.user32.MessageBoxW(
                None,
                "Запустить базовую версию с тем же профилем и закрепить её после проверки готовности?",
                "Восстановление SkynetVS",
                0x124,
            )
            if choice != 6:
                return
            current, trial = "base", "rollback"
        while True:
            approved = None
            try:
                program, version = slots.resolve(current)
                if trial == "install":
                    approved = Client(
                        channel,
                        profile,
                        slots.base.parent,
                        port=port,
                        public_key=public_key,
                        endpoint=endpoint,
                        ssl_context=ssl_context,
                    ).check()
                    if approved.digest != current or approved.version != version:
                        raise Refused("Выпуск отозван перед пробным запуском.")
            except Exception:
                record(slots, "slot_rejected", slot=current)
                if trial:
                    current, trial = state["active"] or "base", None
                elif current != "base":
                    current = state["previous"] or "base"
                    slots.commit(current, None)
                    state = slots.state()
                else:
                    raise
                notice = "Установленная версия не прошла проверку. Восстановлена предыдущая версия."
                continue

            live = ProfileInstance(profile)
            occupied = not live.owner
            live.close()
            if occupied:
                deadline = time.monotonic() + 12
                while time.monotonic() < deadline:
                    time.sleep(0.15)
                    live = ProfileInstance(profile)
                    vacant = live.owner
                    live.close()
                    if vacant:
                        break
                else:
                    reveal(profile)
                    return

            with tempfile.TemporaryDirectory(prefix="run-", dir=slots.root, ignore_cleanup_errors=True) as temp:
                link = Path(temp)
                args = [str(program), "--desktop-worker", str(link), "--profile", str(profile)]
                if channel == "lab":
                    args.append("--update-lab")
                if qa:
                    args.extend(["--probe", "gui"])
                env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
                if trial:
                    try:
                        record(slots, "passive_probe_started", slot=current)
                        checked_proc = subprocess.run([*args, "--preflight"], cwd=program.parent, env=env, timeout=45)
                        if checked_proc.returncode or not (link / "probe-ok").is_file():
                            raise Refused("Пассивная проверка выпуска не пройдена.")
                        record(slots, "passive_probe_passed", slot=current)
                        if (
                            trial == "install"
                            and Client(
                                channel,
                                profile,
                                slots.base.parent,
                                port=port,
                                public_key=public_key,
                                endpoint=endpoint,
                                ssl_context=ssl_context,
                            ).check()
                            != approved
                        ):
                            raise Refused("Решение издателя изменилось до активации.")
                        slots.commit(current, state["active"] if trial == "install" else None)
                        state = slots.state()
                        record(slots, "activation_committed", slot=current)
                    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
                        current = state["active"] or "base"
                        notice = "Переход отменён. Восстановлена рабочая версия."
                        record(slots, "trial_reverted", slot=current, reason=type(error).__name__)
                        trial = None
                        continue
                    trial = None

                write_json(link / "info.json", {"rollback": state["previous"] is not None, "notice": notice})
                notice = ""
                try:
                    process = subprocess.Popen(args, cwd=program.parent, env=env)
                except OSError:
                    if current == "base":
                        raise
                    slots.commit(state["previous"] or "base", None)
                    state = slots.state()
                    current = state["active"] or "base"
                    trial = None
                    notice = "Не удалось запустить версию. Восстановлена предыдущая версия."
                    continue

                client = Client(
                    channel,
                    profile,
                    program.parent,
                    port=port,
                    public_key=public_key,
                    endpoint=endpoint,
                    ssl_context=ssl_context,
                )
                pending: tuple[str, str] | None = None
                ready = False
                show = False
                deadline = time.monotonic() + 60
                record(slots, "worker_started", slot=current, pid=process.pid, trial=bool(trial))
                try:
                    while process.poll() is None:
                        if owner.poll():
                            show = True
                        if show:
                            show = not reveal(profile)
                        if not ready and (link / "ready").exists():
                            ready = True
                            record(slots, "runtime_ready", slot=current)
                        if current != "base" and not ready and (
                            time.monotonic() >= deadline or (link / "failed").exists()
                        ):
                            (link / "stop").touch()
                            try:
                                process.wait(12)
                            except subprocess.TimeoutExpired:
                                process.terminate()
                            break
                        request = link / "request.json"
                        if ready and not pending and request.exists():
                            try:
                                req = read_json(request)
                                request.unlink()
                                action = req["operation"]
                                if action == "install":
                                    rel = slots.prepare(client, req["digest"], version)
                                    if client.check() != rel:
                                        raise Refused("Подтверждение выпуска изменилось.")
                                    target = rel.digest
                                elif action == "rollback" and state["previous"] is not None:
                                    target = state["previous"]
                                    slots.resolve(target)
                                else:
                                    raise Refused("Переход недоступен.")
                                if process.poll() is None and not (link / "closing").exists():
                                    pending = (action, target)
                                    record(slots, "prepared", operation=action, target=target)
                                    (link / "stop").touch()
                            except Exception as error:
                                record(slots, "request_refused", error=type(error).__name__)
                                write_json(
                                    link / "reply.json",
                                    {
                                        "message": str(error)
                                        if isinstance(error, Refused)
                                        else "Переход отклонён. Проверьте пакет, место на диске и права записи."
                                    },
                                )
                        time.sleep(0.1)
                finally:
                    client.stop()
                    if process.poll() is None:
                        (link / "stop").touch()
                        try:
                            process.wait(20)
                        except subprocess.TimeoutExpired:
                            process.terminate()
                            process.wait(10)
                record(slots, "worker_exited", slot=current, code=process.returncode)
                if not ready and current != "base" and not (link / "closing").is_file():
                    current = state["previous"] or "base"
                    slots.commit(current, None)
                    state = slots.state()
                    notice = "Установленная версия не запустилась. Восстановлена рабочая версия."
                    record(slots, "startup_reverted", slot=current)
                elif (
                    pending
                    and process.returncode == 0
                    and (link / "handoff").is_file()
                    and not (link / "closing").exists()
                ):
                    trial, current = pending
                elif (
                    pending is not None
                    and state["previous"] is not None
                    and pending == ("rollback", state["previous"])
                    and current != "base"
                    and process.returncode == 0xC0000005
                    and (link / "handoff").is_file()
                    and not (link / "closing").exists()
                ):
                    record(slots, "rollback_recovery_offered", code=process.returncode)
                    decision = ctypes.windll.user32.MessageBoxW(
                        None,
                        "Приложение аварийно завершилось при откате. Восстановить предыдущую версию с тем же профилем?",
                        "Восстановление SkynetVS",
                        0x124,
                    )
                    if decision == 6:
                        trial, current = pending
                        notice = "Предыдущая версия восстановлена после сбоя завершения."
                    else:
                        notice = "Восстановление отменено. Сохранена текущая версия."
                elif pending and not (link / "closing").exists():
                    record(slots, "handoff_interrupted", operation=pending[0], code=process.returncode)
                    notice = "Переход прерван при завершении приложения. Сохранена текущая версия."
                    continue
                else:
                    return
    finally:
        owner.close()


def validate_installed_lab_profile(selected: Path | None, channel: str = CHANNEL) -> Path:
    """Ensure the outer Lab profile is a direct non-symlinked child of %LOCALAPPDATA%\\SkynetVS-Profiles\\<channel>."""
    if channel not in KEYS:
        raise ValueError("Недопустимый канал профиля.")
    local_appdata = os.environ.get("LOCALAPPDATA")
    if not local_appdata:
        raise ValueError("Не задан каталог LOCALAPPDATA.")
    base = Path(local_appdata)
    if not base.is_absolute() or ".." in base.parts:
        raise ValueError("Недопустимый каталог LOCALAPPDATA.")
    allowed_raw = base / "SkynetVS-Profiles" / channel
    for part in (*reversed(allowed_raw.parents), allowed_raw):
        checked(part)
    allowed_raw.mkdir(parents=True, exist_ok=True)
    allowed = allowed_raw.resolve(strict=True)
    if allowed != allowed_raw.resolve():
        raise ValueError("Недопустимая ссылка в каталоге профилей.")

    if selected is None:
        candidate = allowed / "Default"
    else:
        candidate = Path(selected)
        if not candidate.is_absolute() or ".." in candidate.parts:
            raise ValueError(f"Эта сборка работает с отдельным профилем внутри {allowed}")
        checked(candidate)
        if candidate.parent.resolve() != allowed:
            raise ValueError(f"Эта сборка работает с отдельным профилем внутри {allowed}")
        candidate = allowed / candidate.name

    name = candidate.name
    if (
        not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._ -]{0,62}", name)
        or name.endswith((".", " "))
        or Path(name).is_reserved()
    ):
        raise ValueError("Недопустимое имя профиля.")
    checked(candidate)
    if not candidate.exists():
        candidate.mkdir()
    checked(candidate)
    resolved = candidate.resolve(strict=True)
    if not candidate.is_dir() or resolved != candidate or resolved.parent != allowed:
        raise ValueError(f"Эта сборка работает с отдельным профилем внутри {allowed}")
    return resolved


def get_active_b_profile(outer_lab_profile: Path) -> str:
    """Read <outer_lab_profile>\\desktop-b\\active-profile.json; fall back to 'desk-default' if missing."""
    outer = plain(Path(outer_lab_profile))
    b_dir = outer / "desktop-b"
    pointer = b_dir / "active-profile.json"
    if not b_dir.exists() or not plain(b_dir).is_dir() or not pointer.exists():
        return DEFAULT_B_PROFILE
    try:
        obj = read_json(pointer)
    except (OSError, ValueError, TypeError):
        return DEFAULT_B_PROFILE
    if not isinstance(obj, dict):
        return DEFAULT_B_PROFILE
    name = obj.get("profile")
    if type(name) is not str or not B_PROFILE_PATTERN.fullmatch(name):
        return DEFAULT_B_PROFILE
    if name.startswith("desk-089-"):
        folder = b_dir / f"foundation-{name}"
        try:
            if not (plain(folder).is_dir() and plain(folder / "ready").read_bytes() == b"SV-LAB-1"):
                return DEFAULT_B_PROFILE
        except OSError:
            return DEFAULT_B_PROFILE
    return name


def set_active_b_profile(outer_lab_profile: Path, profile_name: str) -> None:
    """Atomically write <outer_lab_profile>\\desktop-b\\active-profile.json."""
    if type(profile_name) is not str or not B_PROFILE_PATTERN.fullmatch(profile_name):
        raise ValueError("Недопустимое имя профиля Desktop B.")
    outer = plain(Path(outer_lab_profile)).resolve(strict=True)
    for part in (*reversed(outer.parents), outer):
        plain(part)
    b_dir = outer / "desktop-b"
    plain(b_dir)
    b_dir.mkdir(exist_ok=True)
    if plain(b_dir).resolve(strict=True) != b_dir or not b_dir.is_dir():
        raise ValueError("Недопустимый контейнер профиля Desktop B.")
    write_json(b_dir / "active-profile.json", {"profile": profile_name})


def _bundled_app_icon() -> Path | None:
    candidates = [Path(__file__).resolve().parent / "ui" / "skynetvs.ico"]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "skynet" / "ui" / "skynetvs.ico")
    for cand in candidates:
        try:
            if cand.is_file() and not cand.is_symlink():
                return cand
        except OSError:
            continue
    return None


def refresh_shortcut_icon(
    lnk_path: Path,
    ico_path: Path,
    *,
    notify_shell: bool = True,
    expected_target_dir: Path | None = None,
) -> bool:
    """Safely update an existing Windows .lnk shortcut's IconLocation to '<ico_path>,0'.

    Never creates new shortcuts, refuses symlinks/junctions, and optionally restricts updates
    to shortcuts whose TargetPath resides under `expected_target_dir`.
    """
    lnk = Path(lnk_path)
    ico = Path(ico_path)
    try:
        if lnk.suffix.lower() != ".lnk" or not lnk.is_file():
            return False
        plain(lnk)
        if ico.suffix.lower() != ".ico" or not ico.is_file():
            return False
        plain(ico)
    except (OSError, ValueError):
        return False

    ico_resolved = ico.resolve(strict=True)
    desired_loc = f"{ico_resolved},0"
    ole32 = getattr(ctypes.windll, "ole32", None)
    com_inited = False
    if ole32 is not None:
        try:
            com_inited = int(ole32.CoInitializeEx(None, 2)) in (0, 1)
        except Exception:
            com_inited = False
    try:
        from comtypes.client import CreateObject

        shell = CreateObject("WScript.Shell", dynamic=True)
        sc = shell.CreateShortcut(str(lnk))
        if expected_target_dir is not None:
            target_raw = str(getattr(sc, "TargetPath", "") or "").strip()
            if not target_raw:
                return False
            try:
                t_path = Path(target_raw).resolve()
                exp_dir = Path(expected_target_dir).resolve()
                if not t_path.is_relative_to(exp_dir):
                    return False
            except (OSError, ValueError):
                return False
        current_loc = str(getattr(sc, "IconLocation", "") or "").strip()
        if os.path.normcase(current_loc) == os.path.normcase(desired_loc):
            return False
        sc.IconLocation = desired_loc
        sc.Save()
    except Exception:
        return False
    finally:
        if com_inited and ole32 is not None:
            try:
                ole32.CoUninitialize()
            except Exception:
                pass
    if notify_shell:
        try:
            ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
        except Exception:
            pass
    return True


def sync_installed_lab_shortcut_icon(
    b_container: Path,
    *,
    source_ico: Path | None = None,
    channel: str = CHANNEL,
) -> Path | None:
    """Copy skynetvs.ico to slot-independent <outer>\\desktop-b\\skynetvs.ico and refresh Lab shortcuts."""
    src = Path(source_ico) if source_ico is not None else _bundled_app_icon()
    if src is None or not src.is_file():
        return None
    container = plain(Path(b_container)).resolve(strict=True)
    if not container.is_dir():
        return None
    dest = container / "skynetvs.ico"
    plain(dest)
    raw = src.read_bytes()
    if not dest.is_file() or dest.read_bytes() != raw:
        tmp = container / f".skynetvs.{os.getpid()}.ico.tmp"
        try:
            tmp.write_bytes(raw)
            os.replace(tmp, dest)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass

    local_appdata = os.environ.get("LOCALAPPDATA")
    if not local_appdata:
        return dest
    install_dir = Path(local_appdata) / ("SkynetVS Desktop " + channel.title())
    if not install_dir.is_dir():
        return dest

    shortcut_candidates: list[Path] = []
    lnk_name = f"SkynetVS Desktop {channel.title()}.lnk"
    try:
        from . import win32 as _win32

        desktop_dir = Path(_win32.folder("desktop"))
        shortcut_candidates.append(desktop_dir / lnk_name)
    except Exception:
        pass
    appdata = os.environ.get("APPDATA")
    if appdata:
        sm = Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        shortcut_candidates.append(sm / lnk_name)
        shortcut_candidates.append(sm / "SkynetVS" / lnk_name)

    updated_any = False
    for cand in shortcut_candidates:
        if refresh_shortcut_icon(cand, dest, notify_shell=False, expected_target_dir=install_dir):
            updated_any = True
    if updated_any:
        try:
            ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
        except Exception:
            pass
    return dest


def configure_installed_b_container(
    outer_lab_profile: Path,
    *,
    refresh_shortcuts: bool = False,
) -> tuple[Path, str]:
    """Create <outer_lab_profile>\\desktop-b and tmp without mutating 0.8.9 files or LOCALAPPDATA."""
    outer = plain(Path(outer_lab_profile)).resolve(strict=True)
    if not outer.is_dir():
        raise ValueError("Каталог профиля Lab не найден.")
    for part in (*reversed(outer.parents), outer):
        plain(part)

    b_container = outer / "desktop-b"
    plain(b_container)
    b_container.mkdir(exist_ok=True)
    if plain(b_container).resolve(strict=True) != b_container or not b_container.is_dir():
        raise ValueError("Недопустимый контейнер профиля Desktop B.")

    tmp_dir = b_container / "tmp"
    plain(tmp_dir)
    tmp_dir.mkdir(exist_ok=True)
    if plain(tmp_dir).resolve(strict=True) != tmp_dir or not tmp_dir.is_dir():
        raise ValueError("Недопустимый временный каталог профиля Desktop B.")

    for key in ("TEMP", "TMP", "TMPDIR"):
        os.environ[key] = str(tmp_dir)

    local_appdata = os.environ.get("LOCALAPPDATA")
    models_root: Path | None = None
    if local_appdata:
        la_base = checked(Path(local_appdata)).resolve(strict=True)
        models_parent = la_base / "SkynetVS-Models"
        checked(models_parent)
        models_lab = models_parent / "lab"
        checked(models_lab)
        models_root = models_lab

    _profile.set_lab_root(b_container, models_root=models_root)
    for entry in b_container.iterdir():
        if not entry.name.startswith("foundation-desk-"):
            continue
        try:
            elst = entry.lstat()
        except OSError:
            continue
        if (elst.st_file_attributes & 1024) or not entry.is_dir():
            continue
        _profile.relocate_legacy_tts_cache(entry)
    if refresh_shortcuts and getattr(sys, "frozen", False) and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
        try:
            sync_installed_lab_shortcut_icon(b_container)
        except Exception:
            pass
    if not (b_container / "active-profile.json").exists():
        set_active_b_profile(outer, DEFAULT_B_PROFILE)
    active_name = get_active_b_profile(outer)
    return b_container, active_name
