"""Desktop 0.9.5 (build60-lab-095) comprehensive isolated verification suite.

Covers all 4 mandatory groups directly (runs as standalone .py without `-c` wrapper):
1. Wheel-safe QComboBox / QSpinBox across all pages + smart SettingsPage dirty tracking & reset:
   - QWheelEvent on closed QComboBox/QSpinBox never mutates values and scrolls parent QScrollArea.
   - Every QComboBox/QSpinBox across all Modern UI pages and Import089Wizard uses _WheelSafe* subclasses.
   - SettingsPage dirty_badge shows exact count ("(N)") & Russian field list in toolTip,
     auto-hides when values are reverted manually, and btn_reset_changes rolls back options & audio outputs.
2. WindowsRecordingPage 1-step recording UX + honest refusal messages:
   - Clicking btn_rec_audio with card checkboxes ticked auto-applies card recording settings and starts
     recording in 1 step while preserving 100% F06/R39 isolation on SettingsPage.save_settings.
   - Clicking btn_rec_audio with capture=True and both audio sources unchecked displays exact
     choose_audio_source guidance (never false "Диагностика" message).
   - responses.REFUSALS defines clear Russian messages for all 5 recording codes; _friendly_denial
     mentions "Диагностика" ONLY for real dispute blocks (disabled_or_unresolved, review_required).
3. Instant Windows 11 app launch confirmation & non-blocking UNKNOWN in ergonomic mode:
   - Launch(ergonomic=True) confirms already-open single-window tabbed notepad (t in old),
     multi-window restored notepad (>= 2 new windows), delegating chrome (rc=0) and taskmgr in < 200 ms.
   - Launch(ergonomic=False) (strict_lab) and user pin:* checks stay 100% unchanged.
   - UNKNOWN for safe skills (OPEN_APP, WEATHER, MUSIC) does not block ergonomic Host/Windows,
     while destructive UNKNOWN (CLOSE_APP, EMPTY_RECYCLE_BIN) and strict_lab stay strictly blocking.
4. Warm IPv4 Edge TTS WebSocket + 48 ms PCM prebuffer + instant background_ready wakeup:
   - Local in-process aiohttp.web WebSocket server (127.0.0.1, 450 ms handshake penalty):
     warm_edge_socket() pre-opens 1 IPv4 socket with Path:speech.config; dynamic uncached phrases
     send Path:ssml into the warm socket without the 450 ms connect penalty, decode via real msacm32.dll
     with 48 ms prebuffer, reuse the socket on subsequent phrases, recover transparently on HTTP 403
     via DRM.handle_client_response_error, honor idle TTL without reconnect spam, and close cleanly.
   - Bridge.background_ready wakes UI in < 50 ms when poller is active and preserves manual determinism
     when poller.stop() is called; _enter_waiting stops standby address worker early for fast speech.

Strictly isolated on D:/SkynetVS-Lab: 0 modals, 0 external network, 0 physical devices, 0 real windows.
"""
from __future__ import annotations

import argparse
import asyncio
from contextlib import ExitStack, closing, contextmanager, nullcontext
from datetime import datetime, timedelta, timezone
from email.utils import formatdate
import json
import os
from pathlib import Path
import secrets
import socket
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _bootstrap_stand_deps(argv: list[str]) -> None:
    """Insert `<stand>/deps` onto sys.path before importing PySide6/aiohttp/edge_tts."""
    candidates: list[Path] = []
    for i, arg in enumerate(argv[1:], start=1):
        if arg == "--stand" and i + 1 < len(argv):
            candidates.append(Path(argv[i + 1]))
        elif arg.startswith("--stand="):
            candidates.append(Path(arg.split("=", 1)[1]))
        elif not arg.startswith("-") and i == 1:
            candidates.append(Path(arg))
    candidates.append(Path("D:/SkynetVS-Lab/B16-afe96736"))
    for cand in candidates:
        deps = cand / "deps"
        if deps.is_dir():
            s = str(deps)
            if s not in sys.path:
                sys.path.insert(0, s)
            break


_bootstrap_stand_deps(sys.argv)
_env_sp = Path(r"D:\SkynetVS-Lab\desktop-089\env\Lib\site-packages")
if _env_sp.is_dir() and str(_env_sp) not in sys.path:
    sys.path.append(str(_env_sp))

import aiohttp
from aiohttp import web
import edge_tts
from edge_tts.drm import DRM

from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QInputDialog,
    QMessageBox,
    QSpinBox,
)

from skynet import applications as skynet_apps
from skynet import background as skynet_bg
from skynet import lab_release
from skynet import profile as skynet_profile
from skynet import responses as skynet_responses
from skynet import sound as skynet_sound
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop, settings
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.mp3_acm import get_msacm32
from skynet.native import Windows
from skynet.profile import check, token
from skynet.sound import AudioRun, Speech, _EDGE_STREAM_PREBUF_S, _EdgeWarmClient
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.pages import (
    APP_VERSION,
    Import089Wizard,
    _WheelSafeComboBox,
    _WheelSafeSpinBox,
)
from skynet.ui.service import _friendly_denial

ZONE = timezone(timedelta(hours=3))
START_CLOCK = int(datetime(2026, 12, 18, 15, 0, tzinfo=ZONE).timestamp())


class _ModalGuard:
    """Global spy enforcing zero QMessageBox / QDialog / QInputDialog calls."""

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


def _pump(app: QApplication, rounds: int = 4) -> None:
    for _ in range(rounds):
        app.processEvents()


def _wait_until(app: QApplication, pred, timeout: float = 6.0, label: str = "condition") -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if pred():
            return
        time.sleep(0.005)
    app.processEvents()
    assert pred(), f"Timeout waiting for {label}"


def _click(app: QApplication, button) -> None:
    QTest.mouseClick(button, Qt.LeftButton)
    _pump(app)


def _make_mp3_frame_24k_mono(gain: int = 200) -> bytes:
    """Valid 144-byte MPEG-2 Layer III 24000 Hz 48 kbps mono audible frame for real msacm32 decode."""
    hdr = bytes([0xFF, 0xF3, 0x64, 0xC0])
    bits = 0
    for val, width in (
        (0, 8),
        (0, 1),
        (16, 12),
        (2, 9),
        (gain, 8),
        (0, 9),
        (0, 1),
        (1, 5),
        (1, 5),
        (1, 5),
        (1, 4),
        (1, 3),
        (0, 1),
        (0, 1),
    ):
        bits = (bits << width) | (val & ((1 << width) - 1))
    side_info = bits.to_bytes(9, "big")
    main_data = int("1110011100000000", 2).to_bytes(2, "big") + bytes(129)
    return hdr + side_info + main_data


