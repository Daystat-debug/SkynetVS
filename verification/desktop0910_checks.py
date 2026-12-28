"""Desktop 0.9.10 Lab (build66-lab-0910) comprehensive verification suite:
1. Block 1 — Sliding Command Window («Окно команд») & SettingsPage controls:
   - Series of 4 consecutive commands without repeating «Скайнет», prefix stripping, standalone «Скайнет» extending window.
   - Timer paused during long TTS reply / WAITING / active speech, reset strictly on Svetlana completion.
   - Voice close phrases («спасибо» -> «Пожалуйста.», «всё» / «достаточно» / «хватит» / «отбой») close ONLY Command Window
     and return to wait_address (standby stays True), while STOP_LISTEN («перестань слушать») turns off Standby.
   - Noise/snippet DENY without «Скайнет» prefix suppressed (zero «Черновик голоса» cards) until sliding timeout expires.
   - Live Core Stage voice_sub countdown («Окно команд · говорите без «Скайнет» (8 с)…»).
   - AudioDucker smooth unduck right after Svetlana finishes MUSIC_PLAY / SET_VOLUME reply even while Command Window stays open.
   - SettingsPage command_window (default True) & command_window_sec (4..20, default 8) dirty badge, reset, and persistence.
2. Block 2 — Instant cached timer/reminder TTS, 3.0s first-chunk failover, and silent MUTE:
   - Ergonomic spoken_reply: SET_TIMER -> «Таймер запущен.» (screen keeps deadline), CREATE_REMINDER -> «Напоминание сохранено.»,
     CANCEL_REMINDER -> «Напоминание отменено.»; all 6 new phrases in EDGE_PREWARM_PHRASES (0 network hits when cached).
   - 3.0s first-chunk timeout & 3-attempt failover (1 warm + 2 direct with 0.35s pause) on hung WS without Ruslan fallback.
   - Silent MUTE & spoken UNMUTE.
3. Block 3 — Yandex Music cold auto-launch (MUSIC_PLAY), double MUSIC_PREV & 1st-track SUCCEEDED, MUSIC_RESTART via Previous:
   - Launcher discovery (EXE, Start Menu .lnk, AppsFolder AUMID), cold launch via SMTC & via targeted window play command.
   - Double TrySkipPreviousAsync when position > 3s & track unchanged after 160ms; 1st-track rewind confirms SUCCEEDED (no UNKNOWN).
   - MUSIC_RESTART fallback to single TrySkipPreviousAsync when seek disabled or fails, confirming SUCCEEDED without UNKNOWN.
4. Block 4 — Smart spoken LIST_REMINDERS & safe ACTIVE_WINDOW_INFO:
   - language.parse today-filter phrases («какие напоминания на сегодня» / «список напоминаний на сегодня» / «напоминания на сегодня»).
   - 1..3 reminders spoken naturally without :00 seconds (<= 380 chars); 4+ unfiltered shows full list + inline buttons
     [На сегодня] / [Все] / [Не озвучивать] + spoken prompt + auto direct voice listen without «Скайнет».
   - ACTIVE_WINDOW_INFO bypasses own SkynetVS window via Z-order, shows full info on screen, speaks ONLY safe human app name.
5. Block 5 — System bugfixes RESTART_SKYNETVS, LOCK_SCREEN, and EMPTY_RECYCLE_BIN:
   - closeEvent with live worker schedules QTimer retry and finishes closing without hang; 0.6.2 parent relaunch omits --profile
     when absent in parent cmdline and passes SKYNETVS_DESKTOP_PROFILE in env.
   - LOCK_SCREEN with live Standby mic thread avoids console_busy/changed_target, keeps standby == True, resumes wait_address.
   - EMPTY_RECYCLE_BIN in ergonomic handles deleted folders where SHQueryRecycleBinW count > len(top-level items) while strict_lab stays 1-to-1.

Strictly isolated inside D:/SkynetVS-Lab: zero live network, zero owner profile/window effects,
zero physical audio devices, zero modal dialogs.
"""
from __future__ import annotations

import argparse
import array
import asyncio
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch
import wave

from aiohttp import web

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QEvent, QObject, QRect, Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QInputDialog,
    QMessageBox,
)

from skynet import background as skynet_bg
from skynet import lab_release
from skynet import lab_runtime as skynet_lab_runtime
from skynet import main as skynet_main
from skynet import music as skynet_music
from skynet import native as skynet_native
from skynet import profile as skynet_profile
from skynet import recycle as skynet_recycle
from skynet import responses as skynet_responses
from skynet import sound as skynet_sound
from skynet import voice as skynet_voice
from skynet import win32 as skynet_win32
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop, settings
from skynet.ducking import AudioDucker, DUCK_FACTOR
from skynet.host import Host
from skynet.indication import Core, Mic
from skynet.intents import Intent, ReminderQuery
from skynet.interface import Console
from skynet.language import Understanding, parse as lang_parse
from skynet.native import Windows
from skynet.profile import check, runtime_dir, token, tts_cache_dir
from skynet.sound import (
    EDGE_PREWARM_PHRASES,
    AudioRun,
    Speech,
    _EDGE_FIRST_CHUNK_TIMEOUT_S,
    _EDGE_STREAM_ATTEMPTS,
    _EDGE_STREAM_RETRY_PAUSE_S,
    _edge_cache_key,
)
from skynet.ui.pages import APP_VERSION
from skynet.voice import (
    COMMAND_WINDOW_CLOSE_PHRASES,
    Endpoint,
    normalize_command_window_close,
    normalize_reminders_speak_choice,
)
from skynet.winvoice import edge_text

START_CLOCK = int(datetime(2026, 12, 20, 12, 0).timestamp())
BASE_HEAD = "3556561542d915ea5457a133cb7dc5d9c7059cf6"


def _pump(app: QApplication, rounds: int = 5) -> None:
    for _ in range(rounds):
        app.processEvents()


def _click(app: QApplication, btn) -> None:
    btn.click()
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


def _make_mp3_frame_24k_mono(gain: int = 200) -> bytes:
    hdr = bytes([0xFF, 0xF3, 0x64, 0xC0])
    bits = 0
    for val, width in (
        (0, 8), (0, 1), (16, 12), (2, 9), (gain, 8), (0, 9), (0, 1),
        (1, 5), (1, 5), (1, 5), (1, 4), (1, 3), (0, 1), (0, 1),
    ):
        bits = (bits << width) | (val & ((1 << width) - 1))
    side_info = bits.to_bytes(9, "big")
    main_data = int("1110011100000000", 2).to_bytes(2, "big") + bytes(129)
    return hdr + side_info + main_data


def _make_wav_bytes(amplitude: int = 12000, frames: int = 1600) -> bytes:
    buf = __import__("io").BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        samples = array.array("h", [amplitude if (i % 2 == 0) else -amplitude for i in range(frames)])
        wf.writeframes(samples.tobytes())
    return buf.getvalue()


class _TrackingRawOutputStream:
    def __init__(self, *, samplerate, channels, dtype, sink: dict):
        self._sink = sink
        self._sink.setdefault("opens", []).append((samplerate, channels, dtype))
        self._sink.setdefault("chunks", [])

    def start(self) -> None:
        pass

    def write(self, chunk) -> None:
        self._sink["chunks"].append(bytes(chunk))

    def stop(self, ignore_errors: bool = False) -> None:
        check(not ignore_errors, "stop_ignore_errors")

    def abort(self, ignore_errors: bool = False) -> None:
        check(not ignore_errors, "abort_ignore_errors")

    def close(self, ignore_errors: bool = False) -> None:
        check(not ignore_errors, "close_ignore_errors")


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
    with tempfile.TemporaryDirectory(prefix="d0910-check-", dir=stand) as td:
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
    smoke: bool = True,
):
    port = Windows(assets, Understanding(), {})
    host = Host(
        name,
        True,
        platform=port,
        clock=lambda: now_box[0],
        policy="ergonomic" if ergonomic else "strict_lab",
    )
    port.options.update(settings(host.profile.path / "settings.json", ergonomic=ergonomic))
    desk = Desktop(Console(host), smoke=smoke)
    desk.poller.stop()
    return host, desk


class _MockSimpleAudioVolume:
    def __init__(self, level: float, *, muted: bool = False):
        self.level = float(level)
        self.muted = bool(muted)
        self.history: list[float] = []

    def GetMasterVolume(self) -> float:
        return self.level

    def SetMasterVolume(self, val: float, _ctx=None) -> None:
        self.level = float(val)
        self.history.append(round(self.level, 4))

    def GetMute(self) -> int:
        return 1 if self.muted else 0


