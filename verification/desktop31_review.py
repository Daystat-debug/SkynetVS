"""Comprehensive PySide6 verification suite for SkynetVS Desktop 3.1.

Tests real Qt events (QTest), real Console/Host in disposable profiles,
real Desktop.voice_state() integration, native Orb (42/44/56/78/96 px on GPU & CPU,
100% & 125% DPI), all 4 screen workareas (including 1280x600 -> 552 px),
focus preservation, and captures separate offscreen / visible Qt screenshots.

No network, no real audio devices, no physical Windows actions, no user profile data.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
from statistics import median
import sys
import tempfile
from threading import Event
from time import perf_counter
from unittest.mock import Mock, patch

import numpy as np
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFont, QImage, QKeyEvent, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPlainTextEdit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from skynet import profile as skynet_profile
from skynet.assets import Assets
from skynet.clockwork import Reader as TimerReader
from skynet.desk import DEFAULTS, Desktop
from skynet.host import Host
from skynet.indication import Core, Mic, VoiceState
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import token
from skynet.ui import (
    BehaviorMode,
    DesktopShellCoordinator,
    HostCommandService,
    Orb,
    PendingDecision,
    SIZES,
    SurfaceMode,
    VoiceSourceAdapter,
)
from skynet.ui.orb.volume import Volume
from skynet.ui_lab import _SafeBoundaryPlatform, attach_to_existing_desktop

WORKAREAS = {
    "1536x864": QRect(0, 0, 1536, 816),
    "1366x768": QRect(0, 0, 1366, 720),
    "1280x720": QRect(0, 0, 1280, 672),
    "1280x600": QRect(0, 0, 1280, 552),
}
ORB_TARGET_SIZES = (42, 44, 56, 78, 96)
START_CLOCK = 1767250800


class _SafePlatform(_SafeBoundaryPlatform):
    """Forbids physical Windows dispatch and hardware device reads during verification."""


def _rgb(image: QImage) -> QImage:
    out = QImage(image.size(), QImage.Format_RGB32)
    out.setDevicePixelRatio(image.devicePixelRatio())
    out.fill("#080d13")
    with QPainter(out) as p:
        p.drawImage(0, 0, image)
    return out


def _pixels(image: QImage) -> np.ndarray:
    img = _rgb(image)
    return np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.width(), 4)[:, :, :3].copy()


def _grab_rgb(widget) -> QImage:
    return _rgb(widget.grab().toImage())


def _dispose_orb(orb: Orb) -> None:
    vol = orb.volume
    orb.close()
    orb.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert vol.context is None and vol.dc is None and vol.window is None, "WGL context leak!"


def _type_text(widget, text: str) -> None:
    """Deliver real Qt QKeyEvent Press/Release events for Cyrillic/Unicode text.

    Avoids PySide6 6.8.3 QTest.keyClicks Latin-1 assertion on offscreen Windows QPA
    while still exercising real QLineEdit keyPressEvent and textEdited signals.
    """
    for ch in text:
        QApplication.sendEvent(widget, QKeyEvent(QEvent.KeyPress, 0, Qt.NoModifier, ch))
        QApplication.sendEvent(widget, QKeyEvent(QEvent.KeyRelease, 0, Qt.NoModifier, ch))


def _make_host(profile_dir: Path, name: str, now_box: list[float], *, create: bool = True) -> Host:
    assets_dir = profile_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    port = _SafePlatform(Assets(assets_dir), Understanding(), DEFAULTS.copy())
    return Host(name, create, platform=port, clock=lambda: now_box[0])


def run_orb_suite(out_dir: Path, *, dpi_label: str, scale_mode: str, make_sheet: bool) -> dict:
    app = QApplication.instance()
    screen = app.primaryScreen()
    real_dpr = float(screen.devicePixelRatio()) if screen else 1.0
    env_scale = os.environ.get("QT_SCALE_FACTOR", "unset")

    report = {
        "os": platform.platform(),
        "python": platform.python_version(),
        "qt_platform": app.platformName(),
        "dpi_label": dpi_label,
        "scale_mode": scale_mode,
        "qt_scale_factor_env": env_scale,
        "measured_dpr": real_dpr,
        "sizes_tested": list(ORB_TARGET_SIZES),
        "backends": {},
        "gpu_fallback": {},
    }

    sheet_rows: list[tuple[str, list[QImage]]] = []

    for backend in ("gpu", "cpu"):
        b_res = {"sizes": {}, "lifecycle": {}, "marks_42_44": {}}
        orb = Orb(
            side=56,
            state=VoiceState(Core.STANDBY, Mic.ADDRESS, False),
            backend=backend,
            animated=False,
            external_clock=True,
        )
        orb.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint)
        orb.show()
        app.processEvents()
        b_res["driver"] = orb.volume.driver
        b_res["software"] = bool(orb.volume.software)

        # Verify all 5 required logical sizes + frame timing (30 frames after 8 warmup)
        row_normal: list[QImage] = []
        row_warn: list[QImage] = []
        for sz in ORB_TARGET_SIZES:
            orb.set_side(sz)
            orb.set_state(VoiceState(Core.SPEAKING, Mic.INTERRUPT, False))
            orb.set_animated(True)
            for _ in range(8):
                orb.advance(0.033)
                _ = orb.grab()
            times = []
            for _ in range(30):
                t0 = perf_counter()
                orb.advance(0.033)
                _ = orb.grab()
                times.append((perf_counter() - t0) * 1000.0)
            times.sort()
            med_ms = round(median(times), 3)
            p95_ms = round(times[int(0.95 * (len(times) - 1))], 3)
            b_res["sizes"][str(sz)] = {
                "width": orb.width(),
                "height": orb.height(),
                "dpr": float(orb.devicePixelRatioF()),
                "median_ms": med_ms,
                "p95_ms": p95_ms,
            }
            if make_sheet:
                orb.set_animated(False)
                orb.set_state(VoiceState(Core.SPEAKING, Mic.INTERRUPT, False))
                row_normal.append(_grab_rgb(orb))
                orb.set_state(VoiceState(Core.SPEAKING, Mic.UNKNOWN, True))
                row_warn.append(_grab_rgb(orb))

        if make_sheet:
            sheet_rows.append((f"{backend.upper()} speaking/interrupt (unconf=False)", row_normal))
            sheet_rows.append((f"{backend.upper()} speaking/unknown (unconf=True)", row_warn))

        # Check crisp distinct marks at 42 and 44 px (unknown '?' vs unconf '!' vs normal)
        orb.set_animated(False)
        for sz in (42, 44):
            orb.set_side(sz)
            orb.set_state(VoiceState(Core.RECEIVING, Mic.COMMAND, False))
            px_base = _pixels(orb.grab().toImage())
            orb.set_state(VoiceState(Core.RECEIVING, Mic.COMMAND, True))
            px_unconf = _pixels(orb.grab().toImage())
            orb.set_state(VoiceState(Core.SPEAKING, Mic.UNKNOWN, True))
            px_unk = _pixels(orb.grab().toImage())
            diff_unconf = float(np.mean(np.abs(px_base.astype(np.int16) - px_unconf.astype(np.int16))))
            diff_unk = float(np.mean(np.abs(px_unconf.astype(np.int16) - px_unk.astype(np.int16))))
            assert diff_unconf > 0.15, f"Unconfirmed warning mark invisible at {sz}px ({backend})!"
            assert diff_unk > 0.35, f"Unknown mic '?' / speaking mark indistinct at {sz}px ({backend})!"
            b_res["marks_42_44"][str(sz)] = {
                "diff_unconf_flag": round(diff_unconf, 3),
                "diff_speaking_unknown": round(diff_unk, 3),
            }

        # Lifecycle: live timer -> hide (0 paints!) -> show -> pause (0 paints!) -> close/dispose
        orb.external_clock = False
        orb.set_side(56)
        orb.set_animated(True)
        orb.show()
        app.processEvents()
        assert orb.timer.isActive(), "Timer must run when visible & animated"
        paints = [0]
        orig_paint = orb.paintEvent

        def _counting_paint(ev):
            paints[0] += 1
            orig_paint(ev)

        orb.paintEvent = _counting_paint
        orb.hide()
        app.processEvents()
        assert not orb.timer.isActive(), "Timer must stop immediately on hide!"
        paints[0] = 0
        QTest.qWait(220)
        hidden_paints = paints[0]
        assert hidden_paints == 0, f"Hidden orb painted {hidden_paints} times!"

        orb.show()
        app.processEvents()
        assert orb.timer.isActive(), "Timer must resume on show!"
        QTest.qWait(90)
        shown_paints = paints[0]
        assert shown_paints > 0, "Shown orb did not repaint!"

        orb.set_animated(False)
        app.processEvents()
        assert not orb.timer.isActive(), "Paused orb timer must stop!"
        paints[0] = 0
        QTest.qWait(220)
        paused_paints = paints[0]
        assert paused_paints == 0, f"Paused orb painted {paused_paints} times!"

        b_res["lifecycle"] = {
            "hidden_paints_220ms": hidden_paints,
            "resumed_paints_90ms": shown_paints,
            "paused_paints_220ms": paused_paints,
        }
        _dispose_orb(orb)
        b_res["lifecycle"]["wgl_cleanly_disposed"] = True
        report["backends"][backend] = b_res

    # GPU init failure -> automatic CPU fallback test
    real_vol_init = Volume.__init__

    def _fail_gpu_once(self, software):
        if not software:
            raise RuntimeError("Simulated GPU WGL init failure")
        return real_vol_init(self, software)

    with patch.object(Volume, "__init__", _fail_gpu_once):
        fb_orb = Orb(side=44, state=VoiceState(Core.SPEAKING, Mic.UNKNOWN, True), backend="auto", animated=False)
        fb_orb.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint)
        fb_orb.show()
        app.processEvents()
        img = _grab_rgb(fb_orb)
        assert fb_orb.volume.software is True, "Fallback did not switch to CPU software OpenGL!"
        assert fb_orb.fallback and "Simulated GPU" in fb_orb.fallback
        expected_phys = round(44 * fb_orb.devicePixelRatioF())
        assert fb_orb.width() == 44 and fb_orb.height() == 44 and img.width() == expected_phys and img.height() == expected_phys
        report["gpu_fallback"] = {
            "passed": True,
            "software_active": True,
            "driver": fb_orb.volume.driver,
            "recorded_error": fb_orb.fallback,
        }
        _dispose_orb(fb_orb)

    # Save compact comparison sheet PNG
    if make_sheet and sheet_rows:
        pad = 14
        col_w = 112
        row_h = 122
        label_w = 270
        header_h = 62
        w = label_w + len(ORB_TARGET_SIZES) * col_w + pad * 2
        h = header_h + len(sheet_rows) * row_h + pad
        sheet = QImage(w, h, QImage.Format_RGB32)
        sheet.fill(QColor("#080d13"))
        with QPainter(sheet) as p:
            p.setPen(QColor("#a8d6cf"))
            f = QFont("Segoe UI", 10)
            f.setBold(True)
            p.setFont(f)
            p.drawText(pad, 24, f"SkynetVS Orb · {dpi_label} (DPR={real_dpr}) · GPU vs CPU")
            p.setPen(QColor("#8ba3b3"))
            for ci, sz in enumerate(ORB_TARGET_SIZES):
                cx = label_w + ci * col_w + col_w // 2
                p.drawText(cx - 20, 48, f"{sz} px")
            f.setBold(False)
            p.setFont(f)
            for ri, (r_label, imgs) in enumerate(sheet_rows):
                ry = header_h + ri * row_h
                p.setPen(QColor("#d4e7e4"))
                p.drawText(QRect(pad, ry + 36, label_w - 16, 48), Qt.TextWordWrap, r_label)
                for ci, img in enumerate(imgs):
                    lw = round(img.width() / img.devicePixelRatio())
                    lh = round(img.height() / img.devicePixelRatio())
                    x = label_w + ci * col_w + (col_w - lw) // 2
                    y = ry + (row_h - lh) // 2
                    p.drawImage(QRect(x, y, lw, lh), img)
        sheet_path = out_dir / "qt_orb_sizes_sheet.png"
        assert sheet.save(str(sheet_path)), "Failed saving orb sheet"
        report["sheet_png"] = sheet_path.name
        report["sheet_sha256"] = sha256(sheet_path.read_bytes()).hexdigest()

    return report


def run_desktop_suite(out_dir: Path, *, capture_screenshots: bool, shot_prefix: str) -> dict:
    app = QApplication.instance()
    screen = app.primaryScreen()
    real_dpr = float(screen.devicePixelRatio()) if screen else 1.0
    results = {
        "os": platform.platform(),
        "python": platform.python_version(),
        "qt_platform": app.platformName(),
        "measured_dpr": real_dpr,
        "shot_prefix": shot_prefix,
        "checks": {},
        "screenshots": {},
    }

    with tempfile.TemporaryDirectory(prefix="ag-d31-profiles-", dir=str(out_dir.parent / "profiles")) as tmp_root_s:
        tmp_root = Path(tmp_root_s)
        with patch.object(skynet_profile, "LAB", tmp_root):
            return _run_desktop_checks(app, out_dir, tmp_root, results, capture_screenshots=capture_screenshots, shot_prefix=shot_prefix)


def _run_desktop_checks(app, out_dir: Path, tmp_root: Path, results: dict, *, capture_screenshots: bool, shot_prefix: str) -> dict:
    if True:

        # ------------------------------------------------------------------
        # CHECK 1: Real Host E2E Reminder (Cancel -> 0 rows; Approve -> 1 row)
        #          + Draft preservation + Mode/Surface transitions + Guards!
        # ------------------------------------------------------------------
        e2e_res = {}
        for mode_run in ("cancel", "approve"):
            now = [START_CLOCK]
            prof_name = f"d31-{mode_run[0]}-{token()[:12]}"
            with closing(_make_host(tmp_root, prof_name, now)) as host:
                console = Console(host)
                syn = {"vs": VoiceState(Core.STANDBY, Mic.ADDRESS, False), "allowed": True}
                voice = VoiceSourceAdapter(
                    lambda: syn["vs"],
                    voice_allowed_fn=lambda: syn["allowed"],
                )
                coord = DesktopShellCoordinator(
                    HostCommandService(console),
                    voice,
                    orb_backend="cpu",
                    animated=False,
                    workarea=WORKAREAS["1280x720"],
                )
                coord.open_expanded("commands")
                app.processEvents()

                # Measure real Qt input latency on QLineEdit typing + Return
                t0 = perf_counter()
                coord.expanded.cmd_input.setFocus()
                app.processEvents()
                _type_text(coord.expanded.cmd_input, "напомни завтра в девять утра купить хлеб")
                QTest.keyClick(coord.expanded.cmd_input, Qt.Key_Return)
                app.processEvents()
                latency_ms = round((perf_counter() - t0) * 1000.0, 2)

                assert coord.state.has_active_decision(), "Host must return real reminder preview!"
                dec = coord.state.pending_decision
                assert dec.skill == "CREATE_REMINDER" and "купить хлеб" in dec.target_full
                saved_nonce = dec.nonce
                saved_until = dec.until

                # Capture normal-window Qt screenshot with real Host reminder confirmation!
                if capture_screenshots and mode_run == "approve":
                    sp = out_dir / f"{shot_prefix}_expanded_1280x720.png"
                    assert _grab_rgb(coord.expanded).save(str(sp))
                    results["screenshots"][sp.name] = sha256(sp.read_bytes()).hexdigest()

                # Type another draft via real Qt QKeyEvent, switch compact <-> expanded & Mode B <-> A!
                _type_text(coord.expanded.cmd_input, "другой черновик пользователя")
                app.processEvents()
                QTest.mouseClick(coord.expanded.btn_mode, Qt.LeftButton)
                QTest.mouseClick(coord.expanded.btn_to_compact, Qt.LeftButton)
                app.processEvents()
                # Verify single visible assistant & single Orb reparented into compact!
                assert coord.compact.isVisible() and not coord.expanded.isVisible()
                assert coord.orb.parent() is coord.compact.orb_slot
                assert coord.compact.cmd_input.text() == "другой черновик пользователя"
                assert coord.state.pending_decision.nonce == saved_nonce

                # Attempt second command while pending -> blocked! Draft & first decision preserved!
                QTest.mouseClick(coord.compact.btn_send, Qt.LeftButton)
                app.processEvents()
                assert coord.state.pending_decision.nonce == saved_nonce
                assert coord.compact.blocked_notice.isVisible()
                assert coord.compact.cmd_input.text() == "другой черновик пользователя"

                # Return to Expanded window -> same draft, same decision, same deadline (NOT extended!)
                QTest.mouseClick(coord.compact.btn_expand, Qt.LeftButton)
                app.processEvents()
                assert coord.expanded.isVisible() and not coord.compact.isVisible()
                assert coord.orb.parent() is coord.expanded.orb_slot
                assert coord.expanded.cmd_input.text() == "другой черновик пользователя"
                assert coord.state.pending_decision.until == saved_until

                if mode_run == "cancel":
                    QTest.mouseClick(coord.expanded.btn_reject, Qt.LeftButton)
                    app.processEvents()
                    assert not coord.state.has_active_decision()
                    # Stale nonce check directly on Host
                    stale_r = console.invoke("approve", saved_nonce)
                    assert stale_r["status"] == "DENIED"
                else:
                    QTest.mouseClick(coord.expanded.btn_approve, Qt.LeftButton)
                    app.processEvents()
                    assert not coord.state.has_active_decision()
                    # Double-click on Approve must NOT execute twice!
                    QTest.mouseClick(coord.expanded.btn_approve, Qt.LeftButton)
                    app.processEvents()
                    replay_r = console.invoke("approve", saved_nonce)
                    assert replay_r["status"] == "DENIED"

                coord.close_all()

            # Reopen SQLite profile cleanly from disk to verify real persisted count & content!
            with closing(_make_host(tmp_root, prof_name, now, create=False)) as reopened:
                rows = reopened.world.notices()
                if mode_run == "cancel":
                    assert len(rows) == 0, f"Expected 0 reminders after cancel, got {len(rows)}"
                else:
                    assert len(rows) == 1, f"Expected 1 reminder after approve, got {len(rows)}"
                    assert "купить хлеб" in str(rows[0])
                e2e_res[mode_run] = {
                    "passed": True,
                    "reopened_count": len(rows),
                    "input_latency_ms": latency_ms,
                }

        # Expiry guard (clock passes decision.until without extending!)
        now_exp = [START_CLOCK]
        exp_prof = f"d31-exp-{token()[:12]}"
        with closing(_make_host(tmp_root, exp_prof, now_exp)) as host:
            console = Console(host)
            voice = VoiceSourceAdapter(lambda: VoiceState(Core.IDLE, Mic.OFF, False))
            coord = DesktopShellCoordinator(HostCommandService(console), voice, orb_backend="cpu", animated=False)
            coord.open_expanded("commands")
            app.processEvents()
            _type_text(coord.expanded.cmd_input, "напомни завтра в девять утра купить хлеб")
            QTest.keyClick(coord.expanded.cmd_input, Qt.Key_Return)
            app.processEvents()
            deadline = coord.state.pending_decision.until
            now_exp[0] = int(deadline) + 1  # past real Host expiry!
            QTest.mouseClick(coord.expanded.btn_approve, Qt.LeftButton)
            app.processEvents()
            assert len(host.world.notices()) == 0, "Expired decision must NOT create reminder!"
            coord.close_all()
        e2e_res["expiry_guard_passed"] = True
        results["checks"]["host_reminder_e2e"] = e2e_res

        # ------------------------------------------------------------------
        # CHECK 2: Actual Host Timer Behavior (NO fake confirmation on 1st timer!)
        # ------------------------------------------------------------------
        now_t = [START_CLOCK]
        with closing(_make_host(tmp_root, f"d31-tmr-{token()[:12]}", now_t)) as host:
            console = Console(host)
            voice = VoiceSourceAdapter(lambda: VoiceState(Core.IDLE, Mic.OFF, False))
            coord = DesktopShellCoordinator(HostCommandService(console), voice, orb_backend="cpu", animated=False)
            coord.open_expanded("commands")
            app.processEvents()
            _type_text(coord.expanded.cmd_input, "поставь таймер на 12 минут")
            QTest.keyClick(coord.expanded.cmd_input, Qt.Key_Return)
            app.processEvents()
            first_had_fake_confirm = coord.state.has_active_decision()
            assert not first_had_fake_confirm, "First timer must obey Host SUCCEEDED (no fake confirmation)!"
            assert TimerReader(host.profile).read().active(START_CLOCK), "Real Host timer should be active!"

            # Second timer MUST trigger real Host replace ASK!
            _type_text(coord.expanded.cmd_input, "поставь таймер на 5 минут")
            QTest.keyClick(coord.expanded.cmd_input, Qt.Key_Return)
            app.processEvents()
            assert coord.state.has_active_decision() and coord.state.pending_decision.code == "replace"
            coord.close_all()
        results["checks"]["host_timer_honesty"] = {
            "passed": True,
            "first_timer_no_fake_confirm": True,
            "second_timer_host_replace_ask": True,
        }

        # ------------------------------------------------------------------
        # CHECK 3: Real Desktop.voice_state() integration, input_release_unconfirmed flip,
        #          actual interrupt delivery, speaking/unknown/true, Settings save isolation!
        # ------------------------------------------------------------------
        now_v = [START_CLOCK]
        with (
            patch("skynet.desk.input_devices", lambda: []),
            patch("skynet.win32.foreground", lambda: ()),
            patch("skynet.output.snapshot", Mock(side_effect=OSError)),
            patch("skynet.win32.volume", Mock(side_effect=OSError)),
            closing(_make_host(tmp_root, f"d31-vc-{token()[:12]}", now_v)) as host,
        ):
            console = Console(host)
            desktop = Desktop(console, smoke=True)
            desktop.poller.stop()
            coord = attach_to_existing_desktop(desktop, orb_backend="cpu", workarea=WORKAREAS["1280x720"])
            coord.orb.set_animated(False)
            coord.open_expanded("commands")
            app.processEvents()

            # Single snapshot per poll_voice()
            before_reads = coord.voice.poll_reads
            coord.poll_voice(force=True)
            assert coord.voice.poll_reads == before_reads + 1, "Must call Desktop.voice_state() strictly once per tick!"

            # Flip ONLY input_release_unconfirmed while receiving/command is active!
            finish = Event()

            def _fake_stream(cancel):
                cancel.activity.mic = Mic.COMMAND
                finish.wait(5)
                return ""

            desktop.audio("listen", _fake_stream)
            deadline_t = perf_counter() + 3.0
            while desktop.voice_state().mic != Mic.COMMAND and perf_counter() < deadline_t:
                app.processEvents()
            coord.poll_voice()
            assert coord.state.voice_state == VoiceState(Core.RECEIVING, Mic.COMMAND, False)
            assert not coord.expanded.warning_banner.isVisible()

            # Now change ONLY uncertain_input -> True (core and mic stay receiving/command!)
            desktop.uncertain_input = True
            changed = coord.poll_voice()
            assert changed is True, "Must detect input_release_unconfirmed-only change!"
            assert coord.state.voice_state == VoiceState(Core.RECEIVING, Mic.COMMAND, True)
            assert coord.expanded.warning_banner.isVisible()
            finish.set()
            desktop.stop_audio()
            deadline_t = perf_counter() + 3.0
            while desktop.worker is not None and perf_counter() < deadline_t:
                app.processEvents()

            # Now test speaking / unknown / True -> BOTH warning AND Interrupt visible + actual interrupt delivery!
            speak_gate = Event()

            def _fake_speak(cancel):
                cancel.activity.playing = True
                speak_gate.wait(5)
                return True

            desktop.uncertain_input = True
            desktop.audio("speak", _fake_speak)
            deadline_t = perf_counter() + 3.0
            while desktop.voice_state().core != Core.SPEAKING and perf_counter() < deadline_t:
                app.processEvents()
            coord.poll_voice()
            vs_spk = coord.state.voice_state
            assert vs_spk == VoiceState(Core.SPEAKING, Mic.UNKNOWN, True), f"Unexpected VoiceState: {vs_spk}"
            assert coord.expanded.warning_banner.isVisible(), "Warning must be visible on speaking/unknown/True!"
            assert coord.expanded.btn_interrupt.isVisible(), "Interrupt must be visible on speaking/unknown/True!"

            # Settings save isolation check while warning is active!
            coord.expanded.select_page("settings")
            app.processEvents()
            QTest.mouseClick(coord.expanded.btn_save_settings, Qt.LeftButton)
            app.processEvents()
            assert coord.expanded.settings_feedback.isVisible()
            assert coord.expanded.warning_banner.isVisible(), "Settings save wiped mic warning!"

            # Real Qt click on Interrupt delivers actual stop_event.set() to Desktop!
            QTest.mouseClick(coord.expanded.btn_interrupt, Qt.LeftButton)
            app.processEvents()
            assert desktop.stop_event.is_set(), "Interrupt button did NOT deliver stop_event.set() to Desktop!"
            assert coord.voice.interrupt_deliveries >= 1
            speak_gate.set()
            deadline_t = perf_counter() + 3.0
            while desktop.worker is not None and perf_counter() < deadline_t:
                app.processEvents()

            coord.close_all()
            desktop.close()
        results["checks"]["desktop_voice_state_integration"] = {
            "passed": True,
            "single_snapshot_per_tick": True,
            "unconfirmed_only_flip_detected": True,
            "speaking_unknown_true_warning_and_interrupt": True,
            "settings_save_preserves_warning": True,
            "interrupt_delivered_to_desktop": True,
        }

        # ------------------------------------------------------------------
        # CHECK 4: All 4 Workareas + Focus Preservation on Background Editor +
        #          1280x600 (552px) + 32x Long Target 48/49 + Recording State!
        # ------------------------------------------------------------------
        now_g = [START_CLOCK]
        with closing(_make_host(tmp_root, f"d31-gm-{token()[:12]}", now_g)) as host:
            console = Console(host)
            syn = {"vs": VoiceState(Core.STANDBY, Mic.ADDRESS, False), "allowed": True}
            voice = VoiceSourceAdapter(lambda: syn["vs"], voice_allowed_fn=lambda: syn["allowed"])
            coord = DesktopShellCoordinator(
                HostCommandService(console),
                voice,
                orb_backend="cpu",
                animated=False,
                workarea=WORKAREAS["1536x864"],
            )
            coord.commands._recording_status_fn = coord.recording_status_summary

            # Strict focus preservation test with a background editor + typing next character into it!
            bg_editor = QPlainTextEdit()
            bg_editor.setWindowTitle("Рабочий проект.md")
            bg_editor.setPlainText("Текст пользователя")
            cursor = bg_editor.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            bg_editor.setTextCursor(cursor)
            bg_editor.resize(400, 260)
            bg_editor.show()
            bg_editor.activateWindow()
            bg_editor.setFocus()
            app.processEvents()
            assert app.focusWidget() is bg_editor, "Background editor did not acquire initial focus!"

            coord.set_behavior(BehaviorMode.AUTO_EXPAND)
            coord.return_to_compact(collapse_to_orb=True)
            app.processEvents()
            # Trigger error card auto-open while editor has focus
            syn["vs"] = VoiceState(Core.ERROR, Mic.ERROR, False)
            coord.poll_voice(force=True)
            app.processEvents()
            assert coord.compact.isVisible() and coord.state.compact_expanded
            assert app.focusWidget() is bg_editor, f"Focus stolen by {app.focusWidget()!r}!"
            assert not coord.compact.isActiveWindow(), "Compact auto-open became active window!"
            # Type next character directly into current app.focusWidget() -> MUST land in bg_editor!
            target_focus = app.focusWidget()
            _type_text(target_focus, "Z")
            assert bg_editor.toPlainText() == "Текст пользователяZ", (
                f"Next character did not land in background editor: {bg_editor.toPlainText()!r}"
            )
            assert coord.compact.cmd_input.text() == "", "Character leaked into SkynetVS compact input!"
            bg_editor.close()

            # Check all 4 workareas (compact & expanded) stay strictly inside available rect!
            geom_report = {}
            for name, wa in WORKAREAS.items():
                coord.set_workarea(wa)
                coord.open_expanded("commands")
                app.processEvents()
                eg = coord.expanded.frameGeometry()
                exp_ok = wa.contains(eg)
                assert exp_ok, f"Expanded window {eg} out of workarea {wa} on {name}"

                coord.return_to_compact(collapse_to_orb=True)
                app.processEvents()
                cg_orb = coord.compact.frameGeometry()
                assert wa.contains(cg_orb), f"Compact orb {cg_orb} out of workarea {wa} on {name}"

                coord.open_compact_card()
                app.processEvents()
                cg_card = coord.compact.frameGeometry()
                assert wa.contains(cg_card), f"Compact card {cg_card} out of workarea {wa} on {name}"
                geom_report[name] = {
                    "workarea": [wa.width(), wa.height()],
                    "expanded_wh": [eg.width(), eg.height()],
                    "compact_card_wh": [cg_card.width(), cg_card.height()],
                    "all_in_bounds": True,
                }

            # 1280x600 (552px) + unknown mic + 32x "Очень длинное имя " + 49
            coord.set_workarea(WORKAREAS["1280x600"])
            syn["vs"] = VoiceState(Core.ERROR, Mic.UNKNOWN, True)
            syn["allowed"] = False
            coord.poll_voice(force=True)
            long49 = "Очень длинное имя " * 32 + "49"
            coord.inject_pending_decision(
                PendingDecision(
                    nonce="mock-win-49",
                    code="windows",
                    until=START_CLOCK + 60.0,
                    skill="CLOSE_APP",
                    command=f"Закрой окно «{long49}»",
                    action_label="Закрыть окно",
                    target_full=long49,
                    preview_text=long49,
                    params_text="Сверка цели: одноразовое подтверждение без автоповтора",
                )
            )
            coord.open_compact_card()
            app.processEvents()
            assert coord.compact.approve_blocked_in_compact is True
            assert not coord.compact.btn_approve.isEnabled()
            assert coord.compact.btn_reject.isVisible() and coord.compact.btn_reject.isEnabled()
            assert WORKAREAS["1280x600"].contains(coord.compact.frameGeometry())
            if capture_screenshots:
                sp = out_dir / f"{shot_prefix}_compact_1280x600_low.png"
                assert _grab_rgb(coord.compact).save(str(sp))
                results["screenshots"][sp.name] = sha256(sp.read_bytes()).hexdigest()

            # Click Full View -> Expanded window on 1280x600 shows full 49 + tail + enabled Approve/Reject!
            QTest.mouseClick(coord.compact.btn_full_decision, Qt.LeftButton)
            app.processEvents()
            assert coord.expanded.isVisible()
            assert "49" in coord.expanded.target_view.toPlainText()
            assert "49" in coord.expanded.tail_chip.text()
            assert coord.expanded.btn_approve.isEnabled() and coord.expanded.btn_reject.isEnabled()
            assert WORKAREAS["1280x600"].contains(coord.expanded.frameGeometry())
            if capture_screenshots:
                sp = out_dir / f"{shot_prefix}_expanded_1280x600_low.png"
                assert _grab_rgb(coord.expanded).save(str(sp))
                results["screenshots"][sp.name] = sha256(sp.read_bytes()).hexdigest()

            # Keyboard cancel on Reject button
            coord.expanded.btn_reject.setFocus()
            QTest.keyClick(coord.expanded.btn_reject, Qt.Key_Space)
            app.processEvents()
            assert not coord.state.has_active_decision()

            # Independent Recording status reflected in header and immutable journal answers
            coord.set_recording_allowed(False)
            s_before = coord.recording_status_summary()
            coord.set_recording_allowed(True)
            s_allowed = coord.recording_status_summary()
            assert coord.start_recording()
            assert coord.expanded.rec_bar.isVisible()
            s_active = coord.recording_status_summary()
            QTest.mouseClick(coord.expanded.btn_stop_rec, Qt.LeftButton)
            app.processEvents()
            assert not coord.expanded.rec_bar.isVisible()
            s_stopped = coord.recording_status_summary()
            assert len({s_before, s_allowed, s_active, s_stopped}) == 4

            coord.close_all()
        results["checks"]["geometry_focus_long49_recording"] = {
            "passed": True,
            "focus_preserved_on_auto_error": True,
            "workareas": geom_report,
            "long49_compact_guarded_and_expanded_full": True,
            "recording_4_states": [s_before, s_allowed, s_active, s_stopped],
        }

        # 6. Explicit Qt before-vs-after regression proof:
        #    Before (unguarded direct Host call): second command executes while a pending ASK plan exists.
        #    After (DesktopShellCoordinator guard): second command is held, active plan nonce & draft stay intact.
        pname_reg = f"d31-reg1-{token()[:12]}"
        with closing(_make_host(tmp_root, pname_reg, [START_CLOCK])) as host:
            console = Console(host)
            svc = HostCommandService(console)
            r_first = svc.submit_text("напомни завтра в девять утра проверить почту")
            assert r_first.kind == "decision" and r_first.decision and r_first.decision.nonce
            # Unguarded "before" behavior: direct second command hits Host immediately and succeeds
            r_unguarded = svc.submit_text("поставь таймер на 12 минут")
            before_bypassed_pending_plan = (r_unguarded.kind == "completed")
            assert before_bypassed_pending_plan

        pname_reg2 = f"d31-reg2-{token()[:12]}"
        with closing(_make_host(tmp_root, pname_reg2, [START_CLOCK])) as host:
            console = Console(host)
            voice = VoiceSourceAdapter(lambda: VoiceState(Core.STANDBY, Mic.ADDRESS, False))
            coord = DesktopShellCoordinator(
                HostCommandService(console),
                voice,
                orb_backend="cpu",
                animated=False,
                workarea=WORKAREAS["1280x720"],
            )
            coord.open_expanded("commands")
            app.processEvents()
            coord.submit_command("напомни завтра в девять утра проверить почту")
            app.processEvents()
            assert coord.state.has_active_decision()
            orig_nonce = coord.state.pending_decision.nonce
            timer_active_before = TimerReader(host.profile).read().active(START_CLOCK)
            # Guarded "after" behavior: submitting a second command preserves draft & pending plan
            coord.expanded.cmd_input.setFocus()
            _type_text(coord.expanded.cmd_input, "поставь таймер на 12 минут")
            QTest.keyClick(coord.expanded.cmd_input, Qt.Key_Return)
            app.processEvents()
            after_plan_preserved = (
                coord.state.has_active_decision()
                and coord.state.pending_decision.nonce == orig_nonce
            )
            after_draft_preserved = (coord.expanded.cmd_input.text() == "поставь таймер на 12 минут")
            after_no_side_effect = (TimerReader(host.profile).read().active(START_CLOCK) == timer_active_before)
            assert after_plan_preserved and after_draft_preserved and after_no_side_effect
            coord.close_all()

        results["checks"]["qt_regression_before_after"] = {
            "passed": True,
            "before_unguarded_second_command_bypassed_pending_plan": before_bypassed_pending_plan,
            "after_guarded_plan_nonce_preserved": after_plan_preserved,
            "after_guarded_draft_preserved": after_draft_preserved,
            "after_guarded_zero_host_side_effect": after_no_side_effect,
        }

        # 7. Animated input latency (animated=True on live Orb):
        #    Separately measure single keystroke vs full command + Enter + Host execution!
        pname_lat = f"d31-lat-{token()[:12]}"
        with closing(_make_host(tmp_root, pname_lat, [START_CLOCK])) as host:
            console = Console(host)
            voice = VoiceSourceAdapter(lambda: VoiceState(Core.SPEAKING, Mic.INTERRUPT, False))
            coord = DesktopShellCoordinator(
                HostCommandService(console),
                voice,
                orb_backend="auto",
                animated=True,
                workarea=WORKAREAS["1280x720"],
            )
            coord.open_expanded("commands")
            app.processEvents()
            QTest.qWait(50)
            assert coord.orb.timer.isActive(), "Orb animation timer must be active during animated latency test!"

            # 7a: Single keystroke latency (N=30 real QKeyEvent chars while animation timer runs)
            coord.expanded.cmd_input.setFocus()
            coord.expanded.cmd_input.clear()
            key_samples_ms: list[float] = []
            sample_chars = "проверкаоткликаклавиатуры12345"  # 30 chars
            for ch in sample_chars:
                t0 = perf_counter()
                QApplication.sendEvent(coord.expanded.cmd_input, QKeyEvent(QEvent.KeyPress, 0, Qt.NoModifier, ch))
                QApplication.sendEvent(coord.expanded.cmd_input, QKeyEvent(QEvent.KeyRelease, 0, Qt.NoModifier, ch))
                app.processEvents()
                key_samples_ms.append((perf_counter() - t0) * 1000.0)
                QTest.qWait(8)  # let animation timer tick between keystrokes
            assert coord.expanded.cmd_input.text() == sample_chars

            # 7b: Full command latency (N=10 full 'привет' typing + Enter + Host + UI render)
            cmd_samples_ms: list[float] = []
            for _ in range(10):
                coord.expanded.cmd_input.clear()
                coord.expanded.cmd_input.setFocus()
                t0 = perf_counter()
                _type_text(coord.expanded.cmd_input, "привет")
                QTest.keyClick(coord.expanded.cmd_input, Qt.Key_Return)
                app.processEvents()
                cmd_samples_ms.append((perf_counter() - t0) * 1000.0)
                QTest.qWait(12)

            ks_sorted = sorted(key_samples_ms)
            cs_sorted = sorted(cmd_samples_ms)
            p95_k = ks_sorted[min(len(ks_sorted) - 1, int(round(0.95 * (len(ks_sorted) - 1))))]
            p95_c = cs_sorted[min(len(cs_sorted) - 1, int(round(0.95 * (len(cs_sorted) - 1))))]
            orb_driver = coord.orb.volume.driver
            orb_sw = coord.orb.volume.software
            coord.close_all()

        results["checks"]["animated_input_latency"] = {
            "passed": True,
            "animated": True,
            "orb_driver": orb_driver,
            "orb_software": orb_sw,
            "single_keystroke": {
                "method": "QKeyEvent(KeyPress+KeyRelease) + processEvents() with live Orb QTimer active (8ms spacing)",
                "n": len(ks_sorted),
                "median_ms": round(median(ks_sorted), 3),
                "p95_ms": round(p95_k, 3),
            },
            "full_command_submit": {
                "method": "Type 'привет' + Key_Return + Console/Host + Qt render with live Orb QTimer active (12ms spacing)",
                "n": len(cs_sorted),
                "median_ms": round(median(cs_sorted), 3),
                "p95_ms": round(p95_c, 3),
            },
        }

    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="SkynetVS Desktop 3.1 verification suite")
    parser.add_argument("--mode", choices=("orb", "desktop", "all"), default="all")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--dpi-label", default="100%")
    parser.add_argument("--scale-mode", default="real")
    parser.add_argument("--screenshots", action="store_true")
    parser.add_argument("--shot-prefix", default="qt_offscreen")
    parser.add_argument("--orb-sheet", action="store_true")
    args = parser.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out.parent / "profiles").mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    payload = {}
    if args.mode in ("orb", "all"):
        payload["orb"] = run_orb_suite(
            args.out,
            dpi_label=args.dpi_label,
            scale_mode=args.scale_mode,
            make_sheet=args.orb_sheet,
        )
    if args.mode in ("desktop", "all"):
        payload["desktop"] = run_desktop_suite(
            args.out,
            capture_screenshots=args.screenshots,
            shot_prefix=args.shot_prefix,
        )

    out_name = f"desktop31_{args.mode}_{args.shot_prefix}_{args.dpi_label.replace('%', 'pct')}.json"
    out_file = args.out / out_name
    out_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), "utf-8")
    print(f"PASS {args.mode} ({args.dpi_label}, {app.platformName()}): {out_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
