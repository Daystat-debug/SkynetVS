"""Desktop 0.9.1 Step 1A comprehensive verification suite on real Host/Console/Desktop/ProductionDesktopShell.

Covers all 7 mandatory verification groups from Section 5.1:
1. Zero modals invariant (QMessageBox / QDialog / QInputDialog), toggle_standby, VoiceState & R40 gate, policy switch.
2. Instant Tier 0 & Tier 1 execution (1 step, 0 ASK), ambiguous CREATE_REMINDER CLARIFY, SET_TIMER replace (60s).
3. Tier 2 inline DecisionCard (60s window), exact voice confirm/cancel, non-matching voice ignored, [✎ В строку ввода], typing extension.
4. Push-to-Talk (🎤 & Ctrl+Space), inline dictation preview (APPEND_DRAFT), fuzzy suggestions (DRAFT/CORRECTION/DISAGREEMENT).
5. TTS spoken_mode (always/voice_only/off), silent skills, Edge TTS without modals, DLP filter on SHOW_IP, offline fallback.
6. Full background WAITING completion from Modern UI (all 5 WAITING commands + [Отменить операцию] + Stage-2 WAITING).
7. Tier 1 inline quick actions (cancel/restore/edit reminder, undo audio), direct capture button, zero technical labels, height <= 502 on 1280x552.

Runs strictly inside isolated temporary profiles on D:/SkynetVS-Lab with mocked OS boundary adapters.
Zero changes to owner data, real devices, recycle bin, windows, or production installation.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack, closing, contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
)

from skynet import applications as skynet_apps
from skynet import background as skynet_bg
from skynet import native as skynet_native
from skynet import output as skynet_output
from skynet import profile as skynet_profile
from skynet import recording as skynet_recording
from skynet import recycle as skynet_recycle
from skynet import services as skynet_services
from skynet import sound as skynet_sound
from skynet import voice as skynet_voice
from skynet import win32 as skynet_win32
from skynet.assets import Assets
from skynet.classifier import Classifier
from skynet.clockwork import Reader as TimerReader
from skynet.desk import DEFAULTS, Desktop, settings
from skynet.host import Host
from skynet.indication import Core, Mic, VoiceState
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check, token
from skynet.sound import AudioRun, Speech, sanitize_for_cloud_tts
from skynet.ui.state import SurfaceMode
from skynet.voice import Disagreement, Readings, normalize_voice_decision

ZONE = timezone(timedelta(hours=3))
START_CLOCK = int(datetime(2026, 12, 16, 14, 0, tzinfo=ZONE).timestamp())
FORBIDDEN_TECH_STRINGS = ("Host/A2", "CREATE_REMINDER", "CANCEL_REMINDER", "CLOSE_APP", "R40")


class _ModalGuard:
    """Global spy enforcing zero QMessageBox / QDialog / QInputDialog calls across Modern UI scenarios."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple, dict]] = []
        self._stack = ExitStack()

    def _make_spy(self, name: str, retval):
        def _spy(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return retval

        return _spy

    def __enter__(self) -> "_ModalGuard":
        targets = [
            (QMessageBox, "exec", QMessageBox.No),
            (QMessageBox, "information", QMessageBox.Ok),
            (QMessageBox, "warning", QMessageBox.Ok),
            (QMessageBox, "question", QMessageBox.No),
            (QMessageBox, "critical", QMessageBox.Ok),
            (QDialog, "exec", QDialog.Rejected),
            (QInputDialog, "getText", ("", False)),
            (QInputDialog, "getItem", ("", False)),
        ]
        for cls, attr, rv in targets:
            self._stack.enter_context(patch.object(cls, attr, self._make_spy(f"{cls.__name__}.{attr}", rv)))
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self._stack.close()

    def assert_zero(self, context: str) -> None:
        assert len(self.calls) == 0, f"Unexpected modal invocation(s) in {context}: {[c[0] for c in self.calls]}"


def _pump(app: QApplication, rounds: int = 3) -> None:
    for _ in range(rounds):
        app.processEvents()


def _wait_until(app: QApplication, pred, timeout: float = 5.0, label: str = "condition") -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if pred():
            return
        time.sleep(0.005)
    app.processEvents()
    assert pred(), f"Timeout waiting for {label}"


def _enter(app: QApplication, widget, text: str) -> None:
    widget.setFocus()
    widget.setText(text)
    widget.textEdited.emit(text)
    QTest.keyClick(widget, Qt.Key_Return)
    _pump(app)


def _click(app: QApplication, button) -> None:
    QTest.mouseClick(button, Qt.LeftButton)
    _pump(app)


def _reminder_rows(host: Host) -> list[dict]:
    return [r for r in host.read("LIST_REMINDERS")["value"]]


def _make_wav_bytes(rate: int = 16000, frames: int = 800) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes((b"\x00\x04\x00\xfc") * (frames // 2))
    return buf.getvalue()


def _make_desktop(
    app: QApplication,
    assets: Assets,
    name: str,
    now_box: list[int],
    *,
    create: bool = True,
    model=None,
):
    port = Windows(assets, Understanding(model), {})
    host = Host(name, create, platform=port, clock=lambda: now_box[0])
    port.options.update(settings(host.profile.path / "settings.json"))
    desktop = Desktop(Console(host), smoke=True)
    desktop.poller.stop()
    return host, desktop


def _open_modern(app: QApplication, desk: Desktop, *, workarea: QRect = QRect(0, 0, 1280, 720)):
    ok = desk.open_modern_ui(orb_backend="cpu", animated=False)
    assert ok is True and desk.modern_active is True
    shell = desk.modern_shell
    assert shell is not None
    shell.stop_polling()
    shell.set_workarea(workarea)
    _pump(app)
    return shell


def _deliver_voice_listen(app: QApplication, desk: Desktop, payload, *, wake: bool = False) -> None:
    """Deliver a voice recognition payload through real Voice.open + Desktop.completed('listen', ...)."""
    win_obj = desk.client.voice.open(wake=wake)
    desk.ticket = desk.audio_id = win_obj.id
    desk.stop_event = AudioRun("listen")
    desk.worker = object()
    desk.completed("listen", win_obj.id, payload)
    _pump(app)


def _poll_background_to_completion(
    app: QApplication,
    desk: Desktop,
    *,
    timeout: float = 5.0,
) -> list[dict]:
    """Poll desk.receive_background() until all Stage-1 and Stage-2 WAITING jobs finish."""
    stages: list[dict] = []
    deadline = time.monotonic() + timeout
    while desk.port.background is not None and time.monotonic() < deadline:
        job = desk.port.background
        _wait_until(
            app,
            lambda j=job: j.done.is_set() or (getattr(j, "ready", None) is not None and j.ready.is_set()),
            timeout=max(0.5, deadline - time.monotonic()),
            label="bg job ready/done",
        )
        stages.append(
            {
                "preparing": bool(getattr(job, "preparing", False)),
                "skill": getattr(job, "skill", None) or getattr(getattr(job, "plan", None), "skill", ""),
                "epoch_before": desk.background_epoch,
                "host_epoch": desk.host.epoch,
                "waiting_label": desk.modern_shell.state.waiting_label if desk.modern_shell else "",
            }
        )
        desk.receive_background()
        _pump(app)
    assert desk.port.background is None, "Background job did not complete in time"
    return stages


def _wait_worker_idle(app: QApplication, desk: Desktop, timeout: float = 5.0) -> None:
    _wait_until(app, lambda: desk.worker is None, timeout=timeout, label="desktop audio worker idle")
    _pump(app)


class _FakeAudioState:
    """Stateful boundary mock for win32.volume / set_audio / audio_matches / output.snapshot."""

    def __init__(self, level: float = 0.50, muted: bool = False, device_id: str = "dev-hp-1") -> None:
        self.device_id = device_id
        self.level = float(level)
        self.muted = bool(muted)
        self.set_calls: list[tuple[list, list]] = []

    def volume(self):
        return (None, [self.device_id, round(self.level, 4), self.muted])

    def set_audio(self, old, new):
        self.set_calls.append((list(old), list(new)))
        self.level = float(new[1])
        self.muted = bool(new[2])

    def audio_matches(self, expected):
        return (
            expected[0] == self.device_id
            and abs(self.level - float(expected[1])) < 0.005
            and self.muted == bool(expected[2])
        )

    def snapshot(self):
        dev_id = self.device_id
        dev = SimpleNamespace(label=lambda: "Наушники (Mock)")
        return SimpleNamespace(
            defaults=(dev_id, dev_id, dev_id),
            device=lambda key: dev if key == dev_id else SimpleNamespace(label=lambda: "Колонки (Mock)"),
            describe=lambda: "Mock Audio Outputs",
        )

    @contextmanager
    def patch_all(self):
        with (
            patch.object(skynet_win32, "volume", side_effect=self.volume),
            patch.object(skynet_win32, "set_audio", side_effect=self.set_audio),
            patch.object(skynet_win32, "audio_matches", side_effect=self.audio_matches),
            patch.object(skynet_output, "snapshot", side_effect=self.snapshot),
            patch("skynet.ui.pages.audio_output.snapshot", side_effect=self.snapshot),
        ):
            yield self


class _FakeEmptyRecycle:
    """Boundary mock for skynet.recycle.Empty (never touches real Recycle Bin)."""

    instances: list["_FakeEmptyRecycle"] = []

    def __init__(self, port) -> None:
        check(port.options.get("recycle") is True, "recycle_disabled")
        self.port = port
        self.caption = "Очистить корзину (2 элемента · 8 байт · тест)"
        self.before = ["item-1", "item-2"]
        self.sent = False
        self.verified_called = False
        _FakeEmptyRecycle.instances.append(self)

    def fresh(self) -> bool:
        return self.port.options.get("recycle") is True

    def dispatch(self, valid) -> None:
        assert valid(False)
        self.sent = True

    def verify(self) -> bool:
        self.verified_called = True
        return self.sent


@dataclass(frozen=True)
class _FakeTrack:
    source: str
    title: str


@dataclass(frozen=True)
class _FakeBefore:
    track: _FakeTrack


class _FakeMediaAction:
    """Boundary mock for skynet.music.MediaAction (never touches WinRT GSMTC)."""

    calls: list[str] = []
    gate: threading.Event | None = None

    def __init__(self, skill: str, *, target: str = "strict") -> None:
        self.skill = skill
        self.target = target
        self.ticket = f"media-{token()[:8]}"
        self.before = _FakeBefore(_FakeTrack("MockPlayer", "Тестовый трек"))
        self.after = None
        self.applied = False
        if _FakeMediaAction.gate is not None:
            _FakeMediaAction.gate.wait(5.0)

    def fresh(self) -> bool:
        return True

    def apply(self, claim=None) -> None:
        if claim is not None:
            check(claim(), "cancelled")
        self.applied = True
        _FakeMediaAction.calls.append(self.skill)

    def verified(self) -> bool:
        return self.applied


class _FakeLaunch:
    """Boundary mock for skynet.applications.Launch (never launches any real OS app)."""

    starts: list[str] = []
    stage1_gate: threading.Event | None = None
    stage2_gate: threading.Event | None = None
    target_window = [424242, 88881, 1001, "ApplicationFrameWindow", "Калькулятор"]

    def __init__(self, code: str, pin=None, *, ergonomic: bool = False) -> None:
        self.code = code
        self.pin = pin
        self.ergonomic = bool(ergonomic)
        self.caption = f"Калькулятор ({code})"
        self.window = None
        self.started = False
        if _FakeLaunch.stage1_gate is not None:
            _FakeLaunch.stage1_gate.wait(5.0)

    def binding(self):
        return (self.code, "mock-pkg")

    def fresh(self, pin=None) -> bool:
        return True

    def start(self, claim=None) -> None:
        if _FakeLaunch.stage2_gate is not None:
            _FakeLaunch.stage2_gate.wait(5.0)
        if claim is not None:
            check(claim(), "cancelled")
        self.started = True
        self.window = list(_FakeLaunch.target_window)
        _FakeLaunch.starts.append(self.code)

    def verified(self) -> bool:
        return self.started and self.window is not None


class _FakeStdin:
    def __init__(self, proc: "_FakeProc") -> None:
        self._proc = proc
        self.closed = False

    def write(self, data: bytes) -> int:
        if data == b"\n":
            self._proc.returncode = 0
        return len(data)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


class _FakeStdout:
    def close(self) -> None:
        pass


class _FakeProc:
    def __init__(self, pid: int = 77777) -> None:
        self.pid = pid
        self.returncode: int | None = None
        self.stdin = _FakeStdin(self)
        self.stdout = _FakeStdout()

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = 0
        return self.returncode

    def kill(self) -> None:
        self.returncode = -1


class _FakeRecorder:
    """Boundary mock for skynet.native.Recorder (never spawns ffmpeg/helper)."""

    started_paths: list[Path] = []

    def __init__(self, assets) -> None:
        self.assets = assets
        self.proc = None
        self.path = None
        self.started = None
        self.finalized = False
        self.closing = None
        self.expected = None
        self.receipt = None
        self.key = None
        self.sources = None

    def start(self, dest: Path, screen: bool, mic: bool, loop: bool, quality: int, bitrate: int, claim, cancelled) -> bool:
        if cancelled.is_set() or not claim():
            return False
        dest.write_bytes(b"mock-capture-stream")
        self.path = dest
        self.proc = _FakeProc(pid=77778)
        self.started = time.monotonic()
        self.sources = (screen, mic, loop)
        self.expected = (screen, mic, loop)
        self.key = skynet_services.recording_key(dest)
        _FakeRecorder.started_paths.append(dest)
        return True

    def live(self, dest: Path, frozen) -> bool:
        return self.proc is not None and self.proc.poll() is None and dest.exists()

    def stop(self) -> None:
        if self.proc is not None:
            self.proc.returncode = 0
        self.proc = None
        self.started = None


@contextmanager
def _base_isolation(stand: Path):
    """Mandatory base OS isolation patches (profile dir in temp stand, no real devices/windows/audio)."""
    with (
        tempfile.TemporaryDirectory(prefix="d091a-check-", dir=stand) as td,
        patch.object(skynet_profile, "LAB", Path(td)),
        patch("skynet.desk.input_devices", lambda: []),
        patch("skynet.ui.pages.input_devices", lambda: []),
        patch("skynet.win32.foreground", lambda: ()),
        patch("skynet.win32.windows", lambda: []),
        patch("skynet.output.snapshot", Mock(side_effect=OSError)),
        patch("skynet.ui.pages.audio_output.snapshot", Mock(side_effect=OSError)),
        patch("skynet.win32.volume", Mock(side_effect=OSError)),
        patch.object(skynet_bg, "apartment", nullcontext),
    ):
        yield Path(td)


# =============================================================================
# GROUP 1: Zero modals invariant, toggle_standby, VoiceState & R40, policy switch
# =============================================================================
def check_group1_zero_modals_standby_r40_policy(
    app: QApplication, assets: Assets, stand: Path, modal_guard: _ModalGuard
) -> dict:
    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "d091a-g1-" + token()[:10], now)
    with closing(host):
        # Default policy before Modern UI is strict_lab
        assert host.policy == "strict_lab" and host._window() == 15

        # open_modern_ui switches policy -> ergonomic (60s window)
        shell = _open_modern(app, desk)
        assert host.policy == "ergonomic" and host._window() == 60

        # open_classic_ui restores policy -> strict_lab (15s window)
        desk.open_classic_ui()
        _pump(app)
        assert desk.modern_active is False
        assert host.policy == "strict_lab" and host._window() == 15

        # Re-open Modern UI -> ergonomic again
        shell = _open_modern(app, desk)
        assert host.policy == "ergonomic" and host._window() == 60

        # toggle_standby() in Modern UI: 0 modals, VoiceState transitions, R40 mic level gate
        entered_address = threading.Event()
        release_address = threading.Event()

        def fake_wait_address(opts, cancel):
            cancel.activity.mic = Mic.ADDRESS
            cancel.set_level(0.62, -18.0)
            entered_address.set()
            while not cancel.is_set() and not release_address.is_set():
                cancel.wait(0.01)
            cancel.set_level(0.0, -60.0)
            cancel.activity.mic = Mic.OFF
            return False

        desk.speech.name = desk.options["model"]
        with patch.object(desk.speech, "wait_address", side_effect=fake_wait_address):
            desk.toggle_standby()
            _wait_until(app, entered_address.is_set, label="standby entered Mic.ADDRESS")
            assert desk.standby is True
            vs_addr = desk.voice_state()
            assert vs_addr == VoiceState(Core.STANDBY, Mic.ADDRESS, False), f"Unexpected VoiceState: {vs_addr}"
            lvl, db = desk.mic_level()
            assert lvl > 0.5 and db > -25.0, f"Expected live mic level in ADDRESS, got {(lvl, db)}"

            # Poll UI and verify R40 40ms fast path does not call _apply_all() on level-only change
            shell.poll_voice(force=True)
            assert shell.state.voice_state == vs_addr
            assert shell.expanded.mic_meter.active

            apply_calls = [0]
            orig_apply = shell._apply_all
            with patch.object(
                shell,
                "_apply_all",
                side_effect=lambda *a, **kw: (apply_calls.__setitem__(0, apply_calls[0] + 1), orig_apply(*a, **kw))[1],
            ):
                desk.stop_event.set_level(0.84, -9.5)
                changed = shell.poll_voice()
                assert changed is False and apply_calls[0] == 0, "Fast-path level tick must not call _apply_all()"
            assert abs(shell.expanded.mic_meter.level - 0.84) < 0.01

            # Disable standby cleanly with 0 modals
            release_address.set()
            desk.toggle_standby()
            _wait_worker_idle(app, desk)
            assert desk.standby is False
            vs_idle = desk.voice_state()
            assert vs_idle == VoiceState(Core.IDLE, Mic.OFF, False), f"Expected IDLE/OFF, got {vs_idle}"
            assert desk.mic_level() == (0.0, -60.0)

        # Exhaustive R40 mic_level gate verification across blocked Mic states
        fake_thread = object()
        for mic_state, ack_flag, expect_live in (
            (Mic.OFF, False, False),
            (Mic.OFF, True, False),
            (Mic.OPENING, False, False),
            (Mic.REVOKING, False, False),
            (Mic.CLOSING, False, False),
            (Mic.ERROR, False, False),
            (Mic.UNKNOWN, False, False),
            (Mic.ADDRESS, False, True),
            (Mic.COMMAND, False, True),
            (Mic.INTERRUPT, False, True),
        ):
            ev = AudioRun(
                "speak" if (mic_state == Mic.INTERRUPT or ack_flag) else "listen",
                monitor=(mic_state == Mic.INTERRUPT),
            )
            ev.activity.mic = mic_state
            ev.activity.playing = mic_state == Mic.INTERRUPT or ack_flag
            ev.activity.ack = ack_flag
            ev.level, ev.db_fs = 0.75, -14.0
            if ev.monitor is not None:
                ev.monitor.level, ev.monitor.db_fs = 0.75, -14.0
            if mic_state == Mic.REVOKING:
                ev.activity.mic = Mic.COMMAND
                ev.set()
                ev.level, ev.db_fs = 0.75, -14.0
            desk.stop_event = ev
            desk.worker = None
            assert desk.mic_level() == (0.0, -60.0)
            desk.worker = fake_thread
            got = desk.mic_level()
            if expect_live:
                assert got[0] > 0.7 and got[1] > -20.0, f"Expected live for {mic_state}, got {got}"
            else:
                assert got == (0.0, -60.0), f"R40 gate leaked for {mic_state}: {got}"
        desk.worker = None
        desk.stop_event = None

        # R40 warning banner stays visible when uncertain_input=True
        desk.uncertain_input = True
        shell.poll_voice(force=True)
        assert shell.expanded.warning_banner.isVisible()
        desk.uncertain_input = False

        desk.exit()
        _pump(app)

    modal_guard.assert_zero("group1")
    return {
        "pass": True,
        "modals": 0,
        "policy_switch": ["strict_lab", "ergonomic", "strict_lab", "ergonomic"],
        "r40_gate": True,
    }


# =============================================================================
# GROUP 2: Instant Tier 0 & Tier 1 execution (1 step, 0 ASK) + CLARIFY + SET_TIMER replace
# =============================================================================
def check_group2_instant_tier0_tier1(
    app: QApplication, assets: Assets, stand: Path, modal_guard: _ModalGuard
) -> dict:
    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "d091a-g2-" + token()[:10], now)
    audio_mock = _FakeAudioState(level=0.50, muted=False)
    _FakeMediaAction.calls = []
    _FakeMediaAction.gate = None
    _FakeLaunch.starts = []
    _FakeLaunch.stage1_gate = None
    _FakeLaunch.stage2_gate = None

    with closing(host), audio_mock.patch_all():
        shell = _open_modern(app, desk)
        executed: list[str] = []

        # --- Tier 0: GREET ---
        _enter(app, shell.expanded.cmd_input, "привет")
        assert not shell.state.has_active_decision()
        assert host.pending is None
        executed.append("GREET")

        # --- Tier 0: WEATHER (network=True, mocked transport -> WAITING -> SUCCEEDED + A2 receipt, 0 ASK) ---
        desk.options["network"] = True
        desk.options["city"] = "Москва"
        with (
            patch.object(skynet_native, "weather", return_value="Москва · -2 °C, ощущается как -6 °C"),
            patch.object(skynet_services, "weather", return_value="Москва · -2 °C, ощущается как -6 °C"),
        ):
            _enter(app, shell.expanded.cmd_input, "погода")
            assert not shell.state.has_active_decision(), "WEATHER must NOT ask in ergonomic mode"
            assert desk.port.background is not None
            assert desk.background_epoch == host.epoch
            _poll_background_to_completion(app, desk)
            assert not shell.state.has_active_decision()
            assert "Москва" in shell.state.last_result_text
            ext_weather = [
                r[0] for r in host.profile.db.execute("SELECT state FROM external WHERE skill='WEATHER'")
            ]
            assert ext_weather == ["SUCCEEDED"], f"Expected WEATHER A2 receipt, got {ext_weather}"
        executed.append("WEATHER")

        # --- Tier 0: STOP_LISTEN with active mock listen run -> 0 ASK ---
        listen_started = threading.Event()

        def fake_listen(cancel):
            cancel.activity.mic = Mic.COMMAND
            listen_started.set()
            while not cancel.is_set():
                cancel.wait(0.01)
            cancel.activity.mic = Mic.OFF
            return False

        desk.standby = True
        desk.audio("listen", fake_listen, wake=False)
        _wait_until(app, listen_started.is_set, label="mock listen started")
        _enter(app, shell.expanded.cmd_input, "стоп слушать")
        assert not shell.state.has_active_decision(), "STOP_LISTEN must NOT ask"
        assert desk.port.background is not None
        _poll_background_to_completion(app, desk)
        _wait_worker_idle(app, desk)
        assert desk.standby is False
        ext_sl = [r[0] for r in host.profile.db.execute("SELECT state FROM external WHERE skill='STOP_LISTEN'")]
        assert ext_sl == ["SUCCEEDED"], f"Expected STOP_LISTEN SUCCEEDED, got {ext_sl}"
        executed.append("STOP_LISTEN")

        # --- Tier 0: STOP_TALKING with active mock speak run -> 0 ASK ---
        speak_started = threading.Event()

        def fake_speak(cancel):
            cancel.activity.playing = True
            speak_started.set()
            while not cancel.is_set():
                cancel.wait(0.01)
            cancel.activity.playing = False
            return False

        desk.audio("speak", fake_speak)
        _wait_until(app, speak_started.is_set, label="mock speak started")
        _enter(app, shell.expanded.cmd_input, "замолчи")
        assert not shell.state.has_active_decision(), "STOP_TALKING must NOT ask"
        assert desk.port.background is not None
        _poll_background_to_completion(app, desk)
        _wait_worker_idle(app, desk)
        ext_st = [r[0] for r in host.profile.db.execute("SELECT state FROM external WHERE skill='STOP_TALKING'")]
        assert ext_st == ["SUCCEEDED"], f"Expected STOP_TALKING SUCCEEDED, got {ext_st}"
        executed.append("STOP_TALKING")

        # --- Tier 0: STOP_RECORDING with active mock recorder -> 0 ASK ---
        rec_file = host.profile.path / "mock-stop-rec.mp4"
        rec_file.write_bytes(b"mock-mp4-content")
        rec = desk.port.recorder
        rec.path = rec_file
        rec.proc = _FakeProc(pid=70001)
        rec.started = time.monotonic() - 5.0
        rec.expected = (True, False, False)
        rec.sources = (True, False, False)
        rec.key = skynet_services.recording_key(rec_file)
        with (
            patch.object(skynet_services, "media_receipt", return_value=(rec.key, {"video": True}, "a" * 64)),
            patch.object(skynet_recording, "remember", return_value=None),
        ):
            _enter(app, shell.expanded.cmd_input, "останови запись")
            assert not shell.state.has_active_decision(), "STOP_RECORDING must NOT ask"
            assert desk.port.finalizing is not None
            _wait_until(app, lambda: desk.port.finalizing.done.is_set(), label="stop_recording done")
            rec_res = desk.receive_recording()
            _pump(app)
            assert rec_res is not None and rec_res["status"] == "SUCCEEDED", f"Unexpected STOP_RECORDING: {rec_res}"
            assert desk.port.recorder.proc is None
        executed.append("STOP_RECORDING")

        # --- Tier 1: VOLUME_UP ("громче") -> SUCCEEDED + prior_audio, 0 ASK ---
        orig_consume = shell._consume_outcome
        captured_outcomes: list[tuple[str, dict]] = []

        def _spy_consume(cmd, outcome, *args, **kwargs):
            captured_outcomes.append((cmd, dict(outcome.raw or {})))
            return orig_consume(cmd, outcome, *args, **kwargs)

        with patch.object(shell, "_consume_outcome", side_effect=_spy_consume):
            _enter(app, shell.expanded.cmd_input, "громче")
        assert not shell.state.has_active_decision()
        assert abs(audio_mock.level - 0.60) < 0.005, f"Expected 60%, got {audio_mock.level}"
        vol_raw = captured_outcomes[-1][1]
        assert vol_raw.get("status") == "SUCCEEDED" and vol_raw.get("skill") == "VOLUME_UP"
        assert isinstance(vol_raw.get("prior_audio"), dict) and vol_raw["prior_audio"]["level"] == 50
        executed.append("VOLUME_UP")

        # --- Tier 1: MUSIC_NEXT ("следующий трек") -> WAITING -> auto-execute -> SUCCEEDED, 0 ASK ---
        with (
            patch.object(skynet_bg, "MediaAction", _FakeMediaAction),
            patch.object(skynet_native, "MediaAction", _FakeMediaAction),
        ):
            _enter(app, shell.expanded.cmd_input, "следующий трек")
            assert not shell.state.has_active_decision()
            stages = _poll_background_to_completion(app, desk)
            assert len(stages) >= 2, f"Expected Stage-1 lookup + Stage-2 busy, got {stages}"
            assert not shell.state.has_active_decision()
            assert "MUSIC_NEXT" in _FakeMediaAction.calls
            ext_m = [r[0] for r in host.profile.db.execute("SELECT state FROM external WHERE skill='MUSIC_NEXT'")]
            assert ext_m == ["SUCCEEDED"], f"Expected MUSIC_NEXT SUCCEEDED, got {ext_m}"
        executed.append("MUSIC_NEXT")

        # --- Tier 1: CREATE_REMINDER ("напомни через 15 минут позвонить") -> SUCCEEDED + SQLite, 0 ASK ---
        with patch.object(shell, "_consume_outcome", side_effect=_spy_consume):
            _enter(app, shell.expanded.cmd_input, "напомни через 15 минут позвонить")
        assert not shell.state.has_active_decision()
        rem_raw = captured_outcomes[-1][1]
        assert rem_raw.get("status") == "SUCCEEDED" and rem_raw.get("skill") == "CREATE_REMINDER"
        assert isinstance(rem_raw.get("created_reminder"), dict) and rem_raw["created_reminder"]["id"]
        rows = _reminder_rows(host)
        assert len(rows) == 1 and rows[0]["body"] == "позвонить" and rows[0]["deadline"] == now[0] + 15 * 60
        executed.append("CREATE_REMINDER")

        # --- Tier 1: OPEN_APP ("открой калькулятор") -> WAITING -> auto-execute -> SUCCEEDED/SUBMITTED, 0 ASK ---
        with (
            patch.object(skynet_apps, "Launch", _FakeLaunch),
            patch.object(skynet_win32, "same", side_effect=lambda w: w == _FakeLaunch.target_window),
            patch.object(skynet_win32.u, "IsWindowVisible", return_value=True),
        ):
            _enter(app, shell.expanded.cmd_input, "открой калькулятор")
            assert not shell.state.has_active_decision()
            stages = _poll_background_to_completion(app, desk)
            assert len(stages) >= 2, f"Expected Stage-1 launch_lookup + Stage-2 launch_busy, got {stages}"
            assert not shell.state.has_active_decision()
            assert "calc" in _FakeLaunch.starts
            ext_app = [r[0] for r in host.profile.db.execute("SELECT state FROM external WHERE skill='OPEN_APP'")]
            assert ext_app and ext_app[-1] in ("SUCCEEDED", "SUBMITTED"), f"Unexpected OPEN_APP: {ext_app}"
        executed.append("OPEN_APP")

        # --- Ambiguous CREATE_REMINDER must return CLARIFY (never execute blindly!) ---
        rows_before = len(_reminder_rows(host))
        ambig_phrase = "Напомни завтра в 9 утра или вечером позвонить"
        raw_ambig = desk.client.invoke("text", ambig_phrase)
        assert raw_ambig.get("status") == "CLARIFY", f"Expected CLARIFY for ambiguous reminder, got {raw_ambig}"
        assert len(_reminder_rows(host)) == rows_before, "Ambiguous reminder must NEVER create a DB row!"
        # Also verify through Modern UI cmd_input: preserves draft & creates 0 rows
        _enter(app, shell.expanded.cmd_input, ambig_phrase)
        assert len(_reminder_rows(host)) == rows_before
        assert shell.state.draft_text == ambig_phrase
        shell.set_draft("")
        _pump(app)

        # --- SET_TIMER: first immediate, second active timer -> ASK code="replace" with 60s window! ---
        _enter(app, shell.expanded.cmd_input, "поставь таймер на 5 минут")
        assert not shell.state.has_active_decision()
        assert TimerReader(host.profile).read().active(now[0])

        _enter(app, shell.expanded.cmd_input, "поставь таймер на 10 минут")
        assert shell.state.has_active_decision()
        dec_timer = shell.state.pending_decision
        assert dec_timer is not None and dec_timer.code == "replace"
        assert int(dec_timer.until) - now[0] == 60, f"Expected 60s replace window, got {int(dec_timer.until) - now[0]}"
        _click(app, shell.expanded.btn_reject)
        assert not shell.state.has_active_decision()

        desk.exit()
        _pump(app)

    modal_guard.assert_zero("group2")
    return {
        "pass": True,
        "modals": 0,
        "instant_skills": executed,
        "ambiguous_reminder_clarify": True,
        "timer_replace_window_sec": 60,
    }


# =============================================================================
# GROUP 3: Tier 2 inline DecisionCard (60s) + Voice confirm/cancel + [✎ В строку ввода] + typing extend
# =============================================================================
def check_group3_tier2_decision_voice_and_edit(
    app: QApplication, assets: Assets, stand: Path, modal_guard: _ModalGuard
) -> dict:
    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "d091a-g3-" + token()[:10], now)
    _FakeEmptyRecycle.instances = []
    close_sent: list[list] = []
    lock_state = [False]
    lock_calls = [0]

    fake_win_target = [555101, 99123, 2002, "Notepad", "Безымянный — Блокнот"]
    win_alive = [True]

    def fake_msg(target, msg_code, guard=None, claim=None):
        if guard is not None:
            check(guard(), "guard")
        if claim is not None:
            check(claim(), "cancelled")
        close_sent.append(list(target))
        win_alive[0] = False

    def fake_console_lock():
        return (("console-session", 1), lock_state[0])

    def fake_request_lock():
        lock_calls[0] += 1
        lock_state[0] = True

    with (
        closing(host),
        patch.object(skynet_recycle, "Empty", _FakeEmptyRecycle),
        patch.object(skynet_win32, "same", side_effect=lambda t: t == fake_win_target and win_alive[0]),
        patch.object(skynet_win32, "title", side_effect=lambda hwnd: fake_win_target[4] if hwnd == fake_win_target[0] else ""),
        patch.object(skynet_win32.u, "IsWindowVisible", side_effect=lambda ptr: win_alive[0]),
        patch.object(skynet_win32.u, "IsWindow", side_effect=lambda ptr: win_alive[0]),
        patch.object(skynet_win32, "msg", side_effect=fake_msg),
        patch.object(skynet_win32, "console_lock", side_effect=fake_console_lock),
        patch.object(skynet_win32, "request_lock", side_effect=fake_request_lock),
        patch.object(skynet_apps, "close_allowed", return_value=r"C:\Windows\System32\notepad.exe"),
    ):
        shell = _open_modern(app, desk)
        desk.options["recycle"] = True
        desk.options["system"] = True
        desk.port.target = list(fake_win_target)

        # Verify pure two-level normalize_voice_decision mapping (Level 1 ordinary vs Level 2 EMPTY_RECYCLE_BIN)
        for p in ("да", "давай", "подтверждаю", "подтвердить", "принять", "выполняй", "выполни", "хорошо", "ладно", "закрой", "запускай"):
            assert normalize_voice_decision(p) == "approve", f"Expected Level 1 approve for {p}"
            assert normalize_voice_decision(p, skill="EMPTY_RECYCLE_BIN") is None, f"Must NOT approve recycle bin for {p}"
        for p in ("подтверждаю очистку", "подтверждаю удаление", "очистить корзину", "очисти корзину"):
            assert normalize_voice_decision(p, skill="EMPTY_RECYCLE_BIN") == "approve", f"Expected recycle approve for {p}"
        for p in ("нет", "отмена", "отменить", "не надо", "не нужно", "стоп", "отбой"):
            assert normalize_voice_decision(p) == "reject", f"Expected reject for {p}"
            assert normalize_voice_decision(p, skill="EMPTY_RECYCLE_BIN") == "reject", f"Expected recycle reject for {p}"
        for p in ("привет", "ок", "погода"):
            assert normalize_voice_decision(p) is None, f"Must NOT match decision for {p}"

        # --- 1. EMPTY_RECYCLE_BIN: 60s window, short "да"/"подтверждаю" ignored with hint, explicit phrase approves ---
        _enter(app, shell.expanded.cmd_input, "очисти корзину")
        assert shell.state.has_active_decision()
        dec1 = shell.state.pending_decision
        assert dec1 is not None and dec1.skill == "EMPTY_RECYCLE_BIN"
        assert int(dec1.until) - now[0] == 60
        assert shell.expanded.decision_card.isVisible()
        assert shell.expanded.btn_edit_in_input.isVisible()

        # Short or non-matching voice phrases MUST leave pending_decision intact and execute 0 effects!
        for bad_phrase in ("да", "подтверждаю", "привет", "ок"):
            _deliver_voice_listen(app, desk, bad_phrase)
            assert shell.state.pending_decision is dec1, f"Phrase {bad_phrase!r} corrupted DecisionCard!"
            assert host.pending is not None
            assert _FakeEmptyRecycle.instances[-1].sent is False

        # Explicit voice confirmation "подтверждаю очистку" approves cleanly & clears Voice.preview
        _deliver_voice_listen(app, desk, "подтверждаю очистку")
        assert shell.state.pending_decision is None
        assert host.pending is None
        assert _FakeEmptyRecycle.instances[-1].sent is True
        assert desk.client.voice.preview is None

        # Also test "подтверждаю удаление" and "очистить корзину" end-to-end on EMPTY_RECYCLE_BIN
        for approve_word in ("подтверждаю удаление", "очистить корзину"):
            _enter(app, shell.expanded.cmd_input, "очисти корзину")
            assert shell.state.has_active_decision()
            _deliver_voice_listen(app, desk, approve_word)
            assert shell.state.pending_decision is None
            assert _FakeEmptyRecycle.instances[-1].sent is True
            assert desk.client.voice.preview is None

        # --- 2. CLOSE_ACTIVE_WINDOW: 60s window + voice cancellation ("отмена", "отменить", "не надо") ---
        for reject_word in ("отмена", "отменить", "не надо"):
            _enter(app, shell.expanded.cmd_input, "закрой окно")
            assert shell.state.has_active_decision()
            dec_close = shell.state.pending_decision
            assert dec_close is not None and dec_close.skill == "CLOSE_ACTIVE_WINDOW"
            assert int(dec_close.until) - now[0] == 60
            _deliver_voice_listen(app, desk, reject_word)
            assert shell.state.pending_decision is None
            assert host.pending is None
            assert len(close_sent) == 0, f"Voice cancel {reject_word!r} must execute 0 effects!"
            assert desk.client.voice.preview is None

        # --- 3. LOCK_SCREEN: 60s window + typing extension within Host cap + [✎ В строку ввода] ---
        start_lock_ts = now[0]
        _enter(app, shell.expanded.cmd_input, "заблокируй экран")
        assert shell.state.has_active_decision()
        dec_lock = shell.state.pending_decision
        assert dec_lock is not None and dec_lock.skill == "LOCK_SCREEN"
        initial_until = int(dec_lock.until)
        assert initial_until - start_lock_ts == 60

        # Advance 50s (10s left) and type in cmd_input -> draft preserved AND pending window extended cleanly!
        now[0] = start_lock_ts + 50
        shell.expanded.cmd_input.setText("другая фраза")
        shell.expanded.cmd_input.textEdited.emit("другая фраза")
        _pump(app)
        assert shell.state.draft_text == "другая фраза"
        assert shell.state.pending_decision is dec_lock
        extended_until = int(dec_lock.until)
        assert extended_until > initial_until, f"Expected until > {initial_until}, got {extended_until}"
        assert extended_until <= start_lock_ts + 120, f"Extension exceeded Host 120s cap: {extended_until - start_lock_ts}"

        # Check Host cap enforcement by stepping forward before each expiry up to +115s -> capped at start + 120
        for step_sec in (60, 70, 80, 90, 100, 110, 115):
            now[0] = start_lock_ts + step_sec
            draft_val = f"другая фраза {step_sec}"
            shell.expanded.cmd_input.setText(draft_val)
            shell.expanded.cmd_input.textEdited.emit(draft_val)
            _pump(app)
        assert int(dec_lock.until) == start_lock_ts + 120, f"Expected cap +120, got {int(dec_lock.until) - start_lock_ts}"
        assert shell.state.pending_decision is dec_lock

        # Click [✎ В строку ввода] before expiry -> cancels DecisionCard, places original command into cmd_input, 0 lock effects!
        _click(app, shell.expanded.btn_edit_in_input)
        assert shell.state.pending_decision is None
        assert host.pending is None
        assert shell.expanded.cmd_input.text() == "заблокируй экран"
        assert lock_calls[0] == 0 and lock_state[0] is False

        desk.exit()
        _pump(app)

    modal_guard.assert_zero("group3")
    return {
        "pass": True,
        "modals": 0,
        "tier2_window_sec": 60,
        "voice_non_match_ignored": ["да", "привет", "ок"],
        "voice_approve_verified": ["подтверждаю", "выполняй", "принять"],
        "voice_reject_verified": ["отмена", "отменить", "не надо"],
        "edit_in_input_verified": True,
        "typing_extend_within_cap": True,
    }


