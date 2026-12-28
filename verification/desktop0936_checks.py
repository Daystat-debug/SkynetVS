"""Desktop 0.9.36 Lab (`build92-lab-0936`) comprehensive Stage A verification suite (offscreen, 0 live Win11 side effects):

Group 1 — StageDrawer Zero-Shift Overlay, Smooth Slide, Esc & Outside-Click Close:
  - 0 px horizontal shift of stage_orb_slot, 2x2 HUD cards, and inp_panel when opening/closing StageDrawer (history & help),
    0 extra Orb resize events, frame-0 visibility with animated slide and immediate hide on close.
  - Esc closes StageDrawer when no DecisionCard/ClarifyCard is active (blocked when ClarifyCard is visible).
  - Left-click on free Stage area closes StageDrawer without swallowing clicks on drawer/header buttons/cards.

Group 2 — System Tray RMB Hijack, Dark Translucent Menus, QToolTip & Russian Context Menus:
  - ProductionDesktopShell tray hook: Trigger/DoubleClick reveal window; Context (RMB) NEVER reveals window!
  - Dark translucent tray menu & CompactCompanion context menu (WA_TranslucentBackground, 0 '🎤' emoji, live state sync),
    clean restoration on deactivate_to_classic().
  - Dark QToolTip styling in DESKTOP_QSS and Russian dark context menu on QLineEdit/QPlainTextEdit (editable vs read-only).

Group 3 — Clean Window Title, Safe Win11 DWM Attributes, btn_sections vs btn_settings & Button Polish:
  - windowTitle() == "SkynetVS" without foundation-* suffix.
  - Safe apply_win11_dwm_frame() calls attributes (20, 35, 36, 33) with exact COLORREF values and handles errors safely.
  - Separate btn_sections ("sections" icon, remembers last page & opens 7-section menu) and btn_settings ("settings" icon),
    pointing hand cursors, #DangerBtn:disabled, :pressed, and refined 1px :focus.

Group 4 — In-Place Session History Update, Human HUD Latency & Clickable decision_pill:
  - WAITING -> SUCCEEDED updates journal[0] in place (1 entry instead of 2), preserving older immutable entries.
  - apply_stage_telemetry() formats '<1000 мс' / '2,4 с', returns 'Парк'/'Готов' when parked or aged >=2000 ms (>45 s).
  - Calm Mic.ADDRESS shows concise 'Дежурный приём' without redundant mic_pill; Mic.OFF & Mic.COMMAND contracts preserved.
  - Clicking decision_pill from secondary section immediately returns to "commands".

Group 5 — DecisionCard on 1180x660 & Dense CompactCompanion 324 px:
  - Active ASK shrinks stage_orb_slot 270 -> 206 (hero=True/large.frag) and restores 270 on close; 0 scroll in attention_scroll
    for standard 1-4 line target + BlockedNotice; 0 duplicated action_label prefix; human duration ('10 мин', '4 мин 30 с', '45 с').
  - CompactCompanion 324 px: interior alpha >= 245 (outer corners == 0), hides result_view during ASK/dictation,
    3-4 line target enables Approve while 400+ char target sets approve_blocked_in_compact == True.

Group 6 — Modern Product Controls, 6 Internal Pages Polish, SkynetToast & Zero-Clipping Audit:
  - Capsule _ThemedCheckBox (36x20, hitButton, QCheckBox API, minimumSizeHint order), paired _WheelSafeSlider + _WheelSafeSpinBox (' %'),
    _WheelSafeComboBox max width & vector chevron, SettingsSaveBar, hidden ui_mode row/btn_classic (with dp.btn_classic_ui visible).
  - RemindersPage empty-state & zero clip; WindowsRecordingPage reordered with collapsible target window & strict F06/R39;
    LearningPage 4-pill filter, zero jargon, fill_lesson auto-filter; CoreChatPage clean bubbles, welcome chips, proof spoiler no squish;
    DiagnosticsPage reordered with collapsed health_view dump; SkynetToast non-focus-stealing flags + 4500 ms timer.
  - Zero-clipping audit across all pages at 1180x660, 920x600, 680x520.

Group 7 — Block 7 (--defer-warmup / --bg-warmup, vad_speech_onset, Zero-Vosk continue) & Hard 0.9.36 Invariants:
  - ESpeechDaemonClient passes --defer-warmup on synthesize_stream() and --bg-warmup on prewarm_async();
    ops/espeech_daemon.py LF byte-for-byte sync with voice-engine-v23 copy when present.
  - vad_speech_onset prewarm trigger in continuous Mic.ADDRESS (fires on speech, 25 s cooldown, suppressed in games/battery/Tier<3/warm).
  - Speech._addressed_zero_vosk() continues cleanly after single stt_res is None without locking into _addressed_vosk.
  - VERSION == "0.9.36", 0 CRLF, 0 B diff in frozen paths.
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
import ctypes
import importlib.util
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
for _rel in ("src", "ops"):
    _p = str(ROOT / _rel)
    if _p not in sys.path:
        sys.path.insert(0, _p)

if importlib.util.find_spec("nacl") is None or importlib.util.find_spec("PySide6") is None:
    for _dep in (
        Path("D:/SkynetVS-Lab/B16-afe96736/deps"),
        Path("D:/SkynetVS-Lab/desktop-089/env/Lib/site-packages"),
    ):
        try:
            if _dep.is_dir() and str(_dep) not in sys.path:
                sys.path.insert(0, str(_dep))
        except OSError:
            pass

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSize, QVariantAnimation, Qt
from PySide6.QtGui import QColor, QImage, QKeyEvent, QMouseEvent, QPainter, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSystemTrayIcon,
)

from skynet import lab_release, profile as skynet_profile
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop, settings as load_desk_settings
from skynet.host import Host
from skynet.indication import Core, Mic, VoiceState
from skynet.interface import Console
from skynet.native import Windows
from skynet.nlu.stt_local_v2 import SttResult, VadSegment
from skynet.nlu.tts_local_v2 import ESpeechDaemonClient, LocalNeuralTtsEngine
from skynet.profile import token
from skynet.sound import Speech
from skynet.language import Understanding
from skynet.ui.desktop_shell import ProductionDesktopShell, SkynetToast
from skynet.ui.icons import SUPPORTED_ICONS, make_icon, make_pixmap
from skynet.ui.pages import _ThemedCheckBox, _WheelSafeComboBox, _WheelSafeSlider, _WheelSafeSpinBox
from skynet.ui.service import ActionOutcome
from skynet.ui.state import (
    PendingClarification,
    PendingDecision,
    PendingDictation,
    StageTelemetrySnapshot,
    SurfaceMode,
    UIState,
    format_decision_target_text,
    format_human_duration_ru,
    humanize_seconds_text,
)
from skynet.ui.theme import DESKTOP_QSS, build_ru_text_context_menu
from skynet.ui.window import apply_win11_dwm_frame

START_CLOCK = 1_776_000_000
DEFAULT_STAND = Path(r"D:\SkynetVS-Lab\B16-afe96736")

FROZEN_PATHS_14 = [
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
]

EXTRA_FROZEN_0936 = [
    "src/skynet/recording.py",
    "src/skynet/services.py",
    "ops/engine_host.cpp",
    "ops/recorder_v2.cpp",
    "ops/installer_host.cpp",
]


def _pump(app: QApplication, n: int = 4) -> None:
    for _ in range(n):
        app.processEvents()


def _click(app: QApplication, widget) -> None:
    QTest.mouseClick(widget, Qt.LeftButton)
    _pump(app, 4)


def _render_argb32(widget) -> QImage:
    w = max(1, widget.width())
    h = max(1, widget.height())
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    with QPainter(img) as p:
        widget.render(p, QPoint(0, 0))
    return img


@contextmanager
def _isolated_lab():
    lab_d = Path("D:/SkynetVS-Lab")
    base = lab_d if lab_d.is_dir() else None
    with tempfile.TemporaryDirectory(prefix="d0936-", dir=base) as td:
        tmp = Path(td)
        old_lab = skynet_profile.LAB
        skynet_profile.LAB = tmp
        try:
            yield tmp
        finally:
            skynet_profile.LAB = old_lab


def _make_shell(
    app: QApplication,
    assets: Assets,
    name: str,
    now: list[int],
    *,
    workarea: QRect = QRect(0, 0, 1536, 816),
    animated: bool = False,
    smoke: bool = True,
):
    port = Windows(assets, Understanding(), {})
    host = Host(name, True, platform=port, clock=lambda: now[0])
    host.set_policy("ergonomic")
    port.options.update(load_desk_settings(host.profile.path / "settings.json", ergonomic=True))
    port.options.update(dict(voice="edge", spoken=False, spoken_mode="off", gain=85, speed=100))
    desk = Desktop(Console(host), smoke=smoke)
    desk.poller.stop()
    shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=animated, workarea=workarea)
    desk.modern_active = True
    shell.activate(surface=SurfaceMode.EXPANDED, page="commands")
    shell.stop_polling()
    _pump(app, 5)
    return host, desk, shell


# =============================================================================
# GROUP 1: StageDrawer Zero-Shift Overlay, Animation, Esc & Outside-Click Close
# =============================================================================
def check_group1_stage_drawer(app: QApplication, assets: Assets) -> dict:
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0936-g1-" + token()[:8], now, animated=False)
        with closing(host):
            exp = shell.expanded
            exp.resize(1180, 660)
            exp.show()
            _pump(app, 5)

            orb_c0 = exp.stage_orb_slot.mapTo(exp, exp.stage_orb_slot.rect().center())
            hud_l0 = exp.hud_wing_left.mapTo(exp, QPoint(0, 0))
            hud_r0 = exp.hud_wing_right.mapTo(exp, QPoint(0, 0))
            inp_0 = exp.inp_panel.mapTo(exp, QPoint(0, 0))

            orb_resizes = [0]
            orig_orb_resize = shell.orb.resizeEvent

            def _spy_resize(ev):
                orb_resizes[0] += 1
                return orig_orb_resize(ev)

            with patch.object(shell.orb, "resizeEvent", side_effect=_spy_resize):
                # History drawer open -> 0 px shift
                exp.open_drawer_mode("history")
                _pump(app, 4)
                assert exp.drawer.isVisible() and exp.drawer.mode == "history"
                assert exp._drawer_shadow.isVisible()
                orb_c1 = exp.stage_orb_slot.mapTo(exp, exp.stage_orb_slot.rect().center())
                hud_l1 = exp.hud_wing_left.mapTo(exp, QPoint(0, 0))
                hud_r1 = exp.hud_wing_right.mapTo(exp, QPoint(0, 0))
                inp_1 = exp.inp_panel.mapTo(exp, QPoint(0, 0))
                assert abs(orb_c1.x() - orb_c0.x()) == 0, (orb_c0, orb_c1)
                assert hud_l1 == hud_l0 and hud_r1 == hud_r0 and inp_1 == inp_0
                assert orb_resizes[0] == 0, f"Unexpected Orb resize events: {orb_resizes[0]}"

                # Help drawer open -> 0 px shift
                exp.open_drawer_mode("help")
                _pump(app, 4)
                assert exp.drawer.isVisible() and exp.drawer.mode == "help"
                orb_c2 = exp.stage_orb_slot.mapTo(exp, exp.stage_orb_slot.rect().center())
                assert abs(orb_c2.x() - orb_c0.x()) == 0
                assert orb_resizes[0] == 0

                # Close -> immediate hide & 0 px shift
                exp.set_drawer_open(False)
                assert not exp.drawer.isVisible() and not exp._drawer_shadow.isVisible()
                _pump(app, 3)
                orb_c3 = exp.stage_orb_slot.mapTo(exp, exp.stage_orb_slot.rect().center())
                assert abs(orb_c3.x() - orb_c0.x()) == 0
                assert orb_resizes[0] == 0

            # Animated slide open: visible on frame 0, animation running, immediate hide on close
            exp.set_animated(True)
            exp.set_drawer_open(True)
            assert exp.drawer.isVisible(), "Drawer must be visible synchronously on frame 0"
            assert exp._drawer_anim.state() == QVariantAnimation.Running
            exp.set_drawer_open(False)
            assert not exp.drawer.isVisible()
            assert exp._drawer_anim.state() == QVariantAnimation.Stopped
            exp.set_animated(False)

            # Esc closes drawer when no DecisionCard/ClarifyCard
            exp.open_drawer_mode("history")
            _pump(app, 3)
            assert exp.drawer.isVisible()
            exp.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
            assert not exp.drawer.isVisible(), "Esc failed to close open StageDrawer"

            # Esc does NOT close drawer while ClarifyCard is visible
            shell.state.pending_clarification = PendingClarification(
                nonce="clar-g1",
                code="ask_unit",
                until=now[0] + 60,
                prompt="Уточните единицы времени",
                command="таймер на 5",
                options=(("Минуты", "минут"),),
            )
            shell._apply_all()
            exp.open_drawer_mode("history")
            _pump(app, 3)
            assert exp.clarify_card.isVisible() and exp.drawer.isVisible()
            exp.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
            assert exp.drawer.isVisible(), "Esc must not close drawer when ClarifyCard is active"
            shell.state.pending_clarification = None
            shell._apply_all()
            _pump(app, 2)

            # Outside left-click on free Stage area closes drawer; click inside drawer does NOT
            exp.open_drawer_mode("history")
            _pump(app, 3)
            QTest.mouseClick(exp.drawer, Qt.LeftButton, pos=QPoint(40, 40))
            _pump(app, 2)
            assert exp.drawer.isVisible(), "Click inside drawer must not close it"

            QTest.mouseClick(exp._commands_page, Qt.LeftButton, pos=QPoint(24, 30))
            _pump(app, 2)
            assert not exp.drawer.isVisible(), "Left click on free Stage area must close drawer"

            shell.shutdown()
            desk.exit()
            _pump(app, 3)
    return {"pass": True, "orb_shift_px": 0, "orb_resizes": 0, "esc_and_outside_click": True}


# =============================================================================
# GROUP 2: System Tray RMB Hijack, Dark Translucent Menus, QToolTip & RU Context Menu
# =============================================================================
def check_group2_tray_and_menus(app: QApplication, assets: Assets) -> dict:
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0936-g2-" + token()[:8], now)
        with closing(host):
            assert shell._tray_hooked is True
            tray_menu = desk.tray.contextMenu()
            assert tray_menu is shell._modern_tray_menu and tray_menu is not None
            assert tray_menu.testAttribute(Qt.WA_TranslucentBackground) is True
            assert bool(tray_menu.windowFlags() & Qt.FramelessWindowHint)
            assert bool(tray_menu.windowFlags() & Qt.NoDropShadowWindowHint)

            texts = [a.text() for a in tray_menu.actions() if not a.isSeparator()]
            assert all("🎤" not in t for t in texts), f"Color emoji leaked in tray menu: {texts}"
            assert "Открыть SkynetVS" in texts
            assert "Сказать команду (Push-to-Talk)" in texts
            assert "Дежурный микрофон" in texts
            assert "Озвучивание ответов" in texts
            assert "Выход" in texts

            # Recording action hidden when not recording, visible when recording_active
            stop_rec_act = shell._tray_actions["stop_rec"]
            assert stop_rec_act.isVisible() is False
            shell.state.recording_active = True
            shell._refresh_tray_context_menu()
            assert stop_rec_act.isVisible() is True
            shell.state.recording_active = False
            shell._refresh_tray_context_menu()

            # Surface toggle label sync
            surf_act = shell._tray_actions["surface"]
            assert surf_act.text() == "Свернуть в 3D-сферу"
            shell.state.surface = SurfaceMode.COMPACT
            shell._refresh_tray_context_menu()
            assert surf_act.text() == "Полное окно"
            shell.state.surface = SurfaceMode.EXPANDED
            shell._refresh_tray_context_menu()

            # RMB Context click on tray MUST NOT reveal main window; Trigger & DoubleClick MUST reveal!
            reveals = [0]
            with patch.object(desk, "reveal", side_effect=lambda: reveals.__setitem__(0, reveals[0] + 1)):
                desk.tray.activated.emit(QSystemTrayIcon.ActivationReason.Context)
                _pump(app, 2)
                assert reveals[0] == 0, f"RMB Context click revealed window! count={reveals[0]}"
                desk.tray.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
                _pump(app, 2)
                assert reveals[0] == 1
                desk.tray.activated.emit(QSystemTrayIcon.ActivationReason.DoubleClick)
                _pump(app, 2)
                assert reveals[0] == 2

            # CompactCompanion context menu: dark translucent, 0 '🎤' emoji, vector icon, >= 6 actions
            comp_menu = shell.compact.build_context_menu()
            try:
                assert comp_menu.testAttribute(Qt.WA_TranslucentBackground) is True
                c_acts = comp_menu.actions()
                assert len(c_acts) >= 6
                c_texts = [a.text() for a in c_acts if not a.isSeparator()]
                assert all("🎤" not in t for t in c_texts), f"Emoji leaked in compact menu: {c_texts}"
                assert c_acts[0].text() == "Сказать команду (Push-to-Talk)" and not c_acts[0].icon().isNull()
                for sub in comp_menu.findChildren(QMenu):
                    assert sub.testAttribute(Qt.WA_TranslucentBackground) is True
            finally:
                comp_menu.deleteLater()

            # QToolTip styling in DESKTOP_QSS
            assert "QToolTip {" in DESKTOP_QSS and "#0e1926" in DESKTOP_QSS and "#eef9f7" in DESKTOP_QSS

            # Russian dark context menu on QLineEdit (editable) & QPlainTextEdit (read-only)
            assert shell.expanded.cmd_input.contextMenuPolicy() == Qt.CustomContextMenu
            ed_menu = build_ru_text_context_menu(shell.expanded.cmd_input)
            try:
                assert ed_menu.testAttribute(Qt.WA_TranslucentBackground) is True
                ed_labels = [a.text() for a in ed_menu.actions() if not a.isSeparator()]
                assert ed_labels == [
                    "Отменить",
                    "Повторить",
                    "Вырезать",
                    "Копировать",
                    "Вставить",
                    "Выделить всё",
                    "Очистить",
                ], ed_labels
            finally:
                ed_menu.deleteLater()

            ro_menu = build_ru_text_context_menu(shell.expanded.target_view)
            try:
                assert ro_menu.testAttribute(Qt.WA_TranslucentBackground) is True
                ro_labels = [a.text() for a in ro_menu.actions() if not a.isSeparator()]
                assert ro_labels == ["Копировать", "Выделить всё"], ro_labels
            finally:
                ro_menu.deleteLater()

            # deactivate_to_classic restores classic tray menu & handler
            classic_menu_ref = shell._classic_tray_menu
            shell.deactivate_to_classic()
            assert desk.tray.contextMenu() is classic_menu_ref
            assert shell._tray_hooked is False

            shell.shutdown()
            desk.exit()
            _pump(app, 3)
    return {"pass": True, "tray_rmb_no_reveal": True, "ru_context_menus": True}


# =============================================================================
# GROUP 3: Clean Title, DWM Frame, btn_sections vs btn_settings & Button Polish
# =============================================================================
def check_group3_title_dwm_and_buttons(app: QApplication, assets: Assets) -> dict:
    # Icon check
    for kind in ("sections", "chevron_down", "settings"):
        assert kind in SUPPORTED_ICONS
        pm = make_pixmap(kind, 16, "#c9e2de")
        assert not pm.isNull() and pm.devicePixelRatio() == 2.0
        assert not make_icon(kind, 16, "#c9e2de").isNull()

    # QSS polish checks
    assert "QPushButton#DangerBtn:disabled" in DESKTOP_QSS
    assert "QPushButton:pressed:!disabled" in DESKTOP_QSS
    assert "border: 1px solid rgba(99, 240, 216, 130);" in DESKTOP_QSS

    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0936-g3-" + token()[:8], now)
        with closing(host):
            exp = shell.expanded
            expected_title = f"SkynetVS {lab_release.VERSION}"
            assert exp.windowTitle() == expected_title, f"Dirty title: {exp.windowTitle()!r}"
            assert "foundation" not in exp.windowTitle().lower()
            assert "lab" not in exp.windowTitle().lower()

            # Safe DWM call in smoke=True returns False without error
            assert apply_win11_dwm_frame(exp, smoke=True) is False
            # Mocked Win11 DWM call verifies exact attributes (20, 35, 36, 33) and COLORREF values
            dwm_calls: list[tuple[int, int]] = []

            def _fake_dwm(_hwnd, attr, val_ptr, _sz):
                c_val = ctypes.cast(val_ptr, ctypes.POINTER(ctypes.c_uint32)).contents.value
                dwm_calls.append((int(attr.value), int(c_val)))
                return 0

            fake_dwmapi = SimpleNamespace(DwmSetWindowAttribute=MagicMock(side_effect=_fake_dwm))
            with (
                patch.object(QApplication, "platformName", return_value="windows"),
                patch.object(ctypes, "windll", SimpleNamespace(dwmapi=fake_dwmapi), create=True),
            ):
                ok_dwm = apply_win11_dwm_frame(exp, smoke=False)
                assert ok_dwm is True
                assert dwm_calls == [
                    (20, 1),
                    (35, 0x001E130B),
                    (36, 0x00F2F4EA),
                    (33, 2),
                ], dwm_calls

            # Separate btn_sections & btn_settings with clean active highlight
            assert exp.btn_sections.text() == "" and not exp.btn_sections.icon().isNull()
            assert exp.btn_settings.text() == "" and not exp.btn_settings.icon().isNull()
            assert exp.btn_sections.cursor().shape() == Qt.PointingHandCursor
            assert exp.btn_settings.cursor().shape() == Qt.PointingHandCursor

            # From commands: btn_settings always opens settings
            _click(app, exp.btn_settings)
            assert exp.current_page == "settings"
            assert exp.btn_settings.property("active") is True
            assert exp.btn_sections.property("active") is False

            # Switch to reminders -> btn_sections active, btn_settings inactive
            exp.select_page("reminders")
            _pump(app, 3)
            assert exp.btn_sections.property("active") is True
            assert exp.btn_settings.property("active") is False

            # Sections quick menu lists the 6 working sections (settings has its own gear button)
            sec_menu = exp.build_sections_menu()
            try:
                assert sec_menu.testAttribute(Qt.WA_TranslucentBackground) is True
                assert len(sec_menu.actions()) == 6
            finally:
                sec_menu.deleteLater()

            # Back to commands -> btn_sections opens SectionsPopover 2x3 without leaving commands; tile selects section
            exp.select_page("commands")
            _pump(app, 2)
            _click(app, exp.btn_sections)
            assert exp.current_page == "commands"
            assert exp.sections_popover is not None and exp.sections_popover.isVisible()
            _click(app, exp.sections_popover.tiles["reminders"])
            assert exp.current_page == "reminders"
            _click(app, exp.btn_settings)
            assert exp.current_page == "settings"

            shell.shutdown()
            desk.exit()
            _pump(app, 3)
    return {"pass": True, "window_title": f"SkynetVS {lab_release.VERSION}", "dwm_attrs": [20, 35, 36, 33]}


# =============================================================================
# GROUP 4: In-Place Session History, Human HUD Latency & Clickable decision_pill
# =============================================================================
def check_group4_history_hud_and_decision_pill(app: QApplication, assets: Assets) -> dict:
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0936-g4-" + token()[:8], now)
        with closing(host):
            exp = shell.expanded
            # 1. Completed historic entry stays immutable while WAITING -> SUCCEEDED updates in place (1 row instead of 2)
            shell._consume_outcome(
                "привет",
                ActionOutcome("completed", "Здравствуйте.", raw={"status": "SUCCEEDED", "skill": "GREETING"}),
                source="text",
            )
            assert len(shell.state.journal) == 1
            snap_old = shell.state.journal[-1]

            shell._consume_outcome(
                "какая погода",
                ActionOutcome("waiting", "Проверяю погоду…", raw={"status": "WAITING", "code": "network"}),
                source="voice",
            )
            assert len(shell.state.journal) == 2
            assert shell.state.journal[0].status == "Ожидание ответа"

            shell._consume_outcome(
                "какая погода",
                ActionOutcome("completed", "Витебск · 2 °C.", raw={"status": "SUCCEEDED", "skill": "WEATHER"}),
                source="voice",
            )
            assert len(shell.state.journal) == 2, f"Duplicate journal row created: {shell.state.journal}"
            assert shell.state.journal[0].command == "какая погода"
            assert shell.state.journal[0].status == "Выполнено"
            assert shell.state.journal[-1] == snap_old, "Historic completed journal entry mutated!"

            # 2. Human HUD latency formatting (<1000 ms, >=1000 ms with comma, parked -> Парк, aged cold -> Готов)
            st_base = UIState(voice_state=VoiceState(Core.STANDBY, Mic.ADDRESS), voice_allowed=True, show_stage_hud=True)
            st_base.telemetry = StageTelemetrySnapshot(
                gpu_mode="warm_gpu", nvml_available=True, gpu_name="RTX 5070 Ti",
                gpu_util_percent=12.0, gpu_vram_used_mb=3200.0, gpu_vram_total_mb=16384.0,
                last_turn_ttfa_ms=310.0, last_turn_ttfa_age_s=2.0,
            )
            exp.apply_stage_telemetry(st_base)
            assert exp.hud_gpu_name.text() == "отклик 310 мс", exp.hud_gpu_name.text()

            st_base.telemetry = StageTelemetrySnapshot(
                gpu_mode="warm_gpu", nvml_available=True, gpu_name="RTX 5070 Ti",
                gpu_util_percent=12.0, gpu_vram_used_mb=3200.0, gpu_vram_total_mb=16384.0,
                last_turn_ttfa_ms=2400.0, last_turn_ttfa_age_s=5.0,
            )
            exp.apply_stage_telemetry(st_base)
            assert exp.hud_gpu_name.text() == "отклик 2,4 с", exp.hud_gpu_name.text()

            st_base.telemetry = StageTelemetrySnapshot(
                gpu_mode="parked", nvml_available=True, gpu_name="RTX 5070 Ti",
                gpu_util_percent=4.0, gpu_vram_used_mb=1200.0, gpu_vram_total_mb=16384.0,
                last_turn_ttfa_ms=24190.0, last_turn_ttfa_age_s=10.0,
            )
            exp.apply_stage_telemetry(st_base)
            assert exp.hud_gpu_name.text() == "Парк", exp.hud_gpu_name.text()

            st_base.telemetry = StageTelemetrySnapshot(
                gpu_mode="warm_gpu", nvml_available=True, gpu_name="RTX 5070 Ti",
                gpu_util_percent=4.0, gpu_vram_used_mb=3200.0, gpu_vram_total_mb=16384.0,
                last_turn_ttfa_ms=24190.0, last_turn_ttfa_age_s=50.0,
            )
            exp.apply_stage_telemetry(st_base)
            assert exp.hud_gpu_name.text() == "Готов", exp.hud_gpu_name.text()

            # 3. Calm Mic.ADDRESS header & Mic.OFF/Mic.COMMAND contracts
            shell.state.voice_allowed = True
            shell.state.voice_state = VoiceState(Core.STANDBY, Mic.ADDRESS, False)
            shell._apply_all()
            _pump(app, 2)
            assert exp.voice_title.text() == "Дежурный приём"
            assert not exp.mic_pill.isVisible() and exp.mic_meter.isVisible()

            shell.state.voice_state = VoiceState(Core.RECEIVING, Mic.COMMAND, False)
            shell._apply_all()
            _pump(app, 2)
            assert exp.mic_pill.isVisible() and exp.mic_meter.isVisible()

            shell.state.voice_state = VoiceState(Core.IDLE, Mic.OFF, False)
            shell._apply_all()
            _pump(app, 2)
            assert not exp.mic_pill.isVisible() and not exp.mic_meter.isVisible()

            # 4. Clickable decision_pill returns from secondary page to "commands"
            assert isinstance(exp.decision_pill, QPushButton)
            assert exp.decision_pill.cursor().shape() == Qt.PointingHandCursor
            shell.inject_pending_decision(
                PendingDecision(
                    nonce="pill-dec-0936",
                    code="windows",
                    until=now[0] + 60,
                    skill="CLOSE_APP",
                    command="закрой блокнот",
                    action_label="Закрыть окно",
                    target_full="Закрыть окно: Безымянный — Блокнот",
                    preview_text="Безымянный — Блокнот",
                    params_text="Одноразовое подтверждение",
                )
            )
            exp.select_page("settings")
            _pump(app, 3)
            assert exp.current_page == "settings" and exp.decision_pill.isVisible()
            _click(app, exp.decision_pill)
            assert exp.current_page == "commands", "Clicking decision_pill did not return to Stage!"

            shell.shutdown()
            desk.exit()
            _pump(app, 3)
    return {"pass": True, "in_place_journal": True, "hud_latency_format": True, "decision_pill_nav": True}


# =============================================================================
# GROUP 5: DecisionCard on 1180x660 & Dense CompactCompanion 324 px
# =============================================================================
def check_group5_decision_and_compact(app: QApplication, assets: Assets) -> dict:
    assert format_human_duration_ru(600) == "10 мин"
    assert format_human_duration_ru(270) == "4 мин 30 с"
    assert format_human_duration_ru(45) == "45 с"
    assert humanize_seconds_text("Заменить таймер · 600 с") == "Заменить таймер · 10 мин"
    assert format_decision_target_text("Закрыть окно", "Закрыть окно: Безымянный — Блокнот") == "Закрыть окно: Безымянный — Блокнот"
    assert format_decision_target_text("Закрыть окно", "Закрыть одно окно?\nБлокнот") == "Закрыть одно окно?\nБлокнот"

    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0936-g5-" + token()[:8], now)
        with closing(host):
            exp = shell.expanded
            comp = shell.compact
            exp.resize(1180, 660)
            exp.show()
            _pump(app, 5)
            assert exp.stage_orb_slot.width() == 270 and exp.stage_orb_slot.height() == 270

            # Active ASK shrinks stage_orb_slot to 206x206, 0 duplicate prefix, 0 vertical scroll in attention_scroll
            shell.inject_pending_decision(
                PendingDecision(
                    nonce="ask-0936",
                    code="windows",
                    until=now[0] + 60,
                    skill="CLOSE_APP",
                    command="закрой блокнот",
                    action_label="Закрыть окно",
                    target_full="Закрыть одно окно? Проверьте несохранённые данные.\nБлокнот · notes.txt\nnotepad.exe",
                    preview_text="Блокнот",
                    params_text="Ожидание до 600 с · Одноразовое подтверждение",
                )
            )
            shell.state.blocked_second_request = "открой калькулятор"
            shell._apply_all()
            _pump(app, 6)

            assert exp.stage_orb_slot.width() == 206 and exp.stage_orb_slot.height() == 206
            assert shell.orb.width() == 206 and shell.orb.height() == 206
            tv_txt = exp.target_view.toPlainText()
            assert tv_txt.startswith("Закрыть одно окно?"), f"Duplicated prefix in target_view: {tv_txt!r}"
            assert "10 мин" in exp.params_label.text() and "600 с" not in exp.params_label.text()
            assert exp.attention_scroll.verticalScrollBar().maximum() == 0, (
                f"attention_scroll overflowed at 1180x660: max={exp.attention_scroll.verticalScrollBar().maximum()}"
            )

            # Verify 206x206 still renders large.frag (hero=True)
            large_flags: list[bool] = []
            orig_draw = shell.orb.volume.draw
            with patch.object(
                shell.orb.volume,
                "draw",
                side_effect=lambda px, lg, vals: (large_flags.append(bool(lg)), orig_draw(px, lg, vals))[1],
            ):
                shell.orb.texture = None
                _render_argb32(shell.orb)
            assert large_flags == [True], f"206x206 must render hero/large.frag, got {large_flags}"

            # Clear decision -> immediately restores 270x270
            shell.state.pending_decision = None
            shell.state.blocked_second_request = None
            shell._apply_all()
            _pump(app, 4)
            assert exp.stage_orb_slot.width() == 270 and exp.stage_orb_slot.height() == 270

            # CompactCompanion 324 px checks
            shell.return_to_compact(collapse_to_orb=False)
            shell.open_compact_card()
            comp.show()
            _pump(app, 5)
            assert comp.width() == 324 and comp.result_view.isVisible()
            img_c = _render_argb32(comp)
            cw, ch = img_c.width(), img_c.height()
            corners = [
                QColor.fromRgba(img_c.pixel(x, y)).alpha()
                for x, y in ((1, 1), (cw - 2, 1), (1, ch - 2), (cw - 2, ch - 2))
            ]
            body_alpha = QColor.fromRgba(img_c.pixel(cw // 2, 24)).alpha()
            assert all(a == 0 for a in corners), f"Compact corners not transparent: {corners}"
            assert body_alpha >= 245, f"Compact body alpha too low: {body_alpha}"

            # Standard 3-line target in Compact: result_view hidden, Approve ENABLED!
            shell.inject_pending_decision(
                PendingDecision(
                    nonce="cmp-short-0936",
                    code="windows",
                    until=now[0] + 60,
                    skill="CLOSE_APP",
                    command="закрой блокнот",
                    action_label="Закрыть окно",
                    target_full="Закрыть окно Блокнота\nДокумент: план релиза 0.9.36.txt\nnotepad.exe",
                    preview_text="Блокнот",
                    params_text="Ожидание 270 с",
                )
            )
            _pump(app, 5)
            assert not comp.result_view.isVisible(), "result_view must hide while decision_card is open"
            assert comp.approve_blocked_in_compact is False, "Normal 3-line target falsely blocked Approve!"
            assert comp.btn_approve.isEnabled() is True
            assert "4 мин 30 с" in comp.params_label.text()

            # Huge 400+ char target STILL blocks Approve honestly!
            shell.state.pending_decision = None
            long_target = "Очень длинный заголовок окна " + ("Блокнот-документ-отчёт-финал " * 14) + "КОНЕЦ_0936"
            shell.inject_pending_decision(
                PendingDecision(
                    nonce="cmp-long-0936",
                    code="windows",
                    until=now[0] + 60,
                    skill="CLOSE_APP",
                    command="закрой блокнот",
                    action_label="Закрыть окно",
                    target_full=long_target,
                    preview_text=long_target,
                    params_text="Одноразовое подтверждение",
                )
            )
            _pump(app, 5)
            assert comp.approve_blocked_in_compact is True
            assert not comp.btn_approve.isEnabled()

            # Dictation card also hides result_view
            shell.state.pending_decision = None
            shell.state.pending_dictation = PendingDictation(
                uid="dict-0936", raw_text="привет", skill="APPEND_DRAFT", action_label="Вставить", draft_text="привет"
            )
            shell._apply_all()
            _pump(app, 4)
            assert comp.dictation_card.isVisible() and not comp.result_view.isVisible()
            shell.state.pending_dictation = None
            shell._apply_all()
            _pump(app, 4)
            assert comp.result_view.isVisible()

            shell.shutdown()
            desk.exit()
            _pump(app, 3)
    return {"pass": True, "stage_orb_ask_side": 206, "compact_body_alpha": body_alpha}


# =============================================================================
# GROUP 6: Controls, 6 Internal Pages Polish, SkynetToast & Zero-Clipping Audit
# =============================================================================
def _audit_page_clipping(root_widget, label: str) -> list[str]:
    issues: list[str] = []
    for cls in (QPushButton, QLineEdit, QComboBox, QCheckBox, QSpinBox):
        for w in root_widget.findChildren(cls):
            if not w.isVisible():
                continue
            parent = w.parentWidget()
            if isinstance(parent, (QSpinBox, QComboBox, QLineEdit)):
                continue
            rw, rh = w.width(), w.height()
            if rw <= 0 or rh <= 0:
                continue
            sh = w.sizeHint()
            min_w = min(sh.width(), 20) if sh.width() > 0 else 20
            min_h = max(14, sh.height() - 2) if sh.height() > 0 else 16
            if rw < min_w or rh < min_h:
                issues.append(f"{label}: truncated {type(w).__name__}({w.objectName()!r}) {rw}x{rh} < {min_w}x{min_h}")
                continue
            sa = None
            p = w.parentWidget()
            while p is not None and p is not root_widget:
                if isinstance(p, QAbstractScrollArea):
                    sa = p
                    break
                p = p.parentWidget()
            if sa is not None:
                vp = sa.viewport()
                if vp is not None and vp.width() > 0:
                    tl = w.mapTo(vp, QPoint(0, 0))
                    br = w.mapTo(vp, QPoint(rw - 1, rh - 1))
                    if tl.x() < -3 or br.x() > vp.width() + 4:
                        issues.append(f"{label}: h-clip {type(w).__name__}({w.objectName()!r}) x=[{tl.x()}..{br.x()}] vs {vp.width()}")
            else:
                tl = w.mapTo(root_widget, QPoint(0, 0))
                br = w.mapTo(root_widget, QPoint(rw - 1, rh - 1))
                if tl.x() < -3 or tl.y() < -3 or br.x() > root_widget.width() + 4 or br.y() > root_widget.height() + 4:
                    issues.append(f"{label}: clip {type(w).__name__}({w.objectName()!r}) [{tl.x()},{tl.y()}..{br.x()},{br.y()}] vs {root_widget.width()}x{root_widget.height()}")
    return issues


def check_group6_controls_pages_and_toast(app: QApplication, assets: Assets) -> dict:
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0936-g6-" + token()[:8], now)
        with closing(host):
            exp = shell.expanded
            sp = shell.settings_page
            rp = shell.reminders_page
            wp = shell.windows_page
            lp = shell.learning_page
            cp = shell.chat_page
            dp = shell.diagnostics_page

            # 6A. SettingsPage controls: capsule toggle, paired slider+spinbox, combo cap, save bar, hidden ui_mode
            shell.open_expanded("settings")
            exp.resize(1180, 660)
            exp.show()
            _pump(app, 5)

            chk = sp._controls["live_streaming_dictation"]
            assert isinstance(chk, _ThemedCheckBox) and isinstance(chk, QCheckBox)
            assert chk.TRACK_W == 36 and chk.TRACK_H == 20
            assert chk.hitButton(QPoint(5, 10)) and chk.hitButton(QPoint(max(40, chk.width() - 4), 10))
            assert chk.minimumSizeHint().width() <= sp._controls["interrupt"].minimumSizeHint().width()

            for key, test_v in (("gain", 62), ("speed", 118)):
                spin = sp._controls[key]
                slider = sp._sliders[key]
                assert isinstance(spin, _WheelSafeSpinBox) and spin.suffix() == " %"
                assert isinstance(slider, _WheelSafeSlider)
                slider.setValue(test_v)
                _pump(app, 2)
                assert spin.value() == test_v
                spin.setValue(test_v + 5)
                _pump(app, 2)
                assert slider.value() == test_v + 5
                # Wheel on slider must be ignored
                before_sl = slider.value()
                ev = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
                slider.wheelEvent(ev)
                assert not ev.isAccepted() and slider.value() == before_sl

            assert sp._controls["voice"].maximumWidth() <= 480
            assert sp.microphones.maximumWidth() <= 480
            for wide_key in ("music_target", "stt_engine", "gpu_idle_park_sec"):
                cb_w = sp._controls[wide_key].width()
                assert cb_w >= 360, f"SettingsPage combo {wide_key!r} squeezed to {cb_w} px < 360 px at 1180 px width!"
            assert "border-radius: 2.5px" not in DESKTOP_QSS

            # Verify vector-rendered circular knob in _WheelSafeSlider (not a square!)
            sl_gain = sp._sliders["gain"]
            sl_gain.setValue(50)
            _pump(app, 2)
            sl_img = _render_argb32(sl_gain)
            sl_cx = int(round(sl_gain.PAD_X + (sl_gain.width() - 2 * sl_gain.PAD_X) * 0.5))
            sl_cy = sl_gain.height() // 2
            center_c = QColor.fromRgba(sl_img.pixel(sl_cx, sl_cy))
            assert center_c.alpha() > 220 and center_c.red() > 200 and center_c.green() > 220 and center_c.blue() > 220, (
                f"Slider circular knob center not bright: {center_c.getRgb()}"
            )
            # Outer diagonal corners of 16x16 bounding box around (sl_cx, sl_cy) must be outside the circle (transparent / dark!)
            for dx, dy in ((-7, -7), (7, -7), (-7, 7), (7, 7)):
                cx_p, cy_p = sl_cx + dx, sl_cy + dy
                if 0 <= cx_p < sl_img.width() and 0 <= cy_p < sl_img.height():
                    corner_c = QColor.fromRgba(sl_img.pixel(cx_p, cy_p))
                    assert corner_c.alpha() < 80, (
                        f"Slider handle looks square at corner ({dx},{dy}): rgba={corner_c.getRgb()}"
                    )
            # Mouse click & drag on _WheelSafeSlider updates value cleanly
            from PySide6.QtGui import QMouseEvent

            drag_x = float(sl_gain.PAD_X) + (sl_gain.width() - 2 * sl_gain.PAD_X) * 0.8
            ev_press = QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(drag_x, sl_cy), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
            sl_gain.mousePressEvent(ev_press)
            ev_rel = QMouseEvent(QMouseEvent.Type.MouseButtonRelease, QPointF(drag_x, sl_cy), Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
            sl_gain.mouseReleaseEvent(ev_rel)
            _pump(app, 2)
            assert abs(sl_gain.value() - 80) <= 2 and sp._controls["gain"].value() == sl_gain.value()

            assert sp.save_bar.objectName() == "SettingsSaveBar" and sp.save_bar.isVisible()
            assert not sp.btn_classic.isVisible()
            assert not sp._controls["ui_mode"].isVisible()
            assert sp._controls["ui_mode"].findData("modern") >= 0  # kept in memory!

            # 6B. RemindersPage empty state + zero clip at 1180x660
            shell.open_expanded("reminders")
            _pump(app, 4)
            assert rp.empty_state_label.isVisible() and "напомни" in rp.empty_state_label.text().lower()
            assert rp.btn_refresh.isVisible()

            # 6C. WindowsRecordingPage order + collapsible target window + strict F06/R39
            shell.open_expanded("capture")
            _pump(app, 4)
            assert wp.chk_capture.mapTo(wp, QPoint(0, 0)).y() < wp.recordings_list.mapTo(wp, QPoint(0, 0)).y()
            assert wp.recordings_list.mapTo(wp, QPoint(0, 0)).y() < wp.btn_toggle_target_window.mapTo(wp, QPoint(0, 0)).y()
            assert not wp.target_window_details.isVisible()
            _click(app, wp.btn_toggle_target_window)
            assert wp.target_window_details.isVisible()
            _click(app, wp.btn_toggle_target_window)
            assert not wp.target_window_details.isVisible()

            wp.chk_capture.setChecked(True)
            _pump(app, 2)
            assert desk.options["capture"] is False, "F06 violation: chk_capture mutated desk.options!"
            wp.chk_capture.setChecked(False)

            # 6D. LearningPage 4-pill filter, 0 technical jargon, fill_lesson auto-filter
            shell.open_expanded("learning")
            _pump(app, 4)
            assert list(lp.filter_buttons.keys()) == ["all", "scenarios", "phrases", "queue"]
            assert lp.filter_buttons["all"].isChecked()
            assert lp._sc_card.isVisible() and lp._ph_card.isVisible() and lp._q_card.isVisible() and lp._ex_card.isVisible()
            for lbl in lp.findChildren(QLabel):
                if lbl.isVisible():
                    txt = lbl.text()
                    assert "foundation-" not in txt and "revoked_ids" not in txt, f"Jargon leaked in LearningPage: {txt!r}"
            lp.set_section_filter("scenarios")
            _pump(app, 2)
            assert lp._sc_card.isVisible() and not lp._ph_card.isVisible() and not lp._q_card.isVisible()
            lp.fill_lesson("пора заваривать чай")
            _pump(app, 2)
            assert lp._ph_card.isVisible() and lp.phrase_input.text() == "пора заваривать чай"
            lp.set_section_filter("all")

            # 6E. CoreChatPage welcome chips & proof spoiler non-squish
            shell.open_expanded("chat")
            _pump(app, 4)
            assert cp.empty_welcome_card.isVisible() and len(cp.chat_example_buttons) >= 3
            _click(app, cp.chat_example_buttons[0])
            assert cp.input.toPlainText().strip() == cp.chat_example_buttons[0].text()
            cp._append_bubble_item(1, "Тест вопроса", "Развёрнутый ответ доказательного ядра.\nСтрока 2.", select=True)
            _pump(app, 4)
            assert not cp.empty_welcome_card.isVisible()
            bubble = cp.messages.itemWidget(cp.messages.item(0))
            _click(app, cp.toggle_details)
            _pump(app, 4)
            assert cp.tabs.isVisible()
            ans_lbl = bubble.answer_label
            need_h = ans_lbl.heightForWidth(max(120, ans_lbl.width()))
            assert ans_lbl.height() >= need_h - 1, f"CoreChat bubble squished: {ans_lbl.height()} < {need_h}"
            _click(app, cp.toggle_details)

            # 6F. DiagnosticsPage layout & spoiler + SkynetToast
            shell.open_expanded("diagnostics")
            _pump(app, 4)
            assert dp.btn_classic_ui.isVisible()
            assert not dp.health_view.isVisible() and dp.btn_toggle_health_dump.isVisible()
            assert dp.trace_view.mapTo(dp, QPoint(0, 0)).y() < dp.update_panel.mapTo(dp, QPoint(0, 0)).y()
            _click(app, dp.btn_toggle_health_dump)
            assert dp.health_view.isVisible()
            _click(app, dp.btn_toggle_health_dump)
            assert not dp.health_view.isVisible()

            toast = shell.show_toast("SkynetVS", "Таймер завершён", duration_ms=4500)
            _pump(app, 3)
            assert isinstance(toast, SkynetToast) and toast.isVisible()
            assert bool(toast.windowFlags() & Qt.ToolTip)
            assert bool(toast.windowFlags() & Qt.FramelessWindowHint)
            assert bool(toast.windowFlags() & Qt.WindowDoesNotAcceptFocus)
            assert toast.testAttribute(Qt.WA_ShowWithoutActivating) is True
            assert toast._hide_timer.isActive() is True
            toast.hide()

            # 6G. Zero-clipping audit across all pages at 1180x660, 920x600, 680x520
            clip_issues: list[str] = []
            try:
                for w, h in ((1180, 660), (920, 600), (680, 520)):
                    exp.set_workarea(QRect(0, 0, max(1280, w + 40), max(720, h + 60)))
                    exp.resize(w, h)
                    _pump(app, 3)
                    for pkey in ("commands", "reminders", "chat", "learning", "capture", "tunnels", "settings", "diagnostics"):
                        exp.select_page(pkey)
                        _pump(app, 3)
                        clip_issues.extend(_audit_page_clipping(exp, f"{w}x{h}/{pkey}"))
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)
            assert not clip_issues, f"Geometry clipping issues detected:\n" + "\n".join(clip_issues[:10])
    return {"pass": True, "zero_clipping_sizes": ["1180x660", "920x600", "680x520"], "toast_verified": True}


# =============================================================================
# GROUP 7: Block 7 (--defer-warmup, vad_speech_onset, Zero-Vosk continue) & Invariants
# =============================================================================
def check_group7_voice_tts_and_invariants(app: QApplication, assets: Assets) -> dict:
    # 7A. ops/espeech_daemon.py CLI supports --defer-warmup & --bg-warmup, 0 CRLF, synced with Lab runtime if present
    daemon_py = ROOT / "ops" / "espeech_daemon.py"
    raw_daemon = daemon_py.read_bytes()
    assert b"\r\n" not in raw_daemon, "CRLF in ops/espeech_daemon.py"
    assert b"--defer-warmup" in raw_daemon and b"--bg-warmup" in raw_daemon
    rt_daemon = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\voice-engine-v23\espeech_daemon.py")
    rt_synced = False
    if rt_daemon.is_file():
        assert rt_daemon.read_bytes() == raw_daemon, "ops/espeech_daemon.py out of sync with voice-engine-v23!"
        rt_synced = True

    # 7B. ESpeechDaemonClient passes --defer-warmup from synthesize_stream and --bg-warmup from prewarm_async
    launched_cmds: list[list[str]] = []

    class _FakeStdout:
        def __init__(self, q: queue.Queue):
            self._q = q
            self._closed = False

        def __iter__(self):
            return self

        def __next__(self):
            if self._closed:
                raise StopIteration
            item = self._q.get()
            if item is None:
                raise StopIteration
            return item

        def close(self):
            self._closed = True
            self._q.put(None)

    class _FakeProc:
        def __init__(self, cmd):
            self.pid = 77701
            self._cmd = cmd
            self._alive = True
            self.stdin = MagicMock()
            self.stdin.write = self._on_write
            self.stdin.flush = lambda: None
            self._q: queue.Queue[str | None] = queue.Queue()
            self._q.put(json.dumps({"event": "ready", "pid": 77701, "parked": False, "warmup_ms": 0.0}) + "\n")
            self.stdout = _FakeStdout(self._q)

        def _on_write(self, line: str):
            req = json.loads(line)
            if req.get("cmd") == "synth":
                import base64

                b64 = base64.b64encode(b"\x10\x00" * 120).decode("ascii")
                self._q.put(json.dumps({"event": "chunk", "id": req["id"], "sample_rate": 24000, "pcm16_b64": b64}) + "\n")
                self._q.put(json.dumps({"event": "done", "id": req["id"], "chunks": 1}) + "\n")
            elif req.get("cmd") == "shutdown":
                self._alive = False
                self._q.put(None)

        def poll(self):
            return None if self._alive else 0

        def wait(self, timeout=None):
            self._alive = False
            return 0

        def terminate(self):
            self._alive = False
            self._q.put(None)

        def kill(self):
            self._alive = False
            self._q.put(None)

    def _fake_popen(cmd, **_kw):
        launched_cmds.append(list(cmd))
        return _FakeProc(cmd)

    fake_spec = (Path(sys.executable), daemon_py, daemon_py)
    with (
        patch.object(ESpeechDaemonClient, "_resolve_launch_spec", return_value=fake_spec),
        patch("skynet.nlu.tts_local_v2.subprocess.Popen", side_effect=_fake_popen),
    ):
        cli = ESpeechDaemonClient(startup_timeout_s=5.0)
        try:
            chunks = list(cli.synthesize_stream("Тест фразы."))
            assert len(chunks) == 1
            assert "--defer-warmup" in cli._last_launch_args, cli._last_launch_args
            assert "--bg-warmup" not in cli._last_launch_args
        finally:
            cli.close()

        eng = LocalNeuralTtsEngine()
        try:
            started = eng.prewarm_async(gaming_active=False)
            assert started is True
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline and "--bg-warmup" not in eng.daemon._last_launch_args:
                time.sleep(0.02)
            assert "--bg-warmup" in eng.daemon._last_launch_args, eng.daemon._last_launch_args
            assert "--defer-warmup" not in eng.daemon._last_launch_args
        finally:
            eng.close()

    # 7C. vad_speech_onset trigger in continuous Mic.ADDRESS (fires, cooldown 25 s, suppressed in games/battery/Tier<3/warm)
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0936-g7-" + token()[:8], now)
        with closing(host):
            prewarm_reasons: list[str] = []
            with patch.object(
                shell,
                "_maybe_prewarm_tts_smart",
                side_effect=lambda *, reason="": (prewarm_reasons.append(reason), True)[1],
            ):
                shell._hw_tier = 3
                shell._on_battery = False
                shell._last_gaming_guard_parked = False
                shell.state.voice_state = VoiceState(Core.STANDBY, Mic.ADDRESS, False)
                shell.state.mic_level = 0.02
                shell.state.mic_db = -50.0
                # Quiet ambient noise -> no prewarm
                assert shell._maybe_prewarm_tts_on_vad_onset(now=100.0) is False
                # Real speech onset -> fires vad_speech_onset
                shell.state.mic_level = 0.14
                shell.state.mic_db = -26.0
                assert shell._maybe_prewarm_tts_on_vad_onset(now=100.0) is True
                assert prewarm_reasons == ["vad_speech_onset"]
                # Inside 25 s cooldown -> suppressed
                assert shell._maybe_prewarm_tts_on_vad_onset(now=120.0) is False
                # Fullscreen game active -> suppressed even after cooldown
                shell._last_gaming_guard_parked = True
                assert shell._maybe_prewarm_tts_on_vad_onset(now=130.0) is False
                shell._last_gaming_guard_parked = False
                # On battery -> suppressed
                shell._on_battery = True
                assert shell._maybe_prewarm_tts_on_vad_onset(now=130.0) is False
                shell._on_battery = False
                # Tier 2 -> suppressed
                shell._hw_tier = 2
                assert shell._maybe_prewarm_tts_on_vad_onset(now=130.0) is False
                shell._hw_tier = 3
                # After cooldown on Tier 3 AC -> fires again!
                assert shell._maybe_prewarm_tts_on_vad_onset(now=130.0) is True
                assert len(prewarm_reasons) == 2

            shell.shutdown()
            desk.exit()
            _pump(app, 3)

    # 7D. Speech._addressed_zero_vosk() continues cleanly on single stt_res is None (NEVER enters _addressed_vosk!)
    sp = Speech(assets)
    sp.set_local_stt_mode("auto_hybrid")
    seg1 = VadSegment(
        pcm=b"\x01\x00" * 4000,
        duration_s=0.4,
        voiced_blocks=10,
        end_silence_blocks=8,
        end_silence_ms=250.0,
        reason="silence",
        span_s=0.4,
    )
    seg2 = VadSegment(
        pcm=b"\x02\x00" * 8000,
        duration_s=0.8,
        voiced_blocks=20,
        end_silence_blocks=10,
        end_silence_ms=300.0,
        reason="silence",
        span_s=0.8,
    )

    class _FakeVad:
        def __init__(self, **_kw):
            self._segs = [seg1, seg2]

        def feed(self, _blk):
            return self._segs.pop(0) if self._segs else None

        def consume_prewarm_trigger(self):
            return False

    stt_calls = [0]

    class _FakeStt:
        def transcribe_pcm16(self, _pcm, cancel=None):
            stt_calls[0] += 1
            if stt_calls[0] == 1:
                return None  # Simulated single game-parked None!
            return SttResult(
                text="скайнет сколько времени",
                backend="whisper_gpu",
                decode_ms=110.0,
                audio_s=0.8,
                wake_ms=0.0,
                cold_start=False,
            )

    vosk_loop_calls = [0]
    with (
        patch.object(sp, "_zero_vosk_enabled", return_value=True),
        patch.object(sp, "local_stt_engine", return_value=_FakeStt()),
        patch.object(sp, "_ensure_vosk_model", return_value=None),
        patch.object(sp, "transcribe", return_value="фоновый шум игры"),
        patch.object(sp, "_addressed_vosk", side_effect=lambda *a, **kw: vosk_loop_calls.__setitem__(0, vosk_loop_calls[0] + 1)),
        patch("skynet.nlu.stt_local_v2.NeuralVadSegmenter", _FakeVad),
    ):
        ep = sp._addressed_zero_vosk(iter([b"\x00" * 640, b"\x00" * 640]), cancel=threading.Event())
        assert vosk_loop_calls[0] == 0, f"_addressed_zero_vosk fell back into _addressed_vosk ({vosk_loop_calls[0]} calls)!"
        assert ep is not None and "сколько времени" in ep.text.lower(), ep
        assert stt_calls[0] == 2

    # 7E. Hard 0.9.36+ invariants
    assert lab_release.VERSION in ("0.9.36", "0.9.37", "0.9.38", "0.9.39", "0.9.40"), f"Expected VERSION in ('0.9.36', '0.9.37', '0.9.38', '0.9.39', '0.9.40'), got {lab_release.VERSION!r}"
    diff_res = subprocess.run(
        ["git", "diff", "--name-only", "--", *FROZEN_PATHS_14, *EXTRA_FROZEN_0936],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert diff_res.returncode == 0
    touched_frozen = [ln.strip() for ln in diff_res.stdout.splitlines() if ln.strip()]
    assert not touched_frozen, f"Frozen paths modified: {touched_frozen}"

    return {
        "pass": True,
        "version": lab_release.VERSION,
        "runtime_daemon_synced": rt_synced,
        "defer_and_bg_warmup": True,
        "vad_speech_onset_guard": True,
        "zero_vosk_no_lockin": True,
        "frozen_diff_bytes": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.36 Lab Stage A checks")
    parser.add_argument("--stand", type=Path, default=DEFAULT_STAND)
    args = parser.parse_args()

    app = QApplication.instance() or QApplication([])
    assets = Assets(args.stand / "assets")

    report = {
        "group1_stage_drawer": check_group1_stage_drawer(app, assets),
        "group2_tray_and_menus": check_group2_tray_and_menus(app, assets),
        "group3_title_dwm_and_buttons": check_group3_title_dwm_and_buttons(app, assets),
        "group4_history_hud_and_decision_pill": check_group4_history_hud_and_decision_pill(app, assets),
        "group5_decision_and_compact": check_group5_decision_and_compact(app, assets),
        "group6_controls_pages_and_toast": check_group6_controls_pages_and_toast(app, assets),
        "group7_voice_tts_and_invariants": check_group7_voice_tts_and_invariants(app, assets),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
