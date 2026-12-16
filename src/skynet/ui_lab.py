"""Separate laboratory entrypoint for SkynetVS Desktop 3.1 (PySide6).

Does NOT modify default src/skynet/main.py or Desktop startup.
Runs strictly on an isolated disposable profile inside vosk_pack.LAB with
boundary-mocked Windows actions and device reads (zero real audio, network,
device probing, or Windows dispatch). Cleans up strictly its own temporary run
directory on normal or abnormal exit without touching sibling or pre-existing files.
"""
from __future__ import annotations

import argparse
import atexit
from contextlib import closing
from pathlib import Path
import shutil
import sys

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from skynet import profile as skynet_profile
from skynet import vosk_pack
from skynet.assets import Assets
from skynet.desk import DEFAULTS
from skynet.host import Host
from skynet.indication import Core, Mic, VoiceState
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check, token
from skynet.ui import (
    BehaviorMode,
    DesktopShellCoordinator,
    HostCommandService,
    SurfaceMode,
    VoiceSourceAdapter,
)

LAB_RUNS_ROOT = vosk_pack.LAB / "ui-lab-runs"


class _SafeBoundaryPlatform(Windows):
    """Forbids physical Windows dispatch AND real audio/volume device reads in lab mode."""

    def execute(self, *args, **kwargs):
        raise AssertionError("Physical Windows dispatch is disabled in Desktop 3.1 lab mode")

    def health(self, title, details):
        """Laboratory health readout: never queries physical output/volume devices."""
        import psutil

        check(self.p.db.execute("SELECT scope FROM meta").fetchone()[0] == self.p.scope, "profile")
        details["Профиль"] = "доступен"
        details["NLU"] = "загружена" if self.language.model else "отключена"
        try:
            details["Распознавание Vosk"] = self.ui.speech.status() if self.ui else "нет сеанса"
        except (AttributeError, KeyError):
            details["Распознавание Vosk"] = "состояние неизвестно"
        details["Синтез речи"] = (
            "выбран " + self.options.get("voice", "голос по умолчанию") + ", воспроизведение не проверялось"
        )
        network = self.options.get("network", False)
        details["Голосовые ответы"] = "включены" if self.options.get("spoken") else "отключены"
        details["Сеть"] = "разрешена" if network else "запрещена"
        details["Погода"] = "нет запроса к сервису" if network else "сеть отключена"
        details["Запись"] = "реальный захват отключён (лабораторный режим)"
        details["Вывод звука"] = "лабораторная заглушка (устройства не опрашивались)"
        details["Громкость"] = "лабораторная заглушка (устройства не опрашивались)"
        memory = psutil.virtual_memory()
        details["ОЗУ"] = f"занято {memory.percent:.1f}%, свободно {memory.available // (1024 ** 2)} МиБ"
        disk = shutil.disk_usage(self.p.path)
        details["Диск профиля"] = f"свободно {disk.free // (1024 ** 3)} ГиБ"
        summary = title + (" Погода недоступна без сети." if not network else "") + " Лабораторный режим."
        return dict(
            value=title + "\n" + "\n".join(f"{key} {value}." for key, value in details.items()),
            summary=summary,
            services=details,
        )


def parse_workarea(spec: str | None, fallback: QRect) -> QRect:
    """Parse --workarea WxH (e.g. 1280x720) or 'auto'."""
    if not spec or spec.strip().lower() == "auto":
        return QRect(fallback)
    raw = spec.strip().lower().replace("×", "x")
    parts = raw.split("x")
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise ValueError(f"Expected WxH workarea (e.g. 1280x720), got {spec!r}")
    w, h = int(parts[0]), int(parts[1])
    if w < 640 or h < 480:
        raise ValueError(f"Workarea too small: {w}x{h}")
    return QRect(0, 0, w, h)