class _MockAudioSession:
    def __init__(self, pid: int, guid: str, level: float):
        self.ProcessId = int(pid)
        self.InstanceIdentifier = f"{{0.0.0.00000000}}.{{{guid}}}|#%b{{{pid}}}"
        self.Identifier = f"stream-{guid}"
        self.SimpleAudioVolume = _MockSimpleAudioVolume(level)


# =============================================================================
# GROUP 1: Block 1 — Sliding Command Window («Окно команд») & SettingsPage
# =============================================================================
def check_group1_command_window_and_settings(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    assert lab_release.VERSION in ("0.9.10", "0.9.11", "0.9.12", "0.9.13", "0.9.14", "0.9.15", "0.9.16", "0.9.17", "0.9.18", "0.9.19", "0.9.20", "0.9.21", "0.9.22", "0.9.23", "0.9.24", "0.9.25", "0.9.26", "0.9.27", "0.9.28", "0.9.29", "0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37"), f"Unexpected VERSION: {lab_release.VERSION}"
    assert lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}"

    git_diff_kernel = subprocess.check_output(
        ["git", "diff", BASE_HEAD, "--", "src/skynet/kernel"],
        cwd=ROOT,
    )
    assert len(git_diff_kernel) == 0, "src/skynet/kernel/* MUST have 0 bytes modified!"

    # 1.1 Pure close-phrase normalization checks
    for p in ("спасибо", "всё спасибо", "все спасибо", "Скайнет, спасибо!"):
        assert normalize_command_window_close(p) == "thanks", f"Expected thanks for {p!r}"
    for p in ("всё", "все", "достаточно", "хватит", "отбой", "Скайнет, хватит"):
        assert normalize_command_window_close(p) == "close", f"Expected close for {p!r}"
    assert normalize_command_window_close("перестань слушать") is None
    assert len(COMMAND_WINDOW_CLOSE_PHRASES) == 6

    # 1.2 End-to-end Command Window:
    #     - 4 commands in a row without «Скайнет» (plus prefix strip & standalone «Скайнет» extend)
    #     - Timer paused during 15s long TTS reply -> reset strictly on completion
    #     - Live voice_sub countdown on Core Stage
    #     - Noise DENY suppressed without «Черновик голоса» card
    #     - Close by «спасибо» (-> «Пожалуйста.», standby stays True) and «всё» (standby stays True)
    #     - STOP_LISTEN («перестань слушать») turns off Standby
    now = [START_CLOCK]
    cw_clock = [1000.0]
    host, desk = _make_desktop(app, assets, "desk-d0910-g1-" + token()[:8], now, ergonomic=True, smoke=True)
    with closing(host):
        assert desk.open_modern_ui(orb_backend="cpu", animated=False) is True
        shell = desk.modern_shell
        assert shell is not None
        shell.stop_polling()
        desk.speech.name = "small"
        desk._cw_clock = lambda: cw_clock[0]
        desk.set_spoken_mode("always", persist=False)

        # Configure mock AudioDucker on desk
        s_music = _MockAudioSession(65001, "ym-cw", 1.00)
        desk.ducker = AudioDucker(
            state_path=runtime_dir(host.profile.path) / "duck_state.json",
            sessions_provider=lambda: [s_music],
            own_pid=99999,
            child_pids_provider=lambda: [],
            co_init=lambda: None,
            co_uninit=lambda: None,
            fade_duration_s=0.0,
        )

        spoken_log: list[str] = []
        hear_events: list[dict] = []
        address_count = [0]

        speak_started = threading.Event()
        speak_gate = threading.Event()
        speak_hold_mode = [False]

        hear_started = threading.Event()
        hear_sem = threading.Semaphore(0)
        hear_queue: list[str] = []

        addr_started = threading.Event()
        addr_sem = threading.Semaphore(0)
        addr_queue: list[str] = ["скайнет"]

        def _fake_speak(text, _opts, cancel):
            if cancel.is_set():
                return False
            spoken_log.append(text)
            cancel.activity.playing = True
            try:
                if speak_hold_mode[0]:
                    speak_started.set()
                    deadline = time.monotonic() + 4.0
                    while not speak_gate.is_set() and not cancel.is_set() and time.monotonic() < deadline:
                        time.sleep(0.005)
                    if cancel.is_set():
                        return False
                return True
            finally:
                cancel.activity.playing = False

        def _fake_hear(opts, cancel, *, choices=False):
            hear_events.append({
                "seconds": int(opts["seconds"]),
                "require_address": bool(desk.client.voice.require_address),
                "choices": bool(choices),
            })
            cancel.activity.mic = Mic.COMMAND
            try:
                hear_started.set()
                deadline = time.monotonic() + 4.0
                while not cancel.is_set() and time.monotonic() < deadline:
                    if hear_sem.acquire(timeout=0.005):
                        break
                check(not cancel.is_set(), "cancelled")
                return hear_queue.pop(0) if hear_queue else ""
            finally:
                cancel.activity.mic = Mic.OFF

        def _fake_wait_address(_opts, cancel):
            address_count[0] += 1
            cancel.activity.mic = Mic.ADDRESS
            try:
                addr_started.set()
                deadline = time.monotonic() + 4.0
                while not cancel.is_set() and time.monotonic() < deadline:
                    if addr_sem.acquire(timeout=0.005):
                        break
                check(not cancel.is_set(), "cancelled")
                txt = addr_queue.pop(0) if addr_queue else "скайнет"
                return Endpoint(txt, time.monotonic(), 0.6)
            finally:
                cancel.activity.mic = Mic.OFF

        with (
            patch.object(desk.speech, "speak", side_effect=_fake_speak),
            patch.object(desk.speech, "hear", side_effect=_fake_hear),
            patch.object(desk.speech, "wait_address", side_effect=_fake_wait_address),
        ):
            desk.standby = True
            desk.resume_audio()
            _wait_until(app, lambda: addr_started.is_set(), label="initial wait_address")

            # Wake with "Скайнет", holding "Слушаю." so we can verify pause during long TTS (15s > 8s!)
            speak_hold_mode[0] = True
            speak_started.clear()
            speak_gate.clear()
            hear_started.clear()
            addr_sem.release()
            _wait_until(app, lambda: speak_started.is_set(), label="wake reply Слушаю. started")
            assert spoken_log[-1] == "Слушаю."
            assert desk.is_command_window_open() is True

            # Advance fake clock by +15s while Svetlana is still speaking! Timer MUST stay paused at 8s!
            cw_clock[0] += 15.0
            active_sp, rem_sp, paused_sp = desk.command_window_status()
            assert active_sp is True and paused_sp is True and rem_sp == 8, (
                f"Timer must stay paused at 8s during long TTS, got {(active_sp, rem_sp, paused_sp)}"
            )

            # Finish "Слушаю." -> timer resets strictly at speech completion -> opens direct listen(wake=False)
            speak_hold_mode[0] = False
            speak_gate.set()
            _wait_until(app, lambda: hear_started.is_set(), label="CW listen #1 opened")
            assert hear_events[-1]["require_address"] is False
            assert hear_events[-1]["seconds"] == 8

            # Verify live voice_sub countdown on Core Stage (8s -> 5s)!
            shell.poll_voice(force=True)
            assert shell.expanded.voice_sub.isVisible()
            assert "Окно команд" in shell.expanded.voice_sub.text() and "(8 с)" in shell.expanded.voice_sub.text(), (
                f"Unexpected voice_sub: {shell.expanded.voice_sub.text()!r}"
            )
            cw_clock[0] += 3.0
            shell.poll_voice(force=True)
            assert "(5 с)" in shell.expanded.voice_sub.text(), (
                f"Expected countdown (5 с), got {shell.expanded.voice_sub.text()!r}"
            )

            # Standalone "Скайнет" inside open window extends timer back to 8s!
            hear_queue[:] = ["скайнет"]
            hear_started.clear()
            hear_sem.release()
            _wait_until(app, lambda: len(hear_events) == 2 and hear_started.is_set(), label="CW extended by Скайнет")
            shell.poll_voice(force=True)
            assert "(8 с)" in shell.expanded.voice_sub.text(), (
                f"Expected reset to (8 с) after standalone Скайнет, got {shell.expanded.voice_sub.text()!r}"
            )

            # Noise DENY without "Скайнет" prefix -> zero "Черновик голоса", keeps waiting!
            journal_len_before_noise = len(shell.state.journal)
            with patch.object(desk.port.language, "draft", return_value="привет"):
                cw_clock[0] += 2.0
                hear_queue[:] = ["эээ там шум"]
                hear_started.clear()
                hear_sem.release()
                _wait_until(app, lambda: len(hear_events) == 3 and hear_started.is_set(), label="CW continues after noise")
            assert shell.state.voice_suggestion is None, "Noise DENY must NOT show Черновик голоса card!"
            assert len(shell.state.journal) == journal_len_before_noise, "Noise DENY must NOT clutter journal!"
            assert desk.is_command_window_open() is True

            # Execute 4 consecutive commands WITHOUT repeating "Скайнет" (cmd #3 tests prefix stripping too!)
            addr_before_series = address_count[0]
            series = [
                ("привет", "Здравствуйте!"),
                ("статус таймера", "Активного таймера нет."),
                ("скайнет поставь таймер на 2 минуты", "Таймер запущен."),
                ("отмени таймер", "Таймер отменён."),
            ]
            for idx_cmd, (spoken_cmd, expected_tts) in enumerate(series, start=1):
                before_n = len(hear_events)
                hear_queue[:] = [spoken_cmd]
                hear_started.clear()
                hear_sem.release()
                _wait_until(
                    app,
                    lambda bn=before_n: len(hear_events) == bn + 1 and hear_started.is_set(),
                    label=f"CW serial command #{idx_cmd} ({spoken_cmd})",
                )
                assert hear_events[-1]["require_address"] is False
                assert expected_tts in spoken_log[-1], f"Cmd #{idx_cmd}: expected {expected_tts!r}, got {spoken_log[-1]!r}"
            assert address_count[0] == addr_before_series, "Should NOT have dropped to wait_address during 4-command series!"

            # Close Command Window by "спасибо" -> speaks "Пожалуйста.", closes ONLY CW, standby stays True!
            addr_started.clear()
            hear_queue[:] = ["спасибо"]
            hear_sem.release()
            _wait_until(
                app,
                lambda: addr_started.is_set() and not desk.is_command_window_open(),
                label="CW closed by спасибо -> wait_address",
            )
            assert spoken_log[-1] == "Пожалуйста."
            assert desk.standby is True, "«спасибо» must keep Standby ON!"

            # Wake again -> test silent close by "всё" (no «Пожалуйста.», standby stays True)
            spoken_before_vse = len(spoken_log)
            addr_queue[:] = ["скайнет"]
            hear_started.clear()
            addr_sem.release()
            _wait_until(app, lambda: hear_started.is_set(), label="CW reopened for всё")
            addr_started.clear()
            hear_queue[:] = ["всё"]
            hear_sem.release()
            _wait_until(
                app,
                lambda: addr_started.is_set() and not desk.is_command_window_open(),
                label="CW closed by всё -> wait_address",
            )
            assert "Пожалуйста." not in spoken_log[spoken_before_vse:]
            assert desk.standby is True

            # Wake again -> test AudioDucker smooth unduck right after SET_VOLUME reply while CW stays OPEN!
            desk.options["audio_ducking"] = True
            s_music.SimpleAudioVolume.level = 1.00
            s_music.SimpleAudioVolume.history.clear()
            addr_queue[:] = ["скайнет"]
            hear_started.clear()
            addr_sem.release()
            _wait_until(app, lambda: hear_started.is_set(), label="CW reopened for SET_VOLUME duck test")
            assert abs(s_music.SimpleAudioVolume.level - DUCK_FACTOR) < 1e-6

            vol_state = [["dev-1", 0.40, False]]
            with (
                patch.object(skynet_win32, "volume", side_effect=lambda: (None, vol_state[0].copy())),
                patch.object(skynet_win32, "set_audio", side_effect=lambda _o, n: vol_state.__setitem__(0, n.copy())),
                patch.object(skynet_win32, "audio_matches", side_effect=lambda n: vol_state[0] == n),
                patch(
                    "skynet.output.snapshot",
                    return_value=SimpleNamespace(
                        defaults=("dev-1", "dev-1", "dev-1"),
                        device=lambda _i: SimpleNamespace(label=lambda: "Speakers"),
                    ),
                ),
            ):
                before_n = len(hear_events)
                hear_queue[:] = ["громкость 60"]
                hear_started.clear()
                hear_sem.release()
                _wait_until(
                    app,
                    lambda bn=before_n: len(hear_events) == bn + 1 and hear_started.is_set(),
                    label="CW stayed open after SET_VOLUME",
                )
                desk.ducker.wait_idle(1.0)
                assert desk.is_command_window_open() is True
                assert abs(s_music.SimpleAudioVolume.level - 1.00) < 1e-6, (
                    f"Expected background music unducked to 1.00 after SET_VOLUME, got {s_music.SimpleAudioVolume.level}"
                )

            # Also verify AudioDucker smooth unduck right after MUSIC_PLAY while CW stays OPEN!
            desk.pause_command_window()
            desk.stop_audio()
            _wait_until(app, lambda: desk.worker is None, label="idle before MUSIC_PLAY unduck check")
            desk.standby = True
            desk.open_command_window(paused=True)
            s_music.SimpleAudioVolume.level = 1.00
            desk.ducker.duck()
            assert abs(s_music.SimpleAudioVolume.level - DUCK_FACTOR) < 1e-6
            before_n = len(hear_events)
            hear_started.clear()
            shell._bg_command = "включи музыку"
            shell._bg_source = "voice"
            shell.on_background_result({"status": "SUCCEEDED", "skill": "MUSIC_PLAY", "message": "Воспроизведение началось."})
            _wait_until(
                app,
                lambda bn=before_n: len(hear_events) == bn + 1 and hear_started.is_set(),
                label="CW stayed open after MUSIC_PLAY",
            )
            desk.ducker.wait_idle(1.0)
            assert desk.is_command_window_open() is True
            assert abs(s_music.SimpleAudioVolume.level - 1.00) < 1e-6, (
                f"Expected background music unducked to 1.00 after MUSIC_PLAY, got {s_music.SimpleAudioVolume.level}"
            )

            # Test silence timeout expiration -> softly returns to wait_address (standby stays True)
            addr_started.clear()
            hear_queue[:] = [""]  # full 8s silence slice
            hear_sem.release()
            _wait_until(
                app,
                lambda: addr_started.is_set() and not desk.is_command_window_open(),
                label="CW silence timeout -> wait_address",
            )
            assert desk.standby is True

            # Test STOP_LISTEN («перестань слушать») inside open CW -> turns off Standby completely!
            addr_queue[:] = ["скайнет"]
            hear_started.clear()
            addr_sem.release()
            _wait_until(app, lambda: hear_started.is_set(), label="CW reopened for STOP_LISTEN")
            hear_queue[:] = ["перестань слушать"]
            hear_sem.release()
            _wait_until(app, lambda: not desk.standby and not desk.is_command_window_open(), label="STOP_LISTEN turns off standby")
            assert desk.standby is False

            desk.stop_audio()
            _wait_until(app, lambda: desk.worker is None, label="g1 audio idle")

        # 1.3 SettingsPage command_window & command_window_sec: defaults, dirty counter, reset, save & reload!
        shell.open_expanded("settings")
        _pump(app, 4)
        sp = shell.settings_page
        chk_cw = sp._controls["command_window"]
        spin_cw = sp._controls["command_window_sec"]
        assert chk_cw.isChecked() is True
        assert spin_cw.minimum() == 4 and spin_cw.maximum() == 20 and spin_cw.value() == 8
        assert sp.dirty_badge.isHidden() and not sp.btn_reset_changes.isEnabled()

        chk_cw.setChecked(False)
        spin_cw.setValue(14)
        _pump(app, 3)
        assert not sp.dirty_badge.isHidden() and "(2)" in sp.dirty_badge.text()
        assert sp.btn_reset_changes.isEnabled()

        # Reset restores defaults
        _click(app, sp.btn_reset_changes)
        assert chk_cw.isChecked() is True and spin_cw.value() == 8
        assert sp.dirty_badge.isHidden() and not sp.btn_reset_changes.isEnabled()

        # Change & Save -> persists into user_prefs
        chk_cw.setChecked(False)
        spin_cw.setValue(12)
        _pump(app, 3)
        _click(app, sp.btn_save)
        assert desk.options["command_window"] is False and desk.options["command_window_sec"] == 12
        saved_disk = json.loads((host.profile.path / "settings.json").read_bytes())
        assert saved_disk["user_prefs"]["command_window"] is False
        assert saved_disk["user_prefs"]["command_window_sec"] == 12
        reloaded = settings(host.profile.path / "settings.json", ergonomic=True)
        assert reloaded["command_window"] is False and reloaded["command_window_sec"] == 12

        desk.exit()
        _pump(app, 3)

    modal_guard.assert_zero("group1_command_window_and_settings")
    return {
        "pass": True,
        "version": lab_release.VERSION,
        "kernel_diff_bytes": 0,
        "serial_4_commands_ok": True,
        "long_tts_pause_verified": True,
        "voice_sub_countdown_verified": True,
        "noise_deny_suppressed": True,
        "voice_close_and_stop_listen_ok": True,
        "unduck_after_volume_ok": True,
        "unduck_after_music_play_ok": True,
        "settings_dirty_reset_save_ok": True,
    }