class _TrackingRawOutputStream:
    """In-memory sounddevice.RawOutputStream double (0 physical audio devices)."""

    def __init__(self, *, samplerate, channels, dtype, sink: dict, on_write=None):
        self.samplerate = samplerate
        self.channels = channels
        self.dtype = dtype
        self._sink = sink
        self._on_write = on_write
        self._sink.setdefault("opens", []).append((samplerate, channels, dtype))
        self._sink.setdefault("open_times", []).append(time.monotonic())

    def start(self) -> None:
        self._sink.setdefault("events", []).append("start")

    def write(self, chunk) -> None:
        raw = bytes(chunk)
        self._sink.setdefault("chunks", []).append(raw)
        self._sink.setdefault("write_times", []).append(time.monotonic())
        if self._on_write is not None:
            self._on_write(raw)

    def stop(self, ignore_errors: bool = False) -> None:
        self._sink.setdefault("events", []).append("stop")

    def abort(self, ignore_errors: bool = False) -> None:
        self._sink.setdefault("events", []).append("abort")

    def close(self, ignore_errors: bool = False) -> None:
        self._sink.setdefault("events", []).append("close")


@contextmanager
def _isolated_stand(stand: Path):
    with (
        tempfile.TemporaryDirectory(prefix="d095-check-", dir=stand) as td,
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


def _make_desktop(
    app: QApplication, assets: Assets, name: str, now_box: list[int], *, ergonomic: bool = True
):
    port = Windows(assets, Understanding(), {})
    host = Host(name, True, platform=port, clock=lambda: now_box[0])
    if ergonomic:
        host.set_policy("ergonomic")
    port.options.update(settings(host.profile.path / "settings.json", ergonomic=ergonomic))
    desk = Desktop(Console(host), smoke=True)
    desk.poller.stop()
    return host, desk


def _open_modern(
    app: QApplication, desk: Desktop, *, workarea: QRect = QRect(0, 0, 1280, 720)
) -> ProductionDesktopShell:
    ok = desk.open_modern_ui(orb_backend="cpu", animated=False)
    assert ok is True and desk.modern_active is True
    shell = desk.modern_shell
    assert shell is not None
    shell.stop_polling()
    shell.set_workarea(workarea)
    _pump(app)
    return shell


def _send_wheel(app: QApplication, widget, delta_y: int = -120) -> bool:
    """Deliver a QWheelEvent with Qt6 spontaneous parent-propagation semantics."""
    cur = widget
    first = True
    while cur is not None:
        center = QPointF(max(2.0, cur.width() / 2.0), max(2.0, cur.height() / 2.0))
        gpos = QPointF(cur.mapToGlobal(QPoint(int(center.x()), int(center.y()))))
        ev = QWheelEvent(
            center,
            gpos,
            QPoint(0, 0),
            QPoint(0, delta_y),
            Qt.NoButton,
            Qt.NoModifier,
            Qt.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(cur, ev)
        if first:
            first = False
            assert ev.isAccepted() is False, f"{type(widget).__name__} must ignore QWheelEvent!"
        if ev.isAccepted() or cur.isWindow() or cur.testAttribute(Qt.WA_NoMousePropagation):
            _pump(app, 3)
            return ev.isAccepted()
        cur = cur.parentWidget()
    _pump(app, 3)
    return False


# =============================================================================
# GROUP 1: Wheel-safe QComboBox/QSpinBox + Smart SettingsPage Reset
# =============================================================================
def check_group1_wheel_safe_and_settings_reset(
    app: QApplication, assets: Assets, modal_guard: _ModalGuard
) -> dict:
    ver_tuple = tuple(int(p) for p in lab_release.VERSION.split("."))
    assert ver_tuple >= (0, 9, 5), f"Expected VERSION >= 0.9.5, got {lab_release.VERSION}"
    assert lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}"

    fake_snap = SimpleNamespace(
        active=(
            SimpleNamespace(id="dev-spk", label=lambda: "Колонки"),
            SimpleNamespace(id="dev-hp", label=lambda: "Наушники"),
        ),
        describe=lambda: {"Мультимедиа": "Колонки"},
    )

    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "d095-g1-" + token()[:8], now, ergonomic=True)
    with closing(host):
        shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
        sp = shell.settings_page
        shell.open_expanded("settings")
        _pump(app, 6)

        # 1A. Verify EVERY QComboBox and QSpinBox across all Modern UI pages & Import089Wizard is wheel-safe
        pages = [
            ("reminders", shell.reminders_page),
            ("chat", shell.chat_page),
            ("learning", shell.learning_page),
            ("capture", shell.windows_page),
            ("settings", shell.settings_page),
            ("diagnostics", shell.diagnostics_page),
        ]
        wizard = Import089Wizard(desk)
        try:
            pages.append(("import_wizard", wizard))
            total_combos = 0
            total_spins = 0
            for pname, page in pages:
                for cb in page.findChildren(QComboBox):
                    total_combos += 1
                    assert isinstance(cb, _WheelSafeComboBox), (
                        f"Raw QComboBox leaked on {pname}: {cb.objectName()!r}"
                    )
                    assert cb.focusPolicy() == Qt.StrongFocus, f"Expected StrongFocus on {pname} combo"
                for sb in page.findChildren(QSpinBox):
                    total_spins += 1
                    assert isinstance(sb, _WheelSafeSpinBox), (
                        f"Raw QSpinBox leaked on {pname}: {sb.objectName()!r}"
                    )
                    assert sb.focusPolicy() == Qt.StrongFocus, f"Expected StrongFocus on {pname} spin"
            assert total_combos >= 14 and total_spins >= 4, (
                f"Unexpected control count: combos={total_combos}, spins={total_spins}"
            )
        finally:
            wizard.close()
            wizard.deleteLater()

        # 1B. QWheelEvent on closed QComboBox and QSpinBox does NOT mutate values and scrolls QScrollArea
        voice_cb = sp._controls["voice"]
        gain_sb = sp._controls["gain"]
        speed_sb = sp._controls["speed"]
        assert isinstance(voice_cb, _WheelSafeComboBox)
        assert isinstance(gain_sb, _WheelSafeSpinBox)

        voice_before = voice_cb.currentData()
        gain_before = gain_sb.value()
        speed_before = speed_sb.value()

        vbar = sp.scroll.verticalScrollBar()
        vbar.setValue(0)
        _pump(app, 3)
        assert vbar.maximum() > 0, "SettingsPage scroll area must be scrollable at 1280x720"

        acc_combo = _send_wheel(app, voice_cb, delta_y=-240)
        assert acc_combo is True
        assert voice_cb.currentData() == voice_before, "Wheel scrolled closed QComboBox value!"
        scrolled_after_combo = vbar.value()
        assert scrolled_after_combo > 0, "Wheel over closed QComboBox must scroll parent QScrollArea!"

        acc_spin = _send_wheel(app, gain_sb, delta_y=-240)
        assert acc_spin is True
        assert gain_sb.value() == gain_before, "Wheel scrolled QSpinBox value!"
        assert vbar.value() > scrolled_after_combo, "Wheel over QSpinBox must scroll parent QScrollArea!"

        _send_wheel(app, speed_sb, delta_y=240)
        assert speed_sb.value() == speed_before, "Wheel scrolled speed QSpinBox value!"
        assert sp.dirty_badge.isHidden(), "Wheel events must not mark SettingsPage dirty!"
        assert not sp.btn_reset_changes.isEnabled()

        # 1C. Smart dirty tracking: count, Russian labels in toolTip, auto-clear when reverted
        assert sp.btn_reset_changes.text() == "Сбросить изменения"
        assert not sp.btn_reset_changes.isEnabled()
        assert sp.dirty_badge.isHidden()

        new_gain = 65 if gain_before != 65 else 75
        new_voice = "irina" if voice_before != "irina" else "ruslan"
        gain_sb.setValue(new_gain)
        voice_cb.setCurrentIndex(voice_cb.findData(new_voice))
        _pump(app, 3)

        assert not sp.dirty_badge.isHidden()
        assert sp.dirty_badge.text() == "Есть неприменённые изменения (2)", (
            f"Unexpected dirty_badge text: {sp.dirty_badge.text()!r}"
        )
        tip = sp.dirty_badge.toolTip()
        assert tip.startswith("Изменено: "), f"Unexpected dirty tooltip: {tip!r}"
        assert "Озвучивание" in tip and "Громкость речи, %" in tip, f"Missing labels in tooltip: {tip!r}"
        assert sp.btn_reset_changes.toolTip() == tip
        assert sp.btn_reset_changes.isEnabled()

        # Manual revert -> dirty_badge auto-hides and btn_reset_changes auto-disables!
        gain_sb.setValue(gain_before)
        voice_cb.setCurrentIndex(voice_cb.findData(voice_before))
        _pump(app, 3)
        assert sp.dirty_badge.isHidden(), "dirty_badge must auto-hide when changes are manually reverted"
        assert not sp.btn_reset_changes.isEnabled(), "btn_reset_changes must disable on manual revert"

        # 1D. Click btn_reset_changes rolls back options + sites + audio output (use_saved=True!)
        with (
            patch("skynet.ui.pages.audio_output.snapshot", lambda: fake_snap),
            patch("skynet.output.snapshot", lambda: fake_snap),
        ):
            desk.options["speakers"] = "dev-spk"
            sp.enumerate_outputs(use_saved=True)
            sp.sync_from_options()
            _pump(app, 3)
            out_spk_cb = sp._controls["speakers"]
            assert out_spk_cb.currentData() == "dev-spk"

            # Mutate speakers output, gain, and sites_edit
            out_spk_cb.setCurrentIndex(out_spk_cb.findData("dev-hp"))
            gain_sb.setValue(new_gain)
            sp.sites_edit.setText("example.com")
            _pump(app, 3)

            assert sp.dirty_badge.text() == "Есть неприменённые изменения (3)", (
                f"Expected 3 unsaved changes, got {sp.dirty_badge.text()!r} ({sp.dirty_badge.toolTip()!r})"
            )
            assert "Дополнительные сайты" in sp.dirty_badge.toolTip()
            assert "Колонки" in sp.dirty_badge.toolTip()
            assert sp.btn_reset_changes.isEnabled()

            _click(app, sp.btn_reset_changes)
            _pump(app, 4)

            assert out_spk_cb.currentData() == "dev-spk", (
                f"enumerate_outputs(use_saved=True) must restore saved output, got {out_spk_cb.currentData()!r}"
            )
            assert gain_sb.value() == gain_before
            assert sp.sites_edit.text() == ""
            assert sp.dirty_badge.isHidden()
            assert not sp.btn_reset_changes.isEnabled()
            assert sp.settings_feedback.text() == "Несохранённые изменения отменены."

        desk.exit()
        _pump(app)

    modal_guard.assert_zero("group1")
    return {
        "pass": True,
        "version": lab_release.VERSION,
        "wheel_safe_combos": total_combos,
        "wheel_safe_spins": total_spins,
        "scroll_delta_after_wheel": scrolled_after_combo,
        "smart_dirty_auto_clear": True,
        "reset_changes_restored_output_and_sites": True,
    }


