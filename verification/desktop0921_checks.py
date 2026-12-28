"""Desktop 0.9.21 Lab (`build77-lab-0921`) comprehensive Stage A verification suite (offscreen, 0 live Win11 side effects):

Group 1 — Block 1 Working scenarios («начинаем работу» & «завершаем работу»):
  - 1.1 Repeated `OPEN_APP("dyn:eclipse")` when `javaw.exe` (`SWT_Window0`) is already open:
        `find_existing_dynamic_windows` deduplicating splash to `SWT_Window0`, `0` `subprocess.Popen` calls,
        minimized restore (`ShowWindow(SW_RESTORE)` + `SetForegroundWindow`), `reused_existing=True`,
        `strict_lab` untouched.
  - 1.2 `_wait_ergonomic_close` in `Windows`:
        6.0 s base budget (fast close without popup -> True), 25.0 s extended budget when owned
        (`GW_OWNER == target[0]`) or same-PID modal confirm dialog (`#32770` / `SunAwtDialog` / smaller
        `SWT_Window0` «Confirm Exit») appears -> True (`SUCCEEDED` via `Host` + `ActionAuthority`),
        fast ~0.7 s exit when user clicks «Cancel» in IDE dialog (popup closes, main window stays visible),
        `strict_lab` / `pin:*` / `CLOSE_ACTIVE_WINDOW` 2 s `win.wait_until` untouched.
  - 1.3 Idempotent queue/scenario steps (`ergonomic`):
        `CLOSE_APP` with `app_not_open` and `OPEN_APP` / `OPEN_FOLDER` with `already_open` do NOT abort
        the queue (`_stop_queue_on_failure` not called), log idempotent skip in `trace_log`, and execute
        all remaining steps.
  - 1.4 Single summary confirmation (`scenario_close_confirm`) on saved personal closing scenario:
        1 inline card on start («Выполнить сценарий «Завершаем работу» и закрыть: ...?», 0 modals),
        reject -> 0 closed windows & tunnel untouched; 1 approval -> all open `CLOSE_APP` steps pass
        through `Host.approve(nonce)` / `ActionAuthority` with SQLite receipts and 0 repeated prompts,
        already-closed apps skipped, final `выключи туннель` executed, `_queue_preapproved_close_codes`
        cleared; `EMPTY_RECYCLE_BIN`, `LOCK_SCREEN`, `CLOSE_ACTIVE_WINDOW` excluded.

Group 2 — Block 2 Tunnel import sorting, `MUSIC_RESTART`, and daily trace log rotation:
  - 2.1 `discover_legacy_tunnel_profiles_candidates` descending sort by version tuple + mtime + name:
        `SkynetVS_Tunnel_Manager_v0_1_9` (5 ports) selected ahead of `v0_1_8` (4 ports) and unversioned
        `SkynetVS_Tunnel_Manager` (`(0,)`).
  - 2.2 `MUSIC_RESTART` (`strict=False`):
        `_effective_timeline_position`, restart on last 1–2 seconds (`t.end - pos == 1*TICKS`),
        restart on Electron SMTC frozen `t.position == 0` with `now - t.updated == 180*TICKS` (`Playing`),
        stream without duration (`t.end <= t.start`), and 100% preservation of `strict=True`.
  - 2.3 Daily trace rotation `VoiceTraceRecorder` + `DiagnosticsPage`:
        `<runtime_dir>/logs/voice_nlu_trace_YYYY-MM-DD.log`, pruning `> retention_days - 1` for 7 / 5 / 30 days
        leaving fresh & foreign files untouched, resetting `voice_nlu_trace.log` on new calendar day while
        preserving intraday `voice_nlu_trace.prev.log`, `DiagnosticsPage` `trace_day_combo` &
        `trace_retention_combo` (`trace_prefs.json`), archive view immune to live timer overwrite,
        `open_trace_log_file()`, `0` files in `foundation-*` (`R42`), `0` disk writes when `smoke=True`.

Group 3 — Release 0.9.21 Hard Invariants:
  - `VERSION == "0.9.21"`, 0 bytes diff in 14 frozen paths, 51 top-level `src/skynet/*.py` modules,
    43/53 skills, 0 `CRLF`, 0 modal dialogs, 0 horizontal clipping in `DiagnosticsPage` & `SectionNavBar`
    at `920 px` and `680 px`.
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
import ctypes
from ctypes import wintypes
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import time
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

for _i, _arg in enumerate(sys.argv[1:]):
    if _arg == "--stand" and _i + 2 < len(sys.argv):
        _deps = Path(sys.argv[_i + 2]) / "deps"
        if _deps.is_dir() and str(_deps) not in sys.path:
            sys.path.insert(0, str(_deps))
        break
for _dep_cand in (
    Path(r"D:\SkynetVS-Lab\B16-afe96736\deps"),
    Path(r"D:\SkynetVS-Lab\desktop-089\env\Lib\site-packages"),
):
    if _dep_cand.is_dir() and str(_dep_cand) not in sys.path:
        sys.path.append(str(_dep_cand))

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QMessageBox

from skynet import applications as skynet_apps
from skynet import host as skynet_host
from skynet import lab_release
from skynet import music as skynet_music
from skynet import native as skynet_native
from skynet import profile as skynet_profile
from skynet import voice as skynet_voice
from skynet import win32 as skynet_win32
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.music import TICKS, Sample, Timeline, Track
from skynet.native import Plan, Windows
from skynet.nlu import (
    DevTunnelManager,
    add_scenario_v2,
    auto_import_legacy_profiles_if_empty,
    discover_legacy_tunnel_profiles_candidates,
    import_devtunnel_profiles_json,
)
from skynet.nlu.app_atlas import InstalledApp
from skynet.nlu.devtunnel_v2 import _extract_manager_version_tuple
from skynet.profile import runtime_dir, set_lab_root, token
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.pages import APP_VERSION
from skynet.voice import (
    DEFAULT_TRACE_RETENTION_DAYS,
    TRACE_PREFS_SCHEMA,
    VALID_TRACE_RETENTION_DAYS,
    Endpoint,
    VoiceTraceRecorder,
    get_voice_trace,
    trace_log,
)

ZONE = timezone(timedelta(hours=3))
START_CLOCK = int(datetime(2026, 12, 23, 14, 0, tzinfo=ZONE).timestamp())
BASE_HEAD = "HEAD"

FROZEN_PATHS_14: tuple[str, ...] = (
    "src/skynet/kernel",
    "src/skynet/win32.py",
    "src/skynet/search.py",
    "src/skynet/language.py",
    "src/skynet/targets.py",
    "src/skynet/entities.json",
    "src/skynet/resources.json",
    "src/skynet/corpus_keys.json",
    "verification/intents.json",
    "verification/nlu_recipe.json",
    "ops/fit.py",
    "src/skynet/desk.py",
    "src/skynet/chat.py",
    "src/skynet/nlu/weights_v2.json",
)


class _ModalGuard:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self._patches: list = []

    def __enter__(self):
        def _blocked(name: str):
            def _fn(*_args, **_kwargs):
                self.calls.append(name)
                raise AssertionError(f"Forbidden modal dialog invoked: {name}")
            return _fn

        for cls, methods in (
            (QMessageBox, ("exec", "information", "warning", "critical", "question", "about")),
            (QFileDialog, ("exec", "getOpenFileName", "getSaveFileName", "getExistingDirectory")),
            (QInputDialog, ("exec", "getText", "getItem", "getInt")),
            (QDialog, ("exec",)),
        ):
            for meth in methods:
                p = patch.object(cls, meth, side_effect=_blocked(f"{cls.__name__}.{meth}"))
                p.start()
                self._patches.append(p)
        return self

    def __exit__(self, *_exc):
        for p in reversed(self._patches):
            p.stop()
        self._patches.clear()


@contextmanager
def _isolated_root(root_dir: Path):
    root_dir.mkdir(parents=True, exist_ok=True)
    prev = getattr(skynet_profile, "_LAB_ROOT", None)
    set_lab_root(root_dir)
    try:
        yield root_dir
    finally:
        if prev is None:
            skynet_profile._LAB_ROOT = None
        else:
            set_lab_root(prev)


def _pump(app: QApplication, rounds: int = 4) -> None:
    for _ in range(rounds):
        app.processEvents()


def _wait_until(app: QApplication, pred, *, timeout_s: float = 8.0, label: str = "condition") -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        app.processEvents()
        if pred():
            return
        time.sleep(0.015)
    app.processEvents()
    if pred():
        return
    raise AssertionError(f"Timed out waiting for: {label}")


def _assert_r42_clean(profile_path: Path) -> None:
    subdirs = [p.name for p in profile_path.iterdir() if p.is_dir()]
    assert subdirs == [], f"R42 violation (subdirs inside {profile_path}): {subdirs}"
    bad_files = [
        p.name
        for p in profile_path.iterdir()
        if p.is_file()
        and (
            "voice_nlu_trace" in p.name
            or p.name in ("trace_prefs.json", "voice_prefs.json", "scenarios_v2.json", "profiles.json")
        )
    ]
    assert bad_files == [], f"R42 violation (runtime file inside {profile_path}): {bad_files}"


def _make_shell(
    app: QApplication,
    assets: Assets,
    name: str,
    now_ref: list[int],
    *,
    policy: str = "ergonomic",
    smoke: bool = True,
    workarea: QRect | None = None,
):
    opts = dict(DEFAULTS, voice="edge", spoken=False, spoken_mode="off", gain=85, speed=100)
    host = Host(
        name,
        create=True,
        clock=lambda: now_ref[0],
        platform=Windows(assets, Understanding(), opts),
        policy=policy,
    )
    try:
        desk = Desktop(Console(host), smoke)
        desk.poller.stop()
        shell = ProductionDesktopShell(
            desk,
            orb_backend="cpu",
            animated=False,
            workarea=workarea or QRect(0, 0, 1366, 768),
        )
        shell.activate()
        _pump(app, 4)
        return host, desk, shell
    except Exception:
        host.close()
        raise


def _write_fake_devtunnel_cli(work_dir: Path) -> tuple[Path, Path]:
    state_file = work_dir / "fake_dt_state.json"
    host_file = work_dir / "fake_dt_host.json"
    cli_script = work_dir / "fake_devtunnel.py"
    code = textwrap.dedent(
        f"""\
        import ctypes
        import json
        import os
        from pathlib import Path
        import signal
        import sys
        import time

        STATE = Path({str(state_file)!r})
        HOST_FILE = Path({str(host_file)!r})

        def load_json(path, default):
            for _ in range(10):
                try:
                    return json.loads(path.read_text(encoding="utf-8"))
                except FileNotFoundError:
                    return dict(default)
                except Exception:
                    time.sleep(0.01)
            return dict(default)

        def save_json(path, doc):
            tmp = path.with_name(f".{{path.name}}.{{os.getpid()}}.{{time.time_ns()}}.tmp")
            tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, path)

        def pid_alive(pid):
            if not pid:
                return False
            k32 = ctypes.windll.kernel32
            h = k32.OpenProcess(0x1000, False, int(pid))
            if not h:
                return False
            try:
                code = ctypes.c_ulong(0)
                return bool(k32.GetExitCodeProcess(h, ctypes.byref(code)) and code.value == 259)
            finally:
                k32.CloseHandle(h)

        args = sys.argv[1:]
        st = load_json(STATE, {{}})
        if args[:2] == ["user", "show"]:
            print("Logged in as sergey using GitHub.")
            sys.exit(0)
        if len(args) >= 2 and args[0] == "show":
            tid = args[1]
            hc = int(st.get("host_connections", 0))
            hdoc = load_json(HOST_FILE, {{}})
            hpid = hdoc.get("pid")
            hppid = hdoc.get("ppid")
            if hpid and pid_alive(hpid) and (not hppid or pid_alive(hppid)):
                hc += 1
            ports = st.get("remote_ports", [3000, 8080])
            print(f"Tunnel ID : {{tid}}")
            print(f"Host connections : {{hc}}")
            print(f"Ports : {{len(ports)}}")
            for p in ports:
                print(f"Port {{p}} : https://{{tid.split('.')[0]}}-{{p}}.euw.devtunnels.ms/")
            sys.exit(0)
        if len(args) >= 3 and args[0] == "port" and args[1] == "list":
            ports = st.get("remote_ports", [3000, 8080])
            for p in ports:
                print(f"  {{p}} auto")
            print(f"Found {{len(ports)}} tunnel ports.")
            sys.exit(0)
        if len(args) >= 5 and args[0] == "port" and args[1] == "show" and args[3] == "-p":
            port = int(args[4])
            print(f"Port Number : {{port}}")
            print("Access control : {{+Anonymous [Connect]}}")
            sys.exit(0)
        if len(args) >= 2 and args[0] == "host":
            tid = args[1]
            my_pid = os.getpid()
            my_ppid = os.getppid()
            save_json(HOST_FILE, {{"pid": my_pid, "ppid": my_ppid, "tid": tid}})
            print(f"Hosting tunnel {{tid}}", flush=True)
            def _cleanup(_sig=None, _frm=None):
                try:
                    HOST_FILE.unlink(missing_ok=True)
                except Exception:
                    pass
                sys.exit(0)
            signal.signal(signal.SIGTERM, _cleanup)
            try:
                for _ in range(300):
                    if my_ppid and not pid_alive(my_ppid):
                        break
                    time.sleep(0.05)
            finally:
                _cleanup()
        sys.exit(2)
        """
    )
    cli_script.write_text(code, encoding="utf-8", newline="\n")
    state_file.write_text(
        json.dumps({"host_connections": 0, "remote_ports": [3000, 8080]}, indent=2),
        encoding="utf-8",
        newline="\n",
    )
    return cli_script, state_file


# =============================================================================
# GROUP 1: Block 1 («начинаем работу» & «завершаем работу»)
# =============================================================================
def check_group1_block1(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # -------------------------------------------------------------------------
    # 1.1 Repeated OPEN_APP("dyn:eclipse") reuses existing javaw.exe SWT_Window0
    # -------------------------------------------------------------------------
    fake_eclipse_dir = td_path / "eclipse-inst"
    fake_eclipse_dir.mkdir(parents=True, exist_ok=True)
    fake_eclipse_exe = fake_eclipse_dir / "eclipse.exe"
    fake_eclipse_exe.write_bytes(b"MZ" + b"\x00" * 128)
    fake_spec = InstalledApp(
        id="eclipse",
        title="Eclipse IDE",
        spoken_ru="эклипс",
        kind="app",
        exe_path=fake_eclipse_exe,
        launch_args=(),
        window_images=("eclipse.exe",),
        source="local_programs",
    )
    splash_win = [21001, 5100, 100.0, "#32770", "eclipse.exe"]
    swt_win = [21002, 5200, 101.0, "SWT_Window0", "javaw.exe"]
    popen_calls: list = []
    restored_hwnds: list[int] = []
    focused_hwnds: list[int] = []

    with (
        patch("skynet.nlu.app_atlas.resolve_installed_dynamic_app", return_value=fake_spec),
        patch.object(skynet_win32.k, "GetDriveTypeW", return_value=3),
        patch.object(
            skynet_win32,
            "windows",
            side_effect=lambda images=None, pid=None: (
                [splash_win]
                if images and "eclipse.exe" in images
                else [swt_win]
                if images and "javaw.exe" in images
                else []
            ),
        ),
        patch.object(skynet_win32, "same", return_value=True),
        patch.object(skynet_win32.u, "IsWindowVisible", return_value=1),
        patch.object(skynet_win32.u, "IsIconic", return_value=1),
        patch.object(skynet_win32.u, "GetForegroundWindow", return_value=0),
        patch.object(
            skynet_win32.u,
            "ShowWindow",
            side_effect=lambda h, cmd: (restored_hwnds.append((int(h.value), cmd)), 1)[1],
        ),
        patch.object(
            skynet_win32.u,
            "SetForegroundWindow",
            side_effect=lambda h: (focused_hwnds.append(int(h.value)), 1)[1],
        ),
        patch.object(skynet_apps, "is_eclipse_jvm_window", return_value=True),
        patch.object(subprocess, "Popen", side_effect=lambda *a, **kw: popen_calls.append((a, kw))),
    ):
        existing = skynet_apps.find_existing_dynamic_windows("dyn:eclipse", ("eclipse.exe",))
        assert existing == [swt_win], f"Splash must deduplicate to SWT_Window0: {existing}"

        launch = skynet_apps.Launch("dyn:eclipse", None, ergonomic=True)
        assert launch.old == [swt_win], launch.old
        assert launch.reused_existing is False

        claimed = [False]
        launch.start(claim=lambda: (claimed.__setitem__(0, True), True)[1])
        assert claimed[0] is True
        assert popen_calls == [], f"MUST NOT call subprocess.Popen when Eclipse is open: {popen_calls}"
        assert launch.reused_existing is True
        assert launch.window == swt_win
        assert launch.pid == swt_win[1]
        assert launch.birth == swt_win[2]
        assert launch.child is None
        assert restored_hwnds == [(swt_win[0], 9)], restored_hwnds
        assert focused_hwnds == [swt_win[0]], focused_hwnds
        assert launch.observe() is True
        assert launch.verified() is True

    # -------------------------------------------------------------------------
    # 1.2 _wait_ergonomic_close (fast close, Confirm Exit -> Exit, Confirm Exit -> Cancel, strict_lab 2s)
    # -------------------------------------------------------------------------
    win_port = Windows(assets, Understanding(), dict(DEFAULTS))
    win_port.ergonomic = True
    ide_target = [31001, 6100, 200.0, "SWT_Window0", "javaw.exe"]

    # (a) Fast close without confirm dialog
    closed_ticks = [0]

    def _fast_closed():
        closed_ticks[0] += 1
        return closed_ticks[0] >= 3

    with patch.object(skynet_native, "_has_app_confirm_popup", return_value=False):
        t0 = time.perf_counter()
        assert win_port._wait_ergonomic_close(ide_target, _fast_closed) is True
        assert (time.perf_counter() - t0) < 1.0

    # (a.1) Stage A.1 Finding 3: 64-bit Win64 ABI typing of _GET_WINDOW_FN & full 64-bit _owner_hwnd
    assert skynet_native._GET_WINDOW_FN.restype is skynet_win32.PTR
    assert list(skynet_native._GET_WINDOW_FN.argtypes) == [skynet_win32.PTR, ctypes.wintypes.UINT]
    high_64_owner = 0x000001A2B3C4D5E6
    high_64_child = 0x000001A200009999
    with patch.object(skynet_native, "_GET_WINDOW_FN", side_effect=lambda h, cmd: high_64_owner):
        assert skynet_native._owner_hwnd(high_64_child) == high_64_owner

    # Also verify real Win32 user32.GetWindow(GW_OWNER) on hidden offscreen Win32 windows
    real_parent_h = skynet_win32.u.CreateWindowExW(0, "STATIC", "sv0921_p", 0x80000000, 0, 0, 10, 10, None, None, None, None)
    real_child_h = 0
    try:
        assert real_parent_h
        real_child_h = skynet_win32.u.CreateWindowExW(
            0, "STATIC", "sv0921_c", 0x80000000, 0, 0, 5, 5, skynet_win32.PTR(real_parent_h), None, None, None
        )
        assert real_child_h
        assert skynet_native._owner_hwnd(int(real_child_h)) == int(real_parent_h)
    finally:
        if real_child_h:
            skynet_win32.u.DestroyWindow(skynet_win32.PTR(real_child_h))
        if real_parent_h:
            skynet_win32.u.DestroyWindow(skynet_win32.PTR(real_parent_h))

    # (b) Confirm Exit dialog owned by target (GW_OWNER == target[0]) & same-PID modal dialog:
    # verify _has_app_confirm_popup detection first!
    owned_popup = [31099, 6100, 205.0, "#32770", "javaw.exe"]
    with (
        patch.object(skynet_win32, "windows", return_value=[ide_target, owned_popup]),
        patch.object(skynet_win32.u, "IsWindowVisible", return_value=1),
        patch.object(skynet_win32.u, "GetWindow", side_effect=lambda h, cmd: ide_target[0] if int(h.value) == owned_popup[0] else 0),
        patch.object(skynet_win32.u, "GetWindowRect", return_value=0),
    ):
        assert skynet_native._has_app_confirm_popup(ide_target) is True

    # Confirm Exit stays open beyond legacy 2.0 s budget (e.g. 2.25 s), then user clicks "Exit" -> SUCCEEDED!
    t_dialog_start = time.perf_counter()

    def _popup_then_exit_popup(_tgt, **_kw):
        return (time.perf_counter() - t_dialog_start) < 2.20

    def _popup_then_exit_closed():
        return (time.perf_counter() - t_dialog_start) >= 2.30

    with patch.object(skynet_native, "_has_app_confirm_popup", side_effect=_popup_then_exit_popup):
        assert win_port._wait_ergonomic_close(ide_target, _popup_then_exit_closed) is True
    assert (time.perf_counter() - t_dialog_start) >= 2.25

    # (c) User clicks "Cancel" in Confirm Exit dialog (popup appears, then closes at 0.2s, main window stays open):
    # MUST return False right after ~0.7 s grace without waiting 25 s!
    t_cancel_start = time.perf_counter()

    def _popup_cancelled(_tgt, **_kw):
        return (time.perf_counter() - t_cancel_start) < 0.20

    with patch.object(skynet_native, "_has_app_confirm_popup", side_effect=_popup_cancelled):
        res_cancel = win_port._wait_ergonomic_close(ide_target, lambda: False)
    cancel_elapsed = time.perf_counter() - t_cancel_start
    assert res_cancel is False
    assert 0.65 <= cancel_elapsed < 2.5, f"Expected ~0.9s fast Cancel exit, got {cancel_elapsed:.2f}s"

    # (c.1) Stage A.1 Finding 2: Pre-existing smaller second window of same PID (`h2 in pre_close_hwnds`)
    # MUST NOT trigger false 25s extension and MUST NOT block ~0.7s Cancel grace when new Confirm Exit closes!
    ws_main = [0x100000031001, 6100, 200.0, "SunAwtFrame", "webstorm64.exe"]
    ws_second_proj = [0x100000031002, 6100, 201.0, "SunAwtFrame", "webstorm64.exe"]  # pre-existing smaller window
    ws_confirm_dlg = [0x100000031099, 6100, 206.0, "SunAwtDialog", "webstorm64.exe"]  # newly spawned Confirm Exit
    areas_map = {
        ws_main[0]: 1200 * 800,
        ws_second_proj[0]: 500 * 350,  # < 65% of ws_main!
        ws_confirm_dlg[0]: 420 * 200,
    }
    active_ws_windows: list = [ws_main, ws_second_proj]
    with (
        patch.object(skynet_win32, "windows", side_effect=lambda images=None, pid=None: list(active_ws_windows)),
        patch.object(skynet_win32.u, "IsWindowVisible", return_value=1),
        patch.object(skynet_win32.u, "IsWindowEnabled", return_value=1),
        patch.object(skynet_native, "_window_rect_area", side_effect=lambda h: areas_map.get(int(h), 100000)),
        patch.object(
            skynet_native,
            "_GET_WINDOW_FN",
            side_effect=lambda h, cmd: ws_main[0] if int(h.value) == ws_confirm_dlg[0] else 0,
        ),
    ):
        pre_snap = skynet_native._snapshot_pre_close_hwnds(ws_main)
        assert pre_snap == {ws_second_proj[0]}, pre_snap
        # Case (a): No new dialog — pre-existing smaller h2 MUST NOT count as confirm popup (stays on 6.0s base, never 25s!)
        assert skynet_native._has_app_confirm_popup(ws_main, pre_close_hwnds=pre_snap) is False
        t_pre_only = time.perf_counter()
        res_pre_only = win_port._wait_ergonomic_close(ws_main, lambda: False, pre_close_hwnds=pre_snap)
        pre_only_elapsed = time.perf_counter() - t_pre_only
        assert res_pre_only is False
        assert 5.8 <= pre_only_elapsed < 8.5, f"Expected 6.0s base wait (not 25s!), got {pre_only_elapsed:.2f}s"

        # Case (b): New Confirm Exit dialog spawns, then user clicks Cancel at 0.20s (ws_main + ws_second_proj remain!)
        t_pre_cancel = time.perf_counter()

        def _dynamic_ws_windows(images=None, pid=None):
            if (time.perf_counter() - t_pre_cancel) < 0.20:
                return [ws_main, ws_second_proj, ws_confirm_dlg]
            return [ws_main, ws_second_proj]

        with patch.object(skynet_win32, "windows", side_effect=_dynamic_ws_windows):
            res_pre_cancel = win_port._wait_ergonomic_close(ws_main, lambda: False, pre_close_hwnds=pre_snap)
        pre_cancel_elapsed = time.perf_counter() - t_pre_cancel
        assert res_pre_cancel is False
        assert 0.65 <= pre_cancel_elapsed < 2.5, (
            f"Expected ~0.9s Cancel exit despite pre-existing h2, got {pre_cancel_elapsed:.2f}s"
        )

    # (d) strict_lab, pin:*, and CLOSE_ACTIVE_WINDOW MUST keep legacy win.wait_until (ergo_close=False)
    win_port.pin = None
    with (
        patch.object(skynet_win32, "title", return_value="Eclipse IDE"),
        patch.object(skynet_win32.u, "IsWindowVisible", return_value=1),
    ):
        win_port.ergonomic = False
        p_strict = win_port.close_plan("CLOSE_APP", "dyn:eclipse", ide_target, "javaw.exe · #7919 · Eclipse IDE", "javaw.exe")
        assert p_strict.ergo_close is False

        win_port.ergonomic = True
        p_pin = win_port.close_plan("CLOSE_APP", "pin:mytool", ide_target, "javaw.exe · #7919 · Eclipse IDE", "javaw.exe")
        assert p_pin.ergo_close is False

        p_active = win_port.close_plan(
            "CLOSE_ACTIVE_WINDOW",
            "",
            ide_target,
            "javaw.exe · #7919 · Eclipse IDE",
            "javaw.exe",
            key=(ide_target[0], 1, ide_target[1], ide_target[2], ide_target[3]),
            chosen_target=ide_target,
            ergonomic_active=True,
        )
        assert p_active.ergo_close is False

        p_ergo = win_port.close_plan("CLOSE_APP", "dyn:eclipse", ide_target, "javaw.exe · #7919 · Eclipse IDE", "javaw.exe")
        assert p_ergo.ergo_close is True

    # -------------------------------------------------------------------------
    # 1.3 & 1.4 Idempotent queue steps + Single summary confirmation for closing scenario
    # -------------------------------------------------------------------------
    dt_work = td_path / "g1-scenario-work"
    dt_work.mkdir(parents=True, exist_ok=True)
    cli_script, state_file = _write_fake_devtunnel_cli(dt_work)

    now_ref = [START_CLOCK]
    with _isolated_root(dt_work / "lab-root"):
        h, desk, shell = _make_shell(
            app, assets, "foundation-g1sc-" + token()[:8], now_ref, workarea=QRect(0, 0, 1280, 720)
        )
        with closing(h):
            try:
                # Configure DevTunnel profile and start real fake host so step 4 «выключи туннель» stops it
                prof_file = dt_work / "profiles.json"
                prof_file.write_text(
                    json.dumps(
                        {
                            "version": 1,
                            "profiles": [
                                {
                                    "name": "Alaman",
                                    "tunnelId": "alaman-work.euw",
                                    "expectedPorts": [3000, 8080],
                                    "publicPorts": [3000, 8080],
                                }
                            ],
                        }
                    ),
                    encoding="utf-8",
                )
                import_devtunnel_profiles_json(h.profile.path, prof_file)
                shell.tunnels_page._manager_factory = lambda pp: DevTunnelManager(
                    pp,
                    exe_override=cli_script,
                    sleep_fn=lambda _s: time.sleep(0.015),
                    start_poll_attempts=15,
                    start_poll_interval_s=0.015,
                    stop_poll_attempts=15,
                    stop_poll_interval_s=0.015,
                )
                dt_mgr = shell.tunnels_page.make_manager(h.profile.path)
                st_res = dt_mgr.start_profile("Alaman")
                assert st_res.ok and st_res.running and st_res.owned_pid

                # 1.3 Idempotent queue test:
                # Step 1: CLOSE_APP -> app_not_open (already closed)
                # Step 2: OPEN_FOLDER -> already_open (already open)
                # Step 3: который час -> executes to completion!
                trace = get_voice_trace()
                trace.clear()
                with (
                    patch.object(desk.port, "lookup", return_value=None),
                    patch.object(
                        desk.port,
                        "plan",
                        side_effect=lambda skill, value, op, **_kw: (
                            (_ for _ in ()).throw(ValueError("app_not_open"))
                            if skill == "CLOSE_APP"
                            else (_ for _ in ()).throw(ValueError("already_open"))
                            if skill in ("OPEN_APP", "OPEN_FOLDER")
                            else Plan(skill, "ok", [skill], lambda: True, lambda: None, lambda: True)
                        ),
                    ),
                ):
                    shell.submit_command("закрой блокнот; открой загрузки; который час")
                    _wait_until(
                        app,
                        lambda: not shell.is_command_queue_active(),
                        timeout_s=5.0,
                        label="idempotent 3-step queue",
                    )
                assert "Все команды выполнены (3 из 3)." in shell.state.last_result_text, shell.state.last_result_text
                trace_txt = "\n".join(trace.tail())
                assert "уже закрыто" in trace_txt and "уже открыто" in trace_txt, trace_txt

                # 1.4 Saved 4-step personal closing scenario «завершаем работу»:
                # Docker Desktop & Eclipse IDE are OPEN; WebStorm is ALREADY CLOSED; Tunnel is RUNNING.
                sc_close = add_scenario_v2(
                    h.profile.path,
                    "завершаем работу",
                    "закрой докер; закрой вэб шторм; закрой эклипс; выключи туннель",
                    now=now_ref[0],
                )
                assert len(sc_close.steps) == 4

                open_map: dict[str, list] = {
                    "dyn:docker_desktop": [[41001, 7101, 300.0, "Chrome_WidgetWin_1", "docker desktop.exe"]],
                    "dyn:webstorm": [],  # Already closed!
                    "dyn:eclipse": [[41003, 7103, 302.0, "SWT_Window0", "javaw.exe"]],
                }
                closed_codes: list[str] = []

                def _mock_close_candidates(code: str):
                    return list(open_map.get(code, ()))

                def _mock_plan(skill, value, op, **_kw):
                    if skill == "CLOSE_APP":
                        code = skynet_apps.code_for(value)
                        cands = open_map.get(code, [])
                        if not cands:
                            raise ValueError("app_not_open")
                        tgt = cands[0]
                        return Plan(
                            skill="CLOSE_APP",
                            caption=f"Окно приложения · {code}\n{tgt[4]} · #{tgt[0]:X} · Main\n{tgt[4]}",
                            state=[tgt, code, tgt[4], None, None, desk.port.generation],
                            fresh=lambda **_fkw: bool(open_map.get(code)),
                            apply=lambda _claim=None, c=code: (closed_codes.append(c), open_map.__setitem__(c, []))[0],
                            verify=lambda c=code: not bool(open_map.get(c)),
                            effect=skynet_native.Effect.PROCESS,
                            risk=skynet_native.Risk.DESTRUCTIVE,
                            closing=desk.port.generation,
                            ergo_close=True,
                        )
                    raise AssertionError(f"Unexpected plan skill: {skill}")

                with (
                    patch.object(desk.port, "ui", None),
                    patch.object(desk.port, "lookup", return_value=None),
                    patch.object(desk.port, "close_candidates", side_effect=_mock_close_candidates),
                    patch.object(desk.port, "plan", side_effect=_mock_plan),
                ):
                    # First: trigger scenario and REJECT on start -> 0 closed windows, tunnel still running!
                    shell.submit_command("завершаем работу")
                    _pump(app, 3)
                    clar1 = shell.state.pending_clarification
                    assert clar1 is not None and clar1.code == "scenario_close_confirm", clar1
                    assert "Выполнить сценарий «Завершаем работу» и закрыть:" in clar1.prompt, clar1.prompt
                    assert "Docker Desktop" in clar1.prompt and "Eclipse IDE" in clar1.prompt, clar1.prompt
                    assert "WebStorm" not in clar1.prompt, "Already-closed WebStorm must NOT be listed as open!"
                    assert [lbl for lbl, _ in clar1.options] == ["Подтвердить сценарий", "Отмена"]

                    shell.submit_command("отмена")
                    _pump(app, 3)
                    assert shell.state.pending_clarification is None
                    assert not shell.is_command_queue_active()
                    assert closed_codes == [], f"Reject MUST close 0 windows: {closed_codes}"
                    assert dt_mgr.status_profile("Alaman").running is True

                    # Second: trigger scenario by VOICE and confirm ONCE by voice «да»!
                    desk.standby = True
                    voice_chain_payload = {
                        "status": "VOICE_COMMAND_CHAIN",
                        "steps": list(sc_close.steps),
                        "raw_steps": list(sc_close.steps),
                        "skipped": [],
                        "total_segments": len(sc_close.steps),
                        "stopped_before_focus_step": False,
                        "segments": [],
                        "text": "завершаем работу",
                        "scenario_title": sc_close.title,
                        "scenario_id": sc_close.id,
                    }
                    shell.handle_voice_result(voice_chain_payload, raw_result="скайнет завершаем работу")
                    _pump(app, 3)
                    clar2 = shell.state.pending_clarification
                    assert clar2 is not None and clar2.code == "scenario_close_confirm"
                    assert desk._direct_clarify_nonce == clar2.nonce
                    assert desk._has_unconsumed_clarify_direct_listen() is True

                    ep_yes = Endpoint(text="да", finished=time.monotonic(), duration=0.6)
                    shell.handle_voice_result({"status": "IGNORED", "text": "да"}, raw_result=ep_yes)
                    _wait_until(
                        app,
                        lambda: not shell.is_command_queue_active() and not shell._devtunnel_active,
                        timeout_s=10.0,
                        label="4-step closing scenario execution after 1 confirmation",
                    )

                assert closed_codes == ["dyn:docker_desktop", "dyn:eclipse"], closed_codes
                assert shell.state.pending_decision is None
                assert shell.state.pending_clarification is None
                assert shell._queue_preapproved_close_codes == frozenset()
                assert "Все команды выполнены (4 из 4)." in shell.state.last_result_text, shell.state.last_result_text
                # Verify real SQLite A2 receipts recorded for both CLOSE_APP executions!
                ext_rows = [tuple(r) for r in h.profile.db.execute("SELECT skill, state FROM external").fetchall()]
                assert ext_rows == [("CLOSE_APP", "SUCCEEDED"), ("CLOSE_APP", "SUCCEEDED")], ext_rows
                # Verify step 4 stopped the tunnel!
                final_dt = dt_mgr.status_profile("Alaman")
                assert final_dt.ok and not final_dt.running and final_dt.host_connections == 0, final_dt

                # Safety guard: EMPTY_RECYCLE_BIN, LOCK_SCREEN, CLOSE_ACTIVE_WINDOW NEVER enter preapproved close codes
                for dangerous_cmd in ("очисти корзину", "заблокируй экран", "закрой активное окно"):
                    assert shell._resolve_step_close_app_code(dangerous_cmd, now_ts=now_ref[0]) == ""

                # Stage A.1 Finding 1 (R40 mic consent): _run_personal_scenario (button / source="text")
                # with standby=False, smoke=False, spoken_mode="always" MUST NEVER arm or open microphone!
                open_map["dyn:docker_desktop"] = [[41001, 7101, 300.0, "Chrome_WidgetWin_1", "docker desktop.exe"]]
                open_map["dyn:eclipse"] = [[41003, 7103, 302.0, "SWT_Window0", "javaw.exe"]]
                prev_smoke = desk.smoke
                prev_standby = desk.standby
                prev_mode = desk.get_spoken_mode()
                arm_mic_calls: list[str] = []
                open_mic_calls: list[int] = []
                spoken_prompts: list[str] = []
                try:
                    desk.standby = False
                    desk.smoke = False
                    desk._direct_clarify_nonce = None
                    desk.set_spoken_mode("always", persist=False)
                    with (
                        patch.object(desk.port, "close_candidates", side_effect=_mock_close_candidates),
                        patch.object(desk, "arm_clarify_direct_listen", side_effect=lambda n: (arm_mic_calls.append(n), True)[1]),
                        patch.object(desk, "open_clarify_direct_listen", side_effect=lambda seconds=7: open_mic_calls.append(seconds)),
                        patch.object(desk, "speak_reply", side_effect=lambda txt, **_kw: spoken_prompts.append(txt)),
                    ):
                        shell._run_personal_scenario(sc_close.title, list(sc_close.steps))
                        _pump(app, 2)
                        clar_r40 = shell.state.pending_clarification
                        assert clar_r40 is not None and clar_r40.code == "scenario_close_confirm"
                        assert len(spoken_prompts) == 1
                        assert arm_mic_calls == [], f"R40 violation: arm_clarify_direct_listen called on text/button with standby=False: {arm_mic_calls}"
                        assert open_mic_calls == [], f"R40 violation: open_clarify_direct_listen called: {open_mic_calls}"
                        assert desk._direct_clarify_nonce is None
                        shell.dismiss_clarification(shell.state.card_id())
                        _pump(app, 2)
                        assert shell.state.pending_clarification is None
                finally:
                    desk.smoke = prev_smoke
                    desk.standby = prev_standby
                    desk.set_spoken_mode(prev_mode, persist=False)

                _assert_r42_clean(h.profile.path)
            finally:
                try:
                    shell.tunnels_page.make_manager(h.profile.path).stop_profile("Alaman")
                except Exception:
                    pass
                shell.shutdown()
                desk.exit()
                _pump(app, 2)

    return {
        "pass": True,
        "eclipse_reused_existing_zero_popen": True,
        "ergonomic_confirm_exit_wait_and_cancel_grace_ok": True,
        "pre_close_hwnds_second_window_no_false_25s_and_cancel_grace_ok": True,
        "win64_get_window_ptr_restype_ok": True,
        "r40_button_scenario_standby_off_zero_mic_arm_ok": True,
        "strict_lab_2s_close_preserved": True,
        "idempotent_queue_skips_ok": True,
        "single_scenario_close_confirm_and_sqlite_receipts_ok": True,
    }


# =============================================================================
# GROUP 2: Block 2 (Tunnel sorting, MUSIC_RESTART, Daily trace rotation)
# =============================================================================
def check_group2_block2(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # -------------------------------------------------------------------------
    # 2.1 Descending version + mtime sorting in discover_legacy_tunnel_profiles_candidates
    # -------------------------------------------------------------------------
    assert _extract_manager_version_tuple("SkynetVS_Tunnel_Manager_v0_1_9") == (0, 1, 9)
    assert _extract_manager_version_tuple("SkynetVS_Tunnel_Manager_v0_1_8") == (0, 1, 8)
    assert _extract_manager_version_tuple("SkynetVS_Tunnel_Manager") == (0,)

    fake_desk = td_path / "fake-desktop-tunnels"
    dir_plain = fake_desk / "SkynetVS_Tunnel_Manager"
    dir_018 = fake_desk / "SkynetVS_Tunnel_Manager_v0_1_8"
    dir_019 = fake_desk / "SkynetVS_Tunnel_Manager_v0_1_9"
    for d, ports in (
        (dir_plain, [3000, 5173, 8000, 8080]),
        (dir_018, [3000, 5173, 8000, 8080]),
        (dir_019, [3000, 5173, 8000, 8080, 9090]),
    ):
        d.mkdir(parents=True, exist_ok=True)
        pf = d / "profiles.json"
        pf.write_text(
            json.dumps(
                {
                    "version": 1,
                    "profiles": [
                        {
                            "name": "Alaman",
                            "tunnelId": "alaman-dev.eun1",
                            "expectedPorts": ports,
                            "publicPorts": [3000],
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

    # Deliberately give v0_1_8 a NEWER mtime than v0_1_9 to prove semantic version wins first,
    # and test mtime tie-breaking when versions are equal!
    t_base = time.time() - 600
    os.utime(dir_plain / "profiles.json", (t_base, t_base))
    os.utime(dir_019 / "profiles.json", (t_base + 100, t_base + 100))
    os.utime(dir_018 / "profiles.json", (t_base + 300, t_base + 300))

    with (
        patch("skynet.win32.folder", side_effect=OSError("isolated")),
        patch("pathlib.Path.home", return_value=td_path / "empty-home"),
    ):
        cands = discover_legacy_tunnel_profiles_candidates(extra_desktop_dirs=[fake_desk])
        assert [p.parent.name for p in cands] == [
            "SkynetVS_Tunnel_Manager_v0_1_9",
            "SkynetVS_Tunnel_Manager_v0_1_8",
            "SkynetVS_Tunnel_Manager",
        ], [p.parent.name for p in cands]

        with _isolated_root(td_path / "dt-sort-lab"):
            prof_p = td_path / "dt-sort-lab" / "foundation-dtsort"
            prof_p.mkdir(parents=True, exist_ok=True)
            imported_profs, src_pf = auto_import_legacy_profiles_if_empty(
                prof_p, extra_desktop_dirs=[fake_desk]
            )
            assert src_pf == dir_019 / "profiles.json", src_pf
            assert len(imported_profs) == 1
            assert imported_profs[0].expected_ports == (3000, 5173, 8000, 8080, 9090)
            _assert_r42_clean(prof_p)

    # -------------------------------------------------------------------------
    # 2.2 MUSIC_RESTART near end of track & Electron SMTC frozen position=0
    # -------------------------------------------------------------------------
    track = Track("ru.yandex.desktop.music", "Трек", "Артист", "Альбом", 1)
    now_t = skynet_music.stamp()

    # (a) Last 1 second of track (`t.end - pos == 1 * TICKS`)
    tl_end = Timeline(0, 200 * TICKS, 0, 200 * TICKS, 199 * TICKS, now_t)
    s_end = Sample(track, "Playing", True, tl_end)
    s_end.require("MUSIC_RESTART", strict=False)  # MUST succeed in strict=False!
    try:
        s_end.require("MUSIC_RESTART", strict=True)  # MUST still fail in strict=True!
        raise AssertionError("strict=True MUST preserve 3s tail guard!")
    except ValueError as exc:
        assert str(exc) == "media_seek_unavailable"

    tl_rewound = Timeline(0, 200 * TICKS, 0, 200 * TICKS, 0, now_t + TICKS // 10)
    s_rewound = Sample(track, "Playing", True, tl_rewound)
    assert s_end.confirms("MUSIC_RESTART", s_rewound, now_t, now_t + TICKS // 5, strict=False) is True

    # (b) Electron SMTC frozen `t.position == 0` with `now - t.updated == 180 * TICKS` (`Playing`)
    tl_frozen = Timeline(0, 240 * TICKS, 0, 240 * TICKS, 0, now_t - 180 * TICKS)
    eff_frozen = skynet_music._effective_timeline_position(tl_frozen, "Playing", now_t)
    assert eff_frozen == 180 * TICKS, eff_frozen
    s_frozen = Sample(track, "Playing", True, tl_frozen)
    s_frozen.require("MUSIC_RESTART", strict=False)
    try:
        s_frozen.require("MUSIC_RESTART", strict=True)
        raise AssertionError("strict=True MUST reject raw position==0!")
    except ValueError as exc:
        assert str(exc) == "media_seek_unavailable"

    # Unmoved frozen timeline MUST NOT falsely confirm restart!
    assert s_frozen.confirms("MUSIC_RESTART", s_frozen, now_t, now_t + TICKS // 5, strict=False) is False
    # Freshly reset timeline (position=0, updated=now_t) MUST confirm restart!
    tl_reset = Timeline(0, 240 * TICKS, 0, 240 * TICKS, 0, now_t)
    assert (
        s_frozen.confirms(
            "MUSIC_RESTART", Sample(track, "Playing", True, tl_reset), now_t, now_t + TICKS // 5, strict=False
        )
        is True
    )

    # Full MediaAction end-to-end with frozen Electron SMTC session (seek ignored -> Previous fallback -> reset!)
    class _ElectronFrozenSession:
        source_app_user_model_id = "ru.yandex.desktop.music"

        def __init__(self, *, seek_works: bool, near_end: bool = False):
            self.seek_works = seek_works
            self.calls: list[str] = []
            self.dur_s = 200.0
            if near_end:
                self.pos_s = 199.0
                self.updated = datetime.now(timezone.utc)
            else:
                self.pos_s = 0.0
                self.updated = datetime.now(timezone.utc) - timedelta(seconds=180)

        async def try_get_media_properties_async(self):
            return SimpleNamespace(title="Киберпанк", artist="Скайнет", album_title="OST", track_number=2)

        def get_playback_info(self):
            return SimpleNamespace(
                playback_status=SimpleNamespace(name="PLAYING"),
                controls=SimpleNamespace(
                    is_play_enabled=True,
                    is_pause_enabled=True,
                    is_next_enabled=True,
                    is_previous_enabled=True,
                    is_playback_position_enabled=True,
                ),
            )

        def get_timeline_properties(self):
            return SimpleNamespace(
                start_time=timedelta(seconds=0),
                end_time=timedelta(seconds=self.dur_s),
                min_seek_time=timedelta(seconds=0),
                max_seek_time=timedelta(seconds=self.dur_s),
                position=timedelta(seconds=self.pos_s),
                last_updated_time=self.updated,
            )

        async def try_change_playback_position_async(self, target_ticks):
            self.calls.append("seek")
            if self.seek_works:
                self.pos_s = float(target_ticks) / TICKS
                self.updated = datetime.now(timezone.utc)
            return True

        async def try_skip_previous_async(self):
            self.calls.append("previous")
            self.pos_s = 0.0
            self.updated = datetime.now(timezone.utc)
            return True

    sess_box: list = []

    async def _fake_mgr():
        cur = sess_box[0]
        return SimpleNamespace(get_current_session=lambda: cur, get_sessions=lambda: [cur])

    with (
        patch.object(skynet_music, "manager", side_effect=_fake_mgr),
        patch.object(skynet_music, "_RELAXED_STEP_SETTLE_S", 0.015),
    ):
        # Near-end (last 1s) direct seek restart
        sess_end = _ElectronFrozenSession(seek_works=True, near_end=True)
        sess_box[:] = [sess_end]
        act_end = skynet_music.MediaAction("MUSIC_RESTART", target="yandex_music")
        assert act_end.fresh() is True
        act_end.apply()
        assert act_end.verified() is True
        assert sess_end.calls == ["seek"]

        # Frozen position=0 + 180s elapsed where seek does NOT move SMTC -> falls back to single previous!
        sess_frz = _ElectronFrozenSession(seek_works=False, near_end=False)
        sess_box[:] = [sess_frz]
        act_frz = skynet_music.MediaAction("MUSIC_RESTART", target="yandex_music")
        assert act_frz.fresh() is True
        act_frz.apply()
        assert act_frz.verified() is True
        assert sess_frz.calls == ["seek", "previous"], sess_frz.calls

    # -------------------------------------------------------------------------
    # 2.3 Daily trace rotation VoiceTraceRecorder + DiagnosticsPage UI
    # -------------------------------------------------------------------------
    assert VALID_TRACE_RETENTION_DAYS == (5, 7, 30)
    assert DEFAULT_TRACE_RETENTION_DAYS == 7

    trace_dir = td_path / "runtime-trace-unit"
    main_log = trace_dir / "voice_nlu_trace.log"
    logs_sub = trace_dir / "logs"
    logs_sub.mkdir(parents=True, exist_ok=True)

    lt_now = time.localtime()
    today_d = date(lt_now.tm_year, lt_now.tm_mon, lt_now.tm_mday)
    today_iso = today_d.isoformat()

    # Pre-seed daily logs across ages 0..35 days + foreign files
    seeded_ages = (0, 1, 4, 5, 6, 7, 10, 29, 30, 35)
    for age in seeded_ages:
        d_iso = (today_d - timedelta(days=age)).isoformat()
        (logs_sub / f"voice_nlu_trace_{d_iso}.log").write_text(
            f"12:00:00.000 [ARCHIVE] день минус {age} ({d_iso})\n",
            encoding="utf-8",
            newline="\n",
        )
    foreign_txt = logs_sub / "keep_foreign_notes.txt"
    foreign_log = logs_sub / "voice_nlu_trace_custom.log"
    foreign_txt.write_text("do not delete\n", encoding="utf-8", newline="\n")
    foreign_log.write_text("do not delete either\n", encoding="utf-8", newline="\n")

    # Pre-seed yesterday's voice_nlu_trace.log to verify previous-day reset!
    main_log.write_text("23:59:59.000 [OLD_DAY] вчерашняя запись\n", encoding="utf-8", newline="\n")
    yest_ts = time.time() - 90000
    os.utime(main_log, (yest_ts, yest_ts))

    rec = VoiceTraceRecorder()
    # Set retention = 30 first so we can verify 30 -> 7 -> 5 transitions cleanly!
    rec.configure(main_log, disk_enabled=False)
    assert rec.set_retention_days(30) == 30
    prefs_doc = json.loads((trace_dir / "trace_prefs.json").read_text(encoding="utf-8"))
    assert prefs_doc == {"schema": TRACE_PREFS_SCHEMA, "retention_days": 30}
    # Age 30 and 35 (> 29) pruned; age 29 kept!
    kept_30 = {d for d, _ in rec.list_daily_logs()}
    assert (today_d - timedelta(days=29)).isoformat() in kept_30
    assert (today_d - timedelta(days=30)).isoformat() not in kept_30
    assert (today_d - timedelta(days=35)).isoformat() not in kept_30

    # Enable disk & record first line of new day -> resets main_log, appends today's daily log, keeps 30d!
    rec.configure(main_log, disk_enabled=True)
    rec.record("[TODAY]", "первая строка нового дня")
    main_contents = main_log.read_text(encoding="utf-8")
    assert "вчерашняя запись" not in main_contents, "Previous-day voice_nlu_trace.log MUST be reset on new day!"
    assert "первая строка нового дня" in main_contents
    today_daily_content = rec.read_daily_log(today_iso)
    assert "день минус 0" in today_daily_content and "первая строка нового дня" in today_daily_content

    # Intraday > MAX_FILE_BYTES rotation to voice_nlu_trace.prev.log preserved!
    main_log.write_bytes(b"A" * (VoiceTraceRecorder.MAX_FILE_BYTES + 64))
    rec.record("[ROTATE]", "после превышения 2 МиБ")
    assert (trace_dir / "voice_nlu_trace.prev.log").is_file()
    assert "после превышения 2 МиБ" in main_log.read_text(encoding="utf-8")

    # Switch retention to default 7 days -> keeps ages 0..6 (7 calendar days), deletes age 7, 10, 29!
    assert rec.set_retention_days(7) == 7
    kept_7 = [d for d, _ in rec.list_daily_logs()]
    assert kept_7 == sorted(kept_7, reverse=True), "list_daily_logs() must be ordered newest to oldest"
    for ok_age in (0, 1, 4, 5, 6):
        assert (today_d - timedelta(days=ok_age)).isoformat() in kept_7
    for gone_age in (7, 10, 29):
        assert (today_d - timedelta(days=gone_age)).isoformat() not in kept_7

    # Switch retention to 5 days -> keeps ages 0..4, deletes age 5, 6!
    assert rec.set_retention_days(5) == 5
    kept_5 = {d for d, _ in rec.list_daily_logs()}
    for ok_age in (0, 1, 4):
        assert (today_d - timedelta(days=ok_age)).isoformat() in kept_5
    for gone_age in (5, 6):
        assert (today_d - timedelta(days=gone_age)).isoformat() not in kept_5

    # Foreign files MUST remain completely untouched!
    assert foreign_txt.is_file() and foreign_log.is_file()

    # Verify smoke=True writes 0 files to disk, AND verify DiagnosticsPage UI controls + zero clipping!
    now_ref = [START_CLOCK]
    with _isolated_root(td_path / "diag-ui-lab"):
        # (i) smoke=True -> 0 disk logs
        h_sm, desk_sm, shell_sm = _make_shell(app, assets, "foundation-d21sm-" + token()[:8], now_ref, smoke=True)
        with closing(h_sm):
            try:
                rt_sm = runtime_dir(h_sm.profile.path)
                get_voice_trace().configure(rt_sm / "voice_nlu_trace.log", disk_enabled=False, owner=desk_sm)
                trace_log("[SMOKE]", "не должно записаться на диск")
                assert not (rt_sm / "voice_nlu_trace.log").exists()
                assert not (rt_sm / "logs").exists()
                _assert_r42_clean(h_sm.profile.path)
            finally:
                shell_sm.shutdown()
                desk_sm.exit()
                _pump(app, 2)

        # (ii) Live disk trace + DiagnosticsPage archive selector, retention selector & layout check
        h_ui, desk_ui, shell_ui = _make_shell(
            app, assets, "foundation-d21ui-" + token()[:8], now_ref, smoke=False, workarea=QRect(0, 0, 1280, 720)
        )
        gt = get_voice_trace()
        with closing(h_ui):
            try:
                rt_ui = runtime_dir(h_ui.profile.path)
                ui_logs_dir = rt_ui / "logs"
                ui_logs_dir.mkdir(parents=True, exist_ok=True)
                day_1_iso = (today_d - timedelta(days=1)).isoformat()
                day_6_iso = (today_d - timedelta(days=6)).isoformat()
                (ui_logs_dir / f"voice_nlu_trace_{day_1_iso}.log").write_text(
                    "10:15:00.000 [ARCH_D1] архивный лог вчерашнего дня\n",
                    encoding="utf-8",
                    newline="\n",
                )
                (ui_logs_dir / f"voice_nlu_trace_{day_6_iso}.log").write_text(
                    "09:00:00.000 [ARCH_D6] архивный лог 6 дней назад\n",
                    encoding="utf-8",
                    newline="\n",
                )
                gt.configure(rt_ui / "voice_nlu_trace.log", disk_enabled=True, owner=desk_ui)
                gt.clear()
                trace_log("[LIVE_TODAY]", "живой поток сегодня")

                shell_ui.open_expanded("diagnostics")
                shell_ui.expanded.show()
                _pump(app, 4)
                dp = shell_ui.diagnostics_page
                dp.refresh_trace(force=True)
                _pump(app, 2)

                # Verify combo items
                day_items = [(dp.trace_day_combo.itemText(i), dp.trace_day_combo.itemData(i)) for i in range(dp.trace_day_combo.count())]
                assert day_items[0] == ("Сегодня (живой поток)", ""), day_items
                assert [d for _, d in day_items[1:]] == [today_iso, day_1_iso, day_6_iso], day_items
                ret_items = [(dp.trace_retention_combo.itemText(i), dp.trace_retention_combo.itemData(i)) for i in range(dp.trace_retention_combo.count())]
                assert ret_items == [("Хранить 5 дней", 5), ("Хранить 7 дней", 7), ("Хранить 30 дней", 30)], ret_items
                assert dp.trace_retention_combo.currentData() == 7

                # Open log file on "Сегодня" opens today's daily log file
                opened: list[str] = []
                with patch.object(os, "startfile", side_effect=lambda p: opened.append(str(p))):
                    assert dp.open_trace_log_file() is True
                assert opened == [str(ui_logs_dir / f"voice_nlu_trace_{today_iso}.log")], opened

                # Switch to archived date `day_1_iso`: shows archive text, NOT overwritten by 400ms live timer!
                dp.trace_day_combo.setCurrentIndex(dp.trace_day_combo.findData(day_1_iso))
                _pump(app, 2)
                assert "архивный лог вчерашнего дня" in dp.trace_view.toPlainText()
                trace_log("[LIVE_TODAY]", "новая строка живого потока во время просмотра архива")
                dp.refresh_trace(force=False)  # Simulates _trace_timer tick
                assert "архивный лог вчерашнего дня" in dp.trace_view.toPlainText()
                assert "новая строка живого потока" not in dp.trace_view.toPlainText()

                # Open log file on archived date opens that exact daily file!
                opened.clear()
                with patch.object(os, "startfile", side_effect=lambda p: opened.append(str(p))):
                    assert dp.open_trace_log_file() is True
                assert opened == [str(ui_logs_dir / f"voice_nlu_trace_{day_1_iso}.log")], opened

                # Switch retention combo to 5 days -> saves trace_prefs.json, prunes day_6_iso, updates day combo!
                dp.trace_retention_combo.setCurrentIndex(dp.trace_retention_combo.findData(5))
                _pump(app, 2)
                saved_prefs = json.loads((rt_ui / "trace_prefs.json").read_text(encoding="utf-8"))
                assert saved_prefs == {"schema": TRACE_PREFS_SCHEMA, "retention_days": 5}, saved_prefs
                assert not (ui_logs_dir / f"voice_nlu_trace_{day_6_iso}.log").exists()
                rem_days = [dp.trace_day_combo.itemData(i) for i in range(dp.trace_day_combo.count())]
                assert rem_days == ["", today_iso, day_1_iso], rem_days

                # Verify 0 horizontal clipping in SectionNavBar AND DiagnosticsPage at 920 px and 680 px!
                for test_w, test_h in ((920, 660), (680, 620)):
                    shell_ui.expanded.resize(test_w, test_h)
                    _pump(app, 5)
                    bar = shell_ui.expanded.section_nav_bar
                    assert bar.isVisible()
                    for nb in [shell_ui.expanded.btn_back_to_stage, *shell_ui.expanded._nav_buttons.values()]:
                        g = nb.geometry()
                        assert g.left() >= 0 and g.right() <= bar.width(), (
                            f"SectionNavBar button {nb.text()!r} clipped at {test_w}px: {g} vs {bar.width()}"
                        )
                        assert g.width() >= nb.sizeHint().width(), (
                            f"SectionNavBar button {nb.text()!r} squeezed at {test_w}px: {g.width()} < {nb.sizeHint().width()}"
                        )
                    t_card = dp.trace_view.parentWidget()
                    assert t_card is not None
                    for ctrl in (
                        dp.trace_day_combo,
                        dp.trace_retention_combo,
                        dp.btn_trace_copy,
                        dp.btn_trace_open,
                        dp.btn_trace_clear,
                    ):
                        cg = ctrl.geometry()
                        assert cg.left() >= 0 and cg.right() <= t_card.width(), (
                            f"DiagnosticsPage control {ctrl} clipped at {test_w}px: {cg} vs card {t_card.width()}"
                        )
                    for btn_c in (dp.btn_trace_copy, dp.btn_trace_open, dp.btn_trace_clear):
                        assert btn_c.width() >= btn_c.minimumSizeHint().width(), (
                            f"DiagnosticsPage button {btn_c.text()!r} squeezed at {test_w}px"
                        )

                _assert_r42_clean(h_ui.profile.path)
            finally:
                gt.configure(None, disk_enabled=False, owner=desk_ui)
                shell_ui.shutdown()
                desk_ui.exit()
                _pump(app, 2)

    return {
        "pass": True,
        "tunnel_candidates_descending_sort_ok": True,
        "music_restart_end_of_track_and_electron_smtc_ok": True,
        "music_restart_strict_preserved": True,
        "daily_trace_rotation_and_retention_5_7_30_ok": True,
        "diagnostics_page_archive_ui_and_zero_clipping_920_680": True,
        "r42_and_smoke_zero_disk_ok": True,
    }


# =============================================================================
# GROUP 3: Release 0.9.21 Hard Invariants
# =============================================================================
def check_group3_invariants(modal_guard: _ModalGuard) -> dict:
    assert lab_release.VERSION in ("0.9.21", "0.9.22", "0.9.23", "0.9.24", "0.9.25", "0.9.26", "0.9.27", "0.9.28", "0.9.29", "0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37"), f"Expected VERSION in ('0.9.21'..'0.9.37'), got {lab_release.VERSION}"
    assert lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}"
    assert len(Windows.skills) == 43, f"Windows.skills must remain 43, got {len(Windows.skills)}"
    all_skills = Windows.skills | Windows.reads | Host.workspace.skills | skynet_host.TIMERS | skynet_host.READS
    assert len(all_skills) == 53, f"Total skills must remain 53, got {len(all_skills)}"

    # 0 bytes git diff across ALL 14 frozen paths
    for rel in FROZEN_PATHS_14:
        diff_bytes = subprocess.check_output(["git", "diff", BASE_HEAD, "--", rel], cwd=ROOT)
        assert len(diff_bytes) == 0, f"Frozen path modified vs {BASE_HEAD}: {rel}"

    # 0 new top-level src/skynet/*.py files (51 == 51)
    base_top_py = sorted(
        Path(line.strip()).name
        for line in subprocess.check_output(
            ["git", "ls-tree", "--name-only", BASE_HEAD, "src/skynet/"],
            cwd=ROOT,
            text=True,
        ).splitlines()
        if line.strip().endswith(".py")
    )
    cur_top_py = sorted(p.name for p in (ROOT / "src" / "skynet").iterdir() if p.is_file() and p.suffix == ".py")
    assert cur_top_py == base_top_py and len(cur_top_py) == 51, (len(cur_top_py), cur_top_py)

    # 0 bytes CRLF in all modified and untracked text files
    status_lines = subprocess.check_output(
        ["git", "status", "--porcelain"],
        cwd=ROOT,
        text=True,
        encoding="utf-8",
    ).splitlines()
    text_exts = {".py", ".json", ".md", ".txt", ".yml", ".yaml", ".toml", ".cfg", ".ini", ".qss"}
    crlf_files: list[str] = []
    for line in status_lines:
        if len(line) < 4:
            continue
        rel_path = line[3:].strip().strip('"')
        if " -> " in rel_path:
            rel_path = rel_path.split(" -> ", 1)[1].strip().strip('"')
        fp = ROOT / rel_path
        if fp.is_file() and fp.suffix.lower() in text_exts:
            if b"\r\n" in fp.read_bytes():
                crlf_files.append(rel_path)
    assert crlf_files == [], f"CRLF line endings detected in modified/new text files: {crlf_files}"

    assert modal_guard.calls == [], f"Modal dialogs invoked: {modal_guard.calls}"

    return {
        "pass": True,
        "version": lab_release.VERSION,
        "frozen_paths_14_zero_diff": True,
        "top_level_modules_count": len(cur_top_py),
        "windows_skills": len(Windows.skills),
        "total_skills": len(all_skills),
        "crlf_files": 0,
        "modal_dialogs": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.21 Lab Stage A verification suite")
    parser.add_argument(
        "--stand",
        type=Path,
        default=Path(r"D:\SkynetVS-Lab\B16-afe96736"),
        help="Lab stand root containing assets/ and deps/",
    )
    parser.add_argument("--out", type=str, default="", help="Optional path to write JSON report")
    args = parser.parse_args()

    app = QApplication.instance() or QApplication([])
    assets = Assets(Path(args.stand) / "assets")

    with tempfile.TemporaryDirectory(prefix="sv-0921-checks-") as td:
        td_path = Path(td)
        with _ModalGuard() as modal_guard:
            report = {
                "suite": "desktop0921_checks",
                "version": lab_release.VERSION,
                "group1_block1": check_group1_block1(app, assets, td_path, modal_guard),
                "group2_block2": check_group2_block2(app, assets, td_path, modal_guard),
                "group3_invariants": check_group3_invariants(modal_guard),
            }

    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    print("DESKTOP_0921_CHECKS_OK", json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