# =============================================================================
# GROUP 4: Push-to-Talk (🎤 & Ctrl+Space), Inline Dictation Preview & Fuzzy Suggestions
# =============================================================================
def check_group4_ptt_dictation_and_suggestions(
    app: QApplication, assets: Assets, stand: Path, modal_guard: _ModalGuard
) -> dict:
    now = [START_CLOCK]
    model = Classifier(assets.get("nlu").read_bytes())
    host, desk = _make_desktop(app, assets, "d091a-g4-" + token()[:10], now, model=model)

    with closing(host):
        shell = _open_modern(app, desk)
        desk.speech.name = desk.options["model"]

        # --- 1. Push-to-Talk state transitions ---
        hear_entered = threading.Event()
        hear_release = threading.Event()
        hear_calls: list[dict] = []

        def fake_hear(opts, cancel, choices=True):
            cancel.activity.mic = Mic.COMMAND
            hear_calls.append({"wake_required": desk.client.voice.require_address, "choices": choices})
            hear_entered.set()
            while not cancel.is_set() and not hear_release.is_set():
                cancel.wait(0.01)
            cancel.activity.mic = Mic.OFF
            return False

        addr_entered = threading.Event()
        addr_release = threading.Event()

        def fake_wait_address(opts, cancel):
            cancel.activity.mic = Mic.ADDRESS
            addr_entered.set()
            while not cancel.is_set() and not addr_release.is_set():
                cancel.wait(0.01)
            cancel.activity.mic = Mic.OFF
            return False

        with (
            patch.object(desk.speech, "hear", side_effect=fake_hear),
            patch.object(desk.speech, "wait_address", side_effect=fake_wait_address),
        ):
            # 1a. From idle (Mic.OFF) via Expanded btn_ptt -> single-shot listen with wake=False
            assert desk.voice_state().mic == Mic.OFF
            _click(app, shell.expanded.btn_ptt)
            _wait_until(app, hear_entered.is_set, label="PTT listen from idle")
            shell.poll_voice(force=True)
            assert desk.stop_event is not None and desk.stop_event.kind == "listen"
            assert desk.voice_state().mic == Mic.COMMAND
            assert hear_calls[-1]["wake_required"] is False
            assert bool(shell.expanded.btn_ptt.property("pttActive")) is True
            assert not shell.expanded.btn_ptt.icon().isNull()

            # 1b. Second press while in Mic.COMMAND stops capture cleanly
            _click(app, shell.expanded.btn_ptt)
            _wait_worker_idle(app, desk)
            shell.poll_voice(force=True)
            assert desk.voice_state().mic == Mic.OFF
            assert bool(shell.expanded.btn_ptt.property("pttActive")) is False
            assert not shell.expanded.btn_ptt.icon().isNull()

            # 1c. CompactCompanion btn_ptt works identically
            hear_entered.clear()
            shell.open_compact_card()
            _pump(app)
            _click(app, shell.compact.btn_ptt)
            _wait_until(app, hear_entered.is_set, label="PTT listen from Compact")
            shell.poll_voice(force=True)
            assert desk.voice_state().mic == Mic.COMMAND
            assert hear_calls[-1]["wake_required"] is False
            assert bool(shell.compact.btn_ptt.property("pttActive")) is True
            assert not shell.compact.btn_ptt.icon().isNull()
            _click(app, shell.compact.btn_ptt)
            _wait_worker_idle(app, desk)
            shell.open_expanded("commands")
            _pump(app)

            # 1d. Ctrl+Space QShortcut exists and triggers push_to_talk_requested
            assert shell.expanded.ptt_shortcut.key().toString() == "Ctrl+Space"
            assert shell.compact.ptt_shortcut.key().toString() == "Ctrl+Space"
            hear_entered.clear()
            shell.expanded.ptt_shortcut.activated.emit()
            _wait_until(app, hear_entered.is_set, label="PTT via Ctrl+Space shortcut")
            shell.expanded.ptt_shortcut.activated.emit()
            _wait_worker_idle(app, desk)

            # 1e. From standby (Mic.ADDRESS) -> transitions to single-shot listen (wake=False) WITHOUT disabling standby!
            addr_entered.clear()
            hear_entered.clear()
            desk.toggle_standby()
            _wait_until(app, addr_entered.is_set, label="standby address active")
            assert desk.standby is True and desk.voice_state().mic == Mic.ADDRESS
            desk.trigger_push_to_talk()
            _wait_until(app, hear_entered.is_set, label="PTT transition from standby to listen")
            shell.poll_voice(force=True)
            assert desk.standby is True, "PTT from standby MUST NOT disable standby!"
            assert desk.stop_event is not None and desk.stop_event.kind == "listen"
            assert desk.voice_state().mic == Mic.COMMAND
            assert hear_calls[-1]["wake_required"] is False

            # Stop PTT capture; standby stays True until explicitly turned off
            desk.trigger_push_to_talk()
            _wait_worker_idle(app, desk)
            assert desk.standby is True
            # Now cleanly disable standby (stop any resumed address listener)
            addr_release.set()
            desk.stop_audio()
            _wait_worker_idle(app, desk)
            assert desk.standby is False

        # --- 2. Fuzzy Suggestions: CORRECTION, DISAGREEMENT, DRAFT ---
        # 2a. CORRECTION -> suggestion_bar visible, [Выполнить вариант] runs cleanly
        # (In 0.9.16 ergonomic auto-heals unambiguous Vosk readings; test CORRECTION UI card in strict_lab)
        prev_pol = host.policy
        host.set_policy("strict_lab")
        try:
            _deliver_voice_listen(
                app,
                desk,
                Readings(first="проверь састояние системы", alternatives=("проверь состояние системы",)),
            )
        finally:
            host.set_policy(prev_pol)
        assert shell.state.voice_suggestion is not None and shell.state.voice_suggestion.kind == "CORRECTION"
        assert shell.expanded.suggestion_bar.isVisible()
        assert shell.expanded.btn_suggestion_run.isVisible()
        _click(app, shell.expanded.btn_suggestion_run)
        assert shell.state.voice_suggestion is None
        assert not shell.expanded.suggestion_bar.isVisible()
        assert shell.state.last_user_text == "проверь состояние системы"

        # 2b. DISAGREEMENT -> suggestion_bar visible, [✎ В строку ввода] populates cmd_input
        _deliver_voice_listen(app, desk, Disagreement(small="статус системы", large="привет"))
        assert shell.state.voice_suggestion is not None and shell.state.voice_suggestion.kind == "DISAGREEMENT"
        assert shell.expanded.suggestion_bar.isVisible()
        _click(app, shell.expanded.btn_suggestion_edit)
        assert shell.state.voice_suggestion is None
        assert not shell.expanded.suggestion_bar.isVisible()
        assert shell.expanded.cmd_input.text() == "привет"
        shell.set_draft("")
        _pump(app)

        # 2c. DRAFT -> suggestion_bar visible, [Обучить на этой фразе] opens Learning with meaning_combo index 0
        teach_phrase = "доброго солнечного утречка"
        with patch.object(host.platform.language, "draft", return_value="привет"):
            _deliver_voice_listen(app, desk, teach_phrase)
        assert shell.state.voice_suggestion is not None and shell.state.voice_suggestion.kind == "DRAFT"
        assert shell.expanded.suggestion_bar.isVisible()
        assert shell.expanded.btn_suggestion_teach.isVisible()
        _click(app, shell.expanded.btn_suggestion_teach)
        assert shell.state.voice_suggestion is None
        assert shell.learning_page.phrase_input.text() == teach_phrase
        assert shell.learning_page.meaning_combo.currentIndex() == 0
        shell.learning_page.phrase_input.clear()
        shell.open_expanded("commands")
        _pump(app)

        # --- 3. Inline Dictation Preview (APPEND_DRAFT) -> 0 QDialog modals! ---
        fake_target = [333100, 99124, 3001, "Notepad", "Заметка"]
        fake_field = [333101, "Edit", "Поле текста"]
        fake_binding = (1, fake_target, fake_field, "Заметка")
        editor_buf = ["Начало "]
        inserted_calls: list[tuple] = []

        def fake_editor(field):
            return (editor_buf[0], len(editor_buf[0]), len(editor_buf[0]))

        def fake_patch(field, skill, value):
            txt = editor_buf[0]
            pos = len(txt)
            after = (txt + value, pos + len(value), pos + len(value))
            return (txt, pos, pos, value, after)

        def fake_insert(field, change):
            inserted_calls.append(change)
            editor_buf[0] = change[-1][0]

        desk.port.target = fake_target
        desk.port.field = fake_field
        desk.port.dictation = fake_binding

        with (
            patch.object(desk.port, "binding", return_value=fake_binding),
            patch.object(skynet_win32, "field_name", return_value="Поле текста"),
            patch.object(skynet_win32, "editor", side_effect=fake_editor),
            patch.object(skynet_win32, "patch", side_effect=fake_patch),
            patch.object(skynet_win32, "insert", side_effect=fake_insert),
        ):
            assert host.dictating() is True
            # Voice dictation phrase opens inline dictation_card (0 QDialog modals!)
            _deliver_voice_listen(app, desk, "привет мир")
            assert shell.state.pending_dictation is not None
            assert shell.state.pending_dictation.skill == "APPEND_DRAFT"
            assert shell.expanded.dictation_card.isVisible()
            assert shell.expanded.btn_dictation_insert.isVisible()
            assert shell.expanded.btn_dictation_cancel.isVisible()

            # Cancel dictation -> clears inline card & Voice.preview, 0 inserts
            _click(app, shell.expanded.btn_dictation_cancel)
            assert shell.state.pending_dictation is None
            assert not shell.expanded.dictation_card.isVisible()
            assert desk.client.voice.preview is None
            assert len(inserted_calls) == 0

            # Second dictation phrase -> edit inline & click [Вставить] -> Host Tier 2 ASK -> approve -> inserted!
            _deliver_voice_listen(app, desk, "тест диктовки")
            assert shell.state.pending_dictation is not None
            shell.expanded.dictation_edit.setText("тест диктовки 2")
            _click(app, shell.expanded.btn_dictation_insert)
            assert shell.state.pending_dictation is None
            assert shell.state.has_active_decision()
            assert shell.state.pending_decision.skill == "APPEND_DRAFT"
            _click(app, shell.expanded.btn_approve)
            assert len(inserted_calls) == 1
            assert editor_buf[0].endswith("тест диктовки 2")

        desk.port.dictation = None
        desk.exit()
        _pump(app)

    modal_guard.assert_zero("group4")
    return {
        "pass": True,
        "modals": 0,
        "ptt_idle_standby_stop_compact_shortcut": True,
        "suggestions_verified": ["CORRECTION", "DISAGREEMENT", "DRAFT"],
        "inline_dictation_verified": True,
    }