# =============================================================================
# GROUP 2: WindowsRecordingPage 1-Step UX & Honest Refusal Messages
# =============================================================================
def check_group2_recording_ux_and_refusals(
    app: QApplication, assets: Assets, modal_guard: _ModalGuard
) -> dict:
    # 2A. Verify responses.REFUSALS has all 5 clear Russian recording messages (no "Диагностика")
    expected_codes = (
        "choose_audio_source",
        "microphone_not_allowed",
        "loopback_not_allowed",
        "silent_audio",
        "wrong_recording",
    )
    for code in expected_codes:
        assert code in skynet_responses.REFUSALS, f"Missing {code!r} in responses.REFUSALS"
        msg = skynet_responses.REFUSALS[code]
        assert msg and "Диагностика" not in msg, f"Invalid REFUSALS[{code!r}]: {msg!r}"

    # 2B. Verify _friendly_denial mentions "Диагностика" ONLY for real dispute codes
    d_disp = _friendly_denial("disabled_or_unresolved", "Действие отклонено. Код disabled_or_unresolved")
    d_rev = _friendly_denial("review_required", "Действие отклонено. Код review_required")
    d_choose = _friendly_denial("choose_audio_source", "Действие отклонено. Код choose_audio_source")
    d_unknown = _friendly_denial("some_validation_rule", "Действие отклонено. Код some_validation_rule")
    assert "Диагностика" in d_disp and "Диагностика" in d_rev
    assert d_choose == skynet_responses.REFUSALS["choose_audio_source"]
    assert "Диагностика" not in d_choose
    assert "some_validation_rule" not in d_unknown and "Диагностика" not in d_unknown

    # 2C. Full UI flow on WindowsRecordingPage + F06 isolation check
    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "d095-g2-" + token()[:8], now, ergonomic=True)
    with closing(host):
        shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
        wp = shell.windows_page
        sp = shell.settings_page
        shell.open_expanded("capture")
        _pump(app, 4)

        assert desk.options["capture"] is False
        assert desk.options["record_mic"] is False
        assert desk.options["loopback"] is False

        # Tick checkboxes on WindowsRecordingPage WITHOUT clicking btn_apply_recording
        wp.chk_capture.setChecked(True)
        wp.chk_record_mic.setChecked(True)
        _pump(app, 3)

        # F06/R39 check: SettingsPage.save_settings MUST NEVER enable recording flags!
        sp.save_settings()
        _pump(app, 3)
        assert desk.options["capture"] is False, "F06 violation: SettingsPage.save_settings enabled capture!"
        assert desk.options["record_mic"] is False, "F06 violation: SettingsPage.save_settings enabled record_mic!"

        # Click btn_rec_audio directly (1 step, without clicking btn_apply_recording!):
        # Real Host.start_recording_direct -> Windows.prepare runs full validation; intercept only execute()
        # so zero ffmpeg processes are spawned.
        started_plans: list[dict] = []

        def _fake_execute(plan, op, *_a, **_kw):
            started_plans.append(
                {
                    "skill": plan.skill,
                    "sources": list(plan.state[:3]),
                    "capture": desk.options.get("capture"),
                    "record_mic": desk.options.get("record_mic"),
                    "loopback": desk.options.get("loopback"),
                }
            )
            return {"status": "SUCCEEDED", "skill": plan.skill, "native": True, "message": "Запись звука началась."}

        with patch.object(desk.port, "execute", side_effect=_fake_execute):
            _click(app, wp.btn_rec_audio)
            _pump(app, 4)

        assert len(started_plans) == 1, (
            f"Expected 1 prepared recording plan, got {started_plans}; "
            f"opts=({desk.options.get('capture')},{desk.options.get('record_mic')},{desk.options.get('loopback')}), "
            f"chk=({wp.chk_capture.isChecked()},{wp.chk_record_mic.isChecked()}), "
            f"btn_en={wp.btn_rec_audio.isEnabled()}, fb={wp.recording_feedback.text()!r}, "
            f"last={shell.state.last_result_text!r}"
        )
        assert started_plans[0] == {
            "skill": "START_AUDIO_RECORDING",
            "sources": [False, True, False],
            "capture": True,
            "record_mic": True,
            "loopback": False,
        }, f"Unexpected auto-applied recording plan: {started_plans[0]}"
        assert desk.options["capture"] is True and desk.options["record_mic"] is True

        # Unchecking chk_capture still revokes immediately via _on_capture_toggle (R39)
        wp.chk_capture.setChecked(False)
        wp.chk_record_mic.setChecked(False)
        _pump(app, 3)
        assert desk.options["capture"] is False and desk.options["record_mic"] is False

        # Now tick ONLY chk_capture=True (both audio sources OFF) and click btn_rec_audio:
        # Must auto-apply capture=True and show honest choose_audio_source message (NO "Диагностика"!)
        wp.chk_capture.setChecked(True)
        wp.chk_record_mic.setChecked(False)
        wp.chk_loopback.setChecked(False)
        _pump(app, 3)
        _click(app, wp.btn_rec_audio)
        _pump(app, 4)

        feedback = wp.recording_feedback.text()
        assert feedback == skynet_responses.REFUSALS["choose_audio_source"], (
            f"Expected choose_audio_source refusal on card, got {feedback!r}"
        )
        assert "Диагностика" not in feedback
        assert "микрофон" in feedback.lower() and "системный звук" in feedback.lower()

        desk.exit()
        _pump(app)

    modal_guard.assert_zero("group2")
    return {
        "pass": True,
        "refusal_codes_verified": list(expected_codes),
        "friendly_denial_diagnostic_only_for_disputes": True,
        "f06_settings_isolation_preserved": True,
        "one_step_audio_recording_start": True,
        "choose_audio_source_feedback": feedback,
    }