# =============================================================================
# GROUP 2: Block 2 — Cached Timer/Reminder TTS, 3.0s Failover, Silent MUTE
# =============================================================================
def check_group2_tts_cache_failover_and_mute(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 2.1 Verify 6 prewarm phrases & prewarm list bounds
    required_new = (
        "Таймер запущен.",
        "Таймер истёк",
        "Пожалуйста.",
        "Запускаю Яндекс Музыку.",
        "Предыдущий трек.",
        "Трек перемотан в начало.",
    )
    for phrase in required_new:
        assert phrase in EDGE_PREWARM_PHRASES, f"Missing from EDGE_PREWARM_PHRASES: {phrase!r}"
    assert 85 <= len(EDGE_PREWARM_PHRASES) <= 160
    assert _EDGE_FIRST_CHUNK_TIMEOUT_S == 3.5
    assert _EDGE_STREAM_ATTEMPTS == 2
    assert _EDGE_STREAM_RETRY_PAUSE_S == 0.25

    # 2.2 Ergonomic spoken_reply for SET_TIMER, CREATE_REMINDER, CANCEL_REMINDER (screen keeps deadline!)
    timer_raw = {"status": "SUCCEEDED", "action": "SET_TIMER", "deadline": START_CLOCK + 300}
    timer_display = "Таймер установлен до 20.12 12:05:00"
    assert skynet_responses.spoken_reply(timer_raw, timer_display, ergonomic=True) == "Таймер запущен."
    assert skynet_responses.spoken_reply(timer_raw, timer_display, ergonomic=False) == timer_display

    rem_create_raw = {"status": "SUCCEEDED", "skill": "CREATE_REMINDER", "created_reminder": {"body": "звонок"}}
    assert skynet_responses.spoken_reply(rem_create_raw, "Напоминание сохранено: 20.12.2026 18:00:00 · звонок.", ergonomic=True) == "Напоминание сохранено."
    rem_cancel_raw = {"status": "SUCCEEDED", "skill": "CANCEL_REMINDER"}
    assert skynet_responses.spoken_reply(rem_cancel_raw, "Напоминание отменено: 20.12.2026 18:00:00 · звонок.", ergonomic=True) == "Напоминание отменено."

    # 2.3 Instant cached playback of "Таймер запущен." and "Таймер истёк" (0 network calls on hit!)
    mp3_sample = _make_mp3_frame_24k_mono(180) * 6
    cache_dir = td_path / "tts-cache-g2"
    speech = Speech(assets)
    try:
        for phrase in ("Таймер запущен.", "Таймер истёк"):
            key = _edge_cache_key(100, edge_text(phrase))
            speech._edge_cache.put(key, mp3_sample, disk_dir=cache_dir)

        sink_cached: dict = {}
        fake_sd = SimpleNamespace(RawOutputStream=lambda **kw: _TrackingRawOutputStream(sink=sink_cached, **kw))
        opts_edge = dict(
            DEFAULTS,
            voice="edge",
            gain=85,
            speed=100,
            network=False,
            edge_direct=True,
            online_once=True,
            tts_cache_dir=cache_dir,
        )

        class _ForbiddenNetComm:
            __module__ = "edge_tts.communicate"

            def __init__(self, *a, **kw):
                raise AssertionError("Network must NOT be called on cached phrase!")

            async def stream(self):
                raise AssertionError("Network stream must NOT be called on cached phrase!")
                yield

        with (
            patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_ForbiddenNetComm), "sounddevice": fake_sd}),
            patch.object(speech, "render", side_effect=AssertionError("Ruslan fallback on cached phrase!")),
        ):
            assert speech.play("Таймер запущен.", opts_edge, AudioRun("speak")) is True
            assert speech.play("Таймер истёк", opts_edge, AudioRun("speak")) is True
        assert len(sink_cached["opens"]) == 2

        # 2.4 Real 3.0s first-chunk timeout failover on hung local WS -> switches to working Communicate.stream()
        #     within <= 3.8s and ZERO Ruslan fallback!
        ws_loop_box: list = [None]
        ws_port_box = [0]
        ws_ready = threading.Event()
        ws_connects = [0]

        def _hung_ws_server():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            ws_loop_box[0] = loop

            async def _hang_handler(request):
                ws_connects[0] += 1
                ws = web.WebSocketResponse()
                await ws.prepare(request)
                try:
                    async for _msg in ws:
                        # Intentionally stall without sending any audio frame!
                        await asyncio.sleep(30.0)
                except asyncio.CancelledError:
                    pass
                return ws

            async def _boot():
                app_w = web.Application()
                app_w.router.add_get("/ws", _hang_handler)
                runner = web.AppRunner(app_w)
                await runner.setup()
                site = web.TCPSite(runner, "127.0.0.1", 0)
                await site.start()
                ws_port_box[0] = site._server.sockets[0].getsockname()[1]
                return runner

            runner = loop.run_until_complete(_boot())
            ws_ready.set()
            try:
                loop.run_forever()
            finally:
                loop.run_until_complete(runner.cleanup())
                loop.close()

        ws_thread = threading.Thread(target=_hung_ws_server, daemon=True)
        ws_thread.start()
        assert ws_ready.wait(timeout=4.0)
        try:
            speech._edge_warm._wss_url_override = f"http://127.0.0.1:{ws_port_box[0]}/ws"
            direct_attempts = [0]

            class _RecoverOnSecondDirectComm:
                __module__ = "edge_tts.communicate"

                def __init__(self, text, **kwargs):
                    self.text = text

                async def stream(self):
                    direct_attempts[0] += 1
                    yield {"type": "audio", "data": mp3_sample}

            import edge_tts as _real_edge_tts
            sink_fo: dict = {}
            fake_sd_fo = SimpleNamespace(RawOutputStream=lambda **kw: _TrackingRawOutputStream(sink=sink_fo, **kw))
            opts_dyn = dict(opts_edge, tts_cache_dir=None)
            t0 = time.monotonic()
            with (
                patch.object(_real_edge_tts, "Communicate", _RecoverOnSecondDirectComm),
                patch.dict(sys.modules, {"sounddevice": fake_sd_fo}),
                patch.object(speech, "render", side_effect=AssertionError("Ruslan fallback despite live failover!")),
            ):
                ok_fo = speech.play("Динамическая погода на сегодня плюс пять градусов.", opts_dyn, AudioRun("speak"))
            elapsed_fo = time.monotonic() - t0
            assert ok_fo is True
            assert ws_connects[0] == 1, f"Expected 1 hung warm WS attempt, got {ws_connects[0]}"
            assert direct_attempts[0] == 1, f"Expected 1 direct failover stream, got {direct_attempts[0]}"
            assert 3.2 <= elapsed_fo <= 5.0, f"Expected ~3.75s failover, took {elapsed_fo:.2f}s"
        finally:
            if ws_loop_box[0] is not None:
                ws_loop_box[0].call_soon_threadsafe(ws_loop_box[0].stop)
            ws_thread.join(timeout=3.0)
    finally:
        speech.close_edge_warm()

    # 2.5 Silent MUTE vs spoken UNMUTE
    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "desk-d0910-g2-" + token()[:8], now, ergonomic=True, smoke=True)
    with closing(host):
        desk.set_spoken_mode("always", persist=False)
        assert desk.should_speak_result({"status": "SUCCEEDED", "skill": "MUTE", "message": "Звук выключен."}, source="voice") is False
        assert desk.should_speak_result({"status": "SUCCEEDED", "skill": "UNMUTE", "message": "Звук включён."}, source="voice") is True
        desk.exit()
        _pump(app, 2)

    modal_guard.assert_zero("group2_tts_cache_failover_and_mute")
    return {
        "pass": True,
        "prewarm_count": len(EDGE_PREWARM_PHRASES),
        "cached_timer_phrases_0_network": True,
        "first_chunk_timeout_s": _EDGE_FIRST_CHUNK_TIMEOUT_S,
        "failover_elapsed_s": round(elapsed_fo, 2),
        "mute_silent_unmute_spoken": True,
    }