def _resolve_lab_root(profile_root: Path | None) -> Path:
    """Validate that the run parent lives strictly under vosk_pack.LAB (preserving Pack rules)."""
    lab_root = vosk_pack.LAB.resolve()
    if profile_root is None:
        base = LAB_RUNS_ROOT
        base.mkdir(parents=True, exist_ok=True)
        return base.resolve()
    resolved = Path(profile_root).resolve()
    check(resolved == lab_root or lab_root in resolved.parents, "pack_stand")
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def create_lab_session(
    *,
    profile_root: Path | None = None,
    backend: str = "auto",
    start_surface: SurfaceMode = SurfaceMode.EXPANDED,
    workarea: QRect | None = None,
):
    """Create a disposable Host/Console + DesktopShellCoordinator inside its own lab run directory.

    Both Assets and the Host SQLite profile are created inside a unique subdirectory
    run-<token> under profile_root (or vosk_pack.LAB / 'ui-lab-runs').
    Closing host (or process exit via atexit) removes ONLY that unique run-<token> directory,
    never touching sibling files or pre-existing profiles.
    """
    parent_root = _resolve_lab_root(profile_root)
    run_dir = parent_root / f"run-{token()[:12]}"
    assets_dir = run_dir / "assets"
    profiles_dir = run_dir / "profiles"
    assets_dir.mkdir(parents=True, exist_ok=False)
    profiles_dir.mkdir(parents=True, exist_ok=False)

    cleaned = {"done": False}
    host_ref: dict[str, object] = {"host": None, "orig_close": None}

    def _cleanup_own_run() -> None:
        if cleaned["done"]:
            return
        cleaned["done"] = True
        h = host_ref.get("host")
        orig_c = host_ref.get("orig_close")
        if h is not None and callable(orig_c) and not getattr(h, "closed", False):
            try:
                orig_c()
            except Exception:
                pass
        if run_dir.exists():
            shutil.rmtree(run_dir, ignore_errors=True)

    atexit.register(_cleanup_own_run)

    prev_lab = skynet_profile.LAB
    host = None
    try:
        skynet_profile.LAB = profiles_dir
        port = _SafeBoundaryPlatform(Assets(assets_dir), Understanding(), DEFAULTS.copy())
        host = Host("d31-" + token()[:16], True, platform=port)
        host_ref["host"] = host
        host_ref["orig_close"] = host.close
    except BaseException:
        if host is not None:
            try:
                host.close()
            except Exception:
                pass
        _cleanup_own_run()
        raise
    finally:
        skynet_profile.LAB = prev_lab

    # Attach strict own-run cleanup right after host.close() releases SQLite file locks
    orig_close = host.close

    def _close_and_clean():
        try:
            if not getattr(host, "closed", False):
                return orig_close()
            return None
        finally:
            _cleanup_own_run()

    host.close = _close_and_clean  # type: ignore[method-assign]
    host._lab_run_dir = run_dir  # type: ignore[attr-defined]
    console = Console(host)

    synthetic = {"state": VoiceState(Core.STANDBY, Mic.ADDRESS, False), "allowed": True}

    def _toggle() -> bool:
        synthetic["allowed"] = not synthetic["allowed"]
        if synthetic["allowed"]:
            synthetic["state"] = VoiceState(
                Core.STANDBY,
                Mic.ADDRESS,
                synthetic["state"].input_release_unconfirmed,
            )
        else:
            unconf = synthetic["state"].input_release_unconfirmed
            synthetic["state"] = VoiceState(
                Core.ERROR if unconf else Core.IDLE,
                Mic.UNKNOWN if unconf else Mic.OFF,
                unconf,
            )
        return synthetic["allowed"]

    def _interrupt() -> bool:
        unconf = synthetic["state"].input_release_unconfirmed
        if synthetic["allowed"]:
            synthetic["state"] = VoiceState(Core.STANDBY, Mic.ADDRESS, unconf)
        else:
            synthetic["state"] = VoiceState(
                Core.ERROR if unconf else Core.IDLE,
                Mic.UNKNOWN if unconf else Mic.OFF,
                unconf,
            )
        return True

    voice = VoiceSourceAdapter(
        snapshot_fn=lambda: synthetic["state"],
        interrupt_fn=_interrupt,
        toggle_voice_fn=_toggle,
        voice_allowed_fn=lambda: synthetic["allowed"],
    )
    coordinator = DesktopShellCoordinator(
        HostCommandService(console),
        voice,
        orb_backend=backend,
        workarea=workarea,
    )
    coordinator.commands._recording_status_fn = coordinator.recording_status_summary
    if start_surface == SurfaceMode.EXPANDED:
        coordinator.open_expanded("commands")
    else:
        coordinator.return_to_compact(collapse_to_orb=True)
    return host, console, coordinator, synthetic


def attach_to_existing_desktop(desktop, *, orb_backend: str = "auto", workarea: QRect | None = None) -> DesktopShellCoordinator:
    """Cleanly attach the new Desktop 3.1 Qt shell to an existing skynet.desk.Desktop instance.

    Demonstrates non-invasive integration: reads Desktop.voice_state() once per tick
    and routes commands through Desktop's Console/Host without altering Desktop startup.
    """
    voice = VoiceSourceAdapter.from_desktop(desktop)
    commands = HostCommandService(desktop.client)
    coord = DesktopShellCoordinator(commands, voice, orb_backend=orb_backend, workarea=workarea)
    coord.commands._recording_status_fn = coord.recording_status_summary
    return coord


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SkynetVS Desktop 3.1 PySide6 laboratory shell")
    parser.add_argument("--backend", choices=("auto", "gpu", "cpu"), default="auto")
    parser.add_argument("--surface", choices=("compact", "expanded"), default="expanded")
    parser.add_argument("--mode", choices=("B", "A"), default="B")
    parser.add_argument(
        "--workarea",
        default="auto",
        help="Workarea size WxH (e.g. 1280x720, 1280x600) or 'auto' for primary screen",
    )
    parser.add_argument(
        "--stand",
        type=Path,
        default=None,
        help="Optional laboratory root directory inside D:\\SkynetVS-Lab for this run",
    )
    parser.add_argument(
        "--smoke-exit",
        action="store_true",
        help="Initialize window, process one Qt tick, and exit cleanly (for automated CLI verification)",
    )
    args = parser.parse_args(argv)

    app = QApplication.instance() or QApplication(sys.argv)
    screen = app.primaryScreen()
    fallback_wa = screen.availableGeometry() if screen else QRect(0, 0, 1536, 816)
    wa = parse_workarea(args.workarea, fallback_wa)

    host, _console, coord, _syn = create_lab_session(
        profile_root=args.stand,
        backend=args.backend,
        start_surface=SurfaceMode(args.surface),
        workarea=wa,
    )
    with closing(host):
        try:
            coord.set_behavior(BehaviorMode(args.mode))
            coord.show_initial()
            coord.start_polling()
            if args.smoke_exit:
                app.processEvents()
                return 0
            return app.exec()
        finally:
            coord.close_all()


if __name__ == "__main__":
    raise SystemExit(main())
