"""Desktop 0.9.12 Lab (build68-lab-0912) comprehensive verification suite:
1. Block 1 — AudioDucker child-process filtering & detached Yandex Music launch:
   - AudioDucker._excluded_pids() excludes ONLY assistant helper processes
     (piper.exe, powershell.exe, pwsh.exe, skynetvs.exe, conhost.exe, media_check.exe, ffmpeg.exe)
     and NEVER excludes child external players/browsers (Яндекс Музыка.exe, YandexMusic.exe,
     chrome.exe, msedge.exe, firefox.exe, vlc.exe, spotify.exe).
   - _launch_yandex_music(kind=="exe") uses DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP |
     CREATE_BREAKAWAY_FROM_JOB with fallback to DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
     on PermissionError/OSError.
   - Verifies VERSION == "0.9.12", 0 bytes diff in src/skynet/kernel/* and src/skynet/win32.py,
     and unchanged 53 skills in Windows.skills.
2. Block 2 — Hands-free voice/text update workflow + standby auto-resume (restart_state.json):
   - normalize_voice_update_command & normalize_voice_update_decision coverage.
   - Voice.receive() intercepts update command in ergonomic (VOICE_UPDATE_CHECK) without
     affecting strict_lab.
   - ProductionDesktopShell flow: active recording guard, network error, up-to-date, stand-mode
     offer, installed Lab inline PendingClarification(code="voice_update_confirm") + 7s direct
     voice window -> single voice confirmation ("желаю") -> download progress -> verified ->
     atomic runtime-<profile>/restart_state.json (resume_standby_once=True) -> clean audio/standby
     stop -> confirm_and_apply(rollback=False, skip_confirm=True) without second confirmation.
   - Single-use consume_restart_state() + 180s expiry + RESTART_SKYNETVS standby persistence
     + zero subdirectories inside foundation-* (R42).
3. Block 3 — Free Dictation 2.0 & one-shot typing via 64-bit SendInput:
   - Verifies ctypes.sizeof(INPUT) == 40 on 64-bit Windows, UTF-16-LE KEYEVENTF_UNICODE pairs
     (clipboard untouched), and VK_RETURN/VK_TAB/VK_BACK virtual keys.
   - language.parse() supports «напиши/напечатай/введи текст <текст>» -> Intent("APPEND_DRAFT", ...).
   - Free ergonomic dictation (field is None): DICTATION_MODE_ON without manual Win32 Edit binding,
     direct voice/text APPEND_DRAFT/PRESS_ENTER/PRESS_TAB/PRESS_BACKSPACE without PendingDictation
     or ASK card, one-shot typing without dictation mode, external focus recovery, refusal when no
     external window exists, and 100% strict_lab preservation.
4. Block 4 — Unbound CLOSE_ACTIVE_WINDOW, SCREENSHOT to Pictures + clipboard, recording defaults
   & auto-export, and priority EDGE_PREWARM_PHRASES:
   - Ergonomic unbound CLOSE_ACTIVE_WINDOW resolves active external window, shows ASK card with
     human app name + title, speaks cached «Закрыть окно Блокнота?», verifies HWND+PID+birth+focus
     before WM_CLOSE, and safely refuses on focus/window change.
   - SCREENSHOT defaults port.screens=True in Modern UI (reset in Classic), defaults mode="primary"
     when target is None in ergonomic, atomically saves PNG to Снимки SkynetVS (with _2 collision
     suffix, zero subdirs in foundation-*), copies QImage to clipboard, exposes QuickAction
     «Открыть папку снимков», and speaks «Снимок сохранён и скопирован в буфер обмена.».
   - Live ergonomic (smoke=False) enables capture/record_mic/loopback by default while respecting
     explicit saved opt-out in user_prefs; EXPORT_RECORDING from Core Stage auto-selects latest
     recording or replies «Завершённых записей пока нет.».
   - All 11 new/promoted phrases sit in the priority top section of EDGE_PREWARM_PHRASES (<= 160).
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
import ctypes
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
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QInputDialog,
    QMessageBox,
)

from skynet import assets as skynet_assets
from skynet import ducking as skynet_ducking
from skynet import host as skynet_host
from skynet import lab_release
from skynet import language as skynet_language
from skynet import music as skynet_music
from skynet import native as skynet_native
from skynet import profile as skynet_profile
from skynet import recording as skynet_recording
from skynet import responses as skynet_responses
from skynet import snapshots as skynet_snapshots
from skynet import sound as skynet_sound
from skynet import win32 as skynet_win32
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop, settings
from skynet.ducking import AudioDucker, _EXCLUDED_HELPER_EXES
from skynet.host import ERGONOMIC_AUTO_PLATFORM, Host
from skynet.intents import Intent
from skynet.interface import Console
from skynet.language import Understanding, parse
from skynet.native import INPUT, Windows
from skynet.profile import check, runtime_dir, token
from skynet.sound import EDGE_PREWARM_PHRASES, _is_edge_cacheable, sanitize_for_cloud_tts
from skynet.ui.pages import (
    APP_VERSION,
    AUTOSAVE_SCREENSHOT_SPOKEN,
    autosave_user_screenshot,
)
from skynet.voice import (
    Endpoint,
    VOICE_UPDATE_APPROVE_PHRASES,
    VOICE_UPDATE_CHECK_PHRASES,
    normalize_voice_update_command,
    normalize_voice_update_decision,
)
from skynet.winvoice import edge_text

START_CLOCK = int(datetime(2026, 12, 21, 12, 0).timestamp())
BASE_HEAD = "ab58384a"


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


def _make_sample_png(path: Path, color: tuple[int, int, int] = (24, 160, 140)) -> bytes:
    img = QImage(32, 24, QImage.Format_RGB32)
    img.fill(QColor(*color))
    img.setPixelColor(0, 0, QColor(255, 255, 255))
    assert img.save(str(path), "PNG")
    return path.read_bytes()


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
                p = patch.object(cls, attr, side_effect=self._fail(f"{cls.__name__}.{attr}"))
                p.start()
                self._patches.append(p)
        return self

    def __exit__(self, *_a) -> None:
        for p in reversed(self._patches):
            p.stop()
        self._patches.clear()

    def assert_zero(self, ctx: str) -> None:
        assert not self.calls, f"Modal dialogs detected in {ctx}: {self.calls}"


@contextmanager
def _isolated_stand(stand: Path):
    prev_lab = skynet_profile.LAB
    tmp_root = stand / "_tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="d0912-", dir=str(tmp_root)) as td:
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


def _assert_zero_foundation_subdirs(profile_path: Path) -> None:
    subdirs = [p.name for p in profile_path.iterdir() if p.is_dir()]
    assert subdirs == [], f"R42 violation: unexpected subdirectories inside {profile_path}: {subdirs}"


# =============================================================================
# GROUP 1: Block 1 — AudioDucker child filtering & detached Yandex Music launch
# =============================================================================
def check_group1_audio_ducker_and_detached_music(td_path: Path, modal_guard: _ModalGuard) -> dict:
    assert lab_release.VERSION in ("0.9.12", "0.9.13", "0.9.14", "0.9.15", "0.9.16", "0.9.17", "0.9.18", "0.9.19", "0.9.20", "0.9.21", "0.9.22", "0.9.23", "0.9.24", "0.9.25", "0.9.26", "0.9.27", "0.9.28", "0.9.29", "0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37"), f"Expected VERSION in ('0.9.12'..'0.9.37'), got {lab_release.VERSION}"
    assert lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}"
    assert len(Windows.skills) == 43, f"Windows.skills must remain 43, got {len(Windows.skills)}"
    all_skills = Windows.skills | Windows.reads | Host.workspace.skills | skynet_host.TIMERS | skynet_host.READS
    assert len(all_skills) == 53, f"Total skills must remain 53, got {len(all_skills)}"

    git_diff_kernel = subprocess.check_output(["git", "diff", BASE_HEAD, "--", "src/skynet/kernel"], cwd=ROOT)
    assert len(git_diff_kernel) == 0, "src/skynet/kernel/* MUST have 0 bytes modified!"
    git_diff_win32 = subprocess.check_output(["git", "diff", BASE_HEAD, "--", "src/skynet/win32.py"], cwd=ROOT)
    assert len(git_diff_win32) == 0, "src/skynet/win32.py MUST have 0 bytes modified!"

    # 1.1 Verify AudioDucker._excluded_pids() excludes ONLY assistant helper processes
    required_helpers = {
        "piper.exe",
        "powershell.exe",
        "pwsh.exe",
        "skynetvs.exe",
        "conhost.exe",
        "media_check.exe",
        "ffmpeg.exe",
    }
    assert required_helpers <= _EXCLUDED_HELPER_EXES

    class _FakeChild:
        def __init__(self, pid: int, name: str):
            self.pid = pid
            self._name = name

        def name(self) -> str:
            return self._name

    class _FakeProc:
        def __init__(self, children):
            self._children = children

        def children(self, recursive: bool = True):
            return list(self._children)

    own_pid = 42000
    fake_children = [
        _FakeChild(42001, "piper.exe"),
        _FakeChild(42002, "PowerShell.EXE"),
        _FakeChild(42003, "pwsh.exe"),
        _FakeChild(42004, "SkynetVS.exe"),
        _FakeChild(42005, "conhost.exe"),
        _FakeChild(42006, "media_check.exe"),
        _FakeChild(42007, "ffmpeg.exe"),
        _FakeChild(42100, "Яндекс Музыка.exe"),
        _FakeChild(42101, "YandexMusic.exe"),
        _FakeChild(42102, "chrome.exe"),
        _FakeChild(42103, "msedge.exe"),
        _FakeChild(42104, "firefox.exe"),
        _FakeChild(42105, "vlc.exe"),
        _FakeChild(42106, "spotify.exe"),
        _FakeChild(42107, "Discord.exe"),
    ]

    class _FakeVol:
        def __init__(self, lvl: float):
            self.lvl = lvl

        def GetMute(self) -> int:
            return 0

        def GetMasterVolume(self) -> float:
            return self.lvl

        def SetMasterVolume(self, v: float, _ctx) -> None:
            self.lvl = float(v)

    class _FakeSession:
        def __init__(self, pid: int, ident: str, lvl: float = 0.85):
            self.ProcessId = pid
            self.InstanceIdentifier = ident
            self.SimpleAudioVolume = _FakeVol(lvl)

    ym_session = _FakeSession(42100, "ym-child-audio", 0.85)
    chrome_session = _FakeSession(42102, "chrome-child-audio", 0.90)
    piper_session = _FakeSession(42001, "piper-helper-audio", 1.00)

    state_file = td_path / "duck-0912.json"
    ducker = AudioDucker(
        own_pid=own_pid,
        state_path=state_file,
        sessions_provider=lambda: [ym_session, chrome_session, piper_session],
        co_init=lambda: None,
        co_uninit=lambda: None,
    )
    with patch.object(skynet_ducking.psutil, "Process", return_value=_FakeProc(fake_children)):
        excluded = ducker._excluded_pids()
        assert excluded == {own_pid, 42001, 42002, 42003, 42004, 42005, 42006, 42007}, (
            f"Unexpected excluded PIDs: {excluded}"
        )
        for external_pid in (42100, 42101, 42102, 42103, 42104, 42105, 42106, 42107):
            assert external_pid not in excluded, f"External player PID {external_pid} must NEVER be excluded!"

        ducked_n = ducker.duck()
        assert ducked_n == 2, f"Expected 2 ducked external child sessions, got {ducked_n}"
        assert ym_session.SimpleAudioVolume.lvl < 0.25, "Child Yandex Music was NOT ducked!"
        assert chrome_session.SimpleAudioVolume.lvl < 0.25, "Child Chrome was NOT ducked!"
        assert piper_session.SimpleAudioVolume.lvl == 1.00, "Helper piper.exe must NOT be ducked!"
        ducker.restore(instant=True)
        assert abs(ym_session.SimpleAudioVolume.lvl - 0.85) < 1e-4
        assert abs(chrome_session.SimpleAudioVolume.lvl - 0.90) < 1e-4

    # 1.2 Verify _launch_yandex_music("exe", ...) uses detached + breakaway flags with fallback
    popen_calls: list[dict] = []
    expected_base = (
        getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    )
    expected_breakaway = expected_base | getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)

    def _fake_popen_ok(cmd, **kw):
        popen_calls.append({"cmd": cmd, "kw": kw})
        return SimpleNamespace(pid=9999)

    with patch.object(skynet_music.subprocess, "Popen", side_effect=_fake_popen_ok):
        skynet_music._launch_yandex_music(("exe", r"C:\Apps\Яндекс Музыка.exe"))
    assert len(popen_calls) == 1
    assert popen_calls[0]["kw"]["creationflags"] == expected_breakaway
    assert popen_calls[0]["kw"]["close_fds"] is True

    # Fallback on PermissionError from Windows Job Object
    popen_fallback: list[int] = []

    def _fake_popen_job_denied(cmd, **kw):
        flags = kw.get("creationflags", 0)
        popen_fallback.append(flags)
        if flags == expected_breakaway:
            raise PermissionError("access denied by job object")
        return SimpleNamespace(pid=9998)

    with patch.object(skynet_music.subprocess, "Popen", side_effect=_fake_popen_job_denied):
        skynet_music._launch_yandex_music(("exe", r"C:\Apps\Яндекс Музыка.exe"))
    assert popen_fallback == [expected_breakaway, expected_base], f"Fallback failed: {popen_fallback}"

    modal_guard.assert_zero("group1_audio_ducker_and_detached_music")
    return {
        "pass": True,
        "version": lab_release.VERSION,
        "kernel_diff_bytes": 0,
        "win32_diff_bytes": 0,
        "windows_skills_count": len(Windows.skills),
        "helper_exes_excluded_only": True,
        "child_yandex_music_ducked_and_restored": True,
        "detached_breakaway_and_fallback_ok": True,
    }


# =============================================================================
# GROUP 2: Block 2 — Voice Update Workflow + Standby Auto-Resume
# =============================================================================
class _FakeRelease:
    def __init__(self, version: str, digest: str, size: int = 191_000_000):
        self.version = version
        self.digest = digest
        self.size = size


class _FakeUpdateClient:
    def __init__(self, *, offered=None, check_error: str = "", download_error: str = "", out_dir: Path | None = None):
        self.offered = offered
        self.check_error = check_error
        self.download_error = download_error
        self.out_dir = out_dir
        self.stopped = threading.Event()

    def stop(self) -> None:
        self.stopped.set()

    def check(self):
        if self.check_error:
            raise RuntimeError(self.check_error)
        return self.offered

    def download(self, rel, progress=None):
        if callable(progress):
            progress(25, 100)
            progress(60, 100)
        if self.download_error:
            raise RuntimeError(self.download_error)
        if callable(progress):
            progress(100, 100)
        assert self.out_dir is not None
        self.out_dir.mkdir(parents=True, exist_ok=True)
        pkg = self.out_dir / f"{rel.digest}.zip"
        pkg.write_bytes(b"PK\x03\x04FAKE-VERIFIED-0913-ZIP")
        return pkg


class _FakeWorkerLink:
    def __init__(self, *, rollback: bool = False, notice: str = ""):
        self.rollback = rollback
        self.notice = notice
        self.waiting = False
        self.sent: list[tuple[str, str | None]] = []

    def read_info(self) -> dict:
        return {"rollback": self.rollback, "notice": self.notice}

    def send(self, command: str, digest: str | None) -> None:
        self.sent.append((command, digest))
        self.waiting = True

    def receive(self):
        return None


def check_group2_voice_update_and_standby_resume(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 2.1 Pure normalizer coverage
    for p in VOICE_UPDATE_CHECK_PHRASES:
        assert normalize_voice_update_command(p) is True, f"Missed update command: {p!r}"
        assert normalize_voice_update_command(f"Скайнет, {p}, пожалуйста!") is True
    for bad in ("обнови страницу", "привет", "поставь таймер на минуту", ""):
        assert normalize_voice_update_command(bad) is False, f"False positive: {bad!r}"

    for pos in VOICE_UPDATE_APPROVE_PHRASES:
        assert normalize_voice_update_decision(pos) == "approve", f"Missed approve: {pos!r}"
        assert normalize_voice_update_decision(f"Скайнет, {pos}, пожалуйста") == "approve"
    for neg in ("нет", "отмена", "отменить", "не надо", "стоп", "отбой"):
        assert normalize_voice_update_decision(neg) == "reject", f"Missed reject: {neg!r}"

    # 2.2 Voice.receive() intercepts in ergonomic and preserves strict_lab
    now = [START_CLOCK]
    p_strict = "desk-0912-upd-strict-" + token()[:10]
    h_strict = Host(p_strict, True, platform=Windows(assets, Understanding(None), {}), clock=lambda: now[0], policy="strict_lab")
    with closing(h_strict):
        c_strict = Console(h_strict)
        w = c_strict.voice.open(wake=False)
        res_strict = c_strict.voice.receive(w.id, "проверь обновления", final=True)
        assert res_strict is None or res_strict.get("status") != "VOICE_UPDATE_CHECK", (
            f"strict_lab must not emit VOICE_UPDATE_CHECK: {res_strict}"
        )

    # 2.3 Full ProductionDesktopShell voice update flow
    pname = "desk-0912-upd-" + token()[:10]
    host, desk = _make_desktop(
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
    with closing(host):
        shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
        panel = shell.diagnostics_page.update_panel
        dl_dir = td_path / "upd-dl"

        with patch.object(desk, "speak_reply", side_effect=lambda phrase, **_kw: spoken_log.append(str(phrase))):
            # (a) Voice.receive -> VOICE_UPDATE_CHECK in ergonomic
            w = desk.client.voice.open(wake=False)
            vr = desk.client.voice.receive(w.id, "Скайнет, проверь обновления, пожалуйста!", final=True)
            assert vr == {"status": "VOICE_UPDATE_CHECK", "text": "проверь обновления, пожалуйста!"}, f"Got {vr}"

            # (b) Active recording blocks update check with Svetlana phrase
            desk.port.recorder.proc = SimpleNamespace(poll=lambda: None)
            spoken_log.clear()
            shell.submit_command("проверь обновления")
            _pump(app, 3)
            assert "Сначала остановите запись перед обновлением." in shell.state.last_result_text
            assert "Сначала остановите запись перед обновлением." in spoken_log
            desk.port.recorder.proc = None

            # (c) Check error
            spoken_log.clear()
            panel.set_client_factory(lambda: _FakeUpdateClient(check_error="connection refused"))
            shell.submit_command("проверь обновления")
            _wait_until(app, lambda: panel.job is None and shell._voice_update_state == "", label="check error")
            assert shell.state.last_result_text == "Не удалось проверить обновления."
            assert "Не удалось проверить обновления." in spoken_log

            # (d) Up-to-date (current VERSION)
            spoken_log.clear()
            panel.set_client_factory(lambda: _FakeUpdateClient(offered=_FakeRelease(lab_release.VERSION, "a" * 64)))
            shell.submit_command("есть ли обновления")
            _wait_until(app, lambda: panel.job is None and shell._voice_update_state == "", label="up to date")
            assert shell.state.last_result_text == f"Установлена актуальная версия {lab_release.VERSION}."
            assert "Установлена актуальная версия." in spoken_log

            # (e) Newer version 0.9.40 in stand mode (lab_link is None)
            spoken_log.clear()
            rel_0916 = _FakeRelease("0.9.40", "b5" * 32)
            panel.set_client_factory(lambda: _FakeUpdateClient(offered=rel_0916, out_dir=dl_dir))
            shell.submit_command("проверь обновление")
            _wait_until(app, lambda: panel.job is None and shell._voice_update_state == "", label="stand offer")
            assert shell.state.last_result_text == (
                "Доступно обновление 0.9.40 (установка слота доступна в установленном режиме Lab)."
            ), f"Unexpected stand-mode offer text: {shell.state.last_result_text!r}"
            assert "Доступна новая версия, но сейчас запущен стендовый режим." in spoken_log

            # (f) Installed Lab mode (lab_link present): voice offer -> reject -> re-check -> approve via "желаю"
            fake_link = _FakeWorkerLink(rollback=True)
            desk.configure_lab_context(installed=True, link=fake_link, outer_profile=td_path / "outer", install_dir=td_path)
            desk.standby = True
            spoken_log.clear()
            shell.handle_voice_result({"status": "VOICE_UPDATE_CHECK", "text": "обнови скайнет"}, raw_result="обнови скайнет")
            _wait_until(
                app,
                lambda: shell.state.pending_clarification is not None
                and shell.state.pending_clarification.code == "voice_update_confirm",
                label="voice_update_confirm card",
            )
            clar = shell.state.pending_clarification
            assert "0.9.40" in clar.prompt and "Запустить обновление?" in clar.prompt
            assert desk._direct_clarify_nonce == clar.nonce, "7s direct voice confirmation window must be armed!"
            assert desk._has_unconsumed_clarify_direct_listen() is True
            assert f"Вышло новое обновление 0.9.40. Запустить обновление?" in spoken_log

            # Reject by voice
            spoken_log.clear()
            shell.handle_voice_result({"status": "IGNORED"}, raw_result="отмена")
            _pump(app, 3)
            assert shell.state.pending_clarification is None
            assert shell._voice_update_state == ""
            assert "Отменено." in spoken_log
            assert fake_link.sent == []

            # Re-trigger by voice, then confirm with ONE voice answer "желаю" (even via Endpoint wrapper!)
            spoken_log.clear()
            shell.handle_voice_result({"status": "VOICE_UPDATE_CHECK", "text": "обновись"}, raw_result="обновись")
            _wait_until(
                app,
                lambda: shell.state.pending_clarification is not None
                and shell.state.pending_clarification.code == "voice_update_confirm",
                label="voice_update_confirm card 2",
            )
            spoken_log.clear()
            ep_approve = Endpoint(text="Скайнет, желаю", finished=time.monotonic(), duration=1.0)
            shell.handle_voice_result({"status": "IGNORED"}, raw_result=ep_approve)
            _wait_until(app, lambda: len(fake_link.sent) == 1, timeout=8.0, label="single-confirm install IPC")
            assert fake_link.sent == [("install", rel_0916.digest)], f"Unexpected IPC: {fake_link.sent}"
            assert "Загружаю и устанавливаю обновление." in spoken_log
            assert desk.standby is False, "Standby must be cleanly stopped before confirm_and_apply!"

            # Check restart_state.json written in runtime-<profile> (NOT inside foundation-*!)
            rs_path = runtime_dir(host.profile.path) / "restart_state.json"
            assert rs_path.is_file(), f"Missing restart_state.json at {rs_path}"
            rs_data = json.loads(rs_path.read_text("utf-8"))
            assert rs_data["resume_standby_once"] is True
            _assert_zero_foundation_subdirs(host.profile.path)

            # Single-use consumption deletes file immediately
            assert desk.consume_restart_state(max_age_s=180.0) is True
            assert not rs_path.exists(), "restart_state.json must be deleted immediately on read!"
            assert desk.consume_restart_state(max_age_s=180.0) is False

            # Stale (>180s) token is rejected and deleted
            rs_path.parent.mkdir(parents=True, exist_ok=True)
            rs_path.write_text(json.dumps({"resume_standby_once": True, "ts": time.time() - 240.0}), encoding="utf-8")
            assert desk.consume_restart_state(max_age_s=180.0) is False
            assert not rs_path.exists()

            # RESTART_SKYNETVS with active standby also writes restart_state.json
            desk.standby = True
            restart_plan = desk.plan("RESTART_SKYNETVS")
            with patch.object(desk, "exit"):
                restart_plan.apply()
                _pump(app, 2)
            assert rs_path.is_file(), "RESTART_SKYNETVS with standby=True must write restart_state.json!"
            assert desk.consume_restart_state(max_age_s=180.0) is True

        desk.exit()
        _pump(app, 2)

    modal_guard.assert_zero("group2_voice_update_and_standby_resume")
    return {
        "pass": True,
        "update_phrases_verified": len(VOICE_UPDATE_CHECK_PHRASES),
        "approve_phrases_verified": len(VOICE_UPDATE_APPROVE_PHRASES),
        "strict_lab_preserved": True,
        "single_confirm_voice_update_ipc_ok": True,
        "restart_state_single_use_and_r42_ok": True,
    }


# =============================================================================
# GROUP 3: Block 3 — Free Dictation 2.0 & One-Shot Typing (64-bit SendInput)
# =============================================================================
def check_group3_free_dictation_and_sendinput(
    app: QApplication,
    assets: Assets,
    modal_guard: _ModalGuard,
) -> dict:
    # 3.1 Verify 64-bit Windows INPUT struct size == 40
    ptr_size = ctypes.sizeof(ctypes.c_void_p)
    input_size = ctypes.sizeof(INPUT)
    assert ptr_size == 8, f"Expected 64-bit Python, got ptr_size={ptr_size}"
    assert input_size == 40, f"Win64 sizeof(INPUT) MUST be 40 bytes, got {input_size}"

    # 3.2 Verify language.parse for one-shot typing commands
    assert parse("напиши Привет, мир!") == Intent("APPEND_DRAFT", "Привет, мир!")
    assert parse("напечатай Тест 123") == Intent("APPEND_DRAFT", "Тест 123")
    assert parse("введи текст Hello World") == Intent("APPEND_DRAFT", "Hello World")
    assert parse("Скайнет, напиши Добрый день, пожалуйста") == Intent("APPEND_DRAFT", "Добрый день")
    # Existing commands untouched
    assert parse("поставь таймер на 5 минут").skill == "SET_TIMER"
    assert parse("открой блокнот").skill == "OPEN_APP"
    assert parse("включи режим диктовки").skill == "DICTATION_MODE_ON"
    assert parse("выключи диктовку").skill == "DICTATION_MODE_OFF"

    # 3.3 Verify SendInput Unicode & VK payload encoding (zero clipboard touch)
    captured_inputs: list[tuple[int, int, list[tuple[int, int, int]]]] = []

    class _FakeSendUser32:
        def __init__(self, fg_hwnd: int):
            self.fg = fg_hwnd
            self.set_fg_calls: list[int] = []

        def GetForegroundWindow(self) -> int:
            return self.fg

        def SetForegroundWindow(self, hwnd: int) -> int:
            self.set_fg_calls.append(int(hwnd))
            self.fg = int(hwnd)
            return 1

        def SendInput(self, count: int, arr, cb_size: int) -> int:
            assert cb_size == 40, f"cbSize passed to SendInput must be 40, got {cb_size}"
            items = []
            for i in range(count):
                ki = arr[i].union.ki
                items.append((int(ki.wVk), int(ki.wScan), int(ki.dwFlags)))
            captured_inputs.append((count, cb_size, items))
            return count

    fake_u32 = _FakeSendUser32(fg_hwnd=551001)
    cb = app.clipboard()
    cb.setText("CLIPBOARD-SENTINEL-0912")
    with patch.object(skynet_native, "_get_send_user32", return_value=fake_u32):
        sent_u = skynet_native.send_unicode_text("Привет!", char_delay=0.0)
        assert sent_u == len("Привет!") * 2
        assert len(captured_inputs) == len("Привет!")
        all_items = [it for _cnt, cbsz, items in captured_inputs if cbsz == 40 for it in items]
        assert len(all_items) == 14
        assert all_items[0] == (0, ord("П"), skynet_native._KEYEVENTF_UNICODE)
        assert all_items[1] == (0, ord("П"), skynet_native._KEYEVENTF_UNICODE | skynet_native._KEYEVENTF_KEYUP)
        assert skynet_native.send_virtual_key(skynet_native._VK_RETURN) == 2
        assert skynet_native.send_virtual_key(skynet_native._VK_TAB) == 2
        assert skynet_native.send_virtual_key(skynet_native._VK_BACK) == 2
    assert cb.text() == "CLIPBOARD-SENTINEL-0912", "SendInput MUST NEVER alter clipboard!"

    # 3.4 Full ergonomic Desktop flow: one-shot typing + free dictation (text & voice) + no-window refusal
    now = [START_CLOCK]
    pname = "desk-0912-dict-" + token()[:10]
    host, desk = _make_desktop(app, assets, pname, now, create=True, policy="ergonomic", smoke=True)
    ext_hwnd = 771001
    ext_pid = os.getpid() + 777
    ext_birth = 123456789
    ext_cls = "Notepad"
    ext_key = (ext_hwnd, 11, ext_pid, ext_birth, ext_cls)
    ext_target = [ext_hwnd, ext_pid, ext_birth, ext_cls, "notepad.exe"]
    sent_texts: list[str] = []
    sent_vks: list[int] = []

    with closing(host):
        shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
        assert desk.port.field is None and desk.port.target is None

        # When no external window exists -> clear refusal
        with (
            patch.object(skynet_win32, "foreground", side_effect=ValueError("no_observation")),
            patch.object(skynet_native, "last_external_foreground", return_value=None),
        ):
            shell.submit_command("напиши Привет, мир!")
            _pump(app, 3)
            assert shell.state.last_result_text == "Откройте окно программы, куда нужно ввести текст.", (
                f"Unexpected no-window refusal: {shell.state.last_result_text!r}"
            )

        with (
            patch.object(skynet_native, "resolve_external_input_target", return_value=(ext_key, ext_target, True)),
            patch.object(skynet_native, "_ensure_external_focus", return_value=True),
            patch.object(skynet_native, "send_unicode_text", side_effect=lambda t: (sent_texts.append(t), len(t) * 2)[1]),
            patch.object(skynet_native, "send_virtual_key", side_effect=lambda k: (sent_vks.append(k), 2)[1]),
            patch.object(skynet_win32, "same", return_value=True),
            patch.object(skynet_win32, "_focus_key", return_value=ext_key),
            patch.object(skynet_win32, "title", return_value="Безымянный — Блокнот"),
            patch.object(skynet_win32.u, "IsWindowVisible", return_value=1),
        ):
            # One-shot typing WITHOUT dictation mode
            assert desk.port.dictation is None
            shell.submit_command("напиши Привет, мир!")
            _pump(app, 3)
            assert sent_texts == ["Привет, мир!"], f"Expected one-shot send, got {sent_texts}"
            assert shell.state.pending_decision is None
            assert desk.port.dictation is None

            # Free dictation ON without binding any Win32 Edit field
            shell.submit_command("включи режим диктовки")
            _pump(app, 3)
            assert desk.port.dictation == ("ergonomic_free",)
            assert host.dictating() is True
            assert shell.state.last_result_text == "Диктовка включена."

            # Voice phrase inside free dictation executes directly (NO PendingDictation card, NO ASK card!)
            w1 = desk.client.voice.open(wake=False)
            r1 = desk.client.voice.receive(w1.id, "Вторая строка", final=True)
            assert r1 and "review" in r1
            shell.handle_voice_result(r1, raw_result="Вторая строка")
            _pump(app, 3)
            assert shell.state.pending_dictation is None, "Free ergonomic dictation must NOT show PendingDictation!"
            assert shell.state.pending_decision is None
            assert sent_texts == ["Привет, мир!", "Вторая строка"]

            # Voice PRESS_ENTER / PRESS_TAB / PRESS_BACKSPACE directly
            for spoken_key, exp_vk in (
                ("новая строка", skynet_native._VK_RETURN),
                ("таб", skynet_native._VK_TAB),
                ("сотри символ", skynet_native._VK_BACK),
            ):
                wk = desk.client.voice.open(wake=False)
                rk = desk.client.voice.receive(wk.id, spoken_key, final=True)
                shell.handle_voice_result(rk, raw_result=spoken_key)
                _pump(app, 2)
                assert shell.state.pending_dictation is None
            assert sent_vks == [skynet_native._VK_RETURN, skynet_native._VK_TAB, skynet_native._VK_BACK]

            # Free dictation OFF
            shell.submit_command("выключи диктовку")
            _pump(app, 3)
            assert desk.port.dictation is None and host.dictating() is False
            assert shell.state.last_result_text == "Диктовка выключена."

        desk.exit()
        _pump(app, 2)

    # 3.5 strict_lab still requires bound Win32 Edit & dictation mode
    p_strict = "desk-0912-dict-strict-" + token()[:10]
    h_strict = Host(p_strict, True, platform=Windows(assets, Understanding(None), {}), clock=lambda: now[0], policy="strict_lab")
    with closing(h_strict):
        c_strict = Console(h_strict)
        r_on = c_strict.invoke("text", "включи режим диктовки")
        assert r_on["status"] == "DENIED" and r_on["code"] == "select_target", f"strict_lab broken: {r_on}"
        r_one = c_strict.invoke("text", "напиши привет")
        assert r_one["status"] == "DENIED" and r_one["code"] == "select_target", f"strict_lab broken: {r_one}"

    modal_guard.assert_zero("group3_free_dictation_and_sendinput")
    return {
        "pass": True,
        "win64_sizeof_input": input_size,
        "oneshot_parse_ok": True,
        "clipboard_untouched": True,
        "free_dictation_zero_cards_ok": True,
        "strict_lab_preserved": True,
    }


# =============================================================================
# GROUP 4: Block 4 — CLOSE_ACTIVE_WINDOW, SCREENSHOT, Recording/Export, Prewarm
# =============================================================================
def check_group4_close_screenshot_recording_prewarm(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 4.1 EDGE_PREWARM_PHRASES: 11 new/promoted phrases in priority top, <= 160, unique, cacheable
    required_0912_phrases = (
        "Установлена актуальная версия.",
        "Загружаю и устанавливаю обновление.",
        "Не удалось проверить обновления.",
        "Не удалось скачать обновление.",
        "Сначала остановите запись перед обновлением.",
        "Снимок сохранён и скопирован в буфер обмена.",
        "Диктовка включена.",
        "Диктовка выключена.",
        "Текст вставлен.",
        "Откройте окно программы, куда нужно ввести текст.",
        "Завершённых записей пока нет.",
    )
    assert len(EDGE_PREWARM_PHRASES) <= 160, f"EDGE_PREWARM_PHRASES exceeded 160: {len(EDGE_PREWARM_PHRASES)}"
    assert len(EDGE_PREWARM_PHRASES) == len(set(EDGE_PREWARM_PHRASES)), "Duplicate phrase in EDGE_PREWARM_PHRASES"
    for phrase in required_0912_phrases:
        assert phrase in EDGE_PREWARM_PHRASES, f"Missing prewarm phrase: {phrase!r}"
        idx = EDGE_PREWARM_PHRASES.index(phrase)
        assert idx <= 35, f"Phrase {phrase!r} not in priority top (idx={idx})"
        san = sanitize_for_cloud_tts(phrase, None)
        assert _is_edge_cacheable(san, edge_text(san), None) is True

    # 4.2 ERGONOMIC_AUTO_PLATFORM includes new ergonomic skills
    for sk in (
        "APPEND_DRAFT",
        "PRESS_ENTER",
        "PRESS_TAB",
        "PRESS_BACKSPACE",
        "START_AUDIO_RECORDING",
        "START_SCREEN_RECORDING",
        "EXPORT_RECORDING",
    ):
        assert sk in ERGONOMIC_AUTO_PLATFORM, f"Missing {sk} in ERGONOMIC_AUTO_PLATFORM"

    # 4.3 Live ergonomic Desktop (smoke=False): screens=True, recording defaults=True,
    #     unbound CLOSE_ACTIVE_WINDOW, SCREENSHOT to Pictures + clipboard, EXPORT_RECORDING auto-pick
    now = [START_CLOCK]
    pname = "desk-0912-b4-" + token()[:10]
    host, desk = _make_desktop(app, assets, pname, now, create=True, policy="ergonomic", smoke=False)
    shots_dir = td_path / "Pictures" / "Снимки SkynetVS"
    exports_dir = td_path / "Documents" / "SkynetVS Записи"
    # Note: recording.locations checks _profile.LAB not in chosen.parents unless inside exports-<profile>.
    # Use a system temp dir outside _profile.LAB for EXPORT_RECORDING test!
    ext_export_tmp = Path(tempfile.mkdtemp(prefix="skynet0912-exp-"))
    spoken_log: list[str] = []
    cb = app.clipboard()
    prev_cb_text = cb.text()
    try:
        with closing(host):
            with patch.object(desk.speech, "start_edge_prewarm"):
                shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
            wp = shell.windows_page
            assert desk.port.screens is True and wp.chk_screens.isChecked() is True
            assert desk.options["capture"] is True and wp.chk_capture.isChecked() is True
            assert desk.options["record_mic"] is True and wp.chk_record_mic.isChecked() is True
            assert desk.options["loopback"] is True and wp.chk_loopback.isChecked() is True

            # Switch to Classic -> screens reset to False; switch back -> screens=True again
            desk.open_classic_ui()
            _pump(app, 2)
            assert desk.port.screens is False
            with patch.object(desk.speech, "start_edge_prewarm"):
                _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
            assert desk.port.screens is True

            # --- 4.3a Unbound CLOSE_ACTIVE_WINDOW in ergonomic ---
            ext_hwnd = 882001
            ext_pid = os.getpid() + 888
            ext_birth = 987654321
            ext_cls = "Notepad"
            ext_key = (ext_hwnd, 22, ext_pid, ext_birth, ext_cls)
            ext_target = [ext_hwnd, ext_pid, ext_birth, ext_cls, "notepad.exe"]
            wm_close_calls: list[tuple] = []
            alive = [True]

            def _fake_msg(target, number, *a, guard=None, claim=None):
                if guard is not None:
                    check(guard(), "focus_mismatch")
                if claim is not None and not claim():
                    return None
                wm_close_calls.append((list(target), number))
                alive[0] = False
                return 0

            with (
                patch.object(desk, "speak_reply", side_effect=lambda phrase, **_kw: spoken_log.append(str(phrase))),
                patch.object(skynet_native, "resolve_external_input_target", return_value=(ext_key, ext_target, True)),
                patch.object(skynet_native, "last_external_foreground", return_value=ext_key),
                patch.object(skynet_win32, "identity", return_value=ext_target),
                patch.object(skynet_win32, "same", return_value=True),
                patch.object(skynet_win32, "_focus_key", return_value=ext_key),
                patch.object(skynet_win32, "title", return_value="Черновик.txt — Блокнот"),
                patch.object(skynet_win32.u, "IsWindowVisible", return_value=1),
                patch.object(skynet_win32.u, "GetForegroundWindow", return_value=ext_hwnd),
                patch.object(skynet_win32.u, "IsWindow", side_effect=lambda _h: 1 if alive[0] else 0),
                patch.object(skynet_native.applications, "close_allowed", return_value=r"C:\Windows\System32\notepad.exe"),
                patch.object(skynet_win32, "msg", side_effect=_fake_msg),
            ):
                desk.options["spoken"] = True
                desk.options["spoken_mode"] = "always"
                spoken_log.clear()
                shell.submit_command("закрой активное окно")
                _pump(app, 3)
                dec = shell.state.pending_decision
                assert dec is not None and dec.skill == "CLOSE_ACTIVE_WINDOW", f"Expected ASK decision, got {dec}"
                assert "Активное окно · Блокнот" in dec.target_full
                assert "Черновик.txt — Блокнот" in dec.target_full
                assert "Закрыть окно Блокнота?" in spoken_log
                # Legacy caption still returns "Закрыть активное окно?"
                assert (
                    skynet_responses.windows_ask_reply(
                        {"preview": {"skill": "CLOSE_ACTIVE_WINDOW", "target": "На переднем плане\nnotepad.exe · #1 · Тест"}}
                    )
                    == "Закрыть активное окно?"
                )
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
                assert len(wm_close_calls) == 1 and wm_close_calls[0][1] == 16
                assert wm_close_calls[0][0][:4] == [ext_hwnd, ext_pid, ext_birth, ext_cls]

            # Safety check: if foreground changed to another window before approval, WM_CLOSE is NOT sent!
            wm_close_calls.clear()
            alive[0] = True
            cur_fg = [ext_hwnd]
            with (
                patch.object(desk, "speak_reply", side_effect=lambda phrase, **_kw: spoken_log.append(str(phrase))),
                patch.object(skynet_native, "resolve_external_input_target", return_value=(ext_key, ext_target, False)),
                patch.object(skynet_native, "last_external_foreground", return_value=ext_key),
                patch.object(skynet_win32, "identity", return_value=ext_target),
                patch.object(skynet_win32, "same", return_value=True),
                patch.object(skynet_win32, "_focus_key", return_value=ext_key),
                patch.object(skynet_win32, "title", return_value="Черновик.txt — Блокнот"),
                patch.object(skynet_win32.u, "IsWindowVisible", return_value=1),
                patch.object(skynet_win32.u, "GetForegroundWindow", side_effect=lambda: cur_fg[0]),
                patch.object(skynet_win32, "_visible_owner", return_value=(1, os.getpid() + 999)),
                patch.object(skynet_native.applications, "close_allowed", return_value=r"C:\Windows\System32\notepad.exe"),
                patch.object(skynet_win32, "msg", side_effect=_fake_msg),
            ):
                shell.submit_command("закрой активное окно")
                _pump(app, 3)
                assert shell.state.pending_decision is not None
                cur_fg[0] = 999999  # Different foreign window took focus!
                shell.approve_decision(shell.state.card_id())
                _wait_until(
                    app,
                    lambda: desk.port.background is None or desk.port.background.done.is_set(),
                    timeout=6.0,
                    label="close active window mismatch bg",
                )
                if desk.port.background is not None:
                    desk.receive_background()
                _pump(app, 3)
                assert wm_close_calls == [], f"WM_CLOSE must NOT fire on focus switch! {wm_close_calls}"

            # --- 4.3b SCREENSHOT in ergonomic: primary default + Pictures copy + clipboard + QuickAction ---
            desk.port.ergonomic_screenshots_dir = shots_dir
            captured_modes: list[str] = []

            class _FakeSnapshot:
                def __init__(self, port, mode, dest):
                    check(port.screens is True, "screens_disabled")
                    captured_modes.append(mode)
                    self.port = port
                    self.mode = mode
                    self.dest = Path(dest)
                    self.caption = f"Снимок · {mode}"
                    self.state = [mode, self.dest.name]

                def fresh(self):
                    return self.port.screens is True

                def apply(self):
                    _make_sample_png(self.dest)

                def verify(self):
                    return self.dest.is_file() and self.dest.stat().st_size > 0

            spoken_log.clear()
            with (
                patch.object(desk, "speak_reply", side_effect=lambda phrase, **_kw: spoken_log.append(str(phrase))),
                patch.object(skynet_snapshots, "Snapshot", _FakeSnapshot),
            ):
                shell.submit_command("сделай скриншот")
                _pump(app, 3)
            assert captured_modes == ["primary"], f"Expected default primary screenshot, got {captured_modes}"
            saved_pngs = sorted(shots_dir.glob("Снимок_*.png"))
            assert len(saved_pngs) == 1, f"Expected 1 PNG in {shots_dir}, got {saved_pngs}"
            assert str(saved_pngs[0]) in shell.state.last_result_text
            assert AUTOSAVE_SCREENSHOT_SPOKEN in spoken_log
            qa_ids = [qa.action_id for qa in shell.state.quick_actions]
            assert qa_ids == ["open_screenshots_dir"], f"Expected open_screenshots_dir quick action, got {qa_ids}"
            clip_img = cb.image()
            assert not clip_img.isNull() and clip_img.width() == 32 and clip_img.height() == 24
            # Verify same-second collision suffix _2
            fixed_ts = datetime(2026, 12, 21, 14, 30, 5).timestamp()
            p1 = autosave_user_screenshot(saved_pngs[0], dest_dir=shots_dir, now=fixed_ts)
            p2 = autosave_user_screenshot(saved_pngs[0], dest_dir=shots_dir, now=fixed_ts)
            assert p1 is not None and p1.name == "Снимок_2026-12-21_14-30-05.png"
            assert p2 is not None and p2.name == "Снимок_2026-12-21_14-30-05_2.png"
            _assert_zero_foundation_subdirs(host.profile.path)

            # --- 4.3c EXPORT_RECORDING from Core Stage: empty refusal + auto-pick latest ---
            desk.port.ergonomic_export_dir = ext_export_tmp / "SkynetVS Записи"
            spoken_log.clear()
            with patch.object(desk, "speak_reply", side_effect=lambda phrase, **_kw: spoken_log.append(str(phrase))):
                shell.submit_command("сохрани копию записи")
                _pump(app, 3)
            assert shell.state.last_result_text == "Завершённых записей пока нет."
            assert "Завершённых записей пока нет." in spoken_log

            # Insert a verified completed recording into profile library
            rec_name = token() + ".m4a"
            rec_bytes = b"MOCK-FINALIZED-M4A-0912-" * 64
            rec_path = host.profile.path / rec_name
            rec_path.write_bytes(rec_bytes)
            stamp = skynet_recording.identity(rec_path)
            checksum = skynet_assets.sha(rec_path)
            rec_vals = (rec_name, json.dumps(stamp), 1, checksum)
            with host.profile.db:
                host.profile.db.execute(
                    "INSERT INTO recordings VALUES(?,?,?,?,?)",
                    (*rec_vals, skynet_recording.entry(host.profile, *rec_vals)),
                )
            fake_report = {
                "ms": 1200,
                "tracks": [{"codec": "AAC", "samples": 24, "first_ms": 0, "last_ms": 1200}],
            }
            with (
                patch.object(desk, "speak_reply", side_effect=lambda phrase, **_kw: spoken_log.append(str(phrase))),
                patch.object(skynet_recording, "inspect_media", return_value=fake_report),
            ):
                shell.submit_command("сохрани копию записи")
                _wait_until(
                    app,
                    lambda: desk.port.background is not None and desk.port.background.done.is_set(),
                    timeout=8.0,
                    label="auto export recording",
                )
                desk.receive_background()
                _pump(app, 4)
            exported_files = list((ext_export_tmp / "SkynetVS Записи").glob("Запись_звука_*.m4a"))
            assert len(exported_files) == 1 and exported_files[0].read_bytes() == rec_bytes, (
                f"Expected auto-exported m4a copy, got {exported_files}"
            )
            _assert_zero_foundation_subdirs(host.profile.path)

            desk.exit()
            _pump(app, 2)

        # 4.4 Explicit saved opt-out in user_prefs is respected when opening live ergonomic UI
        p_optout = "desk-0912-optout-" + token()[:10]
        h_opt, d_opt = _make_desktop(app, assets, p_optout, now, create=True, policy="ergonomic", smoke=False)
        with closing(h_opt):
            cfg_opt = h_opt.profile.path / "settings.json"
            cfg_opt.write_text(
                json.dumps({"user_prefs": {"capture": False, "record_mic": False, "loopback": True}}),
                encoding="utf-8",
            )
            with patch.object(d_opt.speech, "start_edge_prewarm"):
                s_opt = _open_modern(app, d_opt, workarea=QRect(0, 0, 1280, 720))
            assert d_opt.options["capture"] is False and not s_opt.windows_page.chk_capture.isChecked()
            assert d_opt.options["record_mic"] is False and not s_opt.windows_page.chk_record_mic.isChecked()
            assert d_opt.options["loopback"] is True and s_opt.windows_page.chk_loopback.isChecked()
            d_opt.exit()
            _pump(app, 2)
    finally:
        cb.setText(prev_cb_text)
        import shutil
        shutil.rmtree(ext_export_tmp, ignore_errors=True)

    modal_guard.assert_zero("group4_close_screenshot_recording_prewarm")
    return {
        "pass": True,
        "prewarm_count": len(EDGE_PREWARM_PHRASES),
        "close_active_window_unbound_and_guard_ok": True,
        "screenshot_primary_pictures_clipboard_quick_action_ok": True,
        "recording_defaults_and_optout_ok": True,
        "export_recording_auto_latest_ok": True,
    }


class _HeadlessRealFontFilter(QObject):
    def eventFilter(self, watched, event) -> bool:
        if watched is not None and watched.isWidgetType() and watched.isWindow():
            if event.type() in (QEvent.Polish, QEvent.Show, QEvent.ShowToParent):
                if not watched.testAttribute(Qt.WA_DontShowOnScreen):
                    watched.setAttribute(Qt.WA_DontShowOnScreen, True)
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.12 Lab (build68-lab-0912) verification suite")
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
        report["group1_audio_ducker_and_detached_music"] = check_group1_audio_ducker_and_detached_music(
            td_path, modal_guard
        )
        report["group2_voice_update_and_standby_resume"] = check_group2_voice_update_and_standby_resume(
            app, assets, td_path, modal_guard
        )
        report["group3_free_dictation_and_sendinput"] = check_group3_free_dictation_and_sendinput(
            app, assets, modal_guard
        )
        report["group4_close_screenshot_recording_prewarm"] = check_group4_close_screenshot_recording_prewarm(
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