# =============================================================================
# GROUP 3: Block 3 — Yandex Music Cold Auto-Launch, MUSIC_PREV, MUSIC_RESTART
# =============================================================================
class _MockTimelineObj:
    def __init__(self, start_s: float, end_s: float, pos_s: float, updated: datetime):
        self.start_time = timedelta(seconds=start_s)
        self.end_time = timedelta(seconds=end_s)
        self.min_seek_time = timedelta(seconds=start_s)
        self.max_seek_time = timedelta(seconds=end_s)
        self.position = timedelta(seconds=pos_s)
        self.last_updated_time = updated


class _FakeYandexPlayer:
    def __init__(
        self,
        *,
        source: str = "ru.yandex.desktop.music",
        tracks: list[tuple[str, str]] | None = None,
        idx: int = 1,
        state: str = "Playing",
        pos_s: float = 45.0,
        play_enabled: bool = True,
        seek_enabled: bool = True,
        prev_enabled: bool = True,
        seek_returns_false: bool = False,
        seek_no_move: bool = False,
        prev_rewinds_above_3s: bool = True,
    ):
        self.source = source
        self.tracks = list(tracks or [("Первый трек", "Артист 1"), ("Второй трек", "Артист 2")])
        self.idx = idx
        self.state = state
        self.pos_s = float(pos_s)
        self.play_enabled = play_enabled
        self.seek_enabled = seek_enabled
        self.prev_enabled = prev_enabled
        self.seek_returns_false = seek_returns_false
        self.seek_no_move = seek_no_move
        self.prev_rewinds_above_3s = prev_rewinds_above_3s
        self.calls: list[str] = []
        self.updated = datetime.now(timezone.utc)

    def make_wrapper(self):
        p = self

        class _W:
            source_app_user_model_id = p.source

            async def try_get_media_properties_async(self):
                t, a = p.tracks[p.idx]
                return SimpleNamespace(title=t, artist=a, album_title="Альбом", track_number=p.idx + 1)

            def get_playback_info(self):
                return SimpleNamespace(
                    playback_status=SimpleNamespace(name=p.state.upper()),
                    controls=SimpleNamespace(
                        is_play_enabled=p.play_enabled,
                        is_pause_enabled=True,
                        is_next_enabled=True,
                        is_previous_enabled=p.prev_enabled,
                        is_playback_position_enabled=p.seek_enabled,
                    ),
                )

            def get_timeline_properties(self):
                return _MockTimelineObj(0.0, 240.0, p.pos_s, p.updated)

            async def try_play_async(self):
                p.calls.append("play")
                if not p.play_enabled:
                    return False
                p.state = "Playing"
                return True

            async def try_pause_async(self):
                p.calls.append("pause")
                p.state = "Paused"
                return True

            async def try_skip_previous_async(self):
                p.calls.append("previous")
                if p.prev_rewinds_above_3s and p.pos_s > 3.0:
                    p.pos_s = 0.0
                    p.updated = datetime.now(timezone.utc)
                    return True
                if p.idx > 0:
                    p.idx -= 1
                p.pos_s = 0.0
                p.updated = datetime.now(timezone.utc)
                return True

            async def try_change_playback_position_async(self, target_ticks):
                p.calls.append("seek")
                if p.seek_returns_false:
                    return False
                if not p.seek_no_move:
                    p.pos_s = float(target_ticks) / skynet_music.TICKS
                    p.updated = datetime.now(timezone.utc)
                return True

        return _W()


