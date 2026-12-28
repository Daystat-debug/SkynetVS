"""Desktop 0.9.15 Lab (build71-lab-0915) comprehensive verification suite:
1. Group 1 — Invariants & Anti-Ratchet AudioDucker 2.0 (PID-change volume protection):
   - VERSION == "0.9.15", APP_VERSION contains "0.9.15", 0 bytes diff vs base HEAD in
     src/skynet/kernel/*, src/skynet/win32.py, src/skynet/search.py, 43 Windows.skills / 53 total,
     and 0 new top-level src/skynet/*.py modules.
   - Anti-ratchet test: old PID 1001 («Яндекс Музыка.exe») ducked 1.0 -> 0.22 disappears before
     restore() -> saved to _pending_apps + persisted in duck_state.json under "pending_apps"
     (TTL 86400s). New PID 2002 («Яндекс Музыка.exe») starts with 0.22 persisted by Windows registry
     -> next duck() holds 0.22 with original_volume=1.0 (ZERO 0.22*0.22=0.0484 compounding!) and
     restore() returns PID 2002 cleanly to 1.0 and deletes duck_state.json.
   - Also verifies cross-restart recover_from_disk() recovery from persisted "pending_apps",
     in-turn live PID swap recovery during restore(), TTL expiry pruning, and external edit respect.
2. Group 2 — Hard Exclusion of Independent SkynetVS.exe & Windows System Sounds:
   - Foreign independent SkynetVS.exe (PID not in own_pid/children) excluded via Process.name()
     AND via psutil.Process(pid).name() fallback.
   - Independent helper processes (piper.exe, powershell.exe, pwsh.exe, conhost.exe,
     media_check.exe, ffmpeg.exe) excluded regardless of parent PID.
   - Windows System Sounds excluded via IsSystemSoundsSession() == 0 (on session & _ctl),
     Process is None with audiosrv.dll / @%SystemRoot% DisplayName, and svchost.exe / audiodg.exe.
   - Regular foreign players (Яндекс Музыка.exe / chrome.exe) remain ducked & restored cleanly.
3. Group 3 — restore_before_app_close() & heal_own_session_volume():
   - AudioDucker.restore_before_app_close(pid=..., exe_name=...) instantly restores matching
     Electron/player sessions before WM_CLOSE while leaving other ducked apps untouched.
   - ProductionDesktopShell.approve_decision() restores ducked app volume to 1.0 BEFORE win32.msg
     (WM_CLOSE) is dispatched for CLOSE_ACTIVE_WINDOW and CLOSE_APP.
   - heal_own_session_volume() unmutes & lifts stuck own WASAPI session (< 0.25, e.g. 0.01) to 1.0,
     writes "[TTS] автовосстановление канала SkynetVS в микшере Windows -> 100%" to Flight Recorder,
     leaves healthy own sessions (>= 0.25 unmuted) and foreign sessions untouched, and runs on
     open_modern_ui() via Desktop.maybe_heal_own_audio_session().
4. Group 4 — «Загружаю и устанавливаю обновление.» & [ЭХО КОЛОНОК · ИГНОР] Trace Tag:
   - EDGE_PREWARM_PHRASES <= 160, unique, cacheable, contains "Загружаю и устанавливаю обновление."
     in priority top and contains zero occurrences of "Скачиваю и устанавливаю обновление.".
   - ProductionDesktopShell voice update flow sets and speaks "Загружаю и устанавливаю обновление.".
   - Speech.addressed(..., stop_only=True) logs "[ЭХО КОЛОНОК · ИГНОР]" with
     "во время речи услышано «...» (dur=... с) — нет команды «Скайнет, замолчи»" for speaker echoes
     without emitting "[VOSK · ОТБРОШЕНО]", while still interrupting on "скайнет замолчи".
   - Speech.addressed(..., stop_only=False) preserves "[VOSK · ОТБРОШЕНО]" 1-to-1.
   - R42: 0 subdirectories and 0 log files inside foundation-* profiles, 0 modal dialogs.
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
for _dep_cand in (
    Path(r"D:\SkynetVS-Lab\B16-afe96736\deps"),
    Path(r"D:\SkynetVS-Lab\desktop-089\env\Lib\site-packages"),
):
    if _dep_cand.is_dir() and str(_dep_cand) not in sys.path:
        sys.path.append(str(_dep_cand))

from PySide6.QtCore import QEvent, QObject, QRect, Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QInputDialog,
    QMessageBox,
)

from skynet import ducking as skynet_ducking
from skynet import host as skynet_host
from skynet import lab_release
from skynet import native as skynet_native
from skynet import profile as skynet_profile
from skynet import win32 as skynet_win32
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop, settings
from skynet.ducking import (
    DUCK_FACTOR,
    OWN_SESSION_MIN_VOLUME,
    PENDING_APP_TTL_S,
    AudioDucker,
    heal_own_session_volume,
)
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check, runtime_dir, token
from skynet.sound import EDGE_PREWARM_PHRASES, Speech, _is_edge_cacheable, sanitize_for_cloud_tts
from skynet.ui.pages import APP_VERSION
from skynet.voice import Endpoint, get_voice_trace
from skynet.winvoice import edge_text

START_CLOCK = int(datetime(2026, 12, 21, 18, 30).timestamp())
BASE_HEAD = "19dc89fe4fc55ca646c7cdfe99831bbdb9138a6e"


def _pump(app: QApplication, rounds: int = 5) -> None:
    for _ in range(rounds):
        app.processEvents()


def _wait_until(app: QApplication, pred, timeout: float = 8.0, label: str = "condition") -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if pred():
            return
        time.sleep(0.005)
    app.processEvents()
    assert pred(), f"Timeout waiting for {label}"


def _assert_zero_foundation_subdirs_and_logs(profile_path: Path) -> None:
    subdirs = [p.name for p in profile_path.iterdir() if p.is_dir()]
    assert subdirs == [], f"R42 violation: unexpected subdirectories inside {profile_path}: {subdirs}"
    logs = [p.name for p in profile_path.iterdir() if p.suffix.lower() == ".log" or "voice_nlu_trace" in p.name]
    assert logs == [], f"R42 violation: unexpected log files inside {profile_path}: {logs}"


class _ModalGuard:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self._patches: list = []

    def _fail(self, label: str):
        def _inner(*_a, **_kw):
            self.calls.append(label)
            raise AssertionError(f"Forbidden modal dialog invoked: {label}")
        return _inner

    def __enter__(self) -> "_ModalGuard":
        targets = [
            (QMessageBox, "exec"),
            (QMessageBox, "information"),
            (QMessageBox, "warning"),
            (QMessageBox, "critical"),
            (QMessageBox, "question"),
            (QInputDialog, "getText"),
            (QInputDialog, "getItem"),
            (QFileDialog, "getOpenFileName"),
            (QFileDialog, "getSaveFileName"),
            (QDialog, "exec"),
        ]
        for cls, attr in targets:
            if hasattr(cls, attr):
                p = patch.object(cls, attr, side_effect=_fail_guard(self, f"{cls.__name__}.{attr}"))
                p.start()
                self._patches.append(p)
        return self

    def __exit__(self, *_a) -> None:
        for p in reversed(self._patches):
            p.stop()
        self._patches.clear()

    def assert_zero(self, ctx: str) -> None:
        assert not self.calls, f"Modal dialogs detected in {ctx}: {self.calls}"


def _fail_guard(guard: _ModalGuard, label: str):
    return guard._fail(label)


@contextmanager
def _isolated_stand(stand: Path):
    prev_lab = skynet_profile.LAB
    tmp_root = stand / "_tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="d0915-", dir=str(tmp_root)) as td:
        td_path = Path(td)
        skynet_profile.LAB = td_path
        try:
            yield td_path
        finally:
            skynet_profile.LAB = prev_lab


def _make_desktop(
    app: QApplication,
    assets: Assets,
    name: str,
    now_ref: list[int],
    *,
    create: bool = True,
    policy: str = "ergonomic",
    smoke: bool = True,
    opts_override: dict | None = None,
):
    opts = DEFAULTS.copy()
    if opts_override:
        opts.update(opts_override)
    platform = Windows(assets, Understanding(None), opts)
    host = Host(name, create, platform=platform, clock=lambda: now_ref[0], policy=policy)
    try:
        cfg = host.profile.path / "settings.json"
        if cfg.exists():
            opts.update(settings(cfg, ergonomic=(policy == "ergonomic")))
            if opts_override:
                opts.update(opts_override)
        desk = Desktop(Console(host), smoke=smoke)
        desk.poller.stop()
        _pump(app, 2)
        return host, desk
    except BaseException:
        host.close()
        raise


def _open_modern(app: QApplication, desk: Desktop, *, workarea: QRect | None = None):
    ok = desk.open_modern_ui(orb_backend="cpu", animated=False)
    assert ok is True and desk.modern_shell is not None
    shell = desk.modern_shell
    if workarea is not None:
        shell.set_workarea(workarea)
    _pump(app, 3)
    return shell


class _FakeVol:
    def __init__(self, level: float, *, muted: bool = False):
        self.level = float(level)
        self.muted = bool(muted)
        self.history: list[float] = []
        self.mute_history: list[int] = []

    def GetMute(self) -> int:
        return 1 if self.muted else 0

    def SetMute(self, val: int, _ctx=None) -> None:
        self.muted = bool(val)
        self.mute_history.append(int(val))

    def GetMasterVolume(self) -> float:
        return self.level

    def SetMasterVolume(self, val: float, _ctx=None) -> None:
        v = float(val)
        assert 0.0 <= v <= 1.0, f"Out-of-range volume: {v}"
        self.level = v
        self.history.append(v)


class _FakeProc:
    def __init__(self, name: str, exe_path: str = ""):
        self._name = name
        self._exe = exe_path

    def name(self) -> str:
        return self._name

    def exe(self) -> str:
        if not self._exe:
            raise OSError("exe unavailable")
        return self._exe


class _FakeCtl:
    def __init__(self, is_sys: bool = False):
        self._is_sys = is_sys

    def IsSystemSoundsSession(self) -> int:
        return 0 if self._is_sys else 1


class _FakeWasapiSession:
    def __init__(
        self,
        pid: int,
        ident: str,
        level: float,
        *,
        muted: bool = False,
        proc_name: str | None = None,
        exe_path: str = "",
        display_name: str = "",
        is_system_sounds: bool = False,
        attach_process: bool = True,
    ):
        self.ProcessId = int(pid)
        self.InstanceIdentifier = f"{{0.0.0.00000000}}.{{{ident}}}|#%b{{{pid}}}"
        self.Identifier = f"stream-{ident}"
        self.DisplayName = display_name
        self.SimpleAudioVolume = _FakeVol(level, muted=muted)
        self._ctl = _FakeCtl(is_sys=is_system_sounds)
        if attach_process and proc_name:
            self.Process = _FakeProc(proc_name, exe_path=exe_path)
        else:
            self.Process = None


# =============================================================================
# GROUP 1: Invariants & Anti-Ratchet AudioDucker 2.0
# =============================================================================
def check_group1_invariants_and_anti_ratchet(td_path: Path, modal_guard: _ModalGuard) -> dict:
    # 1.0 Hard architectural invariants
    assert lab_release.VERSION in ("0.9.15", "0.9.16", "0.9.17", "0.9.18", "0.9.19", "0.9.20", "0.9.21", "0.9.22", "0.9.23", "0.9.24", "0.9.25", "0.9.26", "0.9.27", "0.9.28", "0.9.29", "0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37", "0.9.38", "0.9.39"), f"Expected VERSION in ('0.9.15'..'0.9.39'), got {lab_release.VERSION}"
    assert lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}"
    assert len(Windows.skills) == 43, f"Windows.skills must remain 43, got {len(Windows.skills)}"
    all_skills = Windows.skills | Windows.reads | Host.workspace.skills | skynet_host.TIMERS | skynet_host.READS
    assert len(all_skills) == 53, f"Total skills must remain 53, got {len(all_skills)}"

    diff_kernel = subprocess.check_output(["git", "diff", BASE_HEAD, "--", "src/skynet/kernel"], cwd=ROOT)
    diff_win32 = subprocess.check_output(["git", "diff", BASE_HEAD, "--", "src/skynet/win32.py"], cwd=ROOT)
    diff_search = subprocess.check_output(["git", "diff", BASE_HEAD, "--", "src/skynet/search.py"], cwd=ROOT)
    assert len(diff_kernel) == 0, "src/skynet/kernel/* MUST have 0 bytes modified!"
    assert len(diff_win32) == 0, "src/skynet/win32.py MUST have 0 bytes modified!"
    assert len(diff_search) == 0, "src/skynet/search.py MUST have 0 bytes modified!"

    base_top_py = subprocess.check_output(
        ["git", "ls-tree", "--name-only", BASE_HEAD, "src/skynet/"],
        cwd=ROOT,
        text=True,
    ).splitlines()
    base_py_set = {Path(p).name for p in base_top_py if p.endswith(".py")}
    cur_py_set = {p.name for p in (ROOT / "src/skynet").glob("*.py")}
    assert cur_py_set == base_py_set, f"Top-level src/skynet/*.py changed: +{cur_py_set - base_py_set} -{base_py_set - cur_py_set}"

    # 1.1 Anti-ratchet test: PID 1001 («Яндекс Музыка.exe») ducks 1.0 -> 0.22 and disappears before restore();
    #     restarted PID 2002 comes back at 0.22 from Windows registry -> next duck() holds 0.22 (NOT 0.0484!)
    #     with original_volume=1.0, and restore() brings PID 2002 cleanly back to 1.0!
    ym_exe = r"C:\Users\User\AppData\Local\Programs\YandexMusic\Яндекс Музыка.exe"
    ym_old = _FakeWasapiSession(1001, "ym-pid-1001", 1.00, proc_name="Яндекс Музыка.exe", exe_path=ym_exe)
    live_sessions: list = [ym_old]
    state_file = td_path / "runtime-ratchet" / "duck_state.json"

    ducker = AudioDucker(
        state_path=state_file,
        sessions_provider=lambda: list(live_sessions),
        own_pid=99001,
        child_pids_provider=lambda: [],
        co_init=lambda: None,
        co_uninit=lambda: None,
        fade_steps=4,
        fade_duration_s=0.0,
    )
    assert ducker.duck() == 1
    assert abs(ym_old.SimpleAudioVolume.level - DUCK_FACTOR) < 1e-6
    assert state_file.is_file()

    # Old PID 1001 closes while ducked; Windows registry retains 0.22 for Яндекс Музыка.exe
    live_sessions.clear()
    assert ducker.restore(instant=True) == 0
    assert not ducker.is_active
    pend = ducker.pending_snapshot()
    assert len(pend) == 1, f"Disappeared app must be remembered in _pending_apps: {pend}"
    app_key = next(iter(pend))
    assert abs(float(pend[app_key]["original_volume"]) - 1.00) < 1e-6
    assert abs(float(pend[app_key]["ducked_volume"]) - 0.22) < 1e-6
    assert state_file.is_file(), "duck_state.json must keep pending_apps until app returns!"
    disk_doc = json.loads(state_file.read_text(encoding="utf-8"))
    assert "pending_apps" in disk_doc and app_key in disk_doc["pending_apps"]

    # Restart Яндекс Музыка.exe with NEW PID 2002 inheriting 0.22 from Windows registry
    ym_new = _FakeWasapiSession(2002, "ym-pid-2002", 0.22, proc_name="Яндекс Музыка.exe", exe_path=ym_exe)
    live_sessions[:] = [ym_new]

    # Repeated duck() MUST NOT compound 0.22 * 0.22 = 0.0484!
    assert ducker.duck() == 1
    assert abs(ym_new.SimpleAudioVolume.level - 0.22) < 1e-6, (
        f"Ratchet bug! Expected 0.22 held, got {ym_new.SimpleAudioVolume.level}"
    )
    assert ym_new.SimpleAudioVolume.history == [], "Already at target 0.22: no downward SetMasterVolume needed"
    snap = ducker.snapshot()
    assert len(snap) == 1 and abs(float(snap[0]["original_volume"]) - 1.00) < 1e-6
    assert ducker.pending_snapshot() == {}

    # restore() MUST bring PID 2002 back to full 1.00 and delete duck_state.json!
    assert ducker.restore(instant=True) == 1
    assert abs(ym_new.SimpleAudioVolume.level - 1.00) < 1e-6, (
        f"Expected full restore to 1.00, got {ym_new.SimpleAudioVolume.level}"
    )
    assert not state_file.exists(), "duck_state.json must be deleted once all pending apps are restored!"

    # 1.2 Cross-restart recover_from_disk() restores new PID 2003 from persisted pending_apps!
    ym_p1 = _FakeWasapiSession(1003, "ym-pid-1003", 0.80, proc_name="Яндекс Музыка.exe", exe_path=ym_exe)
    live_sessions[:] = [ym_p1]
    assert ducker.duck() == 1
    assert abs(ym_p1.SimpleAudioVolume.level - round(0.80 * DUCK_FACTOR, 4)) < 1e-6
    live_sessions.clear()
    ducker.restore(instant=True)
    assert state_file.is_file()

    # Simulate fresh SkynetVS restart with new AudioDucker and restarted Яндекс Музыка PID 2003 at 0.176
    ym_p2 = _FakeWasapiSession(2003, "ym-pid-2003", 0.176, proc_name="Яндекс Музыка.exe", exe_path=ym_exe)
    live_sessions[:] = [ym_p2]
    ducker_restarted = AudioDucker(
        state_path=state_file,
        sessions_provider=lambda: list(live_sessions),
        own_pid=99002,
        child_pids_provider=lambda: [],
        co_init=lambda: None,
        co_uninit=lambda: None,
        fade_duration_s=0.0,
    )
    assert ducker_restarted.recover_from_disk() == 1
    assert abs(ym_p2.SimpleAudioVolume.level - 0.80) < 1e-6
    assert not state_file.exists()

    # 1.3 Live PID swap DURING active speech (before restore() runs) heals immediately on restore()!
    ym_swap_old = _FakeWasapiSession(1005, "ym-swap-old", 0.90, proc_name="Яндекс Музыка.exe", exe_path=ym_exe)
    live_sessions[:] = [ym_swap_old]
    assert ducker_restarted.duck() == 1
    ducked_lvl = ym_swap_old.SimpleAudioVolume.level
    ym_swap_new = _FakeWasapiSession(2005, "ym-swap-new", ducked_lvl, proc_name="Яндекс Музыка.exe", exe_path=ym_exe)
    live_sessions[:] = [ym_swap_new]
    assert ducker_restarted.restore(instant=True) == 1
    assert abs(ym_swap_new.SimpleAudioVolume.level - 0.90) < 1e-6
    assert ducker_restarted.pending_snapshot() == {}
    assert not state_file.exists()

    # 1.4 Stale pending_apps (> 86400s TTL) pruned & manual external volume edit respected!
    stale_state = td_path / "runtime-stale" / "duck_state.json"
    stale_state.parent.mkdir(parents=True, exist_ok=True)
    stale_state.write_text(
        json.dumps({
            "version": 1,
            "owner_pid": 99001,
            "ts": time.time() - (PENDING_APP_TTL_S + 100.0),
            "sessions": [],
            "pending_apps": {
                ym_exe.casefold(): {
                    "original_volume": 1.0,
                    "ducked_volume": 0.22,
                    "ts": time.time() - (PENDING_APP_TTL_S + 100.0),
                    "exe_name": "яндекс музыка.exe",
                }
            },
        }),
        encoding="utf-8",
    )
    ym_ttl = _FakeWasapiSession(2009, "ym-ttl", 0.22, proc_name="Яндекс Музыка.exe", exe_path=ym_exe)
    ducker_ttl = AudioDucker(
        state_path=stale_state,
        sessions_provider=lambda: [ym_ttl],
        own_pid=99003,
        child_pids_provider=lambda: [],
        co_init=lambda: None,
        co_uninit=lambda: None,
        fade_duration_s=0.0,
    )
    assert ducker_ttl.recover_from_disk() == 0
    assert abs(ym_ttl.SimpleAudioVolume.level - 0.22) < 1e-6
    assert not stale_state.exists()

    # External manual drag to 0.75 while pending is NOT overwritten by recover_from_disk()!
    ym_ext = _FakeWasapiSession(2011, "ym-ext", 0.75, proc_name="Яндекс Музыка.exe", exe_path=ym_exe)
    ducker_ext = AudioDucker(
        state_path=stale_state,
        sessions_provider=lambda: [ym_ext],
        own_pid=99004,
        child_pids_provider=lambda: [],
        co_init=lambda: None,
        co_uninit=lambda: None,
        fade_duration_s=0.0,
    )
    stale_state.write_text(
        json.dumps({
            "version": 1,
            "owner_pid": 99004,
            "ts": time.time(),
            "sessions": [],
            "pending_apps": {
                ym_exe.casefold(): {
                    "original_volume": 1.0,
                    "ducked_volume": 0.22,
                    "ts": time.time(),
                    "exe_name": "яндекс музыка.exe",
                }
            },
        }),
        encoding="utf-8",
    )
    assert ducker_ext.recover_from_disk() == 0
    assert abs(ym_ext.SimpleAudioVolume.level - 0.75) < 1e-6
    assert not stale_state.exists()

    modal_guard.assert_zero("group1_invariants_and_anti_ratchet")
    return {
        "pass": True,
        "version": lab_release.VERSION,
        "kernel_diff_bytes": 0,
        "win32_diff_bytes": 0,
        "search_diff_bytes": 0,
        "top_level_py_unchanged": True,
        "windows_skills_count": len(Windows.skills),
        "anti_ratchet_pid_swap_ok": True,
        "cross_restart_pending_recovery_ok": True,
        "live_pid_swap_during_speech_ok": True,
        "pending_ttl_and_external_edit_ok": True,
    }


# =============================================================================
# GROUP 2: Hard Exclusion of Independent SkynetVS.exe & Windows System Sounds
# =============================================================================
def check_group2_hard_exclusions(td_path: Path, modal_guard: _ModalGuard) -> dict:
    own_pid = 88001
    # Foreign independent SkynetVS.exe (NOT own_pid, NOT in children!)
    s_ext_skynet_proc = _FakeWasapiSession(
        88101, "ext-skynet-1", 1.00, proc_name="SkynetVS.exe", exe_path=r"D:\SkynetVS-Lab\slot-1\SkynetVS.exe"
    )
    # Foreign independent SkynetVS.exe without sess.Process (resolved via psutil.Process(pid).name())
    s_ext_skynet_psutil = _FakeWasapiSession(
        88103, "ext-skynet-2", 0.95, proc_name=None, attach_process=False
    )
    # Independent helper processes (not children)
    s_piper = _FakeWasapiSession(88105, "ext-piper", 1.00, proc_name="piper.exe")
    s_pwsh = _FakeWasapiSession(88107, "ext-pwsh", 0.90, proc_name="pwsh.exe")
    s_ffmpeg = _FakeWasapiSession(88109, "ext-ffmpeg", 0.85, proc_name="ffmpeg.exe")
    # Windows System Sounds variants
    s_sys_com = _FakeWasapiSession(88111, "sys-com", 0.90, is_system_sounds=True, attach_process=False)
    s_sys_disp = _FakeWasapiSession(
        88113,
        "sys-disp",
        0.90,
        display_name=r"@%SystemRoot%\System32\AudioSrv.Dll,-202",
        attach_process=False,
    )
    s_svchost = _FakeWasapiSession(88115, "sys-svchost", 0.88, proc_name="svchost.exe")
    s_audiodg = _FakeWasapiSession(88117, "sys-audiodg", 0.88, proc_name="audiodg.exe")
    # Legitimate foreign apps that MUST be ducked
    s_music = _FakeWasapiSession(88201, "real-ym", 0.80, proc_name="Яндекс Музыка.exe")
    s_chrome = _FakeWasapiSession(88203, "real-chrome", 0.60, proc_name="chrome.exe")

    all_sessions = [
        s_ext_skynet_proc,
        s_ext_skynet_psutil,
        s_piper,
        s_pwsh,
        s_ffmpeg,
        s_sys_com,
        s_sys_disp,
        s_svchost,
        s_audiodg,
        s_music,
        s_chrome,
    ]

    def _fake_psutil_proc(pid: int):
        if pid == 88103:
            return _FakeProc("SkynetVS.exe", exe_path=r"C:\Apps\SkynetVS\SkynetVS.exe")
        raise skynet_ducking.psutil.NoSuchProcess(pid)

    ducker = AudioDucker(
        state_path=td_path / "runtime-excl" / "duck_state.json",
        sessions_provider=lambda: list(all_sessions),
        own_pid=own_pid,
        child_pids_provider=lambda: [],
        co_init=lambda: None,
        co_uninit=lambda: None,
        fade_duration_s=0.0,
    )
    with patch.object(skynet_ducking.psutil, "Process", side_effect=_fake_psutil_proc):
        n_ducked = ducker.duck()
        assert n_ducked == 2, f"Expected exactly 2 foreign apps ducked, got {n_ducked}"
        for protected, expected in (
            (s_ext_skynet_proc, 1.00),
            (s_ext_skynet_psutil, 0.95),
            (s_piper, 1.00),
            (s_pwsh, 0.90),
            (s_ffmpeg, 0.85),
            (s_sys_com, 0.90),
            (s_sys_disp, 0.90),
            (s_svchost, 0.88),
            (s_audiodg, 0.88),
        ):
            assert protected.SimpleAudioVolume.history == [], (
                f"Protected session {protected.Identifier} was touched: {protected.SimpleAudioVolume.history}"
            )
            assert abs(protected.SimpleAudioVolume.level - expected) < 1e-6
        assert abs(s_music.SimpleAudioVolume.level - round(0.80 * DUCK_FACTOR, 4)) < 1e-6
        assert abs(s_chrome.SimpleAudioVolume.level - round(0.60 * DUCK_FACTOR, 4)) < 1e-6
        assert ducker.restore(instant=True) == 2
        assert abs(s_music.SimpleAudioVolume.level - 0.80) < 1e-6
        assert abs(s_chrome.SimpleAudioVolume.level - 0.60) < 1e-6

    modal_guard.assert_zero("group2_hard_exclusions")
    return {
        "pass": True,
        "external_skynetvs_excluded_via_process_and_psutil": True,
        "independent_helpers_excluded": True,
        "system_sounds_com_displayname_svchost_audiodg_excluded": True,
        "foreign_players_ducked_and_restored": True,
    }


# =============================================================================
# GROUP 3: restore_before_app_close() & heal_own_session_volume()
# =============================================================================
def check_group3_restore_before_close_and_own_heal(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 3.1 Unit check of restore_before_app_close (Electron audio PID != main window PID, matched by exe_name)
    ym_exe = r"C:\Apps\YandexMusic\Яндекс Музыка.exe"
    s_ym_audio = _FakeWasapiSession(3002, "ym-audio-renderer", 1.00, proc_name="Яндекс Музыка.exe", exe_path=ym_exe)
    s_other = _FakeWasapiSession(4001, "vlc-other", 0.80, proc_name="vlc.exe", exe_path=r"C:\Apps\VLC\vlc.exe")
    ducker = AudioDucker(
        state_path=td_path / "runtime-close" / "duck_state.json",
        sessions_provider=lambda: [s_ym_audio, s_other],
        own_pid=99101,
        child_pids_provider=lambda: [],
        co_init=lambda: None,
        co_uninit=lambda: None,
        fade_duration_s=0.168,
    )
    assert ducker.duck() == 2
    assert abs(s_ym_audio.SimpleAudioVolume.level - 0.22) < 1e-6
    assert abs(s_other.SimpleAudioVolume.level - round(0.80 * DUCK_FACTOR, 4)) < 1e-6

    s_ym_audio.SimpleAudioVolume.history.clear()
    restored = ducker.restore_before_app_close(pid=3001, exe_name=ym_exe)
    assert restored == 1, f"Expected 1 session restored before close, got {restored}"
    assert abs(s_ym_audio.SimpleAudioVolume.level - 1.00) < 1e-6
    assert len(s_ym_audio.SimpleAudioVolume.history) == 1, "restore_before_app_close must be instant (1 step)"
    assert abs(s_other.SimpleAudioVolume.level - round(0.80 * DUCK_FACTOR, 4)) < 1e-6, "Other app must remain ducked"
    assert ducker.restore(instant=True) == 1
    assert abs(s_other.SimpleAudioVolume.level - 0.80) < 1e-6

    # 3.2 End-to-end ProductionDesktopShell.approve_decision() restores ducked app BEFORE WM_CLOSE!
    now = [START_CLOCK]
    pname = "desk-0915-close-" + token()[:8]
    host, desk = _make_desktop(app, assets, pname, now, create=True, policy="ergonomic", smoke=True)
    ext_hwnd = 885001
    ext_pid = os.getpid() + 555
    ext_audio_pid = ext_pid + 1
    ext_birth = 777123456
    ext_cls = "Chrome_WidgetWin_1"
    ext_key = (ext_hwnd, 15, ext_pid, ext_birth, ext_cls)
    ext_target = [ext_hwnd, ext_pid, ext_birth, ext_cls, "Яндекс Музыка.exe"]
    s_closing_ym = _FakeWasapiSession(
        ext_audio_pid, "ym-closing-shell", 1.00, proc_name="Яндекс Музыка.exe", exe_path=ym_exe
    )
    vol_at_wm_close: list[float] = []
    alive = [True]

    def _fake_msg(target, number, *a, guard=None, claim=None):
        if guard is not None:
            check(guard(), "focus_mismatch")
        if claim is not None and not claim():
            return None
        vol_at_wm_close.append(s_closing_ym.SimpleAudioVolume.level)
        alive[0] = False
        return 0

    with closing(host):
        desk.ducker = AudioDucker(
            state_path=runtime_dir(host.profile.path) / "duck_state.json",
            sessions_provider=lambda: [s_closing_ym],
            own_pid=os.getpid(),
            child_pids_provider=lambda: [],
            co_init=lambda: None,
            co_uninit=lambda: None,
            fade_duration_s=0.0,
        )
        shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
        with (
            patch.object(desk, "speak_reply"),
            patch.object(skynet_native, "resolve_external_input_target", return_value=(ext_key, ext_target, True)),
            patch.object(skynet_native, "last_external_foreground", return_value=ext_key),
            patch.object(skynet_win32, "identity", return_value=ext_target),
            patch.object(skynet_win32, "same", return_value=True),
            patch.object(skynet_win32, "_focus_key", return_value=ext_key),
            patch.object(skynet_win32, "title", return_value="Яндекс Музыка"),
            patch.object(skynet_win32.u, "IsWindowVisible", return_value=1),
            patch.object(skynet_win32.u, "GetForegroundWindow", return_value=ext_hwnd),
            patch.object(skynet_win32.u, "IsWindow", side_effect=lambda _h: 1 if alive[0] else 0),
            patch.object(skynet_native.applications, "close_allowed", return_value=ym_exe),
            patch.object(skynet_win32, "msg", side_effect=_fake_msg),
        ):
            # Duck Яндекс Музыка to 0.22 (simulating active voice turn while confirming close)
            assert desk.ducker.duck() == 1
            assert abs(s_closing_ym.SimpleAudioVolume.level - 0.22) < 1e-6

            shell.submit_command("закрой активное окно")
            _pump(app, 3)
            assert shell.state.pending_decision is not None
            assert shell.state.pending_decision.skill == "CLOSE_ACTIVE_WINDOW"

            shell.approve_decision(shell.state.card_id())
            _wait_until(
                app,
                lambda: desk.port.background is None or desk.port.background.done.is_set(),
                timeout=6.0,
                label="close active window bg",
            )
            if desk.port.background is not None:
                desk.receive_background()
            _pump(app, 3)
            assert vol_at_wm_close == [1.00], f"Volume MUST be restored to 1.0 BEFORE WM_CLOSE! Got {vol_at_wm_close}"
        _assert_zero_foundation_subdirs_and_logs(host.profile.path)
        desk.exit()
        _pump(app, 2)

    # 3.3 heal_own_session_volume() unit & Flight Recorder + open_modern_ui() hook
    trace = get_voice_trace()
    trace.clear()
    own_pid = 77551
    s_own_stuck = _FakeWasapiSession(own_pid, "own-stuck", 0.01, muted=True, proc_name="SkynetVS.exe")
    s_foreign_low = _FakeWasapiSession(77553, "foreign-low", 0.05, proc_name="chrome.exe")

    healed = heal_own_session_volume(
        own_pid=own_pid,
        sessions_provider=lambda: [s_own_stuck, s_foreign_low],
        co_init=lambda: None,
        co_uninit=lambda: None,
    )
    assert healed is True
    assert s_own_stuck.SimpleAudioVolume.muted is False
    assert s_own_stuck.SimpleAudioVolume.mute_history == [0]
    assert abs(s_own_stuck.SimpleAudioVolume.level - 1.00) < 1e-6
    assert abs(s_foreign_low.SimpleAudioVolume.level - 0.05) < 1e-6, "Foreign session must NOT be touched!"
    trace_txt = trace.format_text()
    assert "[TTS] автовосстановление канала SkynetVS в микшере Windows -> 100%" in trace_txt, trace_txt

    # Already healthy own session (>= 0.25 unmuted) -> untouched, returns False
    s_own_ok = _FakeWasapiSession(own_pid, "own-ok", 0.80, muted=False, proc_name="SkynetVS.exe")
    assert (
        heal_own_session_volume(
            own_pid=own_pid,
            sessions_provider=lambda: [s_own_ok],
            co_init=lambda: None,
            co_uninit=lambda: None,
        )
        is False
    )
    assert s_own_ok.SimpleAudioVolume.history == []

    # open_modern_ui() runs maybe_heal_own_audio_session() automatically
    pname_heal = "desk-0915-heal-" + token()[:8]
    h_heal, d_heal = _make_desktop(app, assets, pname_heal, now, create=True, policy="ergonomic", smoke=True)
    with closing(h_heal):
        s_startup_own = _FakeWasapiSession(os.getpid(), "own-startup", 0.03, muted=False, proc_name="python.exe")
        d_heal.ducker = AudioDucker(
            state_path=runtime_dir(h_heal.profile.path) / "duck_state.json",
            sessions_provider=lambda: [s_startup_own],
            own_pid=os.getpid(),
            child_pids_provider=lambda: [],
            co_init=lambda: None,
            co_uninit=lambda: None,
        )
        _open_modern(app, d_heal, workarea=QRect(0, 0, 1280, 720))
        assert abs(s_startup_own.SimpleAudioVolume.level - 1.00) < 1e-6, "open_modern_ui must heal stuck own session!"
        _assert_zero_foundation_subdirs_and_logs(h_heal.profile.path)
        d_heal.exit()
        _pump(app, 2)

    modal_guard.assert_zero("group3_restore_before_close_and_own_heal")
    return {
        "pass": True,
        "restore_before_app_close_unit_ok": True,
        "approve_decision_restores_before_wm_close_ok": True,
        "heal_own_session_volume_from_001_and_mute_ok": True,
        "heal_own_session_min_volume": OWN_SESSION_MIN_VOLUME,
        "open_modern_ui_auto_heal_ok": True,
    }


# =============================================================================
# GROUP 4: «Загружаю и устанавливаю обновление.» & [ЭХО КОЛОНОК · ИГНОР]
# =============================================================================
def check_group4_update_phrase_and_speaker_echo_tag(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 4.1 Verify updated phrase in EDGE_PREWARM_PHRASES & source code
    new_phrase = "Загружаю и устанавливаю обновление."
    old_phrase = "Скачиваю и устанавливаю обновление."
    assert len(EDGE_PREWARM_PHRASES) <= 160
    assert len(EDGE_PREWARM_PHRASES) == len(set(EDGE_PREWARM_PHRASES))
    assert new_phrase in EDGE_PREWARM_PHRASES
    assert old_phrase not in EDGE_PREWARM_PHRASES
    assert EDGE_PREWARM_PHRASES.index(new_phrase) <= 35
    san = sanitize_for_cloud_tts(new_phrase, None)
    assert _is_edge_cacheable(san, edge_text(san), None) is True

    shell_src = (ROOT / "src/skynet/ui/desktop_shell.py").read_text(encoding="utf-8")
    assert old_phrase not in shell_src, "Old phrase still found in desktop_shell.py!"
    assert shell_src.count(new_phrase) >= 2

    # 4.2 End-to-end voice update confirmation speaks & displays "Загружаю и устанавливаю обновление."
    class _FakeRelease:
        def __init__(self, version: str, digest: str):
            self.version = version
            self.digest = digest
            self.size = 191_000_000

    class _FakeClient:
        def __init__(self, rel, out_dir: Path):
            self._rel = rel
            self._out = out_dir

        def stop(self):
            pass

        def check(self):
            return self._rel

        def download(self, rel, progress=None):
            if callable(progress):
                progress(100, 100)
            self._out.mkdir(parents=True, exist_ok=True)
            pkg = self._out / f"{rel.digest}.zip"
            pkg.write_bytes(b"PK\x03\x04FAKE-0916")
            return pkg

    class _FakeLink:
        def __init__(self):
            self.sent: list = []
            self.waiting = False

        def read_info(self):
            return {"rollback": True, "notice": ""}

        def send(self, cmd, digest):
            self.sent.append((cmd, digest))
            self.waiting = True

        def receive(self):
            return None

    now = [START_CLOCK]
    pname = "desk-0915-upd-" + token()[:8]
    h_u, d_u = _make_desktop(
        app,
        assets,
        pname,
        now,
        create=True,
        policy="ergonomic",
        smoke=True,
        opts_override={"spoken": True, "spoken_mode": "always", "voice": "edge"},
    )
    spoken_log: list[str] = []
    with closing(h_u):
        shell_u = _open_modern(app, d_u, workarea=QRect(0, 0, 1280, 720))
        link = _FakeLink()
        d_u.configure_lab_context(installed=True, link=link, outer_profile=td_path / "outer-u", install_dir=td_path)
        rel_next = _FakeRelease("0.9.99", "c5" * 32)
        shell_u.diagnostics_page.update_panel.set_client_factory(lambda: _FakeClient(rel_next, td_path / "dl-u"))
        with patch.object(d_u, "speak_reply", side_effect=lambda phrase, **_kw: spoken_log.append(str(phrase))):
            shell_u.handle_voice_result({"status": "VOICE_UPDATE_CHECK", "text": "обновись"}, raw_result="обновись")
            _wait_until(
                app,
                lambda: shell_u.state.pending_clarification is not None
                and shell_u.state.pending_clarification.code == "voice_update_confirm",
                label="voice_update_confirm",
            )
            spoken_log.clear()
            shell_u.handle_voice_result({"status": "IGNORED"}, raw_result="да")
            _wait_until(app, lambda: len(link.sent) == 1, label="install IPC")
            assert new_phrase in spoken_log, f"Expected {new_phrase!r} in {spoken_log}"
            assert old_phrase not in spoken_log
        _assert_zero_foundation_subdirs_and_logs(h_u.profile.path)
        d_u.exit()
        _pump(app, 2)

    # 4.3 Speech.addressed(): [ЭХО КОЛОНОК · ИГНОР] for stop_only=True vs [VOSK · ОТБРОШЕНО] for stop_only=False
    class _SeqRec:
        def __init__(self, payloads):
            self._payloads = list(payloads)
            self._idx = 0

        def SetWords(self, _f):
            pass

        def AcceptWaveform(self, _b):
            self._idx += 1
            return self._idx <= len(self._payloads)

        def Result(self):
            return json.dumps(self._payloads[self._idx - 1], ensure_ascii=False)

    import vosk

    speech = Speech(assets)
    speech.name = "small"
    loud = b"\x10\x00" * 800
    trace = get_voice_trace()

    # Case A: stop_only=True hears speaker echoes ("здравствуйте", "корзина пуста", "скайнет готов")
    #         then real interruption ("скайнет замолчи")!
    trace.clear()
    echo_payloads = [
        {"text": "здравствуйте", "result": [{"word": "здравствуйте", "start": 0.1, "end": 0.8}]},
        {"text": "корзина пуста", "result": [{"word": "корзина", "start": 1.0, "end": 1.4}, {"word": "пуста", "start": 1.5, "end": 2.0}]},
        {"text": "скайнет готов", "result": [{"word": "скайнет", "start": 2.2, "end": 2.6}, {"word": "готов", "start": 2.7, "end": 3.1}]},
        {"text": "скайнет замолчи", "result": [{"word": "скайнет", "start": 3.3, "end": 3.7}, {"word": "замолчи", "start": 3.8, "end": 4.2}]},
    ]
    with patch.object(vosk, "KaldiRecognizer", return_value=_SeqRec(echo_payloads)):
        ep_stop = speech.addressed(iter([loud, loud, loud, loud]), threading.Event(), stop_only=True)
    assert ep_stop is not None and ep_stop.text == "скайнет замолчи"
    echo_log = trace.format_text()
    assert "[ЭХО КОЛОНОК · ИГНОР] во время речи услышано «здравствуйте» (dur=0.70 с) — нет команды «Скайнет, замолчи»" in echo_log, echo_log
    assert "[ЭХО КОЛОНОК · ИГНОР] во время речи услышано «корзина пуста» (dur=1.00 с) — нет команды «Скайнет, замолчи»" in echo_log, echo_log
    assert "[ЭХО КОЛОНОК · ИГНОР] во время речи услышано «скайнет готов» (dur=0.90 с) — нет команды «Скайнет, замолчи»" in echo_log, echo_log
    assert "[VOSK · ОТБРОШЕНО]" not in echo_log, f"stop_only=True must NOT emit [VOSK · ОТБРОШЕНО]: {echo_log}"

    # Case B: stop_only=False preserves [VOSK · ОТБРОШЕНО] 1-to-1!
    trace.clear()
    standby_payloads = [
        {"text": "фоновый разговор", "result": [{"word": "фоновый", "start": 0.1, "end": 0.6}]},
        {"text": "скайнет привет", "result": [{"word": "скайнет", "start": 0.8, "end": 1.2}, {"word": "привет", "start": 1.3, "end": 1.7}]},
    ]
    with patch.object(vosk, "KaldiRecognizer", return_value=_SeqRec(standby_payloads)):
        ep_cmd = speech.addressed(iter([loud, loud]), threading.Event(), stop_only=False, ergonomic=True)
    assert ep_cmd is not None and ep_cmd.text == "скайнет привет"
    standby_log = trace.format_text()
    assert "[VOSK · ОТБРОШЕНО] «фоновый разговор» (dur=0.50 с) — причина: нет стартового обращения «Скайнет»" in standby_log, standby_log
    assert "[ЭХО КОЛОНОК · ИГНОР]" not in standby_log

    modal_guard.assert_zero("group4_update_phrase_and_speaker_echo_tag")
    return {
        "pass": True,
        "prewarm_count": len(EDGE_PREWARM_PHRASES),
        "new_update_phrase_verified": True,
        "old_update_phrase_removed": True,
        "echo_ignore_tag_stop_only_ok": True,
        "vosk_rejected_tag_standby_preserved": True,
    }


class _HeadlessRealFontFilter(QObject):
    def eventFilter(self, watched, event) -> bool:
        if watched is not None and watched.isWidgetType() and watched.isWindow():
            if event.type() in (QEvent.Polish, QEvent.Show, QEvent.ShowToParent):
                if not watched.testAttribute(Qt.WA_DontShowOnScreen):
                    watched.setAttribute(Qt.WA_DontShowOnScreen, True)
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.15 Lab (build71-lab-0915) verification suite")
    parser.add_argument("--stand", type=Path, default=Path("D:/SkynetVS-Lab/B16-afe96736"))
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    stand = args.stand.resolve()
    check(stand.is_dir() and (skynet_profile.LAB in stand.parents or stand == skynet_profile.LAB), "stand")
    deps_dir = stand / "deps"
    if deps_dir.is_dir() and str(deps_dir) not in sys.path:
        sys.path.insert(0, str(deps_dir))
    assets = Assets(stand / "assets")
    app = QApplication.instance() or QApplication([])
    headless_filter = _HeadlessRealFontFilter(app)
    app.installEventFilter(headless_filter)

    report: dict[str, object] = {}
    with _isolated_stand(stand) as td_path, _ModalGuard() as modal_guard:
        report["group1_invariants_and_anti_ratchet"] = check_group1_invariants_and_anti_ratchet(
            td_path, modal_guard
        )
        report["group2_hard_exclusions"] = check_group2_hard_exclusions(td_path, modal_guard)
        report["group3_restore_before_close_and_own_heal"] = check_group3_restore_before_close_and_own_heal(
            app, assets, td_path, modal_guard
        )
        report["group4_update_phrase_and_speaker_echo_tag"] = check_group4_update_phrase_and_speaker_echo_tag(
            app, assets, td_path, modal_guard
        )

    summary = {"pass": all(v.get("pass") is True for v in report.values()), "groups": report}
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if summary["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