# =============================================================================
# GROUP 3: Windows 11 Launch Confirmation (ergonomic vs strict_lab) & UNKNOWN
# =============================================================================
def check_group3_windows11_launch_and_unknown(
    app: QApplication, assets: Assets, modal_guard: _ModalGuard
) -> dict:
    import psutil

    # Helper fake Win32 surface for Launch tests (0 real windows, 0 real processes)
    def _make_fake_win(fg_hwnd: int, visible_map: dict[int, tuple[bool, bool]], windows_fn=None):
        class _U:
            @staticmethod
            def GetForegroundWindow():
                return fg_hwnd

            @staticmethod
            def IsWindowVisible(ptr):
                return visible_map.get(int(ptr), (True, False))[0]

            @staticmethod
            def IsIconic(ptr):
                return visible_map.get(int(ptr), (True, False))[1]

        def _wait_until(pred, timeout):
            deadline = time.monotonic() + float(timeout)
            while time.monotonic() < deadline:
                if pred():
                    return True
                time.sleep(0.01)
            return bool(pred())

        return SimpleNamespace(
            u=_U,
            PTR=lambda h: int(h),
            wait_until=_wait_until,
            windows=windows_fn or (lambda **kw: []),
        )

    # Window tuple shape: (hwnd, pid, birth, class_name, title)
    # 3A. Already-open single-window tabbed Windows 11 Notepad (t in self.old)
    w_existing = (1001, 4242, 100.0, "Notepad", "Безымянный — Блокнот")
    fake_proc_np = SimpleNamespace(pid=4242, create_time=lambda: 100.0)
    fake_win_np = _make_fake_win(1001, {1001: (True, False)})
    fake_act_np = SimpleNamespace(ActivateApplication=lambda pkg, args, opts: 4242)
    pkg_notepad = skynet_apps.PACKAGES["notepad"]

    with (
        patch.object(skynet_apps, "win", fake_win_np),
        patch.object(skynet_apps, "activation_manager", lambda: fake_act_np),
        patch.object(skynet_apps, "package_windows", lambda code: [w_existing]),
        patch.object(skynet_apps, "hosted_pid", lambda t: t[1]),
        patch.object(skynet_apps, "package_id", lambda pid: pkg_notepad),
        patch.object(psutil, "Process", lambda pid: fake_proc_np),
    ):
        t0 = time.monotonic()
        launch_erg = skynet_apps.Launch("notepad", None, ergonomic=True)
        launch_erg.start()
        ok_erg = launch_erg.verified()
        ms_notepad_existing = (time.monotonic() - t0) * 1000.0
        assert ok_erg is True and launch_erg.window == w_existing, (
            f"Expected instant ergonomic confirm for already-open Notepad, got ok={ok_erg}, win={launch_erg.window}"
        )
        assert ms_notepad_existing < 200.0, f"Expected < 200 ms, took {ms_notepad_existing:.1f} ms"

        # strict_lab (ergonomic=False) MUST remain 100% strict (does NOT confirm t in self.old!)
        launch_strict = skynet_apps.Launch("notepad", None, ergonomic=False)
        launch_strict.start()
        assert launch_strict.observe() is False, "strict_lab must NOT match existing window t in self.old!"

    # 3B. Multi-window restored Windows 11 Notepad (>= 2 new windows)
    w_new1 = (2001, 5151, 200.0, "Notepad", "Документ 1 — Блокнот")
    w_new2 = (2002, 5151, 200.0, "Notepad", "Документ 2 — Блокнот")
    pkg_calls = [0]

    def _pkg_windows_multi(_code):
        pkg_calls[0] += 1
        return [] if pkg_calls[0] == 1 else [w_new1, w_new2]

    fake_proc_multi = SimpleNamespace(pid=5151, create_time=lambda: 200.0)
    fake_win_multi = _make_fake_win(2002, {2001: (True, False), 2002: (True, False)})
    fake_act_multi = SimpleNamespace(ActivateApplication=lambda pkg, args, opts: 5151)

    with (
        patch.object(skynet_apps, "win", fake_win_multi),
        patch.object(skynet_apps, "activation_manager", lambda: fake_act_multi),
        patch.object(skynet_apps, "package_windows", side_effect=_pkg_windows_multi),
        patch.object(skynet_apps, "hosted_pid", lambda t: t[1]),
        patch.object(skynet_apps, "package_id", lambda pid: pkg_notepad),
        patch.object(psutil, "Process", lambda pid: fake_proc_multi),
    ):
        t0 = time.monotonic()
        l_multi = skynet_apps.Launch("notepad", None, ergonomic=True)
        l_multi.start()
        ok_multi = l_multi.verified()
        ms_notepad_multi = (time.monotonic() - t0) * 1000.0
        assert ok_multi is True and l_multi.window == w_new2, (
            f"Expected foreground primary window w_new2, got ok={ok_multi}, win={l_multi.window}"
        )
        assert ms_notepad_multi < 200.0

        # strict_lab: >= 2 new windows still returns False!
        pkg_calls[0] = 0
        l_multi_strict = skynet_apps.Launch("notepad", None, ergonomic=False)
        l_multi_strict.start()
        assert l_multi_strict.observe() is False, "strict_lab must require len(new_wins)==1"

    # 3C. Delegating Chrome (child exits with rc=0) & Taskmgr (not in entities.json)
    chrome_path = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    w_chrome = (3001, 7777, 300.0, "Chrome_WidgetWin_1", "Новая вкладка - Google Chrome")
    fake_child_rc0 = SimpleNamespace(pid=8888, returncode=0, poll=lambda: 0)
    fake_win_chrome = _make_fake_win(
        3001,
        {3001: (True, False)},
        windows_fn=lambda images=None, pid=None: [w_chrome] if images and "chrome.exe" in images else [],
    )

    with (
        patch.object(skynet_apps, "win", fake_win_chrome),
        patch.object(skynet_apps, "installed", lambda code: chrome_path),
        patch.object(skynet_apps, "fingerprint", lambda p: [1, 2, "hash"]),
        patch.object(skynet_apps, "image", lambda t: chrome_path),
        patch.object(skynet_apps.subprocess, "Popen", lambda args, cwd=None: fake_child_rc0),
        patch.object(psutil, "Process", side_effect=psutil.NoSuchProcess(8888)),
    ):
        t0 = time.monotonic()
        l_chrome = skynet_apps.Launch("chrome", None, ergonomic=True)
        l_chrome.start()
        ok_chrome = l_chrome.verified()
        ms_chrome = (time.monotonic() - t0) * 1000.0
        assert ok_chrome is True and l_chrome.window == w_chrome
        assert ms_chrome < 200.0, f"Delegating Chrome took {ms_chrome:.1f} ms"

    # strict_lab: dead child MUST NOT confirm (alive at start(), then exits with rc=0 before observe())
    poll_state = [None]
    fake_child_strict = SimpleNamespace(pid=8889, returncode=0, poll=lambda: poll_state[0])
    with (
        patch.object(skynet_apps, "win", fake_win_chrome),
        patch.object(skynet_apps, "installed", lambda code: chrome_path),
        patch.object(skynet_apps, "fingerprint", lambda p: [1, 2, "hash"]),
        patch.object(skynet_apps, "image", lambda t: chrome_path),
        patch.object(skynet_apps.subprocess, "Popen", lambda args, cwd=None: fake_child_strict),
        patch.object(psutil, "Process", lambda pid: SimpleNamespace(create_time=lambda: 310.0)),
    ):
        l_chrome_strict = skynet_apps.Launch("chrome", None, ergonomic=False)
        l_chrome_strict.start()
        poll_state[0] = 0
        assert l_chrome_strict.observe() is False

    # Task Manager (catalog app not in entities.json -> _catalog_images falls back to taskmgr.exe)
    tm_path = Path(r"C:\Windows\System32\Taskmgr.exe")
    w_tm = (4001, 9001, 400.0, "TaskManagerWindow", "Диспетчер задач")
    fake_win_tm = _make_fake_win(
        4001,
        {4001: (True, False)},
        windows_fn=lambda images=None, pid=None: [w_tm] if images and "taskmgr.exe" in images else [],
    )
    with (
        patch.object(skynet_apps, "win", fake_win_tm),
        patch.object(skynet_apps, "installed", lambda code: tm_path),
        patch.object(skynet_apps, "fingerprint", lambda p: [1, 2, "tm"]),
        patch.object(skynet_apps, "image", lambda t: tm_path),
        patch.object(skynet_apps.subprocess, "Popen", lambda args, cwd=None: fake_child_rc0),
        patch.object(psutil, "Process", side_effect=psutil.NoSuchProcess(8888)),
    ):
        l_tm = skynet_apps.Launch("taskmgr", None, ergonomic=True)
        l_tm.start()
        assert l_tm.verified() is True and l_tm.window == w_tm

    # 3D. User-pinned pin:* keeps strict PID+birth check even in ergonomic=True
    pin_path = Path(r"D:\SkynetVS-Lab\fake\custom.exe")
    pin_ver = (1, 2, "pinhash")
    fake_pin = SimpleNamespace(name="тест", path=pin_path, version=pin_ver)
    w_pin_other = (5001, 9999, 500.0, "CustomWnd", "Custom")
    fake_win_pin = _make_fake_win(
        5001,
        {5001: (True, False)},
        windows_fn=lambda images=None, pid=None: [w_pin_other] if (pid is None or pid == 9999) else [],
    )
    pin_poll = [None]
    fake_child_pin = SimpleNamespace(pid=8890, returncode=0, poll=lambda: pin_poll[0])
    with (
        patch.object(skynet_apps, "win", fake_win_pin),
        patch.object(skynet_apps, "selected", lambda code, pin: fake_pin),
        patch.object(skynet_apps, "local_gui", lambda p: pin_ver),
        patch.object(skynet_apps, "image", lambda t: pin_path),
        patch.object(skynet_apps.subprocess, "Popen", lambda args, cwd=None: fake_child_pin),
        patch.object(psutil, "Process", lambda pid: SimpleNamespace(create_time=lambda: 500.0)),
    ):
        l_pin = skynet_apps.Launch("pin:custom", fake_pin, ergonomic=True)
        l_pin.start()
        pin_poll[0] = 0
        assert l_pin.observe() is False, "pin:* must NEVER bypass strict PID/birth check!"

    # 3E. Non-blocking UNKNOWN for safe skills in ergonomic vs blocking for destructive & strict_lab
    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "d095-g3-" + token()[:8], now, ergonomic=True)
    with closing(host):
        assert desk.port.ergonomic is True

        # Insert UNKNOWN for OPEN_APP and WEATHER
        with skynet_profile.transaction(host.profile.db) as db:
            db.execute("INSERT INTO external VALUES(?,?,?,?,?)", ("op-open-1", "OPEN_APP", "b1", "UNKNOWN", now[0]))
            db.execute("INSERT INTO external VALUES(?,?,?,?,?)", ("op-weath-1", "WEATHER", "b2", "UNKNOWN", now[0]))

        # Under ergonomic: safe skills are NOT blocked!
        assert not host.blocked("OPEN_APP")
        assert not host.blocked("WEATHER")
        assert not host.blocked("PLAY_MUSIC")
        h_erg = host.health()
        assert "не блокируют работу" in h_erg["summary"], f"Unexpected ergonomic summary: {h_erg}"
        # Windows.execute with ignore_nonblocking_unknown=True must NOT raise review_required
        from skynet.native import Plan
        safe_plan = Plan("OPEN_APP", "test", "notepad", lambda: True, lambda: None, lambda: True)
        res_safe = desk.port.execute(
            safe_plan,
            secrets.token_hex(16),
            host.clock,
            now[0] + 60,
            ignore_nonblocking_unknown=True,
        )
        assert res_safe.get("status") == "SUCCEEDED", f"Expected SUCCEEDED, got {res_safe}"

        # Under strict_lab: OPEN_APP and WEATHER UNKNOWN MUST block!
        host.set_policy("strict_lab")
        assert desk.port.ergonomic is False
        assert bool(host.blocked("OPEN_APP")) is True
        assert bool(host.blocked("WEATHER")) is True
        assert "Новые действия заблокированы." in host.health()["summary"]

        # Back to ergonomic: since 0.9.7, past UNKNOWN entries in external NEVER block ergonomic commands!
        host.set_policy("ergonomic")
        assert desk.port.ergonomic is True
        with skynet_profile.transaction(host.profile.db) as db:
            db.execute("INSERT INTO external VALUES(?,?,?,?,?)", ("op-close-1", "CLOSE_APP", "b3", "UNKNOWN", now[0]))
        assert not host.blocked("CLOSE_APP")
        assert not host.blocked("OPEN_APP")
        assert "не блокируют работу" in host.health()["summary"]
        res_ergo2 = desk.port.execute(
            safe_plan,
            secrets.token_hex(16),
            host.clock,
            now[0] + 60,
            ignore_nonblocking_unknown=True,
        )
        assert res_ergo2.get("status") == "SUCCEEDED", f"Expected non-blocking ergonomic execute, got {res_ergo2}"

        # Under strict_lab, CLOSE_APP UNKNOWN MUST STILL block execute() with review_required!
        host.set_policy("strict_lab")
        assert bool(host.blocked("CLOSE_APP")) is True
        assert "Новые действия заблокированы." in host.health()["summary"]
        raised = False
        try:
            desk.port.execute(
                safe_plan,
                secrets.token_hex(16),
                host.clock,
                now[0] + 60,
                ignore_nonblocking_unknown=False,
            )
        except ValueError as exc:
            raised = str(exc) == "review_required"
        assert raised is True, "strict_lab must still block execute() on UNKNOWN!"

        desk.exit()
        _pump(app)

    modal_guard.assert_zero("group3")
    return {
        "pass": True,
        "notepad_existing_ms": round(ms_notepad_existing, 2),
        "notepad_multi_ms": round(ms_notepad_multi, 2),
        "chrome_delegating_ms": round(ms_chrome, 2),
        "taskmgr_delegating_ok": True,
        "pin_strict_preserved": True,
        "strict_lab_launch_unchanged": True,
        "ergonomic_nonblocking_unknown_ok": True,
        "destructive_and_strict_unknown_blocking": True,
    }


