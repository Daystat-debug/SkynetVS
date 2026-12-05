"""GUI entry point and explicit diagnostics for an isolated Desktop Preview profile."""
import argparse
import ctypes
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import sys
import traceback


_diagnostic_folder = None


def run():
    global _diagnostic_folder
    parser = argparse.ArgumentParser(description="SkynetVS Desktop Preview")
    parser.add_argument("--import-small-vosk", type=Path, help="Импортировать проверенный пакет малой Vosk")
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--update-lab",action="store_true",help="Тестовый каталог для отдельного профиля")
    parser.add_argument("--recover-base",action="store_true",help="Восстановить базовую версию с подтверждением")
    parser.add_argument("--import-vosk", type=Path, help="Установить отдельную проверенную модель Lab")
    parser.add_argument("--vosk-manifest", type=Path, help="Подписанное описание обновления модели")
    parser.add_argument("--preflight", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--msi-cleanup", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--desktop-worker", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--probe", choices=("reminder", "teach", "inspect", "sync", "spoken-sequence",
                                            "model", "gui"))
    args = parser.parse_args()
    from modules.desktop_release import CHANNEL as channel
    if args.import_small_vosk:
        if len(sys.argv) != 3 or channel != "lab":
            raise ValueError("Используйте --import-small-vosk отдельно в Lab.")
        from modules.desktop_small_vosk import ensure
        ensure([], lambda _: args.import_small_vosk)
        return
    if args.import_vosk or args.vosk_manifest:
        if channel != "lab" or not args.import_vosk or any((args.profile, args.update_lab, args.probe,
                args.preflight, args.msi_cleanup, args.recover_base, args.desktop_worker)):
            raise ValueError("Недопустимый режим установки модели.")
        from modules.desktop_vosk_store import install
        install(args.import_vosk, args.vosk_manifest)
        return
    from modules.desktop_installation import installation_in_use, passive_probe, remove_packages
    if (args.update_lab or args.probe) and channel != "lab":
        raise ValueError("Этот режим доступен только в сборке Lab.")
    if args.preflight and not args.desktop_worker:
        raise ValueError("Пассивная проверка требует сеанса менеджера.")
    if args.msi_cleanup:
        if len(sys.argv) != 2:
            raise ValueError("Недопустимые параметры удаления.")
        remove_packages()
        return
    allowed = (Path(os.environ["LOCALAPPDATA"])/"SkynetVS-Profiles"/channel).absolute()
    selected = args.profile or allowed/"Default"
    if (not selected.is_absolute() or selected.resolve() != selected or allowed.resolve() != allowed
            or selected.parent != allowed):
        raise ValueError(f"Эта тестовая сборка работает с отдельным профилем внутри {allowed}")
    if args.probe and args.profile is None:
        parser.error("Для проверки укажите явный --profile")
    os.environ["SKYNETVS_DESKTOP_PROFILE"] = str(selected.resolve())
    from modules.core.config import PATHS
    _diagnostic_folder = PATHS.data / "logs"
    from modules.desktop_assets import ASSETS
    from modules.desktop_session import ProfileInstance
    from modules.desktop_manager import WorkerLink, run_manager
    link = None
    if args.desktop_worker:
        import psutil
        from modules.desktop_slots import Slots, plain
        parent = psutil.Process(os.getppid())
        loc = args.desktop_worker
        if (parent.name().lower() != "skynetvs.exe" or not loc.is_dir() or not loc.name.startswith("run-")
                or plain(loc).resolve().parent != Slots(Path(parent.exe()), selected, channel).root):
            raise ValueError("Недопустимый сеанс установщика.")
        link = WorkerLink(loc)
    elif args.probe in (None, "gui"):
        with installation_in_use():
            run_manager(PATHS.profile, channel, args.probe == "gui", args.recover_base)
        return

    def validate():
        if getattr(sys, "frozen", False):
            from modules.desktop_small_vosk import PREFIX, ensure, fetch_model
            from modules.desktop_updates import Client
            sources = [PATHS.resources / "models/model_small"]
            if link:
                base = Path(parent.exe())
                sources.append(base.parent / "_internal/models/model_small")
                slots = Slots(base, selected, channel)
                active = slots.state()["active"]
                if active != "base":
                    sources.append(slots.root / active[:20] / "app/_internal/models/model_small")
            client = Client(channel, selected, Path(sys.executable).parent)
            ensure(sources, lambda path: fetch_model(client, path))
            for name, digest in ASSETS.items():
                if name.startswith(PREFIX):
                    continue
                path = PATHS.resources / name
                if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                    raise ValueError(f"Отсутствует или изменён обязательный ресурс {name}")

    if args.preflight:
        import threading
        import time

        def watch_parent():
            while not link.should_stop():
                time.sleep(.2)
            os._exit(2)
        threading.Thread(target=watch_parent, daemon=True).start()
        passive_probe(validate)
        (link.path/"probe-ok").touch()
        return

    instance = ProfileInstance(PATHS.profile)
    try:
        if not instance.owner:
            instance.request_show()
            if args.probe:
                raise RuntimeError("Профиль занят запущенным SkynetVS")
            return
        if args.probe and args.probe != "gui":
            validate()
            PATHS.data.mkdir(parents=True, exist_ok=True)
            from modules.desktop_preview_check import exercise
            result = exercise(args.probe, PATHS)
            print("DESKTOP_RESULT=" + json.dumps(result, ensure_ascii=True), flush=True)
            (PATHS.profile/"desktop-probe.json").write_text(json.dumps(result), encoding="utf8")
        else:
            PATHS.data.mkdir(parents=True, exist_ok=True)
            if args.probe:
                os.environ.update(HOTWORDS="скайнет", IGNORE_AFTER_TTS_SEC="0", ACK_IGNORE_SEC="0")
            from modules.desktop_window import run as run_window
            run_window(PATHS, instance, validate, args.probe == "gui", channel == "lab", link)
    finally:
        instance.close()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if sys.argv[1:] == ["--voice-phonemes"]:
        from modules.desktop_pronunciation import run as pronunciation
        sys.exit(pronunciation())
    if sys.argv[1:] == ["--play-wave"]:
        from modules.desktop_piper import play_wave
        sys.exit(play_wave())
    if sys.argv[1:] == ["--speech-render"]:
        from modules.desktop_speech import render
        sys.exit(render())
    for stream in ("stdout", "stderr"):
        handle = getattr(sys, stream)
        if handle is None:
            setattr(sys, stream, open(os.devnull, "w", encoding="utf8"))
        elif not handle.isatty():
            handle.reconfigure(encoding="utf8")
    try:
        run()
    except Exception as error:
        detail = traceback.format_exc()
        print(detail, file=sys.stderr, flush=True)
        try:
            if _diagnostic_folder is None:
                raise ValueError("Нет проверенного тестового профиля")
            folder = _diagnostic_folder
            folder.mkdir(parents=True, exist_ok=True)
            with (folder/"desktop-errors.log").open("a", encoding="utf8") as f:
                f.write(detail)
        except Exception:
            pass
        if not {"--probe","--preflight","--msi-cleanup"}.intersection(sys.argv):
            ctypes.windll.user32.MessageBoxW(None, str(error), "SkynetVS — ошибка запуска", 16)
        sys.exit(1)