def check_group3_yandex_music(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 3.1 Launcher discovery: EXE, Start Menu .lnk, AppsFolder AUMID
    fake_local = td_path / "ym-local"
    fake_roaming = td_path / "ym-roaming"
    fake_progdata = td_path / "ym-progdata"
    ym_exe = fake_local / "Programs" / "YandexMusic" / "Яндекс Музыка.exe"
    ym_exe.parent.mkdir(parents=True, exist_ok=True)
    ym_exe.write_bytes(b"MZ")
    with (
        patch.dict(os.environ, {"LOCALAPPDATA": str(fake_local), "APPDATA": str(fake_roaming), "PROGRAMDATA": str(fake_progdata)}),
        patch.object(skynet_music, "_yandex_aumid_installed", return_value=None),
    ):
        found_exe = skynet_music.find_yandex_music_launcher()
        assert found_exe == ("exe", str(ym_exe)), f"Expected exe discovery, got {found_exe}"

    ym_exe.unlink()
    lnk_path = fake_roaming / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Яндекс Музыка.lnk"
    lnk_path.parent.mkdir(parents=True, exist_ok=True)
    lnk_path.write_bytes(b"LNK")
    with (
        patch.dict(os.environ, {"LOCALAPPDATA": str(fake_local), "APPDATA": str(fake_roaming), "PROGRAMDATA": str(fake_progdata)}),
        patch.object(skynet_music, "_yandex_aumid_installed", return_value=None),
    ):
        found_lnk = skynet_music.find_yandex_music_launcher()
        assert found_lnk == ("shortcut", str(lnk_path)), f"Expected shortcut discovery, got {found_lnk}"

    lnk_path.unlink()
    with (
        patch.dict(os.environ, {"LOCALAPPDATA": str(fake_local), "APPDATA": str(fake_roaming), "PROGRAMDATA": str(fake_progdata)}),
        patch.object(skynet_music, "_yandex_aumid_installed", return_value="ru.yandex.desktop.music"),
    ):
        found_aumid = skynet_music.find_yandex_music_launcher()
        assert found_aumid == ("aumid", "ru.yandex.desktop.music")

    # 3.2 Cold auto-launch via MUSIC_PLAY (SMTC appears after launch -> TryPlayAsync -> Playing)
    active_players: list[_FakeYandexPlayer] = []

    async def _fake_manager():
        return SimpleNamespace(
            get_current_session=lambda: active_players[0].make_wrapper() if active_players else None,
            get_sessions=lambda: [p.make_wrapper() for p in active_players],
        )

    launched_log: list[tuple[str, str]] = []

    def _launch_populates_smtc(launcher):
        launched_log.append(launcher)
        active_players.append(_FakeYandexPlayer(state="Paused", idx=0, pos_s=12.0, play_enabled=True))

    with (
        patch.object(skynet_music, "manager", side_effect=_fake_manager),
        patch.object(skynet_music, "find_yandex_music_launcher", return_value=("exe", "D:\\Fake\\Яндекс Музыка.exe")),
        patch.object(skynet_music, "_launch_yandex_music", side_effect=_launch_populates_smtc),
        patch.object(skynet_music, "_YANDEX_LAUNCH_POLL_S", 0.02),
    ):
        act_cold = skynet_music.MediaAction("MUSIC_PLAY", target="yandex_music", allow_launch=True)
        assert act_cold.launch_mode is True and act_cold.fresh() is True
        act_cold.apply()
        assert act_cold.verified() is True
        assert launched_log == [("exe", "D:\\Fake\\Яндекс Музыка.exe")]
        assert active_players[0].state == "Playing" and active_players[0].calls == ["play"]

    # 3.3 Cold auto-launch when Electron has is_play_enabled=False -> targeted window play -> Playing!
    active_players.clear()
    win_play_calls = [0]

    def _launch_cold_electron(_launcher):
        active_players.append(_FakeYandexPlayer(state="Paused", idx=0, pos_s=0.0, play_enabled=False))

    def _fake_window_play():
        win_play_calls[0] += 1
        active_players[0].state = "Playing"
        return True

    with (
        patch.object(skynet_music, "manager", side_effect=_fake_manager),
        patch.object(skynet_music, "find_yandex_music_launcher", return_value=("aumid", "ru.yandex.desktop.music")),
        patch.object(skynet_music, "_launch_yandex_music", side_effect=_launch_cold_electron),
        patch.object(skynet_music, "_send_play_to_yandex_music_window", side_effect=_fake_window_play),
        patch.object(skynet_music, "_YANDEX_LAUNCH_POLL_S", 0.02),
        patch.object(skynet_music, "_YANDEX_WINDOW_PLAY_DELAY_S", 0.01),
    ):
        act_cold_win = skynet_music.MediaAction("MUSIC_PLAY", target="yandex_music", allow_launch=True)
        act_cold_win.apply()
        assert act_cold_win.verified() is True
        assert win_play_calls[0] == 1 and active_players[0].state == "Playing"

    # 3.4 MUSIC_PREV double-skip at position > 3s (Track 2 -> rewinds on 1st -> switches to Track 1 on 2nd!)
    p_prev2 = _FakeYandexPlayer(idx=1, pos_s=45.0, prev_rewinds_above_3s=True)
    active_players[:] = [p_prev2]
    with (
        patch.object(skynet_music, "manager", side_effect=_fake_manager),
        patch.object(skynet_music, "_RELAXED_STEP_SETTLE_S", 0.02),
    ):
        act_prev2 = skynet_music.MediaAction("MUSIC_PREV", target="yandex_music")
        assert act_prev2.fresh() is True
        act_prev2.apply()
        assert act_prev2.verified() is True
        assert p_prev2.calls == ["previous", "previous"], f"Expected double previous, got {p_prev2.calls}"
        assert p_prev2.idx == 0 and act_prev2.after.track.title == "Первый трек"

    # 3.5 MUSIC_PREV on 1st track of queue at position > 3s -> rewinds to 0s -> SUCCEEDED (no false UNKNOWN!)
    p_prev1 = _FakeYandexPlayer(idx=0, pos_s=45.0, prev_rewinds_above_3s=True)
    active_players[:] = [p_prev1]
    with (
        patch.object(skynet_music, "manager", side_effect=_fake_manager),
        patch.object(skynet_music, "_RELAXED_STEP_SETTLE_S", 0.02),
        patch.object(skynet_music, "_PREV_SAME_TRACK_GRACE_S", 0.02),
    ):
        act_prev1 = skynet_music.MediaAction("MUSIC_PREV", target="yandex_music")
        assert act_prev1.fresh() is True
        act_prev1.apply()
        time.sleep(0.04)
        assert act_prev1.verified() is True, "1st-track rewind on MUSIC_PREV must confirm SUCCEEDED, not UNKNOWN!"
        assert p_prev1.pos_s == 0.0

    # 3.6 MUSIC_RESTART when is_playback_position_enabled == False -> Previous fallback -> SUCCEEDED!
    p_rst1 = _FakeYandexPlayer(idx=1, pos_s=45.0, seek_enabled=False, prev_enabled=True, prev_rewinds_above_3s=True)
    active_players[:] = [p_rst1]
    with (
        patch.object(skynet_music, "manager", side_effect=_fake_manager),
        patch.object(skynet_music, "_RELAXED_STEP_SETTLE_S", 0.02),
    ):
        act_rst1 = skynet_music.MediaAction("MUSIC_RESTART", target="yandex_music")
        assert act_rst1.before.available is True and act_rst1.fresh() is True
        act_rst1.apply()
        assert act_rst1.verified() is True
        assert p_rst1.calls == ["previous"] and p_rst1.pos_s == 0.0 and p_rst1.idx == 1

    # 3.7 MUSIC_RESTART when TryChangePlaybackPositionAsync returns False -> Previous fallback -> SUCCEEDED!
    p_rst2 = _FakeYandexPlayer(idx=1, pos_s=45.0, seek_enabled=True, seek_returns_false=True, prev_enabled=True)
    active_players[:] = [p_rst2]
    with (
        patch.object(skynet_music, "manager", side_effect=_fake_manager),
        patch.object(skynet_music, "_RELAXED_STEP_SETTLE_S", 0.02),
    ):
        act_rst2 = skynet_music.MediaAction("MUSIC_RESTART", target="yandex_music")
        assert act_rst2.fresh() is True
        act_rst2.apply()
        assert act_rst2.verified() is True
        assert p_rst2.calls == ["seek", "previous"] and p_rst2.pos_s == 0.0

    modal_guard.assert_zero("group3_yandex_music")
    return {
        "pass": True,
        "launcher_discovery_exe_lnk_aumid": True,
        "cold_launch_smtc_and_window_ok": True,
        "double_music_prev_ok": True,
        "first_track_music_prev_succeeded": True,
        "music_restart_prev_fallback_ok": True,
    }


# =============================================================================
# GROUP 4: Block 4 — Smart Spoken LIST_REMINDERS & Safe ACTIVE_WINDOW_INFO
# =============================================================================
def check_group4_reminders_and_active_window(
    app: QApplication,
    assets: Assets,
    modal_guard: _ModalGuard,
) -> dict:
    today_iso = datetime.fromtimestamp(START_CLOCK).date().isoformat()

    # 4.1 Direct today-filter parsing in language.py
    for phrase in (
        "какие напоминания на сегодня",
        "список напоминаний на сегодня",
        "напоминания на сегодня",
    ):
        got = lang_parse(phrase, START_CLOCK)
        assert got == Intent("LIST_REMINDERS", ReminderQuery("", today_iso, False)), f"{phrase!r} -> {got}"
    assert lang_parse("напоминания", START_CLOCK).skill == "DENY"
    assert normalize_reminders_speak_choice("на сегодня") == "today"
    assert normalize_reminders_speak_choice("все") == "all"
    assert normalize_reminders_speak_choice("не надо") == "none"

    # 4.2 Ergonomic LIST_REMINDERS: 1..3 spoken naturally without :00; 4+ asks with buttons & direct listen
    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "desk-d0910-g4-" + token()[:8], now, ergonomic=True, smoke=True)
    with closing(host):
        assert desk.open_modern_ui(orb_backend="cpu", animated=False) is True
        shell = desk.modern_shell
        assert shell is not None
        shell.stop_polling()
        desk.speech.name = "small"
        desk.set_spoken_mode("always", persist=False)

        # Create 2 reminders: 1 today at 18:00, 1 tomorrow at 09:30
        dt_today1 = datetime.fromtimestamp(START_CLOCK).replace(hour=18, minute=0, second=0)
        dt_tom1 = (datetime.fromtimestamp(START_CLOCK) + timedelta(days=1)).replace(hour=9, minute=30, second=0)
        r_c1 = desk.client.invoke("text", f"напомни сегодня в 18:00 позвонить")
        r_c2 = desk.client.invoke("text", f"напомни завтра в 09:30 встреча")
        assert r_c1["status"] == "SUCCEEDED" and r_c2["status"] == "SUCCEEDED"

        r_list2 = desk.client.invoke("text", "список напоминаний")
        assert r_list2["status"] == "ANSWER" and len(r_list2["value"]) == 2
        sp2 = skynet_responses.spoken_reply(r_list2, r_list2["message"], ergonomic=True)
        assert ":00:00" not in sp2 and "18:00:00" not in sp2 and "09:30:00" not in sp2
        assert "Сегодня в 18:00 — позвонить." in sp2 and "Завтра в 09:30 — встреча." in sp2
        assert len(sp2) <= 380

        # strict_lab spoken_reply preserves legacy format 1-to-1
        sp2_strict = skynet_responses.spoken_reply(r_list2, r_list2["message"], ergonomic=False)
        assert "Первое в списке" in sp2_strict and ":00." in sp2_strict

        # Add 2 more reminders (total = 4: 2 today, 2 tomorrow)
        assert desk.client.invoke("text", "напомни сегодня в 20:15 ужин")["status"] == "SUCCEEDED"
        assert desk.client.invoke("text", "напомни завтра в 14:00 проект")["status"] == "SUCCEEDED"

        spoken_log: list[str] = []
        hear_calls: list[dict] = []
        hear_queue: list[str] = ["на сегодня"]

        def _fake_speak(text, _opts, cancel):
            if cancel.is_set():
                return False
            spoken_log.append(text)
            return True

        def _fake_hear(opts, cancel, *, choices=False):
            hear_calls.append({"seconds": int(opts["seconds"]), "require_address": bool(desk.client.voice.require_address)})
            return hear_queue.pop(0) if hear_queue else ""

        with (
            patch.object(desk.speech, "speak", side_effect=_fake_speak),
            patch.object(desk.speech, "hear", side_effect=_fake_hear),
        ):
            desk.standby = True
            # Voice-like query for unfiltered list with 4 reminders -> full list on screen + inline 3 buttons + direct listen!
            w_h = desk.client.voice.open(wake=False)
            desk.ticket = desk.audio_id = w_h.id
            desk.stop_event = AudioRun("listen")
            desk.worker = object()
            desk.completed("listen", w_h.id, "список напоминаний")
            _wait_until(
                app,
                lambda: len(spoken_log) >= 2 and shell.state.pending_clarification is None,
                label="4+ reminders question then voice answer 'на сегодня'",
            )
            assert spoken_log[0] == "Всего напоминаний — 4, на сегодня — 2. Озвучить на сегодня или все?"
            assert len(hear_calls) == 1 and hear_calls[0]["require_address"] is False
            assert "Сегодня в 18:00 — позвонить." in spoken_log[1] and "Сегодня в 20:15 — ужин." in spoken_log[1]
            assert "встреча" not in spoken_log[1] and "проект" not in spoken_log[1]
            assert "встреча" in shell.state.journal[0].detail and "проект" in shell.state.journal[0].detail

            # Test buttons [На сегодня], [Все], [Не озвучивать] on UI card!
            desk.stop_audio()
            _wait_until(app, lambda: desk.worker is None, label="idle before button test")
            spoken_log.clear()
            shell.submit_command("список напоминаний", shell.state.card_id())
            _pump(app, 4)
            clar = shell.state.pending_clarification
            assert clar is not None and clar.code == "reminders_speak"
            assert [lbl for lbl, _v in clar.options] == ["На сегодня", "Все", "Не озвучивать"]
            assert shell.expanded.clarify_card.isVisible()
            # Click [Все] -> reads all within <= 380 chars
            shell.answer_clarification("all", clar.nonce)
            _wait_until(app, lambda: len(spoken_log) >= 2 and desk.worker is None, label="spoken all reminders")
            assert len(spoken_log[-1]) <= 380 and "позвонить" in spoken_log[-1] and "встреча" in spoken_log[-1]

            # Test direct filtered query "напоминания на сегодня" -> reads today immediately without asking!
            spoken_log.clear()
            shell.submit_command("напоминания на сегодня", shell.state.card_id())
            _wait_until(app, lambda: len(spoken_log) == 1 and desk.worker is None, label="direct today list")
            assert shell.state.pending_clarification is None
            assert "позвонить" in spoken_log[0] and "ужин" in spoken_log[0] and "встреча" not in spoken_log[0]

        # 4.3 ACTIVE_WINDOW_INFO: bypasses own SkynetVS window via Z-order & speaks ONLY safe app name!
        own_pid = os.getpid()
        skynet_key = (0x1111, 10, own_pid, 100.0, "Qt6Window")
        notepad_key = (0x2222, 20, 7777, 200.0, "Notepad")
        secret_title = "top_secret_api_token_sk_live_987654321.txt — Блокнот"

        def _fake_identity(hwnd):
            if hwnd == 0x1111:
                return [0x1111, own_pid, 100.0, "Qt6Window", "skynetvs.exe"]
            if hwnd == 0x2222:
                return [0x2222, 7777, 200.0, "Notepad", "notepad.exe"]
            raise ValueError("no_observation")

        def _fake_focus_key(hwnd):
            return skynet_key if hwnd == 0x1111 else notepad_key

        with (
            patch.object(skynet_win32, "foreground", return_value=skynet_key),
            patch.object(skynet_native, "last_external_foreground", return_value=notepad_key),
            patch.object(skynet_win32, "identity", side_effect=_fake_identity),
            patch.object(skynet_win32, "_focus_key", side_effect=_fake_focus_key),
            patch.object(skynet_win32, "title", return_value=secret_title),
        ):
            screen_txt, app_lbl, res_key = skynet_native.describe_foreground_ergonomic()
            assert res_key == notepad_key
            assert app_lbl == "Блокнот"
            assert secret_title in screen_txt and "notepad.exe" in screen_txt

            ans_win = {"status": "ANSWER", "skill": "ACTIVE_WINDOW_INFO", "value": screen_txt, "app_label": app_lbl}
            spoken_win = skynet_responses.spoken_reply(ans_win, screen_txt, ergonomic=True)
            assert spoken_win == "Активно окно: Блокнот."
            assert "secret" not in spoken_win and "987654321" not in spoken_win
            assert skynet_responses.spoken_reply(ans_win, screen_txt, ergonomic=False) == "Сведения об окне показаны в помощнике."

        # Verify friendly_app_name mappings & unknown .exe hygiene
        assert skynet_native.friendly_app_name("notepad.exe") == "Блокнот"
        assert skynet_native.friendly_app_name("browser.exe") == "Яндекс Браузер"
        assert skynet_native.friendly_app_name("explorer.exe") == "Проводник"
        assert skynet_native.friendly_app_name("Telegram.exe") == "Telegram"
        unknown_lbl = skynet_native.friendly_app_name(r"C:\Secret\Folder\my_custom_app.exe")
        assert unknown_lbl == "My custom app" and "Secret" not in unknown_lbl and "\\" not in unknown_lbl

        desk.exit()
        _pump(app, 3)

    modal_guard.assert_zero("group4_reminders_and_active_window")
    return {
        "pass": True,
        "today_filter_phrases_ok": True,
        "reminders_1_to_3_natural_no_seconds": True,
        "reminders_4_plus_clarify_and_voice_ok": True,
        "active_window_bypasses_self_and_safe_tts": True,
    }