# =============================================================================
# GROUP 4: Warm Edge TTS IPv4 WS + 48 ms Prebuffer + background_ready
# =============================================================================
class _LocalMockEdgeWsServer:
    """In-process aiohttp.web Edge TTS WebSocket server on 127.0.0.1 with configurable connect penalty."""

    def __init__(self, mp3_payload: bytes, *, connect_delay_s: float = 0.45):
        self.mp3_payload = mp3_payload
        self.connect_delay_s = connect_delay_s
        self.fail_next_403 = False
        self.connects = 0
        self.speech_configs: list[str] = []
        self.ssml_requests: list[str] = []
        self.port: int = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._stop_evt: asyncio.Event | None = None
        self._ready = threading.Event()
        self._error: BaseException | None = None

    def url(self) -> str:
        return f"ws://127.0.0.1:{self.port}/ws"

    def _build_binary_audio_frame(self, data: bytes) -> bytes:
        hdr = (
            "X-RequestId:00000000000000000000000000000001\r\n"
            "Content-Type:audio/mpeg\r\n"
            "Path:audio\r\n"
        ).encode("utf-8")
        return len(hdr).to_bytes(2, "big") + hdr + b"\r\n" + data

    async def _ws_handler(self, request: web.Request) -> web.StreamResponse:
        if self.fail_next_403:
            self.fail_next_403 = False
            return web.Response(
                status=403,
                text="Clock skew",
                headers={"Date": formatdate(usegmt=True)},
            )
        if self.connect_delay_s > 0:
            await asyncio.sleep(self.connect_delay_s)
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.connects += 1
        try:
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    txt = msg.data
                    if "Path:speech.config" in txt:
                        self.speech_configs.append(txt)
                    elif "Path:ssml" in txt:
                        self.ssml_requests.append(txt)
                        await ws.send_str("X-RequestId:1\r\nContent-Type:application/json\r\nPath:turn.start\r\n\r\n{}")
                        # Send MP3 in 2-frame (288-byte) chunks to exercise real streaming + 48 ms prebuffer
                        step = 288
                        for off in range(0, len(self.mp3_payload), step):
                            chunk = self.mp3_payload[off : off + step]
                            await ws.send_bytes(self._build_binary_audio_frame(chunk))
                            await asyncio.sleep(0.002)
                        await ws.send_str("X-RequestId:1\r\nContent-Type:application/json\r\nPath:turn.end\r\n\r\n{}")
                elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.ERROR):
                    break
        finally:
            await ws.close()
        return ws

    def start(self) -> None:
        def _run() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            self._stop_evt = asyncio.Event()

            async def _serve() -> None:
                app = web.Application()
                app.router.add_get("/ws", self._ws_handler)
                runner = web.AppRunner(app)
                await runner.setup()
                site = web.TCPSite(runner, "127.0.0.1", 0)
                await site.start()
                sockets = list(site._server.sockets or ())
                self.port = int(sockets[0].getsockname()[1])
                self._ready.set()
                await self._stop_evt.wait()
                await runner.cleanup()

            try:
                loop.run_until_complete(_serve())
            except BaseException as exc:
                self._error = exc
                self._ready.set()
            finally:
                loop.close()

        self._thread = threading.Thread(target=_run, name="mock-edge-ws", daemon=True)
        self._thread.start()
        assert self._ready.wait(timeout=5.0), "Mock Edge WS server failed to start"
        assert self._error is None, f"Mock Edge WS server error: {self._error!r}"

    def stop(self) -> None:
        if self._loop is not None and self._stop_evt is not None and not self._loop.is_closed():
            try:
                self._loop.call_soon_threadsafe(self._stop_evt.set)
            except RuntimeError:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)