# =============================================================================
# GROUP 5: TTS spoken_mode (3 modes), Edge TTS without modals, DLP filter on SHOW_IP, offline fallback
# =============================================================================
def check_group5_tts_spoken_mode_edge_and_dlp(
    app: QApplication, assets: Assets, stand: Path, modal_guard: _ModalGuard
) -> dict:
    # --- Pure unit tests for sanitize_for_cloud_tts ---
    placeholder = "IP-адрес показан на экране."
    assert sanitize_for_cloud_tts("Любая строка", "SHOW_IP") == placeholder
    assert sanitize_for_cloud_tts("Ваш IP 192.168.1.10 готов", None) == placeholder
    assert sanitize_for_cloud_tts("Внешний IPv4 · 8.8.8.8", None) == placeholder
    assert sanitize_for_cloud_tts("Адрес 2001:db8::1", None) == placeholder
    assert sanitize_for_cloud_tts("Локальный fe80::1", None) == placeholder
    assert sanitize_for_cloud_tts("Напоминание 18.12.2026 в 10:00:00", None) == "Напоминание 18.12.2026 в 10:00:00"
    assert sanitize_for_cloud_tts("Дата 18.12.2026 и время 10:00:00", None) == "Дата 18.12.2026 и время 10:00:00"

    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "d091a-g5-" + token()[:10], now)

    with closing(host):
        shell = _open_modern(app, desk)

        # --- 1. Cycle btn_spoken_mode in Expanded & Compact + SettingsPage sync + spoken boolean sync ---
        assert desk.get_spoken_mode() == "off"
        expected_cycle = ["always", "voice_only", "off"]
        for expected in expected_cycle:
            _click(app, shell.expanded.btn_spoken_mode)
            assert desk.get_spoken_mode() == expected
            assert desk.options["spoken_mode"] == expected
            assert desk.options["spoken"] is (expected != "off")
            assert shell.state.spoken_mode == expected
            assert shell.settings_page._controls["spoken_mode"].currentData() == expected
            assert shell.settings_page._controls["spoken"].isChecked() is (expected != "off")

        shell.open_compact_card()
        _pump(app)
        for expected in expected_cycle:
            _click(app, shell.compact.btn_spoken_mode)
            assert desk.get_spoken_mode() == expected
            assert desk.options["spoken"] is (expected != "off")
            assert shell.settings_page._controls["spoken_mode"].currentData() == expected
        shell.open_expanded("commands")
        _pump(app)

        # --- 2. Speaking behavior in all 3 modes (always / voice_only / off) ---
        spoken_log: list[tuple[str, dict]] = []

        def fake_speech_speak(text, opts, cancel):
            spoken_log.append((text, dict(opts)))
            return True

        with patch.object(desk.speech, "speak", side_effect=fake_speech_speak):
            # Mode "always": speaks text commands, voice commands, and clarification questions
            desk.set_spoken_mode("always")
            spoken_log.clear()
            _enter(app, shell.expanded.cmd_input, "привет")
            _wait_worker_idle(app, desk)
            assert len(spoken_log) == 1, f"Expected 1 spoken reply for text in 'always', got {spoken_log}"

            _deliver_voice_listen(app, desk, "привет")
            _wait_worker_idle(app, desk)
            assert len(spoken_log) == 2, f"Expected spoken reply for voice in 'always', got {spoken_log}"

            _enter(app, shell.expanded.cmd_input, "поставь таймер")
            _wait_worker_idle(app, desk)
            assert shell.state.has_active_clarification()
            assert len(spoken_log) == 3, f"Expected spoken clarification in 'always', got {spoken_log}"
            _click(app, shell.expanded.btn_dismiss_clarify)

            # Silent skills NEVER spoken even in "always" (both policy check and end-to-end STOP_TALKING)
            for sk in ("STOP_TALKING", "STOP_LISTEN", "LOCK_SCREEN", "EXIT_SKYNETVS", "RESTART_SKYNETVS"):
                assert desk.should_speak_result({"status": "SUCCEEDED", "skill": sk}, source="voice") is False
                assert desk.should_speak_result({"status": "SUCCEEDED", "skill": sk}, source="text") is False
            spoken_log.clear()
            sp_ev = threading.Event()

            def _blocking_speak(cancel):
                cancel.activity.playing = True
                sp_ev.set()
                while not cancel.is_set():
                    cancel.wait(0.01)
                cancel.activity.playing = False
                return False

            desk.audio("speak", _blocking_speak)
            _wait_until(app, sp_ev.is_set, label="blocking speak for STOP_TALKING silence check")
            _enter(app, shell.expanded.cmd_input, "замолчи")
            _poll_background_to_completion(app, desk)
            _wait_worker_idle(app, desk)
            assert len(spoken_log) == 0, f"Silent skill STOP_TALKING must NOT trigger TTS, got {spoken_log}"

            # Mode "voice_only": speaks ONLY voice commands & due timer/reminder alerts (NOT text!)
            desk.set_spoken_mode("voice_only")
            spoken_log.clear()
            _enter(app, shell.expanded.cmd_input, "привет")
            _wait_worker_idle(app, desk)
            assert len(spoken_log) == 0, f"Text command MUST NOT speak in voice_only, got {spoken_log}"

            _deliver_voice_listen(app, desk, "привет")
            _wait_worker_idle(app, desk)
            assert len(spoken_log) == 1, f"Voice command MUST speak in voice_only, got {spoken_log}"

            # Due timer alert in voice_only MUST speak
            _enter(app, shell.expanded.cmd_input, "поставь таймер на 5 секунд")
            _wait_worker_idle(app, desk)
            assert len(spoken_log) == 1  # text command itself stayed silent
            now[0] += 10
            desk.poll()
            _wait_worker_idle(app, desk)
            assert len(spoken_log) == 2, f"Due alert MUST speak in voice_only, got {spoken_log}"
            # Mark due timer alert read so next timer can start
            shell.open_expanded("reminders")
            _pump(app)
            shell.reminders_page.list_widget.setCurrentRow(0)
            _click(app, shell.reminders_page.btn_mark_read)
            shell.open_expanded("commands")
            _pump(app)

            # Mode "off": speaks NOTHING (text, voice, or due alerts)
            desk.set_spoken_mode("off")
            spoken_log.clear()
            _enter(app, shell.expanded.cmd_input, "привет")
            _wait_worker_idle(app, desk)
            _deliver_voice_listen(app, desk, "привет")
            _wait_worker_idle(app, desk)
            _enter(app, shell.expanded.cmd_input, "поставь таймер на 5 секунд")
            now[0] += 10
            desk.poll()
            _wait_worker_idle(app, desk)
            assert len(spoken_log) == 0, f"Mode 'off' MUST speak nothing, got {spoken_log}"

            # --- 3. Edge TTS without modals (online_once=True) for both say() and preview_voice() ---
            desk.options["voice"] = "edge"
            desk.options["network"] = True
            desk.widgets["network"].setChecked(True)
            desk.set_spoken_mode("always")
            spoken_log.clear()
            _enter(app, shell.expanded.cmd_input, "привет")
            _wait_worker_idle(app, desk)
            assert len(spoken_log) == 1
            assert spoken_log[0][1].get("online_once") is True

            preview_opts: list[dict] = []
            edge_idx = desk.widgets["voice"].findData("edge")
            assert edge_idx >= 0
            desk.widgets["voice"].setCurrentIndex(edge_idx)
            with patch.object(
                desk.speech,
                "online",
                side_effect=lambda txt, opts, cancel: (preview_opts.append(dict(opts)), True)[1],
            ):
                desk.preview_voice()
                _wait_worker_idle(app, desk)
            assert len(preview_opts) == 1 and preview_opts[0].get("online_once") is True

        # --- 4. End-to-end SHOW_IP with voice="edge" NEVER passes IP digits to Edge TTS! ---
        edge_received_texts: list[str] = []

        class _FakeCommunicate:
            def __init__(self, text, **kwargs) -> None:
                edge_received_texts.append(text)

            async def save(self, out_path: str) -> None:
                Path(out_path).write_bytes(b"ID3-fake-mp3-audio-payload")

        fake_edge_mod = SimpleNamespace(Communicate=_FakeCommunicate)

        def fake_mci(cmd_str, buf, buf_len, cb):
            if cmd_str.startswith("status ") and buf is not None:
                buf.value = "stopped"
            return 0

        fake_winmm = SimpleNamespace(mciSendStringW=fake_mci)
        fake_windll = SimpleNamespace(winmm=fake_winmm)

        desk.options["voice"] = "edge"
        desk.options["network"] = True
        desk.set_spoken_mode("always")
        with (
            patch.dict(sys.modules, {"edge_tts": fake_edge_mod}),
            patch("ctypes.windll", fake_windll, create=True),
            patch.object(skynet_services, "local_addresses", return_value=("192.168.1.42",)),
            patch.object(skynet_services, "public_response", return_value=b"8.8.8.8"),
        ):
            # Local IP
            _enter(app, shell.expanded.cmd_input, "мой локальный ip")
            _wait_worker_idle(app, desk)
            assert "192.168.1.42" in shell.state.last_result_text, "Local IP should still display on screen"
            assert len(edge_received_texts) == 1
            assert "192.168.1.42" not in edge_received_texts[0]
            assert edge_received_texts[0] == placeholder

            # Public IP (background WAITING -> SUCCEEDED -> TTS)
            _enter(app, shell.expanded.cmd_input, "мой внешний ip")
            _poll_background_to_completion(app, desk)
            _wait_worker_idle(app, desk)
            assert "8.8.8.8" in shell.state.last_result_text
            assert len(edge_received_texts) == 2
            assert "8.8.8.8" not in edge_received_texts[1]
            assert edge_received_texts[1] == placeholder

        # --- 5. Silent fallback to offline voice ("ruslan") when Edge TTS raises an error (0 modals) ---
        render_voices: list[str] = []

        class _FakeOutStream:
            def __init__(self, **kwargs) -> None:
                self.written = 0

            def start(self) -> None:
                pass

            def write(self, chunk) -> None:
                self.written += len(chunk)

            def stop(self, ignore_errors=False) -> None:
                pass

            def abort(self, ignore_errors=False) -> None:
                pass

            def close(self, ignore_errors=False) -> None:
                pass

        fake_sd = SimpleNamespace(RawOutputStream=_FakeOutStream)
        speech_inst = Speech(assets)
        with (
            patch.object(speech_inst, "online", side_effect=RuntimeError("edge_network_timeout")),
            patch.object(
                speech_inst,
                "render",
                side_effect=lambda txt, v, spd=100, cancel=None: (render_voices.append(v), _make_wav_bytes())[1],
            ),
            patch.dict(sys.modules, {"sounddevice": fake_sd}),
        ):
            ok_play = speech_inst.play(
                "Проверка резервного голоса",
                dict(DEFAULTS, voice="edge", network=True, online_once=True),
                AudioRun("speak"),
            )
            assert ok_play is True
            assert render_voices == ["ruslan"], f"Expected offline fallback to 'ruslan', got {render_voices}"

        desk.exit()
        _pump(app)

    modal_guard.assert_zero("group5")
    return {
        "pass": True,
        "modals": 0,
        "spoken_modes_cycled": ["always", "voice_only", "off"],
        "edge_tts_zero_modals": True,
        "dlp_ip_redacted_local_and_public": edge_received_texts,
        "edge_fallback_voice": render_voices[0],
    }