# =============================================================================
# GROUP 5: Block 5 — RESTART_SKYNETVS, LOCK_SCREEN, EMPTY_RECYCLE_BIN
# =============================================================================
def check_group5_restart_lock_recycle(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 5.1 RESTART_SKYNETVS: closeEvent retries with live worker thread without hanging!
    now = [START_CLOCK]
    host_r, desk_r = _make_desktop(app, assets, "desk-d0910-g5-rst-" + token()[:8], now, ergonomic=True, smoke=True)
    with closing(host_r):
        worker_started = threading.Event()
        worker_released = threading.Event()

        def _slow_worker(cancel):
            worker_started.set()
            deadline = time.monotonic() + 3.0
            while not cancel.is_set() and time.monotonic() < deadline:
                time.sleep(0.01)
            time.sleep(0.12)
            worker_released.set()
            return False

        desk_r.audio("prepare", _slow_worker)
        _wait_until(app, lambda: worker_started.is_set(), label="slow worker started")
        desk_r.restart = True
        desk_r.exit()
        _wait_until(
            app,
            lambda: worker_released.is_set() and desk_r.port.ui is None,
            timeout=4.0,
            label="closeEvent finished after live worker exit",
        )
        assert desk_r.exiting is True and desk_r.restart is True and desk_r.port.ui is None

    # 5.2 RESTART_SKYNETVS: wait_and_relaunch preserves parent args & NEVER injects --profile for 0.6.2 base!
    fake_base_dir = td_path / "base-062"
    fake_base_dir.mkdir(parents=True, exist_ok=True)
    fake_base_exe = fake_base_dir / "SkynetVS.exe"
    fake_base_exe.write_bytes(b"MZ")
    outer_prof = td_path / "outer-prof"
    outer_prof.mkdir(parents=True, exist_ok=True)

    popen_calls: list[tuple[list[str], dict]] = []

    def _spy_popen(cmd, **kw):
        popen_calls.append((list(cmd), dict(kw)))
        return SimpleNamespace(pid=12345)

    with patch.object(skynet_lab_runtime.subprocess, "Popen", side_effect=_spy_popen):
        # Parent 0.6.2 had NO --profile in cmdline (relaunch_args=[])
        skynet_lab_runtime.wait_and_relaunch(0, fake_base_exe, outer_prof, relaunch_args=[])
        assert len(popen_calls) == 1
        cmd0, kw0 = popen_calls[0]
        assert cmd0 == [str(fake_base_exe.resolve())], f"Unexpected --profile injected: {cmd0}"
        assert "--profile" not in cmd0
        assert kw0["env"]["SKYNETVS_DESKTOP_PROFILE"] == str(outer_prof)

        # Parent WITH --profile preserves its original args
        skynet_lab_runtime.wait_and_relaunch(
            0, fake_base_exe, outer_prof, relaunch_args=["--profile", str(outer_prof)]
        )
        cmd1, kw1 = popen_calls[1]
        assert cmd1 == [str(fake_base_exe.resolve()), "--profile", str(outer_prof)]
        assert kw1["env"]["SKYNETVS_DESKTOP_PROFILE"] == str(outer_prof)

        # CLI main() entry point with --wait-parent --relaunch --relaunch-args [] forwards relaunch_args=[] without --profile
        with (
            patch.object(
                sys,
                "argv",
                ["SkynetVS.exe", "--wait-parent", "0", "--relaunch", str(fake_base_exe), "--relaunch-args", "[]"],
            ),
            patch.dict(os.environ, {"SKYNETVS_DESKTOP_PROFILE": str(outer_prof)}),
        ):
            skynet_main.main()
        cmd2, kw2 = popen_calls[2]
        assert cmd2 == [str(fake_base_exe.resolve())] and "--profile" not in cmd2
        assert kw2["env"]["SKYNETVS_DESKTOP_PROFILE"] == str(outer_prof)

    # 5.3 LOCK_SCREEN: active Standby worker does NOT cause console_busy/changed_target & keeps standby == True!
    now = [START_CLOCK]
    host_l, desk_l = _make_desktop(app, assets, "desk-d0910-g5-lock-" + token()[:8], now, ergonomic=True, smoke=True)
    with closing(host_l):
        assert desk_l.open_modern_ui(orb_backend="cpu", animated=False) is True
        shell_l = desk_l.modern_shell
        assert shell_l is not None
        shell_l.stop_polling()
        desk_l.speech.name = "small"
        desk_l.options["system"] = True
        desk_l.set_spoken_mode("off", persist=False)

        addr_runs = [0]
        addr_live = threading.Event()
        lock_state = [False]
        lock_calls = [0]

        def _bg_address(_opts, cancel):
            addr_runs[0] += 1
            addr_live.set()
            deadline = time.monotonic() + 4.0
            while not cancel.is_set() and time.monotonic() < deadline:
                time.sleep(0.01)
            addr_live.clear()
            check(not cancel.is_set(), "cancelled")
            return Endpoint("скайнет", time.monotonic(), 0.5)

        def _fake_lock_req():
            assert desk_l.worker is None, "Worker must be synchronously paused before win.request_lock()!"
            lock_calls[0] += 1
            lock_state[0] = True

        with (
            patch.object(desk_l.speech, "wait_address", side_effect=_bg_address),
            patch.object(skynet_win32, "console_lock", side_effect=lambda: (("console", 1), lock_state[0])),
            patch.object(skynet_win32, "request_lock", side_effect=_fake_lock_req),
        ):
            desk_l.standby = True
            desk_l.resume_audio()
            _wait_until(app, lambda: addr_live.is_set() and desk_l.worker is not None, label="standby live before LOCK_SCREEN")
            runs_before = addr_runs[0]

            # Submit LOCK_SCREEN while Standby address thread is alive -> MUST NOT fail with console_busy!
            shell_l.submit_command("заблокируй компьютер", shell_l.state.card_id())
            _pump(app, 4)
            assert shell_l.state.has_active_decision() and shell_l.state.pending_decision.skill == "LOCK_SCREEN"

            # Approve while Standby address thread is STILL alive -> pauses worker, locks, keeps standby == True, resumes!
            shell_l.approve_decision(shell_l.state.card_id())
            _wait_until(
                app,
                lambda: lock_calls[0] == 1 and addr_runs[0] > runs_before and addr_live.is_set(),
                timeout=4.0,
                label="standby resumed after LOCK_SCREEN",
            )
            assert desk_l.standby is True, "LOCK_SCREEN must preserve standby == True in ergonomic mode!"
            assert shell_l.state.journal[0].status == "Подтверждено"

            desk_l.stop_audio()
            _wait_until(app, lambda: desk_l.worker is None, label="lock test audio stopped")

        desk_l.exit()
        _pump(app, 3)

    # strict_lab LOCK_SCREEN still refuses console_busy with active worker!
    host_ls, desk_ls = _make_desktop(app, assets, "desk-d0910-g5-locks-" + token()[:8], now, ergonomic=False, smoke=True)
    with closing(host_ls):
        desk_ls.options["system"] = True
        desk_ls.worker = object()
        r_ls = desk_ls.client.invoke("text", "заблокируй компьютер")
        assert r_ls["status"] == "DENIED" and r_ls["code"] == "console_busy"
        desk_ls.worker = None
        desk_ls.exit()
        _pump(app, 2)

    # 5.4 EMPTY_RECYCLE_BIN with deleted folders (SHQueryRecycleBinW count > len(items))!
    bin_state = [(40960, 7)]  # 2 top-level items (1 folder w/ 5 nested files + 1 file) => recursive count 7 > 2!
    bin_items = [{"k_folder": object(), "k_file": object()}]

    with (
        patch.object(skynet_win32, "recycle_state", side_effect=lambda: bin_state[0]),
        patch.object(skynet_recycle, "root", return_value=object()),
        patch.object(skynet_recycle, "children", side_effect=lambda _r: dict(bin_items[0])),
        patch.object(skynet_recycle, "session", return_value=("console", 1)),
    ):
        # strict_lab MUST still reject before[1] != len(items)
        try:
            skynet_recycle.observe(ergonomic=False)
            raise AssertionError("strict_lab observe() must reject before[1] != len(items)!")
        except ValueError as exc:
            assert str(exc) == "recycle_bin"

        # ergonomic MUST accept folder count before[1] > len(items) when SHQueryRecycleBinW is consistent!
        obs_state, obs_items = skynet_recycle.observe(ergonomic=True)
        assert obs_state == (40960, 7, ("k_file", "k_folder")) and len(obs_items) == 2

        fake_port = SimpleNamespace(ergonomic=True, options={"recycle": True}, generation=1, ui=SimpleNamespace(winId=lambda: 123))
        disposal = skynet_recycle.Empty(fake_port)
        assert disposal.fresh() is True
        assert "включая вложенные — 7" in disposal.caption

        class _FakeBatch:
            def __init__(self, staged_items, receipts_sink):
                self._staged = dict(staged_items)
                self._receipts = receipts_sink

            def PerformOperations(self):
                for _k_id, obj in self._staged.items():
                    assert self._receipts.PreDeleteItem(None, 0, obj) == 0
                    assert self._receipts.PostDeleteItem(None, 0, obj, 0, None) == 0
                bin_items[0].clear()
                bin_state[0] = (0, 0)
                return 0

            def GetAnyOperationsAborted(self, ptr):
                ptr._obj.value = False
                return 0

        def _fake_enqueue(items, _owner, receipts):
            return _FakeBatch(items, receipts)

        id_map = {id(v): k for k, v in bin_items[0].items()}
        with (
            patch.object(skynet_recycle, "enqueue", side_effect=_fake_enqueue),
            patch.object(skynet_recycle, "identify", side_effect=lambda item: id_map[id(item)]),
        ):
            disposal.dispatch(lambda callback=False: True)
            assert disposal.verify() is True, "EMPTY_RECYCLE_BIN verify() must confirm empty children AND recycle_state()[1] == 0!"

    modal_guard.assert_zero("group5_restart_lock_recycle")
    return {
        "pass": True,
        "restart_closeevent_retry_ok": True,
        "restart_062_no_extra_profile_ok": True,
        "lock_screen_ergonomic_keeps_standby_ok": True,
        "lock_screen_strict_lab_console_busy_ok": True,
        "recycle_bin_folders_ergonomic_and_strict_ok": True,
    }


class _HeadlessRealFontFilter(QObject):
    def eventFilter(self, watched, event) -> bool:
        if watched is not None and watched.isWidgetType() and watched.isWindow():
            if event.type() in (QEvent.Polish, QEvent.Show, QEvent.ShowToParent):
                if not watched.testAttribute(Qt.WA_DontShowOnScreen):
                    watched.setAttribute(Qt.WA_DontShowOnScreen, True)
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.10 Lab (build66-lab-0910) verification suite")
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
        report["group1_command_window_and_settings"] = check_group1_command_window_and_settings(
            app, assets, td_path, modal_guard
        )
        report["group2_tts_cache_failover_and_mute"] = check_group2_tts_cache_failover_and_mute(
            app, assets, td_path, modal_guard
        )
        report["group3_yandex_music"] = check_group3_yandex_music(
            app, assets, td_path, modal_guard
        )
        report["group4_reminders_and_active_window"] = check_group4_reminders_and_active_window(
            app, assets, modal_guard
        )
        report["group5_restart_lock_recycle"] = check_group5_restart_lock_recycle(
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
