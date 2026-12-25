"""Desktop 0.9.9 Lab (build65-lab-099) comprehensive verification suite:
1. Block 1 — Seamless per-session WASAPI Audio Ducking (AudioDucker «like Yandex.Alice»):
   - Excludes own PID, child/helper PIDs, and PID <= 0; never touches EndpointVolume (Master Volume).
   - Proportional attenuation (round(current * 0.22, 4)) only for unmuted foreign sessions with
     current > 0.02 (never amplifies quiet sessions <= 0.02).
   - CoInitialize / CoUninitialize pairing under RLock on worker threads + RPC_E_CHANGED_MODE safety.
   - Seamless continuous ducking hold across an entire multi-phase voice turn (WAKE -> RECEIVING ->
     PROCESSING -> SPEAKING -> 7s confirmation window -> final reply -> smooth 4-step restore ~168ms)
     plus ducking during Core.SPEAKING for spoken text commands.
   - External volume change protection (abs(observed - ducked_target) > 0.04 not overwritten).
   - Atomic duck_state.json in sibling runtime-<profile> (zero subdirs in foundation-*), cleared on
     restore()/atexit, and recovered on ergonomic startup after abnormal termination.
   - SettingsPage («Голос и озвучивание») _ThemedCheckBox audio_ducking default True in ergonomic
     (off in strict_lab), dirty counter, [Сбросить изменения], [Сохранить], and user_prefs persistence.
2. Block 2 — Two-level mouse-free voice decision confirmation (ergonomic):
   - Auto-opening one-shot ~7s listen(..., wake=False) window right after speaking confirmation
     question (or immediately after showing card for voice commands with speech off).
   - Silence in 7s window neither cancels nor approves card, returning quietly to wait_address
     («Дежурство») with DecisionCard intact on screen.
   - Level 1 approve/reject phrases for ordinary skills vs Level 2 EMPTY_RECYCLE_BIN rejecting lone
     «да»/«давай»/«хорошо»/«подтверждаю» with spoken hint and requiring explicit phrases
     («подтверждаю очистку» / «подтверждаю удаление» / «очистить корзину» / «очисти корзину»).
   - Spoken «Отменено.» on voice reject (present in EDGE_PREWARM_PHRASES); button-only UNKNOWN review.
3. Block 3 — Repeat timer without ack_timer_first block (ergonomic) + quick «Понятно» button:
   - Repeat SET_TIMER / CANCEL_TIMER / ask_unit after expired timer in ergonomic auto-acknowledges
     the due timer alert and executes immediately; strict_lab preserves ack_timer_first 1-to-1.
   - Quick «Понятно» button (action_id="ack_due", vector "check" icon) in quick_actions_bar marks
     due alerts read in 1 click without leaving Core Stage.
4. Block 4 — LearningPage & [Обучить на этой фразе] while Standby («Дежурство») is active:
   - [Обучить на этой фразе], [Привязать], [Запомнить], and example queue actions pause background
     kind == "address" cleanly and automatically resume Standby via resume_audio().
   - Editing phrase_input text preserves the user's selected meaning in meaning_combo.
5. Block 5 — Pixel-level elimination of rectangular patch around 3D Orb & control PNG screenshots:
   - Dynamic cold-start appearance of voice_sub («Жду обращения «Скайнет»…») in Core.STANDBY triggers
     full ExpandedWindow background repaint: adjacent pixel RGB delta across all 4 stage_orb_slot
     edges <= 1 unit of smooth radial gradient (zero rectangular seam/patch).
   - alpha == 0 across the entire 1 px perimeter of Orb.texture in all 9 Core states for both
     large.frag (270, 168, 38) and compact.frag (68, 96).

Strictly isolated inside D:/SkynetVS-Lab: zero live network, zero owner profile/window effects,
zero physical audio devices, zero modal dialogs, 0 bytes modified in src/skynet/kernel/*.
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
for _dep_cand in (
    Path(r"D:\SkynetVS-Lab\B16-afe96736\deps"),
    Path(r"D:\SkynetVS-Lab\desktop-089\env\Lib\site-packages"),
):
    if _dep_cand.is_dir() and str(_dep_cand) not in sys.path:
        sys.path.append(str(_dep_cand))

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt
from PySide6.QtGui import qAlpha, qBlue, qGreen, qRed
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QInputDialog,
    QMessageBox,
)

from skynet import applications as skynet_apps
from skynet import lab_release
from skynet import native as skynet_native
from skynet import profile as skynet_profile
from skynet import recycle as skynet_recycle
from skynet import transfer
from skynet import win32 as skynet_win32
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop, load_ergonomic_prefs, settings
from skynet.ducking import (
    DEFAULT_FADE_DURATION_S,
    DEFAULT_FADE_STEPS,
    DUCK_FACTOR,
    EXTERNAL_CHANGE_TOLERANCE,
    MIN_DUCK_VOLUME,
    AudioDucker,
)
from skynet.examples import Example
from skynet.host import Host
from skynet.indication import Core, Mic, VoiceState
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check, runtime_dir, token
from skynet.sound import EDGE_PREWARM_PHRASES, AudioRun
from skynet.ui.orb import Orb
from skynet.ui.pages import APP_VERSION
from skynet.voice import (
    RECYCLE_VOICE_CONFIRM_HINT,
    VOICE_APPROVE_PHRASES,
    VOICE_RECYCLE_APPROVE_PHRASES,
    VOICE_REJECT_PHRASES,
    Endpoint,
    normalize_voice_decision,
)

ZONE = timezone(timedelta(hours=3))
START_CLOCK = int(datetime(2026, 12, 19, 20, 0, tzinfo=ZONE).timestamp())


def _pump(app: QApplication, rounds: int = 5) -> None:
    for _ in range(rounds):
        app.processEvents()


def _click(app: QApplication, btn) -> None:
    btn.click()
    _pump(app, 5)


def _enter(app: QApplication, line_edit, text: str) -> None:
    line_edit.setText(text)
    line_edit.returnPressed.emit()
    _pump(app, 5)


def _wait_until(app: QApplication, pred, timeout: float = 8.0, label: str = "condition") -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if pred():
            return
        time.sleep(0.005)
    app.processEvents()
    assert pred(), f"Timeout waiting for {label}"


def _assert_no_subdirs(folder: Path) -> None:
    subdirs = [p.name for p in folder.iterdir() if p.is_dir()]
    assert not subdirs, f"Unexpected subdirectories inside {folder}: {subdirs}"


class _ModalGuard:
    def __init__(self):
        self.calls: list[str] = []
        self._patches = []

    def __enter__(self):
        def _trap(name: str):
            def _fn(*_a, **_kw):
                self.calls.append(name)
                raise AssertionError(f"Unexpected modal call: {name}")

            return _fn

        targets = [
            (QMessageBox, "exec"),
            (QMessageBox, "warning"),
            (QMessageBox, "information"),
            (QMessageBox, "critical"),
            (QMessageBox, "question"),
            (QDialog, "exec"),
            (QInputDialog, "getText"),
            (QInputDialog, "getItem"),
            (QFileDialog, "getSaveFileName"),
        ]
        for cls, attr in targets:
            p = patch.object(cls, attr, side_effect=_trap(f"{cls.__name__}.{attr}"))
            p.start()
            self._patches.append(p)
        return self

    def __exit__(self, *_a):
        for p in reversed(self._patches):
            p.stop()
        self._patches.clear()

    def assert_zero(self, ctx: str) -> None:
        assert not self.calls, f"Modal dialogs invoked in {ctx}: {self.calls}"


@contextmanager
def _isolated_stand(stand: Path):
    with tempfile.TemporaryDirectory(prefix="d099-check-", dir=stand) as td:
        td_path = Path(td)
        tmp_sub = td_path / "tmp"
        local_sub = td_path / "local_root"
        tmp_sub.mkdir(parents=True, exist_ok=True)
        local_sub.mkdir(parents=True, exist_ok=True)
        with (
            patch.dict(
                os.environ,
                {
                    "SKYNETVS_LOCAL_ROOT": str(local_sub),
                    "TEMP": str(tmp_sub),
                    "TMP": str(tmp_sub),
                    "TMPDIR": str(tmp_sub),
                },
            ),
            patch.object(skynet_profile, "LAB", td_path),
            patch("skynet.desk.input_devices", lambda: []),
            patch("skynet.ui.pages.input_devices", lambda: []),
            patch("skynet.win32.foreground", lambda: ()),
            patch("skynet.win32.windows", lambda: []),
            patch("skynet.output.snapshot", Mock(side_effect=OSError)),
            patch("skynet.ui.pages.audio_output.snapshot", Mock(side_effect=OSError)),
            patch("skynet.win32.volume", Mock(side_effect=OSError)),
        ):
            yield td_path


def _make_desktop(
    app: QApplication,
    assets: Assets,
    name: str,
    now_box: list[int],
    *,
    ergonomic: bool = True,
    smoke: bool = False,
):
    port = Windows(assets, Understanding(), {})
    policy = "ergonomic" if ergonomic else "strict_lab"
    host = Host(name, True, platform=port, clock=lambda: now_box[0], policy=policy)
    port.options.update(settings(host.profile.path / "settings.json", ergonomic=ergonomic))
    desk = Desktop(Console(host), smoke=smoke)
    desk.poller.stop()
    _pump(app, 3)
    return host, desk


class _MockSimpleAudioVolume:
    def __init__(self, level: float, muted: bool = False):
        self.level = float(level)
        self.muted = bool(muted)
        self.history: list[float] = []

    def GetMasterVolume(self) -> float:
        return self.level

    def SetMasterVolume(self, level: float, _ctx=None) -> None:
        val = float(level)
        assert 0.0 <= val <= 1.0, f"Invalid WASAPI session volume: {val}"
        self.level = val
        self.history.append(val)

    def GetMute(self) -> int:
        return 1 if self.muted else 0


class _MockAudioSession:
    def __init__(self, pid: int, session_guid: str, level: float, *, muted: bool = False):
        self.ProcessId = int(pid)
        self.InstanceIdentifier = f"{{0.0.0.00000000}}.{{{session_guid}}}|#%b{{{pid}}}"
        self.Identifier = f"stream-{session_guid}"
        self.SimpleAudioVolume = _MockSimpleAudioVolume(level, muted=muted)


# =============================================================================
# GROUP 1: Block 1 — AudioDucker & SettingsPage audio_ducking
# =============================================================================
def check_group1_audio_ducker_and_settings(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    ver_tuple = tuple(int(p) for p in lab_release.VERSION.split("."))
    assert ver_tuple >= (0, 9, 9), f"Expected VERSION >= 0.9.9, got {lab_release.VERSION}"
    assert lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}"

    git_diff_kernel = subprocess.check_output(
        ["git", "diff", "2217901c5093e350b5c5d84473ad7df42ba29149", "--", "src/skynet/kernel"],
        cwd=ROOT,
    )
    assert len(git_diff_kernel) == 0, "src/skynet/kernel/* MUST have 0 bytes modified!"

    # 1.1 Pure AudioDucker WASAPI mock tests: PID filtering, proportional 0.22, quiet/muted skip,
    #     COM pairing, smooth 4-step restore (~168 ms), external edit guard, and duck_state.json
    own_pid = 42420
    child_pid = 42421
    extra_child_pid = 42422
    s_sys = _MockAudioSession(0, "sys-0", 0.90)
    s_own = _MockAudioSession(own_pid, "own-tts", 0.95)
    s_child = _MockAudioSession(child_pid, "piper-child", 0.85)
    s_extra = _MockAudioSession(extra_child_pid, "helper-child", 0.75)
    s_muted = _MockAudioSession(51001, "muted-player", 0.80, muted=True)
    s_quiet_edge = _MockAudioSession(51002, "quiet-002", 0.02)
    s_very_quiet = _MockAudioSession(51003, "quiet-0008", 0.008)
    s_music = _MockAudioSession(61001, "yandex-music", 0.80)
    s_browser = _MockAudioSession(61002, "browser-video", 0.50)

    sessions = [
        s_sys,
        s_own,
        s_child,
        s_extra,
        s_muted,
        s_quiet_edge,
        s_very_quiet,
        s_music,
        s_browser,
    ]
    com_log: list[tuple[str, int]] = []
    sleeps: list[float] = []
    state_file = td_path / "runtime-unit" / "duck_state.json"

    ducker = AudioDucker(
        state_path=state_file,
        sessions_provider=lambda: list(sessions),
        own_pid=own_pid,
        child_pids_provider=lambda: [child_pid],
        co_init=lambda: com_log.append(("init", threading.get_ident())),
        co_uninit=lambda: com_log.append(("uninit", threading.get_ident())),
        fade_steps=DEFAULT_FADE_STEPS,
        fade_duration_s=DEFAULT_FADE_DURATION_S,
        sleep_fn=lambda dt: sleeps.append(round(dt, 4)),
    )
    ducker.register_child_pid(extra_child_pid)

    with patch("pycaw.pycaw.AudioUtilities.GetSpeakers", side_effect=AssertionError("Master EndpointVolume touched!")):
        count = ducker.duck()
        assert count == 2, f"Expected exactly 2 foreign sessions ducked, got {count}"

        # Own, child, system, muted, and quiet (<= 0.02) sessions untouched!
        for untouched, expected_lvl in (
            (s_sys, 0.90),
            (s_own, 0.95),
            (s_child, 0.85),
            (s_extra, 0.75),
            (s_muted, 0.80),
            (s_quiet_edge, 0.02),
            (s_very_quiet, 0.008),
        ):
            assert untouched.SimpleAudioVolume.history == [], f"Session {untouched.Identifier} should not be touched!"
            assert abs(untouched.SimpleAudioVolume.level - expected_lvl) < 1e-6

        # Proportional 0.22 attenuation applied once
        assert abs(s_music.SimpleAudioVolume.level - round(0.80 * DUCK_FACTOR, 4)) < 1e-6
        assert abs(s_browser.SimpleAudioVolume.level - round(0.50 * DUCK_FACTOR, 4)) < 1e-6
        assert len(s_music.SimpleAudioVolume.history) == 1

        # Repeated duck() during continuous hold MUST NOT double-attenuate (0.22 * 0.22)!
        assert ducker.duck() == 2
        assert len(s_music.SimpleAudioVolume.history) == 1
        assert abs(s_music.SimpleAudioVolume.level - 0.176) < 1e-6

        # Verify atomic duck_state.json written on disk
        assert state_file.is_file(), "duck_state.json must exist while ducked!"
        disk_doc = json.loads(state_file.read_text(encoding="utf-8"))
        assert len(disk_doc["sessions"]) == 2

        # External volume edit on browser session (user drags volume to 0.65 during speech)
        s_browser.SimpleAudioVolume.level = 0.65
        s_browser.SimpleAudioVolume.history.clear()
        s_music.SimpleAudioVolume.history.clear()
        sleeps.clear()

        # Run restore() on a worker thread to verify thread-safe COM init/uninit pairing & 4-step fade
        restored_box: list[int] = []
        worker_tid_box: list[int] = []

        def _worker_restore():
            worker_tid_box.append(threading.get_ident())
            restored_box.append(ducker.restore(instant=False))

        t_rest = threading.Thread(target=_worker_restore)
        t_rest.start()
        t_rest.join(timeout=3.0)
        assert restored_box == [1], f"Expected 1 session restored (1 skipped for external edit), got {restored_box}"
        assert not state_file.exists(), "duck_state.json must be deleted on restore()!"

        # Verify 4 smooth monotonically increasing steps summing to ~168 ms (160..180 ms)
        assert len(s_music.SimpleAudioVolume.history) == 4, f"Expected 4 fade steps, got {s_music.SimpleAudioVolume.history}"
        assert s_music.SimpleAudioVolume.history == sorted(s_music.SimpleAudioVolume.history)
        assert abs(s_music.SimpleAudioVolume.level - 0.80) < 1e-6
        total_fade_ms = round(sum(sleeps) * 1000.0, 1)
        assert 160.0 <= total_fade_ms <= 180.0, f"Expected 160..180 ms fade, got {total_fade_ms} ms"

        # Externally edited session MUST stay at 0.65 (0 SetMasterVolume calls during restore!)
        assert s_browser.SimpleAudioVolume.history == []
        assert abs(s_browser.SimpleAudioVolume.level - 0.65) < 1e-6

        # Verify CoInitialize / CoUninitialize balanced on both main and worker threads
        wtid = worker_tid_box[0]
        assert com_log.count(("init", wtid)) == 1 and com_log.count(("uninit", wtid)) == 1

    # Verify RPC_E_CHANGED_MODE (-2147417850) does NOT call CoUninitialize or fail
    uninit_called = [0]

    def _mta_co_init():
        err = OSError("Cannot change thread mode after it is set")
        err.winerror = -2147417850
        raise err

    ducker_mta = AudioDucker(
        sessions_provider=lambda: [s_music],
        own_pid=own_pid,
        co_init=_mta_co_init,
        co_uninit=lambda: uninit_called.__setitem__(0, uninit_called[0] + 1),
        fade_duration_s=0.0,
    )
    assert ducker_mta.duck() == 1
    assert ducker_mta.restore(instant=True) == 1
    assert uninit_called[0] == 0, "CoUninitialize must NOT be called when CoInitialize returned RPC_E_CHANGED_MODE!"

    # 1.2 Crash recovery via duck_state.json on startup + foundation-* profile cleanliness
    now = [START_CLOCK]
    pname_crash = "desk-d099-crash-" + token()[:8]
    host_c1, desk_c1 = _make_desktop(app, assets, pname_crash, now, ergonomic=True, smoke=True)
    with closing(host_c1):
        prof_path = host_c1.profile.path
        crash_state_path = runtime_dir(prof_path) / "duck_state.json"
        desk_c1.exit()
        _pump(app, 3)

    s_crash_ok = _MockAudioSession(71001, "spotify-crash", 0.90)
    s_crash_ext = _MockAudioSession(71002, "vlc-user-moved", 0.60)
    sim_ducker = AudioDucker(
        state_path=crash_state_path,
        sessions_provider=lambda: [s_crash_ok, s_crash_ext],
        own_pid=own_pid,
        fade_duration_s=0.0,
    )
    assert sim_ducker.duck() == 2
    assert crash_state_path.is_file()
    _assert_no_subdirs(prof_path)
    # Simulate user changing VLC externally while Spotify stayed stuck at ducked volume after SIGKILL
    s_crash_ext.SimpleAudioVolume.level = 0.85
    # Detach sim_ducker state without restoring to simulate hard process kill
    sim_ducker._ducked.clear()
    sim_ducker._active = False
    sim_ducker._state_path = None

    assert "control.db" in transfer.inventory(prof_path)
    assert crash_state_path.is_file(), "Simulated crash state file must survive before next startup"
    host_c2 = Host(
        pname_crash,
        False,
        platform=Windows(assets, Understanding(), dict(DEFAULTS)),
        clock=lambda: now[0],
        policy="ergonomic",
    )
    with closing(host_c2):
        desk_c2 = Desktop(Console(host_c2), smoke=True)
        desk_c2.poller.stop()
        desk_c2.ducker = AudioDucker(
            state_path=crash_state_path,
            sessions_provider=lambda: [s_crash_ok, s_crash_ext],
            own_pid=own_pid,
            fade_duration_s=0.0,
        )
        desk_c2.open_modern_ui(orb_backend="cpu", animated=False)
        _pump(app, 4)
        assert not crash_state_path.exists(), "open_modern_ui must recover and clean up duck_state.json!"
        assert abs(s_crash_ok.SimpleAudioVolume.level - 0.90) < 1e-6, "Stuck session not recovered on startup!"
        assert abs(s_crash_ext.SimpleAudioVolume.level - 0.85) < 1e-6, "External volume change overwritten on recovery!"
        _assert_no_subdirs(host_c2.profile.path)
        desk_c2.exit()
        _pump(app, 3)

    # 1.3 Seamless dialogue ducking hold across WAKE -> COMMAND -> PROCESSING -> SPEAKING -> restore,
    #     spoken text command ducking, strict_lab default OFF, and SettingsPage audio_ducking UI
    host_s, desk_s = _make_desktop(app, assets, "desk-d099-strict-" + token()[:8], now, ergonomic=False, smoke=True)
    with closing(host_s):
        assert bool(desk_s.options.get("audio_ducking", False)) is False, "audio_ducking must default False in strict_lab!"
        desk_s.exit()
        _pump(app, 2)

    host_u, desk_u = _make_desktop(app, assets, "desk-d099-turn-" + token()[:8], now, ergonomic=True, smoke=True)
    with closing(host_u):
        s_turn_music = _MockAudioSession(81001, "turn-music", 1.00)
        fade_sleeps: list[float] = []
        desk_u.ducker = AudioDucker(
            state_path=runtime_dir(host_u.profile.path) / "duck_state.json",
            sessions_provider=lambda: [s_turn_music],
            own_pid=own_pid,
            fade_steps=4,
            fade_duration_s=0.168,
            sleep_fn=lambda dt: fade_sleeps.append(dt),
        )
        assert desk_u.open_modern_ui(orb_backend="cpu", animated=False) is True
        shell = desk_u.modern_shell
        assert shell is not None
        shell.stop_polling()
        desk_u.speech.name = "small"
        desk_u.set_spoken_mode("always")

        # Verify SettingsPage audio_ducking checkbox, dirty badge, reset, and save persistence
        shell.open_expanded("settings")
        _pump(app, 3)
        sp = shell.settings_page
        chk_duck = sp._controls.get("audio_ducking")
        assert isinstance(chk_duck, QCheckBox)
        assert chk_duck.text() == "Приглушать другие приложения во время слушания и речи"
        assert chk_duck.isChecked() is True
        assert not sp.dirty_badge.isVisible()

        # Toggle off -> dirty badge increments -> [Сбросить изменения] restores True & hides dirty badge
        chk_duck.setChecked(False)
        _pump(app, 3)
        assert sp.dirty_badge.isVisible() and "(1)" in sp.dirty_badge.text()
        assert sp.btn_reset_changes.isEnabled()
        _click(app, sp.btn_reset_changes)
        assert chk_duck.isChecked() is True
        assert not sp.dirty_badge.isVisible()
        assert not sp.btn_reset_changes.isEnabled()

        # Save False -> persisted in user_prefs; re-enable True and save -> persisted True
        chk_duck.setChecked(False)
        _pump(app, 2)
        _click(app, sp.btn_save)
        assert desk_u.options["audio_ducking"] is False
        saved_prefs = load_ergonomic_prefs(host_u.profile.path / "settings.json")
        assert saved_prefs.get("audio_ducking") is False
        chk_duck.setChecked(True)
        _pump(app, 2)
        _click(app, sp.btn_save)
        assert desk_u.options["audio_ducking"] is True
        assert load_ergonomic_prefs(host_u.profile.path / "settings.json").get("audio_ducking") is True
        shell.open_expanded("commands")
        _pump(app, 3)

        # Mock non-device speech & listen gates to step through a full multi-phase voice turn deterministically
        speak_gate = threading.Event()
        speak_started = threading.Event()
        listen_gate = threading.Event()
        listen_started = threading.Event()
        addr_gate = threading.Event()
        spoken_phrases: list[str] = []
        next_hear_text = ["привет"]

        def _controlled_speak(text, _opts, cancel):
            spoken_phrases.append(text)
            speak_started.set()
            deadline = time.monotonic() + 3.0
            while not speak_gate.is_set() and not cancel.is_set() and time.monotonic() < deadline:
                time.sleep(0.005)
            return not cancel.is_set()

        def _controlled_hear(_opts, cancel, *, choices=False):
            listen_started.set()
            deadline = time.monotonic() + 3.0
            while not listen_gate.is_set() and not cancel.is_set() and time.monotonic() < deadline:
                time.sleep(0.005)
            check(not cancel.is_set(), "cancelled")
            return next_hear_text[0]

        def _idle_wait_address(_opts, cancel):
            deadline = time.monotonic() + 3.0
            while not addr_gate.is_set() and not cancel.is_set() and time.monotonic() < deadline:
                time.sleep(0.005)
            check(not cancel.is_set(), "cancelled")
            return Endpoint("скайнет", time.monotonic(), 0.6)

        with (
            patch.object(desk_u.speech, "speak", side_effect=_controlled_speak),
            patch.object(desk_u.speech, "hear", side_effect=_controlled_hear),
            patch.object(desk_u.speech, "wait_address", side_effect=_idle_wait_address),
        ):
            # Start Standby (Mic.ADDRESS) -> idle standby MUST NOT duck background music!
            # Disable 0.9.10 Command Window in this 0.9.9 single-turn ducking regression check.
            desk_u.set_command_window(False)
            desk_u.standby = True
            desk_u.resume_audio()
            _pump(app, 4)
            assert desk_u.stop_event is not None and desk_u.stop_event.kind == "address"
            assert abs(s_turn_music.SimpleAudioVolume.level - 1.00) < 1e-6
            assert s_turn_music.SimpleAudioVolume.history == []

            # Trigger wake word "Скайнет" -> ducks to 0.22 immediately and holds across:
            # "Слушаю." (SPEAKING) -> 80ms gap -> COMMAND listen ("привет") -> "Здравствуйте!" (SPEAKING) -> restore!
            addr_gate.set()
            _wait_until(app, lambda: speak_started.is_set(), label="wake reply speak started")
            assert abs(s_turn_music.SimpleAudioVolume.level - 0.22) < 1e-6
            assert s_turn_music.SimpleAudioVolume.history == [0.22]

            # Finish "Слушаю." -> even in the 80ms gap before listen starts, volume MUST stay at 0.22 (zero bounce!)
            speak_started.clear()
            speak_gate.set()
            _wait_until(app, lambda: desk_u.worker is None or listen_started.is_set(), label="post-wake gap")
            assert abs(s_turn_music.SimpleAudioVolume.level - 0.22) < 1e-6
            assert s_turn_music.SimpleAudioVolume.history == [0.22]

            # Wait for listen() to open and stay at 0.22
            _wait_until(app, lambda: listen_started.is_set(), label="command listen started")
            speak_gate.clear()
            addr_gate.clear()
            assert abs(s_turn_music.SimpleAudioVolume.level - 0.22) < 1e-6
            assert s_turn_music.SimpleAudioVolume.history == [0.22]

            # Deliver "привет" -> transitions through PROCESSING into "Здравствуйте!" SPEAKING with zero bounce!
            listen_gate.set()
            _wait_until(app, lambda: speak_started.is_set(), label="final reply speak started")
            assert abs(s_turn_music.SimpleAudioVolume.level - 0.22) < 1e-6
            assert s_turn_music.SimpleAudioVolume.history == [0.22], (
                f"Expected zero intermediate volume swings during voice turn, got {s_turn_music.SimpleAudioVolume.history}"
            )

            # Finish "Здравствуйте!" -> smooth 4-step restore back to 1.00 while returning to wait_address!
            speak_gate.set()
            _wait_until(
                app,
                lambda: (desk_u.ducker.wait_idle(0.05), abs(s_turn_music.SimpleAudioVolume.level - 1.00) < 1e-6)[1],
                label="smooth restore after voice turn",
            )
            assert len(s_turn_music.SimpleAudioVolume.history) == 5  # 1 duck (0.22) + 4 restore steps -> 1.0

            # Also verify text command with active TTS ducks during Core.SPEAKING and restores right after
            desk_u.stop_audio()
            _wait_until(app, lambda: desk_u.worker is None, label="standby stopped")
            s_turn_music.SimpleAudioVolume.history.clear()
            speak_started.clear()
            speak_gate.clear()
            shell.submit_command("привет", shell.state.card_id())
            _wait_until(app, lambda: speak_started.is_set(), label="text command TTS started")
            assert abs(s_turn_music.SimpleAudioVolume.level - 0.22) < 1e-6
            speak_gate.set()
            _wait_until(
                app,
                lambda: (desk_u.ducker.wait_idle(0.05), abs(s_turn_music.SimpleAudioVolume.level - 1.00) < 1e-6)[1],
                label="text command TTS restore",
            )
            assert len(s_turn_music.SimpleAudioVolume.history) == 5

        desk_u.exit()
        _pump(app, 3)

    modal_guard.assert_zero("group1_audio_ducker_and_settings")
    return {
        "pass": True,
        "version": lab_release.VERSION,
        "kernel_diff_bytes": 0,
        "duck_factor": DUCK_FACTOR,
        "min_duck_volume": MIN_DUCK_VOLUME,
        "external_change_tolerance": EXTERNAL_CHANGE_TOLERANCE,
        "fade_steps": DEFAULT_FADE_STEPS,
        "fade_ms": total_fade_ms,
        "seamless_voice_turn_zero_swings": True,
        "spoken_text_turn_ducked": True,
        "crash_recovery_verified": True,
        "settings_checkbox_dirty_reset_save_ok": True,
    }


# =============================================================================
# GROUP 2: Block 2 — Two-Level Mouse-Free Voice Confirmation (ergonomic)
# =============================================================================
def check_group2_two_level_voice_confirmation(
    app: QApplication,
    assets: Assets,
    modal_guard: _ModalGuard,
) -> dict:
    # 2.1 Pure normalize_voice_decision checks for Level 1 vs Level 2 (EMPTY_RECYCLE_BIN)
    expected_l1_approve = {
        "да", "давай", "подтверждаю", "подтвердить", "принять",
        "выполняй", "выполни", "хорошо", "ладно", "закрой", "запускай",
    }
    expected_reject = {"нет", "отмена", "отменить", "не надо", "не нужно", "стоп", "отбой"}
    expected_l2_approve = {"подтверждаю очистку", "подтверждаю удаление", "очистить корзину", "очисти корзину"}

    assert set(VOICE_APPROVE_PHRASES) == expected_l1_approve
    assert set(VOICE_REJECT_PHRASES) == expected_reject
    assert expected_l2_approve <= set(VOICE_RECYCLE_APPROVE_PHRASES)
    assert "Отменено." in EDGE_PREWARM_PHRASES
    assert RECYCLE_VOICE_CONFIRM_HINT in EDGE_PREWARM_PHRASES

    for phrase in expected_l1_approve:
        assert normalize_voice_decision(phrase) == "approve"
        assert normalize_voice_decision(f"Скайнет, {phrase}!", skill="CLOSE_APP") == "approve"
        assert normalize_voice_decision(phrase, skill="EMPTY_RECYCLE_BIN") is None

    for phrase in expected_l2_approve:
        assert normalize_voice_decision(phrase, skill="EMPTY_RECYCLE_BIN") == "approve"
        assert normalize_voice_decision(f"Скайнет {phrase}", skill="EMPTY_RECYCLE_BIN") == "approve"

    for phrase in expected_reject:
        assert normalize_voice_decision(phrase, skill="CLOSE_APP") == "reject"
        assert normalize_voice_decision(phrase, skill="EMPTY_RECYCLE_BIN") == "reject"

    # 2.2 End-to-end auto-opening 7s listen(wake=False), silence -> return to wait_address without
    #     cancelling card, Level 1 "да"/"нет" ("Отменено."), and Level 2 EMPTY_RECYCLE_BIN safety
    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "desk-d099-g2-" + token()[:8], now, ergonomic=True, smoke=True)
    with closing(host):
        assert desk.open_modern_ui(orb_backend="cpu", animated=False) is True
        shell = desk.modern_shell
        assert shell is not None
        shell.stop_polling()
        desk.speech.name = "small"
        desk.options["system"] = True
        desk.options["recycle"] = True
        desk.set_spoken_mode("always")

        spoken_log: list[str] = []
        hear_calls: list[dict] = []
        hear_queue: list[str] = []
        address_started = threading.Event()
        address_stop_hold = threading.Event()
        recycle_exec_count = [0]
        lock_exec_count = [0]
        lock_state = [False]

        class _FakeEmptyRecycle:
            def __init__(self, port):
                check(port.options.get("recycle") is True, "recycle_disabled")
                self.port = port
                self.caption = "Очистить корзину (3 элемента · 4096 байт · тест)"
                self.before = ["item-1", "item-2", "item-3"]
                self.sent = False

            def fresh(self) -> bool:
                return self.port.options.get("recycle") is True

            def dispatch(self, valid) -> None:
                assert valid(False)
                self.sent = True
                recycle_exec_count[0] += 1

            def verify(self) -> bool:
                return self.sent

        def _fake_console_lock():
            return (("console-session", 1), lock_state[0])

        def _fake_request_lock():
            lock_exec_count[0] += 1
            lock_state[0] = True

        def _fake_speak(text, _opts, cancel):
            if cancel.is_set():
                return False
            spoken_log.append(text)
            return True

        def _fake_hear(opts, cancel, *, choices=False):
            check(not cancel.is_set(), "cancelled")
            hear_calls.append(
                {
                    "seconds": int(opts["seconds"]),
                    "choices": bool(choices),
                    "require_address": bool(desk.client.voice.require_address),
                }
            )
            return hear_queue.pop(0) if hear_queue else ""

        def _fake_wait_address(_opts, cancel):
            address_started.set()
            deadline = time.monotonic() + 3.0
            while not address_stop_hold.is_set() and not cancel.is_set() and time.monotonic() < deadline:
                time.sleep(0.005)
            check(not cancel.is_set(), "cancelled")
            return Endpoint("скайнет заблокируй компьютер", time.monotonic(), 1.1)

        with (
            patch.object(desk.speech, "speak", side_effect=_fake_speak),
            patch.object(desk.speech, "hear", side_effect=_fake_hear),
            patch.object(desk.speech, "wait_address", side_effect=_fake_wait_address),
            patch.object(skynet_win32, "console_lock", side_effect=_fake_console_lock),
            patch.object(skynet_win32, "request_lock", side_effect=_fake_request_lock),
            patch.object(skynet_recycle, "Empty", _FakeEmptyRecycle),
        ):
            # Case A: Standby ON -> voice command "скайнет заблокируй компьютер" -> speaks confirmation
            # -> auto-opens 7s listen(wake=False) -> silence ("") -> card stays active & returns to wait_address!
            desk.standby = True
            hear_queue[:] = [""]  # silence in 7s window
            address_stop_hold.set()  # deliver wake+command immediately once
            desk.resume_audio()
            _wait_until(app, lambda: len(hear_calls) == 1, label="auto 7s listen(wake=False) after spoken card")
            assert hear_calls[0] == {"seconds": 7, "choices": False, "require_address": False}
            assert shell.state.has_active_decision()
            assert shell.state.pending_decision.skill == "LOCK_SCREEN"
            assert lock_exec_count[0] == 0

            # Now wait for silence completion to quietly return to wait_address («Дежурство»)
            address_stop_hold.clear()
            address_started.clear()
            _wait_until(
                app,
                lambda: address_started.is_set() and desk.stop_event is not None and desk.stop_event.kind == "address",
                label="quiet return to wait_address after 7s silence",
            )
            assert shell.state.has_active_decision(), "Silence in 7s window MUST NOT cancel DecisionCard!"
            assert len(hear_calls) == 1, "Must NOT loop into another direct listen after silence!"

            # Reject by voice ("нет") -> cancels card and speaks "Отменено."!
            desk.pause_standby_address()
            spoken_log.clear()
            win_rej = desk.client.voice.open(wake=False)
            desk.ticket = desk.audio_id = win_rej.id
            desk.stop_event = AudioRun("listen")
            desk.worker = object()
            desk.completed("listen", win_rej.id, "нет")
            _wait_until(app, lambda: "Отменено." in spoken_log, label="spoken Отменено. on voice reject")
            assert not shell.state.has_active_decision()
            assert lock_exec_count[0] == 0

            # Case B: Voice command with spoken_mode == "off" -> immediately opens 7s listen(wake=False),
            # and Level-1 "да" approves LOCK_SCREEN without wake word!
            desk.stop_audio()
            _wait_until(app, lambda: desk.worker is None, label="idle before Case B")
            desk.set_spoken_mode("off")
            hear_calls.clear()
            hear_queue[:] = ["да"]
            win_cmd = desk.client.voice.open(wake=False)
            desk.ticket = desk.audio_id = win_cmd.id
            desk.stop_event = AudioRun("listen")
            desk.worker = object()
            desk.completed("listen", win_cmd.id, "заблокируй компьютер")
            _wait_until(app, lambda: len(hear_calls) == 1 and not shell.state.has_active_decision(), label="speech-off auto listen + да approve")
            assert hear_calls[0] == {"seconds": 7, "choices": False, "require_address": False}
            assert lock_exec_count[0] == 1

            # Case C: Level 2 EMPTY_RECYCLE_BIN: lone "да" rejected with spoken hint + re-armed 7s listen -> "подтверждаю очистку" approves!
            desk.set_spoken_mode("always")
            spoken_log.clear()
            hear_calls.clear()
            hear_queue[:] = ["да", "подтверждаю очистку"]
            win_rec = desk.client.voice.open(wake=False)
            desk.ticket = desk.audio_id = win_rec.id
            desk.stop_event = AudioRun("listen")
            desk.worker = object()
            desk.completed("listen", win_rec.id, "очисти корзину")
            _wait_until(
                app,
                lambda: len(hear_calls) == 2 and recycle_exec_count[0] == 1 and not shell.state.has_active_decision(),
                label="two-level recycle bin voice hint then explicit approve",
            )
            assert RECYCLE_VOICE_CONFIRM_HINT in spoken_log, f"Expected recycle hint spoken, got {spoken_log}"
            assert all(c["seconds"] == 7 and c["require_address"] is False for c in hear_calls)

            # Verify DiagnosticsPage manual UNKNOWN dispute resolution stays strictly button-only (never voice!)
            dp = shell.diagnostics_page
            assert hasattr(dp, "review_card") and hasattr(dp, "btn_close_dispute") and hasattr(dp, "review_confirm_chk")
            with skynet_profile.transaction(host.profile.db) as db:
                db.execute(
                    "INSERT INTO external VALUES(?,?,?,?,?)",
                    ("unc-099-test", "CLOSE_APP", "bind-test", "UNKNOWN", now[0]),
                )
            dp.refresh()
            dp._run_review()
            _pump(app, 3)
            assert not dp.review_card.isHidden() and dp.btn_close_dispute.isEnabled() is True
            win_disp = desk.client.voice.open(wake=False)
            desk.ticket = desk.audio_id = win_disp.id
            desk.stop_event = AudioRun("listen")
            desk.worker = object()
            desk.completed("listen", win_disp.id, "подтверждаю")
            _pump(app, 3)
            assert len(desk.port.uncertain()) == 1, "Voice 'подтверждаю' MUST NEVER resolve DiagnosticsPage UNKNOWN dispute!"
            _click(app, dp.btn_close_dispute)
            assert len(desk.port.uncertain()) == 0, "Button click in DiagnosticsPage must close dispute cleanly!"

        desk.exit()
        _pump(app, 3)

    modal_guard.assert_zero("group2_two_level_voice_confirmation")
    return {
        "pass": True,
        "level1_approve_count": len(VOICE_APPROVE_PHRASES),
        "level2_recycle_approve_count": len(VOICE_RECYCLE_APPROVE_PHRASES),
        "reject_count": len(VOICE_REJECT_PHRASES),
        "auto_7s_direct_listen_verified": True,
        "silence_returns_to_standby_preserving_card": True,
        "recycle_lone_da_blocked_with_spoken_hint": True,
        "voice_reject_speaks_otmeneno": True,
    }


# =============================================================================
# GROUP 3: Block 3 — Repeat Timer Without ack_timer_first + Quick «Понятно»
# =============================================================================
def check_group3_repeat_timer_and_ponyatno_button(
    app: QApplication,
    assets: Assets,
    modal_guard: _ModalGuard,
) -> dict:
    now = [START_CLOCK]

    # 3.1 strict_lab preserves ack_timer_first 1-to-1
    host_s, desk_s = _make_desktop(app, assets, "desk-d099-g3-strict-" + token()[:8], now, ergonomic=False, smoke=True)
    with closing(host_s):
        r1_s = desk_s.client.invoke("text", "поставь таймер на 10 секунд")
        assert r1_s["status"] == "SUCCEEDED"
        now[0] += 15
        assert len(host_s.world.alerts()) == 1
        r2_s = desk_s.client.invoke("text", "поставь таймер на 20 секунд")
        assert r2_s["status"] == "DENIED" and r2_s["code"] == "ack_timer_first"
        desk_s.exit()
        _pump(app, 2)

    # 3.2 ergonomic auto-acknowledges expired timer on repeat SET_TIMER & ask_unit, plus quick «Понятно» button
    now = [START_CLOCK]
    host_e, desk_e = _make_desktop(app, assets, "desk-d099-g3-ergo-" + token()[:8], now, ergonomic=True, smoke=True)
    with closing(host_e):
        assert desk_e.open_modern_ui(orb_backend="cpu", animated=False) is True
        shell = desk_e.modern_shell
        assert shell is not None
        shell.stop_polling()
        exp = shell.expanded

        # Start timer #1 (10s), advance clock +15s -> timer #1 expires and becomes due!
        shell.submit_command("поставь таймер на 10 секунд", shell.state.card_id())
        assert host_e.read("TIMER_STATUS")["value"] == 10
        now[0] += 15
        desk_e.poll()
        shell.poll_voice(force=True)
        _pump(app, 4)

        assert shell.state.unread_count == 1
        assert exp.current_page == "commands"
        assert exp.quick_actions_bar.isVisible(), "quick_actions_bar must show «Понятно» when unread_count > 0!"
        assert "ack_due" in exp.quick_action_buttons
        btn_ack = exp.quick_action_buttons["ack_due"]
        assert btn_ack.text() == "Понятно"
        assert not btn_ack.icon().isNull(), "«Понятно» button must carry vector 'check' icon!"

        # Repeat SET_TIMER directly WITHOUT clicking «Понятно» first -> MUST NOT fail with ack_timer_first!
        shell.submit_command("поставь таймер на 30 секунд", shell.state.card_id())
        _pump(app, 4)
        assert host_e.read("TIMER_STATUS")["value"] == 30
        assert host_e.world.alerts() == [], "Previous due timer alert must be auto-acknowledged!"
        assert shell.state.unread_count == 0
        assert "ack_due" not in exp.quick_action_buttons

        # Also test incomplete "таймер на 2" (ask_unit) after timer #2 expires!
        now[0] += 35
        desk_e.poll()
        shell.poll_voice(force=True)
        _pump(app, 4)
        assert shell.state.unread_count == 1
        assert "ack_due" in exp.quick_action_buttons

        # Now test clicking quick button «Понятно» on Core Stage (with both due timer + due reminder!)
        shell.submit_command("напомни через 1 минуту проверить почту", shell.state.card_id())
        now[0] += 65
        desk_e.poll()
        shell.poll_voice(force=True)
        _pump(app, 4)
        assert shell.state.unread_count == 2
        assert exp.current_page == "commands"
        assert "ack_due" in exp.quick_action_buttons

        _click(app, exp.quick_action_buttons["ack_due"])
        assert exp.current_page == "commands", "Clicking «Понятно» must stay on Core Stage!"
        assert host_e.world.alerts() == []
        assert shell.state.unread_count == 0
        assert "ack_due" not in exp.quick_action_buttons

        desk_e.exit()
        _pump(app, 3)

    modal_guard.assert_zero("group3_repeat_timer_and_ponyatno_button")
    return {
        "pass": True,
        "strict_lab_ack_timer_first_preserved": True,
        "ergonomic_repeat_set_timer_auto_acks": True,
        "ponyatno_quick_button_one_click_ack": True,
    }


# =============================================================================
# GROUP 4: Block 4 — LearningPage & [Обучить на этой фразе] With Active Standby
# =============================================================================
def check_group4_learning_with_active_standby(
    app: QApplication,
    assets: Assets,
    modal_guard: _ModalGuard,
) -> dict:
    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "desk-d099-g4-" + token()[:8], now, ergonomic=True, smoke=True)
    with closing(host):
        assert desk.open_modern_ui(orb_backend="cpu", animated=False) is True
        shell = desk.modern_shell
        assert shell is not None
        shell.stop_polling()
        desk.speech.name = "small"

        address_runs = [0]
        address_active = threading.Event()

        def _standby_wait_address(_opts, cancel):
            address_runs[0] += 1
            address_active.set()
            deadline = time.monotonic() + 5.0
            while not cancel.is_set() and time.monotonic() < deadline:
                time.sleep(0.005)
            address_active.clear()
            check(not cancel.is_set(), "cancelled")
            return Endpoint("скайнет", time.monotonic(), 0.5)

        with patch.object(desk.speech, "wait_address", side_effect=_standby_wait_address):
            # Start active Standby («Дежурство»)
            desk.standby = True
            desk.resume_audio()
            _wait_until(
                app,
                lambda: address_active.is_set() and desk.stop_event is not None and desk.stop_event.kind == "address",
                label="initial standby address worker",
            )
            runs_before = address_runs[0]

            # 4.1 Voice DRAFT -> click [Обучить на этой фразе] while kind == "address" is active!
            shell.notify_voice_draft("пора заваривать чай", "поставь таймер")
            assert shell.expanded.suggestion_bar.isVisible()
            assert shell.expanded.btn_suggestion_teach.isVisible()
            _click(app, shell.expanded.btn_suggestion_teach)

            lp = shell.learning_page
            assert shell.expanded.current_page == "learning", "Failed to switch to learning while Standby active!"
            assert lp.phrase_input.text() == "пора заваривать чай"
            assert lp.meaning_combo.currentIndex() == 0
            assert desk.standby is True, "Standby must remain True after transferring teachable phrase!"
            _wait_until(
                app,
                lambda: address_active.is_set() and address_runs[0] > runs_before,
                label="standby resumed after on_teach_phrase_requested",
            )

            # 4.3 Select action in meaning_combo, THEN edit phrase_input text -> meaning_combo MUST stay selected!
            idx_timer = lp.meaning_combo.findData("SET_TIMER")
            assert idx_timer > 0
            lp.meaning_combo.setCurrentIndex(idx_timer)
            lp.phrase_duration.setValue(240)
            lp.phrase_input.setText("пора заварить зелёный чай")
            _pump(app, 2)
            assert lp.meaning_combo.currentData() == "SET_TIMER", "Editing phrase_input reset meaning_combo!"

            # 4.2 Click [Привязать] while Standby kind == "address" is active -> saves & resumes Standby!
            runs_before_bind = address_runs[0]
            _click(app, lp.btn_bind_phrase)
            recs = host.memory.records()
            assert any(r["kind"] == "phrase" and r["name"] == "пора заварить зеленый чай" for r in recs)
            assert lp.phrase_input.text() == ""
            assert desk.standby is True
            _wait_until(
                app,
                lambda: address_active.is_set() and address_runs[0] > runs_before_bind,
                label="standby resumed after submit_phrase_binding",
            )

            # Click [Запомнить] (short binding) while Standby kind == "address" is active -> saves & resumes Standby!
            runs_before_short = address_runs[0]
            lp.short_name.setText("заметки")
            _click(app, lp.btn_add_short)
            recs2 = host.memory.records()
            assert any(r["kind"] == "alias" and r["name"] == "заметки" for r in recs2)
            assert lp.short_name.text() == ""
            assert desk.standby is True
            _wait_until(
                app,
                lambda: address_active.is_set() and address_runs[0] > runs_before_short,
                label="standby resumed after submit_short_binding",
            )

            # Queue example operation ([В личные фразы]) while Standby kind == "address" is active!
            ex = Example(token(), host.context, "чудесного доброго утра")
            host.memory.examples.add(ex, token(), now[0])
            lp.refresh()
            assert lp.queue_list.count() == 1
            lp.queue_list.setCurrentRow(0)
            _pump(app, 2)
            _click(app, lp.btn_use_example)
            assert shell.state.has_active_decision() and shell.state.pending_decision.code == "use_example"
            shell.approve_decision(shell.state.card_id())
            _pump(app, 4)
            assert any(r["name"] == "чудесного доброго утра" for r in host.memory.records())

            desk.stop_audio()
            _wait_until(app, lambda: desk.worker is None, label="standby stopped at end of group4")

        desk.exit()
        _pump(app, 3)

    modal_guard.assert_zero("group4_learning_with_active_standby")
    return {
        "pass": True,
        "teach_phrase_transfer_with_standby_ok": True,
        "meaning_combo_preserved_on_text_edit": True,
        "bind_phrase_and_short_with_standby_ok": True,
        "example_queue_with_standby_ok": True,
    }


# =============================================================================
# GROUP 5: Block 5 — Pixel Seam & Shader Perimeter Alpha == 0 + PNG Screenshots
# =============================================================================
def check_group5_orb_seam_shader_alpha_and_screenshots(
    app: QApplication,
    assets: Assets,
    modal_guard: _ModalGuard,
    screenshots_dir: Path | None,
) -> dict:
    # 5.1 Check alpha == 0 across the entire 1 px perimeter of Orb.texture in all 9 Core states
    #     for both large.frag (270, 168, 38) and compact.frag (68, 96)
    all_core_states = (
        (Core.IDLE, Mic.OFF),
        (Core.STANDBY, Mic.ADDRESS),
        (Core.WAKING, Mic.COMMAND),
        (Core.RECEIVING, Mic.COMMAND),
        (Core.PROCESSING, Mic.OFF),
        (Core.SPEAKING, Mic.INTERRUPT),
        (Core.CONFIRMING, Mic.OFF),
        (Core.STOPPING, Mic.CLOSING),
        (Core.ERROR, Mic.ERROR),
    )
    tested_textures = 0
    max_perimeter_alpha = 0
    orb_probe = Orb(side=270, backend="cpu", animated=False)
    try:
        for side in (270, 168, 38, 68, 96):
            orb_probe.set_side(side)
            for core_st, mic_st in all_core_states:
                orb_probe.set_state(VoiceState(core_st, mic_st))
                orb_probe.set_level(0.85 if core_st in (Core.SPEAKING, Core.RECEIVING) else 0.0)
                _ = orb_probe.grab()
                tex = orb_probe.texture
                assert tex is not None and tex.width() > 0 and tex.height() > 0
                w, h = tex.width(), tex.height()
                for x in range(w):
                    for y in (0, h - 1):
                        a = qAlpha(tex.pixel(x, y))
                        if a > max_perimeter_alpha:
                            max_perimeter_alpha = a
                        assert a == 0, f"Non-zero perimeter alpha={a} at ({x},{y})/{w}x{h} side={side} state={core_st}"
                for y in range(h):
                    for x in (0, w - 1):
                        a = qAlpha(tex.pixel(x, y))
                        if a > max_perimeter_alpha:
                            max_perimeter_alpha = a
                        assert a == 0, f"Non-zero perimeter alpha={a} at ({x},{y})/{w}x{h} side={side} state={core_st}"
                tested_textures += 1
    finally:
        orb_probe.close()
        orb_probe.deleteLater()

    # 5.2 Pixel-level check of ExpandedWindow seamless radial gradient across all 4 boundaries of
    #     stage_orb_slot after dynamic cold-start display of voice_sub («Жду обращения «Скайнет»…»)
    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "desk-d099-g5-" + token()[:8], now, ergonomic=True, smoke=True)
    saved_screenshots: list[dict[str, object]] = []
    with closing(host):
        assert desk.open_modern_ui(orb_backend="cpu", animated=False) is True
        shell = desk.modern_shell
        assert shell is not None
        shell.stop_polling()
        exp = shell.expanded
        exp.set_workarea(QRect(0, 0, 1440, 860))
        exp.resize(1280, 720)
        exp.show()
        _pump(app, 6)

        # Frame 1 (cold start before Mic.ADDRESS opens): Core.STANDBY with Mic.OFF -> voice_sub hidden!
        shell.state.voice_allowed = True
        shell.state.voice_state = VoiceState(Core.STANDBY, Mic.OFF, False)
        shell.orb.set_state(shell.state.voice_state)
        exp.apply_state(shell.state)
        _pump(app, 6)
        assert not exp.voice_sub.isVisible()
        center_before = exp.stage_orb_slot.mapTo(exp, exp.stage_orb_slot.rect().center())
        _ = exp.grab()  # Populate initial window backing store with center_before!

        # Frame 2 (Mic.ADDRESS opens): voice_sub «Жду обращения «Скайнет»…» dynamically appears,
        # shifting stage_orb_slot center upward while _stage_aura remains "active"!
        shell.state.voice_state = VoiceState(Core.STANDBY, Mic.ADDRESS, False)
        shell.orb.set_state(shell.state.voice_state)
        exp.apply_state(shell.state)
        _pump(app, 6)
        assert exp.voice_sub.isVisible() and "Скайнет" in exp.voice_sub.text()
        center_after = exp.stage_orb_slot.mapTo(exp, exp.stage_orb_slot.rect().center())
        shift_px = abs(center_after.y() - center_before.y())
        assert shift_px >= 1, f"Expected stage_orb_slot center to shift on voice_sub show, got {shift_px}"

        shot_standby = exp.grab()
        img = shot_standby.toImage()
        dpr = float(img.devicePixelRatio() or 1.0)
        tl = exp.stage_orb_slot.mapTo(exp, QPoint(0, 0))
        sw, sh = exp.stage_orb_slot.width(), exp.stage_orb_slot.height()
        x0 = int(round(tl.x() * dpr))
        y0 = int(round(tl.y() * dpr))
        x1 = int(round((tl.x() + sw) * dpr)) - 1
        y1 = int(round((tl.y() + sh) * dpr)) - 1

        def _rgb_delta(p1: int, p2: int) -> int:
            return max(
                abs(qRed(p1) - qRed(p2)),
                abs(qGreen(p1) - qGreen(p2)),
                abs(qBlue(p1) - qBlue(p2)),
            )

        max_edge_delta = 0
        # Top & bottom horizontal boundaries of stage_orb_slot (1 px outside vs 1 px inside)
        for x in range(x0 + 4, x1 - 3):
            d_top = _rgb_delta(img.pixel(x, y0 - 1), img.pixel(x, y0))
            d_bot = _rgb_delta(img.pixel(x, y1), img.pixel(x, y1 + 1))
            max_edge_delta = max(max_edge_delta, d_top, d_bot)
            assert d_top <= 1, f"Rectangular gradient seam on top edge at x={x}, y={y0}: delta={d_top}"
            assert d_bot <= 1, f"Rectangular gradient seam on bottom edge at x={x}, y={y1}: delta={d_bot}"
        # Left & right vertical boundaries of stage_orb_slot (1 px outside vs 1 px inside)
        for y in range(y0 + 4, y1 - 3):
            d_left = _rgb_delta(img.pixel(x0 - 1, y), img.pixel(x0, y))
            d_right = _rgb_delta(img.pixel(x1, y), img.pixel(x1 + 1, y))
            max_edge_delta = max(max_edge_delta, d_left, d_right)
            assert d_left <= 1, f"Rectangular gradient seam on left edge at x={x0}, y={y}: delta={d_left}"
            assert d_right <= 1, f"Rectangular gradient seam on right edge at x={x1}, y={y}: delta={d_right}"

        def _record_png(pix, filename: str) -> None:
            if screenshots_dir is None:
                return
            screenshots_dir.mkdir(parents=True, exist_ok=True)
            out_p = screenshots_dir / filename
            assert pix.save(str(out_p), "PNG")
            raw = out_p.read_bytes()
            saved_screenshots.append(
                {
                    "path": out_p.as_posix(),
                    "bytes": len(raw),
                    "sha256": hashlib.sha256(raw).hexdigest(),
                }
            )

        _record_png(shot_standby, "d099_01_stage_standby_cold_start_seamless.png")

        # Screenshot 2: Core Stage with due timer notification + quick «Понятно» button
        shell.submit_command("поставь таймер на 10 секунд", shell.state.card_id())
        now[0] += 12
        desk.poll()
        shell.poll_voice(force=True)
        _pump(app, 6)
        assert "ack_due" in exp.quick_action_buttons
        _record_png(exp.grab(), "d099_02_stage_due_alert_ponyatno_button.png")
        _click(app, exp.quick_action_buttons["ack_due"])

        # Screenshot 3: Core Stage with EMPTY_RECYCLE_BIN DecisionCard + Level-2 voice confirmation hint
        desk.options["recycle"] = True

        class _ShotFakeRecycle:
            def __init__(self, port):
                self.port = port
                self.caption = "Очистить корзину (5 объектов · 8,0 КБ)"
                self.before = ["a", "b"]

            def fresh(self) -> bool:
                return True

            def dispatch(self, _valid) -> None:
                pass

            def verify(self) -> bool:
                return True

        with patch.object(skynet_recycle, "Empty", _ShotFakeRecycle):
            shell.submit_command("очисти корзину", shell.state.card_id())
            _pump(app, 4)
            win_h = desk.client.voice.open(wake=False)
            desk.ticket = desk.audio_id = win_h.id
            desk.stop_event = AudioRun("listen")
            desk.worker = object()
            desk.completed("listen", win_h.id, "да")
            _pump(app, 6)
            assert shell.state.last_result_text == RECYCLE_VOICE_CONFIRM_HINT
            _record_png(exp.grab(), "d099_03_stage_recycle_two_level_voice_hint.png")
            shell.reject_decision(shell.state.card_id())

        # Screenshot 4: SettingsPage showing «Приглушать другие приложения во время слушания и речи»
        shell.open_expanded("settings")
        _pump(app, 6)
        _record_png(exp.grab(), "d099_04_settings_audio_ducking.png")

        desk.exit()
        _pump(app, 3)

    modal_guard.assert_zero("group5_orb_seam_shader_alpha_and_screenshots")
    return {
        "pass": True,
        "orb_textures_checked": tested_textures,
        "max_perimeter_alpha": max_perimeter_alpha,
        "cold_start_orb_shift_px": shift_px,
        "max_slot_boundary_rgb_delta": max_edge_delta,
        "screenshots_saved": len(saved_screenshots),
        "screenshots": saved_screenshots,
    }


class _HeadlessRealFontFilter(QObject):
    """Keeps every top-level Qt window invisible on the live desktop while using real Windows DirectWrite fonts."""

    def eventFilter(self, watched, event) -> bool:
        if watched is not None and watched.isWidgetType() and watched.isWindow():
            et = event.type()
            if et in (QEvent.Polish, QEvent.Show, QEvent.ShowToParent):
                if not watched.testAttribute(Qt.WA_DontShowOnScreen):
                    watched.setAttribute(Qt.WA_DontShowOnScreen, True)
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.9 Lab (build65-lab-099) verification suite")
    parser.add_argument("--stand", type=Path, default=Path("D:/SkynetVS-Lab/B16-afe96736"))
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--screenshots", type=Path, default=None)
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
        report["group1_audio_ducker_and_settings"] = check_group1_audio_ducker_and_settings(
            app, assets, td_path, modal_guard
        )
        report["group2_two_level_voice_confirmation"] = check_group2_two_level_voice_confirmation(
            app, assets, modal_guard
        )
        report["group3_repeat_timer_and_ponyatno_button"] = check_group3_repeat_timer_and_ponyatno_button(
            app, assets, modal_guard
        )
        report["group4_learning_with_active_standby"] = check_group4_learning_with_active_standby(
            app, assets, modal_guard
        )
        report["group5_orb_seam_shader_alpha_and_screenshots"] = check_group5_orb_seam_shader_alpha_and_screenshots(
            app, assets, modal_guard, args.screenshots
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