# =============================================================================
# GROUP 6: Full background WAITING completion from Modern UI (all 5 commands + Cancel + Stage 2)
# =============================================================================
def check_group6_waiting_background_completion(
    app: QApplication, assets: Assets, stand: Path, modal_guard: _ModalGuard
) -> dict:
    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "d091a-g6-" + token()[:10], now)

    fake_fg = (66001, "focus", 99125, 4001, "Notepad")
    fake_close_target = [66002, 99126, 4002, "Notepad", "Блокнот — отчёт.txt"]
    close_alive = [True]
    close_dispatched = [0]
    spoken_phrases: list[str] = []

    def fake_speak(text, opts, cancel):
        spoken_phrases.append(text)
        return True

    def fake_close_msg(target, msg_code, guard=None, claim=None):
        if guard is not None:
            check(guard(), "guard")
        if claim is not None:
            check(claim(), "cancelled")
        close_dispatched[0] += 1
        close_alive[0] = False

    with closing(host), patch.object(desk.speech, "speak", side_effect=fake_speak):
        shell = _open_modern(app, desk)
        desk.set_spoken_mode("always")
        desk.options["network"] = True
        desk.options["city"] = "Казань"
        desk.port.target = list(fake_close_target)
        completed_cmds: list[str] = []

        # --- 0. Verify waiting_bar + [Отменить операцию] cancels cleanly ---
        cancel_gate = threading.Event()
        entered_cancel_obs = threading.Event()

        def gated_describe(focus, observed=None):
            entered_cancel_obs.set()
            cancel_gate.wait(5.0)
            return ("Блокнот · #101D1.", "Блокнот", fake_fg)

        with (
            patch.object(skynet_win32, "foreground", return_value=fake_fg),
            patch.object(skynet_win32, "_focus_key", return_value=fake_fg),
            patch.object(skynet_native, "describe_foreground_ergonomic", side_effect=gated_describe),
        ):
            _enter(app, shell.expanded.cmd_input, "активное окно")
            _wait_until(app, entered_cancel_obs.is_set, label="waiting obs entered")
            assert desk.background_epoch == host.epoch
            assert shell.expanded.waiting_bar.isVisible()
            assert shell.expanded.btn_cancel_background.isVisible()
            assert shell.expanded.btn_cancel_background.isEnabled()

            _click(app, shell.expanded.btn_cancel_background)
            assert desk.port.background is not None and desk.port.background.cancelled.is_set()
            cancel_gate.set()
            _poll_background_to_completion(app, desk)
            assert not shell.expanded.waiting_bar.isVisible()
            assert shell.state.waiting_label == ""
            _wait_worker_idle(app, desk)

        # --- 1. "активное окно" (ACTIVE_WINDOW_INFO) -> WAITING -> ANSWER + journal + TTS ---
        spoken_phrases.clear()
        with (
            patch.object(skynet_win32, "foreground", return_value=fake_fg),
            patch.object(skynet_win32, "_focus_key", return_value=fake_fg),
            patch.object(skynet_native, "describe_foreground_ergonomic", return_value=("Блокнот · #101D1.", "Блокнот", fake_fg)),
        ):
            _enter(app, shell.expanded.cmd_input, "активное окно")
            assert desk.background_epoch == host.epoch
            assert shell.expanded.waiting_bar.isVisible()
            _poll_background_to_completion(app, desk)
            _wait_worker_idle(app, desk)
            assert not shell.expanded.waiting_bar.isVisible()
            assert "Блокнот" in shell.state.last_result_text
            assert shell.state.journal[0].status == "Выполнено"
            assert len(spoken_phrases) == 1
        completed_cmds.append("ACTIVE_WINDOW_INFO")

        # --- 2. "погода" (WEATHER) -> WAITING -> SUCCEEDED + journal + TTS ---
        spoken_phrases.clear()
        with (
            patch.object(skynet_native, "weather", return_value="Казань · +3 °C, ощущается как +1 °C"),
            patch.object(skynet_services, "weather", return_value="Казань · +3 °C, ощущается как +1 °C"),
        ):
            _enter(app, shell.expanded.cmd_input, "погода")
            assert desk.background_epoch == host.epoch
            assert shell.expanded.waiting_bar.isVisible()
            _poll_background_to_completion(app, desk)
            _wait_worker_idle(app, desk)
            assert not shell.expanded.waiting_bar.isVisible()
            assert "Казань" in shell.state.last_result_text
            assert shell.state.journal[0].status == "Выполнено"
            assert len(spoken_phrases) == 1
        completed_cmds.append("WEATHER")

        # --- 3. "открой калькулятор" (OPEN_APP) -> Stage-1 launch_lookup -> Stage-2 launch_busy -> SUCCEEDED + TTS ---
        spoken_phrases.clear()
        _FakeLaunch.starts = []
        _FakeLaunch.stage1_gate = None
        _FakeLaunch.stage2_gate = None
        with (
            patch.object(skynet_apps, "Launch", _FakeLaunch),
            patch.object(skynet_win32, "same", side_effect=lambda w: w == _FakeLaunch.target_window),
            patch.object(skynet_win32.u, "IsWindowVisible", return_value=True),
        ):
            _enter(app, shell.expanded.cmd_input, "открой калькулятор")
            assert desk.background_epoch == host.epoch
            assert shell.expanded.waiting_bar.isVisible()
            stages = _poll_background_to_completion(app, desk)
            _wait_worker_idle(app, desk)
            assert len(stages) == 2 and stages[0]["preparing"] is True and stages[1]["preparing"] is False
            assert stages[0]["epoch_before"] == stages[0]["host_epoch"]
            assert stages[1]["epoch_before"] == stages[1]["host_epoch"]
            assert not shell.expanded.waiting_bar.isVisible()
            assert shell.state.journal[0].status == "Выполнено"
            assert len(spoken_phrases) == 1
        completed_cmds.append("OPEN_APP")

        # --- 4. "следующий трек" (MUSIC_NEXT) -> Stage-1 media_lookup -> Stage-2 media_busy -> SUCCEEDED + TTS ---
        spoken_phrases.clear()
        _FakeMediaAction.calls = []
        _FakeMediaAction.gate = None
        with (
            patch.object(skynet_bg, "MediaAction", _FakeMediaAction),
            patch.object(skynet_native, "MediaAction", _FakeMediaAction),
        ):
            _enter(app, shell.expanded.cmd_input, "следующий трек")
            assert desk.background_epoch == host.epoch
            assert shell.expanded.waiting_bar.isVisible()
            stages = _poll_background_to_completion(app, desk)
            _wait_worker_idle(app, desk)
            assert len(stages) == 2 and stages[0]["preparing"] is True and stages[1]["preparing"] is False
            assert not shell.expanded.waiting_bar.isVisible()
            assert shell.state.journal[0].status == "Выполнено"
            assert len(spoken_phrases) == 1
        completed_cmds.append("MUSIC_NEXT")

        # --- 5. "закрой блокнот" (CLOSE_APP) -> Stage-1 close_lookup -> Tier-2 ASK -> Approve -> Stage-2 close_busy -> SUCCEEDED + TTS ---
        spoken_phrases.clear()
        with (
            patch.object(skynet_win32, "same", side_effect=lambda t: t == fake_close_target and close_alive[0]),
            patch.object(skynet_win32, "title", side_effect=lambda hwnd: fake_close_target[4] if hwnd == fake_close_target[0] else ""),
            patch.object(skynet_win32.u, "IsWindowVisible", side_effect=lambda ptr: close_alive[0]),
            patch.object(skynet_win32.u, "IsWindow", side_effect=lambda ptr: close_alive[0]),
            patch.object(skynet_win32, "msg", side_effect=fake_close_msg),
            patch.object(skynet_apps, "close_allowed", return_value=r"C:\Windows\System32\notepad.exe"),
        ):
            _enter(app, shell.expanded.cmd_input, "закрой блокнот")
            assert desk.background_epoch == host.epoch
            assert shell.expanded.waiting_bar.isVisible()
            stages1 = _poll_background_to_completion(app, desk)
            _wait_worker_idle(app, desk)
            assert len(stages1) == 1 and stages1[0]["preparing"] is True
            assert shell.state.has_active_decision()
            assert shell.state.pending_decision.skill == "CLOSE_APP"
            assert int(shell.state.pending_decision.until) - now[0] == 60
            assert not shell.expanded.waiting_bar.isVisible()

            # Approve Tier-2 CLOSE_APP -> Stage-2 close_busy -> SUCCEEDED + journal + TTS
            spoken_phrases.clear()
            _click(app, shell.expanded.btn_approve)
            assert desk.port.background is not None
            assert desk.background_epoch == host.epoch
            assert shell.expanded.waiting_bar.isVisible()
            stages2 = _poll_background_to_completion(app, desk)
            _wait_worker_idle(app, desk)
            assert len(stages2) == 1 and stages2[0]["preparing"] is False
            assert close_dispatched[0] == 1
            assert not shell.expanded.waiting_bar.isVisible()
            assert shell.state.journal[0].status == "Подтверждено" or shell.state.journal[0].status == "Выполнено"
            assert len(spoken_phrases) == 1
        completed_cmds.append("CLOSE_APP")

        desk.exit()
        _pump(app)

    modal_guard.assert_zero("group6")
    return {
        "pass": True,
        "modals": 0,
        "cancel_waiting_verified": True,
        "waiting_commands_completed": completed_cmds,
    }