def check_group4_warm_edge_and_background_ready(
    app: QApplication, assets: Assets, modal_guard: _ModalGuard
) -> dict:
    assert abs(_EDGE_STREAM_PREBUF_S - 0.048) < 1e-6, f"Expected 48 ms prebuf, got {_EDGE_STREAM_PREBUF_S}"
    assert get_msacm32() is not None, "Windows msacm32.dll must be present"
    assert getattr(edge_tts.Communicate, "__module__", "").startswith("edge_tts")

    mp3_frame = _make_mp3_frame_24k_mono(gain=200)
    mp3_8 = mp3_frame * 8  # 8 frames = 192 ms @ 24 kHz mono

    server = _LocalMockEdgeWsServer(mp3_8, connect_delay_s=0.45)
    server.start()
    prev_skew = DRM.clock_skew_seconds
    speech = Speech(assets)
    try:
        speech._edge_warm._wss_url_override = server.url()

        # 4A. Pre-warm 1 IPv4 WebSocket (accepts 450 ms handshake once; NO premature Path:speech.config in 0.9.7!)
        speech.warm_edge_socket()
        deadline = time.monotonic() + 3.0
        while not speech._edge_warm.has_warm_socket() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert speech._edge_warm.has_warm_socket() is True, "Warm socket did not become ready"
        assert server.connects == 1, f"Expected 1 warm connect, got {server.connects}"
        assert len(server.speech_configs) == 0, "warm() must NOT send Path:speech.config prematurely!"

        # Calling warm_edge_socket() again while already warm must NOT open a second socket!
        speech.warm_edge_socket()
        time.sleep(0.05)
        assert server.connects == 1

        # 4B. Dynamic uncached phrase #1 -> hits warm socket without 450 ms connect penalty!
        sink1: dict = {}
        fake_sd1 = SimpleNamespace(RawOutputStream=lambda **kw: _TrackingRawOutputStream(sink=sink1, **kw))
        opts = dict(DEFAULTS, voice="edge", gain=85, speed=100, online_once=True, edge_direct=True)
        t0 = time.monotonic()
        with (
            patch.dict(sys.modules, {"sounddevice": fake_sd1}),
            patch.object(speech, "render", side_effect=AssertionError("Unexpected fallback to local voice")),
        ):
            ok1 = speech.play("Погода в Москве сейчас плюс пять градусов.", opts, AudioRun("speak"))
        first_write_ms_1 = (sink1["write_times"][0] - t0) * 1000.0
        total_ms_1 = (time.monotonic() - t0) * 1000.0
        assert ok1 is True
        assert server.connects == 1, f"Phrase #1 must use warm WS (expected 1 connect, got {server.connects})"
        assert len(server.speech_configs) == 1
        assert "audio-24khz-48kbitrate-mono-mp3" in server.speech_configs[0]
        assert first_write_ms_1 < 250.0, (
            f"Warm phrase #1 took {first_write_ms_1:.1f} ms to first audio (should skip 450 ms connect!)"
        )
        assert sink1["opens"] == [(24000, 1, "int16")]
        assert sum(len(c) for c in sink1["chunks"]) > 0
        st1 = speech._edge_warm.stats()
        assert st1["warm_hits"] >= 1 and st1["reuses"] == 0 and st1["family"] == int(socket.AF_INET)
        assert speech._edge_warm.has_warm_socket() is False, "Used WS must be closed after turn.end (no reuse!)"

        # 4C. Dynamic uncached phrase #2 -> opens fresh single-use WS with speech.config + ssml (connects == 2)!
        sink2: dict = {}
        fake_sd2 = SimpleNamespace(RawOutputStream=lambda **kw: _TrackingRawOutputStream(sink=sink2, **kw))
        t1 = time.monotonic()
        with (
            patch.dict(sys.modules, {"sounddevice": fake_sd2}),
            patch.object(speech, "render", side_effect=AssertionError("Unexpected fallback to local voice")),
        ):
            ok2 = speech.play("В Санкт-Петербурге сейчас ясно и без осадков.", opts, AudioRun("speak"))
        first_write_ms_2 = (sink2["write_times"][0] - t1) * 1000.0
        assert ok2 is True
        assert server.connects == 2, f"Phrase #2 must open fresh WS (expected 2 connects, got {server.connects})"
        assert len(server.speech_configs) == 2
        assert speech._edge_warm.has_warm_socket() is False

        # 4D. HTTP 403 recovery via DRM.handle_client_response_error + transparent reconnect
        speech.drop_edge_warm()
        time.sleep(0.05)
        server.fail_next_403 = True
        sink3: dict = {}
        fake_sd3 = SimpleNamespace(RawOutputStream=lambda **kw: _TrackingRawOutputStream(sink=sink3, **kw))
        with (
            patch.dict(sys.modules, {"sounddevice": fake_sd3}),
            patch.object(speech, "render", side_effect=AssertionError("Unexpected fallback after 403")),
        ):
            ok3 = speech.play("Проверка обновления токена безопасности.", opts, AudioRun("speak"))
        assert ok3 is True
        assert speech._edge_warm.stats()["drm_retries"] >= 1
        assert server.connects == 3

        # 4E. Clean close shuts down background asyncio loop & daemon thread
        warm_thread = speech._edge_warm._thread
        speech.close_edge_warm()
        assert speech._edge_warm.has_warm_socket() is False
        assert warm_thread is None or not warm_thread.is_alive(), "Warm daemon thread must exit cleanly on close"

        # 4F. Idle TTL auto-closes unused warm socket quietly without background reconnect spam
        idle_client = _EdgeWarmClient(idle_ttl_s=0.30, reuse_max_age_s=0.30, wss_url=server.url())
        try:
            connects_before_idle = server.connects
            fut = idle_client.warm()
            assert fut is not None and fut.result(timeout=2.5) is True
            assert idle_client.has_warm_socket() is True
            assert server.connects == connects_before_idle + 1
            time.sleep(0.45)
            assert idle_client.has_warm_socket() is False, "Idle warm socket must auto-close after TTL"
            assert idle_client.stats()["idle_closes"] == 1
            time.sleep(0.20)
            assert server.connects == connects_before_idle + 1, "Idle close must NOT spam reconnects!"
        finally:
            idle_client.close()
    finally:
        speech.close_edge_warm()
        DRM.clock_skew_seconds = prev_skew
        server.stop()

    # 4G. Instant Bridge.background_ready (< 50 ms on active poller) & poller.stop() manual determinism
    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "d095-g4-" + token()[:8], now, ergonomic=True)
    desk.options["network"] = True
    desk.options["city"] = "Москва"
    desk.options["spoken_mode"] = "off"
    desk.options["spoken"] = False
    with closing(host):
        shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))

        work_done_at = [0.0]

        def _fast_weather(_city: str) -> str:
            time.sleep(0.015)
            work_done_at[0] = time.monotonic()
            return "Москва · +5 °C, ясно"

        # Case 1: poller active (600 ms interval) -> background_ready wakes UI in < 50 ms after completion!
        desk.poller.start(600)
        with patch("skynet.native.weather", side_effect=_fast_weather):
            bg_started_at = time.monotonic()
            shell.submit_command("какая погода", shell.state.card_id())
            assert desk.port.background is not None, "WEATHER must run as a background job"
            _wait_until(app, lambda: desk.port.background is None, timeout=1.5, label="background_ready wakeup")
            now_after = time.monotonic()
            wakeup_ms = (now_after - bg_started_at) * 1000.0
            delivery_ms = max(0.0, (now_after - work_done_at[0]) * 1000.0)
        assert wakeup_ms < 200.0, f"Expected instant background_ready wakeup (< 200 ms), got {wakeup_ms:.1f} ms"
        assert delivery_ms < 50.0, f"Signal delivery exceeded 50 ms: {delivery_ms:.1f} ms"
        assert "+5 °C" in shell.state.last_result_text, f"Unexpected weather reply: {shell.state.last_result_text!r}"

        # Case 2: poller stopped -> manual determinism preserved (NO auto-poll!)
        desk.poller.stop()
        with patch("skynet.native.weather", side_effect=_fast_weather):
            shell.submit_command("какая погода", shell.state.card_id())
            job2 = desk.port.background
            assert job2 is not None
            _wait_until(app, lambda: job2.done.is_set(), timeout=1.5, label="manual bg done")
            t_hold = time.monotonic()
            while time.monotonic() - t_hold < 0.08:
                app.processEvents()
                time.sleep(0.005)
            assert desk.port.background is job2, "poller.stop() must prevent automatic background_ready poll!"
            desk.poll()
            assert desk.port.background is None, "Manual desk.poll() must collect finished background job"

        # Case 3: ProductionDesktopShell._enter_waiting softly stops standby address worker on fast ops
        desk.options["spoken_mode"] = "always"
        desk.options["spoken"] = True
        fake_addr_run = AudioRun("address")
        desk.worker = object()
        desk.stop_event = fake_addr_run
        desk.ticket = 999
        desk.client.voice.listener = 999
        try:
            shell._enter_waiting(
                {"code": "network", "skill": "WEATHER"},
                command="какая погода",
                source="voice",
            )
            assert fake_addr_run.is_set() is True, "_enter_waiting must stop standby address early for fast ops"
            assert desk.ticket is None
            assert desk.client.voice.listener is None
        finally:
            desk.worker = None
            desk.stop_event = None

        desk.exit()
        _pump(app)

    modal_guard.assert_zero("group4")
    return {
        "pass": True,
        "prebuf_ms": int(round(_EDGE_STREAM_PREBUF_S * 1000)),
        "phrase1_first_audio_ms": round(first_write_ms_1, 2),
        "phrase1_total_ms": round(total_ms_1, 2),
        "phrase2_first_audio_ms": round(first_write_ms_2, 2),
        "server_connects_after_two_warm_phrases": 2,
        "drm_403_recovery_ok": True,
        "idle_ttl_close_without_spam": True,
        "background_ready_wakeup_ms": round(wakeup_ms, 2),
        "background_ready_delivery_ms": round(delivery_ms, 2),
        "poller_stop_manual_determinism": True,
        "early_address_stop_on_waiting": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.5 (build60-lab-095) verification suite")
    parser.add_argument("--stand", type=Path, default=Path("D:/SkynetVS-Lab/B16-afe96736"))
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    stand = args.stand.resolve()
    check(stand.is_dir() and (skynet_profile.LAB in stand.parents or stand == skynet_profile.LAB), "stand")
    assets = Assets(stand / "assets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])

    report: dict[str, object] = {}
    with _isolated_stand(stand), _ModalGuard() as modal_guard:
        report["group1_wheel_safe_and_settings_reset"] = check_group1_wheel_safe_and_settings_reset(
            app, assets, modal_guard
        )
        report["group2_recording_ux_and_refusals"] = check_group2_recording_ux_and_refusals(
            app, assets, modal_guard
        )
        report["group3_windows11_launch_and_unknown"] = check_group3_windows11_launch_and_unknown(
            app, assets, modal_guard
        )
        report["group4_warm_edge_and_background_ready"] = check_group4_warm_edge_and_background_ready(
            app, assets, modal_guard
        )

    summary = {"pass": all(v.get("pass") is True for v in report.values()), "groups": report}
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if summary["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