# =============================================================================
# GROUP 7: Tier 1 Inline Quick Actions + Direct Capture + Zero Tech Strings + Height <= 502
# =============================================================================
def _collect_visible_texts(root_widget) -> list[str]:
    texts: list[str] = []
    for cls in (QLabel, QPushButton):
        for w in root_widget.findChildren(cls):
            if w.isVisible():
                t = w.text()
                if t:
                    texts.append(t)
    return texts


def check_group7_quick_actions_capture_labels_geometry(
    app: QApplication, assets: Assets, stand: Path, modal_guard: _ModalGuard
) -> dict:
    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "d091a-g7-" + token()[:10], now)
    audio_mock = _FakeAudioState(level=0.50, muted=False)
    _FakeRecorder.started_paths = []

    with closing(host), audio_mock.patch_all():
        shell = _open_modern(app, desk)

        # --- 1. Create reminder -> [✎ Изменить время] + [✕ Отменить напоминание] ---
        _enter(app, shell.expanded.cmd_input, "напомни через 15 минут позвонить")
        rows_after_create = _reminder_rows(host)
        assert len(rows_after_create) == 1
        orig_deadline = rows_after_create[0]["deadline"]
        orig_body = rows_after_create[0]["body"]

        assert shell.expanded.quick_actions_bar.isVisible()
        assert "edit_reminder_time" in shell.expanded.quick_action_buttons
        assert "cancel_reminder" in shell.expanded.quick_action_buttons
        assert shell.expanded.quick_action_buttons["edit_reminder_time"].text() == "Изменить время"
        assert not shell.expanded.quick_action_buttons["edit_reminder_time"].icon().isNull()
        assert shell.expanded.quick_action_buttons["cancel_reminder"].text() == "Отменить напоминание"
        assert not shell.expanded.quick_action_buttons["cancel_reminder"].icon().isNull()

        # --- 2. Click [✕ Отменить напоминание] -> 0 rows in DB -> [↩ Восстановить] appears! ---
        _click(app, shell.expanded.quick_action_buttons["cancel_reminder"])
        assert len(_reminder_rows(host)) == 0
        assert shell.expanded.quick_actions_bar.isVisible()
        assert "restore_reminder" in shell.expanded.quick_action_buttons
        assert shell.expanded.quick_action_buttons["restore_reminder"].text() == "Восстановить"
        assert not shell.expanded.quick_action_buttons["restore_reminder"].icon().isNull()

        # --- 3. Click [↩ Восстановить] -> exact same deadline and body (1 row in DB)! ---
        _click(app, shell.expanded.quick_action_buttons["restore_reminder"])
        rows_restored = _reminder_rows(host)
        assert len(rows_restored) == 1
        assert rows_restored[0]["deadline"] == orig_deadline
        assert rows_restored[0]["body"] == orig_body
        assert "edit_reminder_time" in shell.expanded.quick_action_buttons

        # --- 4. Click [✎ Изменить время] -> removes reminder (0 rows) and populates cmd_input! ---
        _click(app, shell.expanded.quick_action_buttons["edit_reminder_time"])
        assert len(_reminder_rows(host)) == 0
        assert "позвонить" in shell.expanded.cmd_input.text().lower()
        shell.set_draft("")
        _pump(app)

        # --- 5. "громче" (50% -> 60%) -> [↩ Вернуть звук] -> restores volume back to 50%! ---
        _enter(app, shell.expanded.cmd_input, "громче")
        assert abs(audio_mock.level - 0.60) < 0.005
        assert shell.expanded.quick_actions_bar.isVisible()
        assert "undo_audio" in shell.expanded.quick_action_buttons
        assert shell.expanded.quick_action_buttons["undo_audio"].text() == "Вернуть звук"
        assert not shell.expanded.quick_action_buttons["undo_audio"].icon().isNull()

        _click(app, shell.expanded.quick_action_buttons["undo_audio"])
        assert abs(audio_mock.level - 0.50) < 0.005, f"Expected volume restored to 50%, got {audio_mock.level}"

        # --- 6. Direct capture start button (windows_page.btn_rec_screen) ---
        shell.open_expanded("capture")
        _pump(app)
        assert desk.options["capture"] is False
        _click(app, shell.windows_page.btn_rec_screen)
        assert not shell.state.has_active_decision(), "Direct capture when disabled must deny safely, not ASK"
        assert desk.port.background is None and desk.port.recorder.proc is None

        # Enable capture -> direct launch WITHOUT Tier 2 ASK!
        desk.options["capture"] = True
        with patch.object(skynet_native, "Recorder", _FakeRecorder):
            _click(app, shell.windows_page.btn_rec_screen)
            assert not shell.state.has_active_decision(), "Direct capture button must NOT show Tier 2 ASK!"
            assert desk.port.background is not None
            _poll_background_to_completion(app, desk)
            assert desk.port.recorder.proc is not None
            assert len(_FakeRecorder.started_paths) == 1
        # Cleanly detach fake recorder before exit
        desk.port.recorder.stop()
        desk.options["capture"] = False

        # --- 7. Zero technical strings in visible Commands & Compact labels ---
        shell.open_expanded("commands")
        _enter(app, shell.expanded.cmd_input, "напомни через 15 минут проверить почту")
        _pump(app)
        expanded_texts = _collect_visible_texts(shell.expanded)
        for bad in FORBIDDEN_TECH_STRINGS:
            hits = [t for t in expanded_texts if bad in t]
            assert not hits, f"Technical string {bad!r} leaked in ExpandedWindow Commands: {hits}"

        shell.open_compact_card()
        _pump(app)
        compact_texts = _collect_visible_texts(shell.compact)
        for bad in FORBIDDEN_TECH_STRINGS:
            hits = [t for t in compact_texts if bad in t]
            assert not hits, f"Technical string {bad!r} leaked in CompactCompanion: {hits}"

        # --- 8. Geometry constraint: expanded.height() <= 502 on 1280x552 ---
        shell.set_workarea(QRect(0, 0, 1280, 552))
        shell.open_expanded("commands")
        _pump(app)
        assert shell.expanded.minimumSizeHint().height() <= 494, (
            f"ExpandedWindow minSizeHint {shell.expanded.minimumSizeHint().height()} exceeded 494 on 1280x552!"
        )
        assert shell.expanded.frameGeometry().height() <= 532, (
            f"ExpandedWindow frame height {shell.expanded.frameGeometry().height()} exceeded 532 on 1280x552!"
        )
        if QApplication.platformName().lower() == "windows":
            assert shell.expanded.height() <= 502, (
                f"ExpandedWindow height {shell.expanded.height()} exceeded 502 on 1280x552 Windows QPA!"
            )

        desk.exit()
        _pump(app)

    # Also verify fresh ProductionDesktopShell at 1280x552 (both Windows & offscreen QPA): height() <= 502!
    host_552, desk_552 = _make_desktop(app, assets, "d091a-g7-552-" + token()[:10], now)
    with closing(host_552):
        from skynet.ui.desktop_shell import ProductionDesktopShell

        host_552.set_policy("ergonomic")
        shell_552 = ProductionDesktopShell(
            desk_552,
            orb_backend="cpu",
            animated=False,
            workarea=QRect(0, 0, 1280, 552),
        )
        desk_552.modern_active = True
        shell_552.activate(surface=SurfaceMode.EXPANDED, page="commands")
        shell_552.stop_polling()
        _enter(app, shell_552.expanded.cmd_input, "напомни через 15 минут проверить окно")
        _pump(app)
        exp_h = shell_552.expanded.height()
        assert exp_h <= 502, f"ExpandedWindow height {exp_h} exceeded 502 on 1280x552 workarea!"
        shell_552.shutdown()
        desk_552.exit()
        _pump(app)

    modal_guard.assert_zero("group7")
    return {
        "pass": True,
        "modals": 0,
        "reminder_quick_actions": ["cancel_reminder", "restore_reminder", "edit_reminder_time"],
        "audio_undo_50_to_60_to_50": True,
        "direct_capture_denied_and_started": True,
        "zero_technical_strings": True,
        "expanded_height_on_1280x552": exp_h,
    }


def run_suite(stand: Path) -> dict:
    app = QApplication.instance() or QApplication([])
    assets = Assets(stand / "assets")
    results: dict[str, dict] = {}

    with _ModalGuard() as modal_guard, _base_isolation(stand):
        results["group1_zero_modals_standby_r40_policy"] = check_group1_zero_modals_standby_r40_policy(
            app, assets, stand, modal_guard
        )
        results["group2_instant_tier0_tier1"] = check_group2_instant_tier0_tier1(
            app, assets, stand, modal_guard
        )
        results["group3_tier2_decision_voice_and_edit"] = check_group3_tier2_decision_voice_and_edit(
            app, assets, stand, modal_guard
        )
        results["group4_ptt_dictation_and_suggestions"] = check_group4_ptt_dictation_and_suggestions(
            app, assets, stand, modal_guard
        )
        results["group5_tts_spoken_mode_edge_and_dlp"] = check_group5_tts_spoken_mode_edge_and_dlp(
            app, assets, stand, modal_guard
        )
        results["group6_waiting_background_completion"] = check_group6_waiting_background_completion(
            app, assets, stand, modal_guard
        )
        results["group7_quick_actions_capture_labels_geometry"] = check_group7_quick_actions_capture_labels_geometry(
            app, assets, stand, modal_guard
        )
        modal_guard.assert_zero("entire_suite")

    return results


def capture_screenshots(stand: Path, out_dir: Path) -> list[str]:
    """Capture 2 consistent full-window (1280x720) screenshots of Desktop 0.9.1 Step 1A Modern UI."""
    app = QApplication.instance() or QApplication([])
    assets = Assets(stand / "assets")
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []

    with _ModalGuard() as modal_guard, _base_isolation(stand):
        now = [START_CLOCK]
        host, desk = _make_desktop(app, assets, "d091a-shots-" + token()[:8], now)
        with (
            closing(host),
            patch.object(skynet_recycle, "Empty", _FakeEmptyRecycle),
            patch.object(desk.speech, "speak", return_value=True),
        ):
            shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
            shell.expanded.resize(1280, 720)
            _pump(app)

            # Screenshot 1: ExpandedWindow with Quick Actions + PTT 🎤 + 🔊 Всегда (after instant Tier 1 reminder)
            desk.set_spoken_mode("always")
            _enter(app, shell.expanded.cmd_input, "напомни через 15 минут позвонить Сергею")
            _wait_worker_idle(app, desk)
            shell.poll_voice(force=True)
            shell.expanded.resize(1280, 720)
            _pump(app, 5)
            p1 = out_dir / "d091a_expanded_quick_actions_ptt_tts_1280x720.png"
            shell.expanded.grab().save(str(p1))
            saved.append(str(p1))

            # Screenshot 2: ExpandedWindow with Tier 2 DecisionCard ([✎ В строку ввода]) + WaitingBar ([Отменить операцию])
            desk.options["recycle"] = True
            _enter(app, shell.expanded.cmd_input, "очисти корзину")
            _wait_worker_idle(app, desk)
            shell.poll_voice(force=True)
            shell.state.waiting_label = "Сверяю окно и программу…"
            shell.state.waiting_cancellable = True
            shell._apply_all()
            shell.expanded.resize(1280, 720)
            _pump(app, 5)
            p2 = out_dir / "d091a_expanded_decision_waiting_1280x720.png"
            shell.expanded.grab().save(str(p2))
            saved.append(str(p2))

            desk.exit()
            _pump(app)
        modal_guard.assert_zero("screenshots")

    return saved


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.1 Step 1A verification checks")
    parser.add_argument("stand", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    stand = args.stand.resolve(strict=True)
    res = run_suite(stand)
    if args.screenshots:
        res["screenshots"] = {
            "pass": True,
            "files": capture_screenshots(stand, args.screenshots),
        }
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(res, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    assert all(v.get("pass") for v in res.values())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
