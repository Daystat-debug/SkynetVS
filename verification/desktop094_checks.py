"""Desktop 0.9.4 (UI 3.0 «Сцена Ядра / Core Stage» & Transparent 3D Companion) verification suite.

Covers all 5 mandatory groups directly (no `-c` wrapper required; adds `<stand>/deps` internally):
1. CompactCompanion without dark square:
   - Qt.WA_TranslucentBackground == True, autoFillBackground() == False.
   - Collapsed 74x74 sphere hosts 68x68 Orb; rendered ARGB32_Premultiplied pixels in all 4 corners
     (2, 2), (71, 2), (2, 71), (71, 71) have alpha == 0 (even during bright Core.SPEAKING);
     center (37, 37) has alpha > 0.
   - Expanded 324px companion card has alpha == 0 outside rounded 16px corners (1, 1) and
     opaque card interior (alpha > 200).
   - Preserves drag + compact_pos, click-to-open card, build_context_menu(), and approve_blocked_in_compact.
2. Core Stage («Сцена Ядра») and single-Orb reparenting:
   - On "commands": no visible left sidebar, section_nav_bar/header_orb_slot hidden;
     single Orb mounted in stage_orb_slot at 270x270 on 1280x720 (hero/large.frag)
     and 168x168 on 1280x552 (hero/large.frag); inp_panel sits below stage_orb_slot
     (inp_panel.geometry().top() > stage_orb_slot.geometry().bottom()).
   - On select_page("settings"): Orb moves to header_orb_slot (44x44), section_nav_bar shown.
   - On return to "commands": Orb moves back to stage_orb_slot (270x270).
   - On collapse to CompactCompanion: Orb moves to compact.orb_slot (68x68).
   - Strictly ONE Orb widget instance exists across all transitions.
3. Live Orb pulsation from Svetlana's voice (Desktop.speech_level()) + R40 gate:
   - Streaming Svetlana Edge TTS (real msacm32.dll + in-memory RawOutputStream double) during
     Core.SPEAKING + Mic.OFF produces shell.state.speech_level > 0, shell.orb.motion.level > 0,
     shell.orb.motion.skynetAmp > 0, while shell.state.mic_level == 0.0,
     shell.expanded.mic_meter.active is False, and desk.mic_level() == (0.0, -60.0) (R40).
   - After speech finishes, speech_level resets to 0.0 and orb.motion.level resets to None.
   - Active mic (Mic.COMMAND) drives both orb.motion.level and MicLevelMeter.
4. Slide-out StageDrawer («☰ История и таймер») and live stage_timer_pill:
   - Click btn_drawer opens StageDrawer; preset [5 мин] starts real durable timer in Host;
     stage_timer_pill lights up under 3D Orb with live countdown and ticks down on clock advance;
     upcoming reminders & session history populate cleanly; [Сбросить] cancels timer;
     second click / ✕ hides StageDrawer; history ↺ populates cmd_input safely.
5. Geometry & DPI 100% / 125% on 1280x720 and 1280x552 + PNG screenshots:
   - 0 truncated or clipped controls on Core Stage, open StageDrawer, all 6 secondary sections,
     and CompactCompanion (sphere + card) at 100% and 125% DPI.
   - On 1280x552: expanded.height() <= 502 and minimumSizeHint().height() <= 494.
   - 0 forbidden technical strings in visible Core Stage / StageDrawer / Compact widgets.
   - Optional --screenshots <dir> writes Core Stage, StageDrawer, transparent 74x74 sphere,
     secondary section, and transparent compact card PNGs.

Strictly isolated on D:/SkynetVS-Lab: 0 modals, 0 network calls, 0 physical devices, 0 owner profile access.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack, closing, contextmanager, nullcontext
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

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _bootstrap_stand_deps(argv: list[str]) -> None:
    """Insert `<stand>/deps` and lab site-packages onto sys.path before importing PySide6/third-party deps."""
    candidates: list[Path] = []
    for i, arg in enumerate(argv[1:], start=1):
        if arg == "--stand" and i + 1 < len(argv):
            candidates.append(Path(argv[i + 1]))
        elif arg.startswith("--stand="):
            candidates.append(Path(arg.split("=", 1)[1]))
        elif not arg.startswith("-") and i == 1:
            candidates.append(Path(arg))
    extra_dirs: list[Path] = [cand / "deps" for cand in candidates]
    extra_dirs.extend([
        Path("D:/SkynetVS-Lab/B16-afe96736/deps"),
        Path("D:/SkynetVS-Lab/desktop-089/env/Lib/site-packages"),
    ])
    for dep_dir in extra_dirs:
        try:
            if dep_dir.is_dir():
                s = str(dep_dir)
                if s not in sys.path:
                    sys.path.insert(0, s)
        except OSError:
            pass


_bootstrap_stand_deps(sys.argv)

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
)

from skynet import background as skynet_bg
from skynet import lab_release
from skynet import profile as skynet_profile
from skynet.assets import Assets
from skynet.clockwork import Reader as TimerReader
from skynet.desk import Desktop, settings
from skynet.host import Host
from skynet.indication import Core, Mic, VoiceState
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check, token
from skynet.ui.compact import ORB_COLLAPSED_SIDE
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.icons import SUPPORTED_ICONS, make_icon, make_pixmap
from skynet.ui.orb import Orb
from skynet.ui.pages import APP_VERSION
from skynet.ui.service import VoiceSourceAdapter
from skynet.ui.state import PendingDecision, QuickAction, SurfaceMode

ZONE = timezone(timedelta(hours=3))
START_CLOCK = int(datetime(2026, 12, 18, 12, 0, tzinfo=ZONE).timestamp())
FORBIDDEN_TECH_STRINGS = ("Host/A2", "CREATE_REMINDER", "CANCEL_REMINDER", "CLOSE_APP", "R40")
FORBIDDEN_COLOR_EMOJI = ("🎤", "🎙", "⌨", "⏱", "⏹", "🔇", "🔊", "🔉", "👋", "🌤", "📋")
ALL_PAGES = ("commands", "reminders", "chat", "learning", "capture", "settings", "diagnostics")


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


def _enter(app: QApplication, widget, text: str) -> None:
    widget.setFocus()
    widget.setText(text)
    widget.textEdited.emit(text)
    QTest.keyClick(widget, Qt.Key_Return)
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

    def start(self) -> None:
        self._sink.setdefault("events", []).append("start")

    def write(self, chunk) -> None:
        raw = bytes(chunk)
        self._sink.setdefault("chunks", []).append(raw)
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
        tempfile.TemporaryDirectory(prefix="d094-check-", dir=stand) as td,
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


def _make_desktop(app: QApplication, assets: Assets, name: str, now_box: list[int]):
    port = Windows(assets, Understanding(), {})
    host = Host(name, True, platform=port, clock=lambda: now_box[0])
    port.options.update(settings(host.profile.path / "settings.json", ergonomic=False))
    desk = Desktop(Console(host), smoke=True)
    desk.poller.stop()
    return host, desk


def _open_modern(app: QApplication, desk: Desktop, *, workarea: QRect = QRect(0, 0, 1280, 720)) -> ProductionDesktopShell:
    ok = desk.open_modern_ui(orb_backend="cpu", animated=False)
    assert ok is True and desk.modern_active is True
    shell = desk.modern_shell
    assert shell is not None
    shell.stop_polling()
    shell.set_workarea(workarea)
    _pump(app)
    return shell


def _render_transparent_argb32(widget) -> QImage:
    """Render widget onto a freshly cleared transparent ARGB32_Premultiplied QImage."""
    img = QImage(widget.width(), widget.height(), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    widget.render(img)
    return img


# =============================================================================
# GROUP 1: Transparent Floating CompactCompanion (0 Dark Square)
# =============================================================================
def check_group1_transparent_compact_companion(
    app: QApplication, assets: Assets, modal_guard: _ModalGuard
) -> dict:
    assert tuple(int(p) for p in lab_release.VERSION.split(".")) >= (0, 9, 4), (
        f"Expected VERSION >= 0.9.4, got {lab_release.VERSION}"
    )
    assert lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}"

    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "d094-g1-" + token()[:8], now)
    cfg_path = host.profile.path / "settings.json"
    with closing(host):
        shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
        comp = shell.compact

        # Verify translucent background attributes
        assert comp.testAttribute(Qt.WA_TranslucentBackground) is True, "CompactCompanion must enable WA_TranslucentBackground!"
        assert comp.autoFillBackground() is False, "CompactCompanion must disable autoFillBackground!"
        assert comp.testAttribute(Qt.WA_ShowWithoutActivating) is True

        # Switch to collapsed 74x74 floating sphere
        shell.return_to_compact(collapse_to_orb=True)
        _pump(app, 5)
        assert comp._collapsed is True
        assert comp.width() == ORB_COLLAPSED_SIDE and comp.height() == ORB_COLLAPSED_SIDE
        assert shell.orb.parent() is comp.orb_slot
        assert shell.orb.width() == 68 and shell.orb.height() == 68, (
            f"Expected 68x68 orb inside 74x74 sphere, got {shell.orb.width()}x{shell.orb.height()}"
        )

        # Render collapsed sphere in IDLE and inspect alpha at 4 corners + center
        img_idle = _render_transparent_argb32(comp)
        corner_coords = ((2, 2), (71, 2), (2, 71), (71, 71))
        idle_corner_alphas = [QColor.fromRgba(img_idle.pixel(x, y)).alpha() for x, y in corner_coords]
        idle_center_alpha = QColor.fromRgba(img_idle.pixel(37, 37)).alpha()
        assert all(a == 0 for a in idle_corner_alphas), f"Dark square detected in IDLE corners: {idle_corner_alphas}"
        assert idle_center_alpha > 0, f"Sphere center alpha must be > 0, got {idle_center_alpha}"

        # Also check bright Core.SPEAKING state — corners MUST stay alpha == 0!
        shell.state.voice_state = VoiceState(Core.SPEAKING, Mic.OFF, False)
        shell._apply_all()
        _pump(app, 4)
        img_speak = _render_transparent_argb32(comp)
        speak_corner_alphas = [QColor.fromRgba(img_speak.pixel(x, y)).alpha() for x, y in corner_coords]
        assert all(a == 0 for a in speak_corner_alphas), f"Corners leaked alpha during SPEAKING: {speak_corner_alphas}"
        shell.state.voice_state = VoiceState(Core.IDLE, Mic.OFF, False)
        shell._apply_all()
        _pump(app, 3)

        # Verify drag + compact_pos persistence still works cleanly
        start_pt = comp.pos()
        target_x = 260 if start_pt.x() != 260 else 320
        target_y = 190 if start_pt.y() != 190 else 230
        local_pt = QPointF(37.0, 37.0)
        g_start = QPointF(start_pt.x() + 37.0, start_pt.y() + 37.0)
        g_end = QPointF(g_start.x() + (target_x - start_pt.x()), g_start.y() + (target_y - start_pt.y()))
        comp.mousePressEvent(QMouseEvent(QEvent.MouseButtonPress, local_pt, g_start, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
        comp.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, local_pt, g_end, Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
        comp.mouseReleaseEvent(QMouseEvent(QEvent.MouseButtonRelease, local_pt, g_end, Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
        _pump(app)
        assert [comp.x(), comp.y()] == [target_x, target_y]
        assert json.loads(cfg_path.read_bytes())["user_prefs"]["compact_pos"] == [target_x, target_y]

        # Click sphere (no drag) -> opens expanded 324px companion card
        g_click = QPointF(comp.x() + 37.0, comp.y() + 37.0)
        comp.mousePressEvent(QMouseEvent(QEvent.MouseButtonPress, local_pt, g_click, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
        comp.mouseReleaseEvent(QMouseEvent(QEvent.MouseButtonRelease, local_pt, g_click, Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
        _pump(app, 4)
        assert comp._collapsed is False and comp.width() == 324

        # Render expanded rounded card: outer corner (1, 1) alpha == 0, interior alpha > 200
        img_card = _render_transparent_argb32(comp)
        cw, ch = img_card.width(), img_card.height()
        card_outer_alphas = [
            QColor.fromRgba(img_card.pixel(x, y)).alpha()
            for x, y in ((1, 1), (cw - 2, 1), (1, ch - 2), (cw - 2, ch - 2))
        ]
        card_body_alpha = QColor.fromRgba(img_card.pixel(cw // 2, 24)).alpha()
        assert all(a == 0 for a in card_outer_alphas), f"Expanded card outer corners not transparent: {card_outer_alphas}"
        assert card_body_alpha > 200, f"Expanded card interior expected opaque > 200, got {card_body_alpha}"

        # Verify context menu builds cleanly & approve_blocked_in_compact guard still works on long target
        menu = comp.build_context_menu()
        try:
            assert len(menu.actions()) >= 6
        finally:
            menu.deleteLater()

        long_target = "Очень длинный заголовок окна " + ("Блокнот-документ-отчёт-финал " * 14) + "КОНЕЦ_ЦЕЛИ_094"
        shell.inject_pending_decision(
            PendingDecision(
                nonce="long-target-nonce-094",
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
        _pump(app, 4)
        assert comp.approve_blocked_in_compact is True, "Long target must block Approve in compact card!"
        assert not comp.btn_approve.isEnabled() and comp.btn_reject.isEnabled()

        desk.exit()
        _pump(app)

    modal_guard.assert_zero("group1")
    return {
        "pass": True,
        "wa_translucent_background": True,
        "collapsed_orb_size": [68, 68],
        "idle_corner_alphas": idle_corner_alphas,
        "idle_center_alpha": idle_center_alpha,
        "speaking_corner_alphas": speak_corner_alphas,
        "expanded_card_outer_corner_alphas": card_outer_alphas,
        "expanded_card_body_alpha": card_body_alpha,
        "drag_click_menu_long_target_guard": True,
    }


# =============================================================================
# GROUP 2: Core Stage («Сцена Ядра») & Single-Orb Reparenting
# =============================================================================
def check_group2_core_stage_and_single_orb(
    app: QApplication, assets: Assets, modal_guard: _ModalGuard
) -> dict:
    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "d094-g2-" + token()[:8], now)
    with closing(host):
        shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
        exp = shell.expanded
        comp = shell.compact
        orb_id = id(shell.orb)

        def _count_orbs() -> int:
            found = {id(w) for w in exp.findChildren(Orb)} | {id(w) for w in comp.findChildren(Orb)}
            assert found == {orb_id}, f"Expected strictly 1 Orb instance ({orb_id}), found {found}"
            return len(found)

        # 2A. Core Stage on 1280x720: no sidebar, 270x270 hero Orb in stage_orb_slot, inp_panel below
        assert getattr(exp, "sidebar", None) is None or not exp.sidebar.isVisible()
        assert not exp.section_nav_bar.isVisible()
        assert not exp.header_orb_slot.isVisible()
        assert exp.stage_orb_slot.isVisible()
        assert shell.orb.parent() is exp.stage_orb_slot
        assert shell.orb.width() == 270 and shell.orb.height() == 270
        assert exp.inp_panel.geometry().top() > exp.stage_orb_slot.geometry().bottom(), (
            f"inp_panel top={exp.inp_panel.geometry().top()} must be > stage_orb_slot bottom={exp.stage_orb_slot.geometry().bottom()}"
        )
        # Verify monochrome vector icons module & embedded btn_spoken_mode inside bottom capsule!
        for kind in SUPPORTED_ICONS:
            pm = make_pixmap(kind, 16, "#9ef5e6")
            assert not pm.isNull() and pm.devicePixelRatio() == 2.0
            ic = make_icon(kind, 16, "#9ef5e6")
            assert not ic.isNull()
        assert exp.btn_spoken_mode.parent() is exp.inp_panel, "btn_spoken_mode must be embedded inside inp_panel!"
        assert not exp.btn_ptt.icon().isNull() and exp.btn_ptt.text() == ""
        assert not exp.btn_spoken_mode.icon().isNull() and exp.btn_spoken_mode.text() == ""
        assert not exp.btn_send.icon().isNull() and exp.btn_send.text() == ""
        assert not exp.btn_drawer.icon().isNull() and exp.btn_drawer.text() == ""
        assert not exp.btn_sections.icon().isNull() and exp.btn_sections.text() == ""
        assert not exp.btn_to_compact.icon().isNull() and exp.btn_to_compact.text() == ""
        # Minimalist header at rest (Mic.OFF): mic_pill & mic_meter hidden; visible on Mic.COMMAND!
        assert not exp.mic_pill.isVisible(), "mic_pill must be hidden at rest (Mic.OFF)!"
        assert not exp.mic_meter.isVisible(), "mic_meter must be hidden at rest (Mic.OFF)!"
        assert not exp.voice_sub.isVisible(), "voice_sub must be hidden in calm idle!"
        shell.state.voice_state = VoiceState(Core.RECEIVING, Mic.COMMAND, False)
        shell._apply_all()
        _pump(app, 2)
        assert exp.mic_pill.isVisible() and exp.mic_meter.isVisible(), "mic_pill & mic_meter must show on Mic.COMMAND!"
        assert exp.voice_sub.isVisible() and "Слушаю" in exp.voice_sub.text()
        shell.state.voice_state = VoiceState(Core.IDLE, Mic.OFF, False)
        shell._apply_all()
        _pump(app, 2)
        assert not exp.mic_pill.isVisible() and not exp.mic_meter.isVisible()
        # Verify hero=True uses large.frag (draw called with large=True) on 270x270!
        large_flags_270: list[bool] = []
        orig_draw = shell.orb.volume.draw

        def _spy_draw(px, large, values):
            large_flags_270.append(bool(large))
            return orig_draw(px, large, values)

        with patch.object(shell.orb.volume, "draw", side_effect=_spy_draw):
            shell.orb.texture = None
            _render_transparent_argb32(shell.orb)
        assert large_flags_270 == [True], f"270x270 must render large.frag (hero=True), got {large_flags_270}"
        assert _count_orbs() == 1

        # 2B. Core Stage on short 1280x552: 168x168 hero Orb (also large.frag!), inp_panel below
        shell.set_workarea(QRect(0, 0, 1280, 552))
        _pump(app, 4)
        assert shell.orb.parent() is exp.stage_orb_slot
        assert shell.orb.width() == 168 and shell.orb.height() == 168
        assert exp.inp_panel.geometry().top() > exp.stage_orb_slot.geometry().bottom()
        large_flags_168: list[bool] = []
        with patch.object(shell.orb.volume, "draw", side_effect=lambda px, lg, vals: (large_flags_168.append(bool(lg)), orig_draw(px, lg, vals))[1]):
            shell.orb.texture = None
            _render_transparent_argb32(shell.orb)
        assert large_flags_168 == [True], f"168x168 must render large.frag (hero=True), got {large_flags_168}"
        assert _count_orbs() == 1

        # Restore 1280x720 workarea
        shell.set_workarea(QRect(0, 0, 1280, 720))
        _pump(app, 4)
        assert shell.orb.width() == 270 and shell.orb.height() == 270

        # 2C. Switch to secondary section via select_page("settings") -> Orb moves to header_orb_slot (44x44)
        exp.select_page("settings")
        _pump(app, 4)
        assert exp.section_nav_bar.isVisible()
        assert exp.header_orb_slot.isVisible()
        assert shell.orb.parent() is exp.header_orb_slot
        assert shell.orb.width() == 44 and shell.orb.height() == 44
        assert _count_orbs() == 1

        # 2D. Return to Core Stage via "← На сцену Ядра" -> Orb returns to stage_orb_slot (270x270)
        _click(app, exp.btn_back_to_stage)
        assert exp.current_page == "commands"
        assert not exp.section_nav_bar.isVisible()
        assert not exp.header_orb_slot.isVisible()
        assert shell.orb.parent() is exp.stage_orb_slot
        assert shell.orb.width() == 270 and shell.orb.height() == 270
        assert _count_orbs() == 1

        # Verify btn_settings opens settings and btn_sections opens SectionsPopover (6 working tiles, zero settings duplicate)
        _click(app, exp.btn_sections)
        assert exp.current_page == "commands"
        assert exp.sections_popover is not None and exp.sections_popover.isVisible()
        assert "settings" not in exp.sections_popover.tiles and len(exp.sections_popover.tiles) == 6
        _click(app, exp.sections_popover.tiles["reminders"])
        assert exp.current_page == "reminders"
        assert shell.orb.parent() is exp.header_orb_slot and shell.orb.width() == 44
        _click(app, exp.btn_settings)
        assert exp.current_page == "settings"
        assert shell.orb.parent() is exp.header_orb_slot and shell.orb.width() == 44
        _click(app, exp.btn_back_to_stage)
        assert exp.current_page == "commands" and shell.orb.width() == 270

        # 2E. Collapse to floating sphere -> Orb moves to compact.orb_slot (68x68)
        _click(app, exp.btn_to_compact)
        assert shell.state.surface == SurfaceMode.COMPACT
        assert shell.orb.parent() is comp.orb_slot
        assert shell.orb.width() == 68 and shell.orb.height() == 68
        assert _count_orbs() == 1

        desk.exit()
        _pump(app)

    modal_guard.assert_zero("group2")
    return {
        "pass": True,
        "sidebar_hidden_on_stage": True,
        "stage_orb_720": [270, 270],
        "stage_orb_552": [168, 168],
        "hero_large_frag_both": True,
        "secondary_header_orb": [44, 44],
        "compact_orb": [68, 68],
        "single_orb_instance_preserved": True,
    }


# =============================================================================
# GROUP 3: Live Orb Pulsation from Svetlana's Voice + Strict R40 Gate
# =============================================================================
def check_group3_live_speech_pulsation_and_r40(
    app: QApplication, assets: Assets, modal_guard: _ModalGuard
) -> dict:
    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "d094-g3-" + token()[:8], now)
    frame = _make_mp3_frame_24k_mono(gain=200)

    with closing(host):
        shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))

        # 3A. Streaming Svetlana (Core.SPEAKING, Mic.OFF) -> Orb pulses with speech_level, R40 mic stays 0!
        in_write = threading.Event()
        release_write = threading.Event()
        sink: dict = {}

        class _LiveEdgeComm:
            def __init__(self, text, **kwargs):
                pass

            async def stream(self):
                yield {"type": "audio", "data": frame * 6}

        def _on_write(_raw: bytes) -> None:
            if not in_write.is_set():
                in_write.set()
                release_write.wait(4.0)

        fake_sd = SimpleNamespace(
            RawOutputStream=lambda **kw: _TrackingRawOutputStream(sink=sink, on_write=_on_write, **kw)
        )
        desk.options["voice"] = "edge"
        desk.options["local_neural_tts"] = False
        desk.options["gain"] = 85
        desk.set_spoken_mode("always")

        with patch.dict(
            sys.modules,
            {"edge_tts": SimpleNamespace(Communicate=_LiveEdgeComm), "sounddevice": fake_sd},
        ):
            desk.say("Проверка живой пульсации 3D-Ядра от голоса Светланы.")
            _wait_until(app, in_write.is_set, label="svetlana streaming in write")

            # Poll VoiceSourceAdapter wired to real Desktop.speech_level() & Desktop.mic_level()
            shell.poll_voice(force=True)
            _pump(app, 2)

            vs = desk.voice_state()
            assert vs.core == Core.SPEAKING and vs.mic == Mic.OFF, f"Unexpected VoiceState: {vs}"
            assert shell.state.speech_level > 0.0 and shell.state.speech_db > -60.0, (
                f"Expected live speech_level > 0, got {(shell.state.speech_level, shell.state.speech_db)}"
            )
            expected_orb_lvl = min(1.0, shell.state.speech_level * 1.25)
            assert shell.orb.motion.level is not None and abs(shell.orb.motion.level - expected_orb_lvl) < 1e-4, (
                f"Expected orb.motion.level={expected_orb_lvl}, got {shell.orb.motion.level}"
            )
            assert shell.orb.motion.skynetAmp > 0.0, f"Expected skynetAmp > 0, got {shell.orb.motion.skynetAmp}"

            # R40 strict mic isolation check!
            assert shell.state.mic_level == 0.0 and shell.state.mic_db == -60.0
            assert shell.expanded.mic_meter.active is False and shell.expanded.mic_meter.level == 0.0
            assert shell.compact.mic_meter.active is False
            assert desk.mic_level() == (0.0, -60.0), f"R40 violation: desk.mic_level()={desk.mic_level()}"

            live_snapshot = {
                "speech_level": round(shell.state.speech_level, 4),
                "speech_db": round(shell.state.speech_db, 2),
                "orb_level": round(shell.orb.motion.level, 4),
                "skynet_amp": round(shell.orb.motion.skynetAmp, 4),
            }

            release_write.set()
            _wait_until(app, lambda: desk.worker is None, label="svetlana speaking finished")

        shell.poll_voice(force=True)
        assert shell.state.speech_level == 0.0 and shell.state.speech_db == -60.0
        assert shell.orb.motion.level is None
        assert shell.expanded.mic_meter.active is False

        # 3B. Synthetic adapter without speech_level_fn stays None during Core.SPEAKING, active mic drives Orb + meter
        syn_vs = [VoiceState(Core.SPEAKING, Mic.OFF, False)]
        syn_mic = [(0.62, -18.0)]
        shell.voice = VoiceSourceAdapter(
            snapshot_fn=lambda: syn_vs[0],
            voice_allowed_fn=lambda: True,
            level_fn=lambda: syn_mic[0],
            speech_level_fn=None,
        )
        shell.poll_voice(force=True)
        assert shell.orb.motion.level is None and shell.state.mic_level == 0.0 and not shell.expanded.mic_meter.active

        syn_vs[0] = VoiceState(Core.RECEIVING, Mic.COMMAND, False)
        shell.poll_voice(force=True)
        assert abs(shell.state.mic_level - 0.62) < 1e-4
        assert shell.orb.motion.level is not None and abs(shell.orb.motion.level - 0.62) < 1e-4
        assert shell.expanded.mic_meter.active is True and abs(shell.expanded.mic_meter.level - 0.62) < 1e-4

        desk.exit()
        _pump(app)

    modal_guard.assert_zero("group3")
    return {
        "pass": True,
        "svetlana_live_pulsation": live_snapshot,
        "r40_mic_zero_during_speaking": True,
        "post_speech_reset_zero": True,
        "mic_command_pulsation_ok": True,
    }


# =============================================================================
# GROUP 4: Slide-out StageDrawer («☰ История и таймер») & Live stage_timer_pill
# =============================================================================
def check_group4_stage_drawer_and_timer_pill(
    app: QApplication, assets: Assets, modal_guard: _ModalGuard
) -> dict:
    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "d094-g4-" + token()[:8], now)
    with closing(host), patch.object(desk.speech, "speak", return_value=True):
        shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
        exp = shell.expanded

        assert not exp.drawer.isVisible()
        assert not exp.stage_timer_pill.isVisible()

        # Run a command first so session history has an entry
        _enter(app, exp.cmd_input, "привет")
        assert len(shell.state.journal) == 1

        # Open StageDrawer via btn_drawer
        _click(app, exp.btn_drawer)
        assert exp.drawer.isVisible() and exp.btn_drawer.isChecked()
        assert len(exp.drawer.history_items) == 1

        # Click [5 мин] preset inside StageDrawer -> real Host timer starts + stage_timer_pill lights up!
        _click(app, exp.drawer.timer_preset_buttons[5])
        snap = TimerReader(host.profile).read()
        assert snap.active(now[0]) and snap.deadline == now[0] + 5 * 60
        assert exp.stage_timer_pill.isVisible(), "stage_timer_pill did not appear under 3D Orb!"
        assert "05:00" in exp.stage_timer_pill.text(), f"Unexpected pill text: {exp.stage_timer_pill.text()!r}"
        assert "05:00" in exp.drawer.timer_display.text()
        assert exp.drawer.btn_reset_timer.isEnabled()

        # Advance clock by 2 seconds -> live countdown updates to 04:58!
        now[0] += 2
        shell._tick_stage_live()
        _pump(app)
        assert "04:58" in exp.stage_timer_pill.text(), f"Expected 04:58 tick, got {exp.stage_timer_pill.text()!r}"
        assert "04:58" in exp.drawer.timer_display.text()

        # Add a reminder -> upcoming reminders block inside StageDrawer shows it!
        _enter(app, exp.cmd_input, "напомни через 15 минут проверить UI 3.0")
        assert len(exp.drawer.reminder_items) == 1

        # Spotlight single-reply invariant: >=3 entries in journal, STRICTLY 1 visible FeedCard on Core Stage,
        # while StageDrawer shows all >=3 entries in Session History!
        assert len(shell.state.journal) >= 3
        visible_cards = [c for c in exp.feed_cards if c.isVisible()]
        assert len(visible_cards) == 1 and exp.feed_cards[0].isVisible(), (
            f"Spotlight must display strictly 1 visible FeedCard, got {len(visible_cards)}/{len(exp.feed_cards)}"
        )
        assert len(exp.drawer.history_items) >= 3, (
            f"StageDrawer must show all >=3 session history entries, got {len(exp.drawer.history_items)}"
        )
        # Zero color Windows emoji anywhere in visible Core Stage or open StageDrawer texts!
        stage_and_drawer_texts = _collect_visible_texts(exp)
        for emo in FORBIDDEN_COLOR_EMOJI:
            emo_hits = [t for t in stage_and_drawer_texts if emo in t]
            assert not emo_hits, f"Color emoji {emo!r} leaked in Core Stage / StageDrawer: {emo_hits}"

        # Reset timer inside StageDrawer -> timer cancelled, stage_timer_pill hides
        _click(app, exp.drawer.btn_reset_timer)
        assert not TimerReader(host.profile).read().active(now[0])
        assert not exp.stage_timer_pill.isVisible()
        assert "Таймер не запущен" in exp.drawer.timer_display.text()

        # Toggle drawer closed via second click on btn_drawer
        _click(app, exp.btn_drawer)
        assert not exp.drawer.isVisible() and not exp.btn_drawer.isChecked()

        # Reopen and close via drawer ✕ button
        _click(app, exp.btn_drawer)
        assert exp.drawer.isVisible()
        _click(app, exp.drawer.btn_close)
        assert not exp.drawer.isVisible() and not exp.btn_drawer.isChecked()

        # Reopen and click history ↺ button -> inserts command into cmd_input cleanly without executing
        _click(app, exp.btn_drawer)
        assert len(exp.drawer.history_items) >= 3
        repeat_btn = exp.drawer.history_items[-1].findChild(QPushButton, "IconBtn")
        assert repeat_btn is not None
        journal_before = len(shell.state.journal)
        _click(app, repeat_btn)
        assert not exp.drawer.isVisible()
        assert exp.cmd_input.text() == "привет"
        assert len(shell.state.journal) == journal_before

        # Clicking "Все напоминания →" navigates to "reminders" and closes drawer
        _click(app, exp.btn_drawer)
        _click(app, exp.drawer.btn_all_reminders)
        assert exp.current_page == "reminders" and not exp.drawer.isVisible()

        desk.exit()
        _pump(app)

    modal_guard.assert_zero("group4")
    return {
        "pass": True,
        "drawer_open_close_ok": True,
        "preset_5m_started_host_timer": True,
        "live_stage_timer_pill_ticked": ["05:00", "04:58"],
        "upcoming_reminders_shown": 1,
        "history_insert_safe": True,
    }


# =============================================================================
# GROUP 5: Geometry & DPI 100% / 125% Audit (1280x720 & 1280x552) + Screenshots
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


def _enclosing_scroll_area(widget, stop_at):
    p = widget.parentWidget()
    while p is not None and p is not stop_at:
        if isinstance(p, QAbstractScrollArea):
            return p
        p = p.parentWidget()
    return None


def _audit_visible_controls(root_widget, label: str) -> list[str]:
    issues: list[str] = []
    seen_ids: set[int] = set()
    for cls in (QPushButton, QLineEdit, QComboBox, QCheckBox, QSpinBox):
        for w in root_widget.findChildren(cls):
            if id(w) in seen_ids or not w.isVisible():
                continue
            seen_ids.add(id(w))
            parent = w.parentWidget()
            if isinstance(parent, (QSpinBox, QComboBox, QLineEdit)):
                continue
            rw, rh = w.width(), w.height()
            sh = w.sizeHint()
            if isinstance(w, QPushButton):
                min_w = min(sh.width(), 24) if sh.width() > 0 else 24
                min_h = max(18, sh.height() - 2) if sh.height() > 0 else 20
            elif isinstance(w, QCheckBox):
                min_w = min(sh.width(), 20) if sh.width() > 0 else 20
                min_h = max(14, sh.height() - 1) if sh.height() > 0 else 14
            else:
                min_w = min(sh.width(), 24) if sh.width() > 0 else 24
                min_h = max(18, sh.height() - 2) if sh.height() > 0 else 20
            name = w.objectName() or (w.text()[:24] if hasattr(w, "text") else type(w).__name__)
            if rw < min_w or rh < min_h:
                issues.append(
                    f"{label}: truncated {type(w).__name__}({name!r}) size={rw}x{rh} hint={sh.width()}x{sh.height()}"
                )
                continue

            scroll_area = _enclosing_scroll_area(w, root_widget)
            if scroll_area is not None:
                vp = scroll_area.viewport()
                if vp is not None and vp.width() > 0:
                    tl = w.mapTo(vp, QPoint(0, 0))
                    br = w.mapTo(vp, QPoint(rw - 1, rh - 1))
                    if tl.x() < -3 or br.x() > vp.width() + 3:
                        issues.append(
                            f"{label}: horizontal clip {type(w).__name__}({name!r}) "
                            f"x=[{tl.x()}..{br.x()}] vs vp_w={vp.width()}"
                        )
            else:
                tl = w.mapTo(root_widget, QPoint(0, 0))
                br = w.mapTo(root_widget, QPoint(rw - 1, rh - 1))
                if (
                    tl.x() < -3
                    or tl.y() < -3
                    or br.x() > root_widget.width() + 3
                    or br.y() > root_widget.height() + 3
                ):
                    issues.append(
                        f"{label}: clip {type(w).__name__}({name!r}) "
                        f"rect=[{tl.x()},{tl.y()}..{br.x()},{br.y()}] vs {root_widget.width()}x{root_widget.height()}"
                    )
    return issues


def _run_geometry_audit_pass(app: QApplication, assets: Assets, dpi_tag: str) -> dict:
    now = [START_CLOCK]
    summary: dict[str, dict] = {}
    all_issues: list[str] = []

    for wa_name, rect in (("1280x720", QRect(0, 0, 1280, 720)), ("1280x552", QRect(0, 0, 1280, 552))):
        host, desk = _make_desktop(app, assets, f"d094-g5-{dpi_tag}-{wa_name}-" + token()[:6], now)
        with closing(host):
            host.set_policy("ergonomic")
            shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=rect)
            desk.modern_active = True
            shell.activate(surface=SurfaceMode.EXPANDED, page="commands")
            shell.stop_polling()
            _pump(app, 4)

            # Audit Welcome Core Stage first + zero color emoji check
            all_issues.extend(_audit_visible_controls(shell.expanded, f"{dpi_tag}/{wa_name}/commands_welcome"))
            welcome_texts = _collect_visible_texts(shell.expanded)
            for emo in FORBIDDEN_COLOR_EMOJI:
                hits = [t for t in welcome_texts if emo in t]
                assert not hits, f"[{dpi_tag}/{wa_name}] Color emoji {emo!r} leaked on Welcome Core Stage: {hits}"

            # Start timer + reminder so stage_timer_pill, Spotlight FeedCard, quick_actions_bar & StageDrawer are populated!
            _enter(app, shell.expanded.cmd_input, "привет")
            _enter(app, shell.expanded.cmd_input, "поставь таймер на 5 минут")
            _enter(app, shell.expanded.cmd_input, "напомни через 15 минут сверить UI 3.0")
            _pump(app, 4)
            assert shell.expanded.stage_timer_pill.isVisible()
            assert sum(1 for c in shell.expanded.feed_cards if c.isVisible()) == 1

            # Forbidden technical strings & color emoji check on Core Stage
            stage_texts = _collect_visible_texts(shell.expanded)
            for bad in FORBIDDEN_TECH_STRINGS:
                hits = [t for t in stage_texts if bad in t]
                assert not hits, f"[{dpi_tag}/{wa_name}] Technical string {bad!r} leaked in Core Stage: {hits}"
            for emo in FORBIDDEN_COLOR_EMOJI:
                hits = [t for t in stage_texts if emo in t]
                assert not hits, f"[{dpi_tag}/{wa_name}] Color emoji {emo!r} leaked in Core Stage: {hits}"

            # Audit Core Stage with StageDrawer open!
            shell.expanded.set_drawer_open(True)
            _pump(app, 5)
            drawer_texts = _collect_visible_texts(shell.expanded)
            for bad in FORBIDDEN_TECH_STRINGS:
                hits = [t for t in drawer_texts if bad in t]
                assert not hits, f"[{dpi_tag}/{wa_name}] Technical string {bad!r} leaked in StageDrawer: {hits}"
            for emo in FORBIDDEN_COLOR_EMOJI:
                hits = [t for t in drawer_texts if emo in t]
                assert not hits, f"[{dpi_tag}/{wa_name}] Color emoji {emo!r} leaked in StageDrawer: {hits}"
            if wa_name == "1280x552":
                assert shell.expanded.height() <= 502
                assert shell.expanded.minimumSizeHint().height() <= 494
            all_issues.extend(_audit_visible_controls(shell.expanded, f"{dpi_tag}/{wa_name}/commands_drawer"))
            shell.expanded.set_drawer_open(False)
            _pump(app, 3)

            # Audit Core Stage with active DecisionCard (amber aura) on both 1280x720 and 1280x552!
            shell.inject_pending_decision(
                PendingDecision(
                    nonce="audit-dec-094",
                    code="windows",
                    until=now[0] + 60,
                    skill="CLOSE_APP",
                    command="закрой блокнот",
                    action_label="Закрыть окно",
                    target_full="Блокнот — черновик.txt",
                    preview_text="Закрыть окно: Блокнот — черновик.txt",
                    params_text="Одноразовое подтверждение действия",
                )
            )
            _pump(app, 5)
            if wa_name == "1280x552":
                assert shell.expanded.height() <= 502
                assert shell.expanded.minimumSizeHint().height() <= 494
            all_issues.extend(_audit_visible_controls(shell.expanded, f"{dpi_tag}/{wa_name}/commands_decision"))
            shell.state.pending_decision = None
            shell._apply_all()
            _pump(app, 3)

            page_heights: dict[str, list[int]] = {}
            for page_key in ALL_PAGES:
                shell.open_expanded(page_key)
                _pump(app, 5)
                exp_h = shell.expanded.height()
                min_h = shell.expanded.minimumSizeHint().height()
                page_heights[page_key] = [exp_h, min_h]
                if wa_name == "1280x552":
                    assert exp_h <= 502, f"[{dpi_tag}/{wa_name}/{page_key}] expanded.height()={exp_h} > 502!"
                    assert min_h <= 494, f"[{dpi_tag}/{wa_name}/{page_key}] minSizeHint().height()={min_h} > 494!"
                all_issues.extend(_audit_visible_controls(shell.expanded, f"{dpi_tag}/{wa_name}/{page_key}"))

            # Audit Compact collapsed sphere & expanded card
            shell.return_to_compact(collapse_to_orb=True)
            _pump(app, 4)
            assert shell.compact.width() == ORB_COLLAPSED_SIDE and shell.compact.height() == ORB_COLLAPSED_SIDE

            shell.open_compact_card()
            _pump(app, 4)
            for bad in FORBIDDEN_TECH_STRINGS:
                hits = [t for t in _collect_visible_texts(shell.compact) if bad in t]
                assert not hits, f"[{dpi_tag}/{wa_name}] Technical string {bad!r} leaked in Compact: {hits}"
            all_issues.extend(_audit_visible_controls(shell.compact, f"{dpi_tag}/{wa_name}/compact_card"))

            summary[wa_name] = {
                "page_heights": page_heights,
                "compact_card_size": [shell.compact.width(), shell.compact.height()],
            }
            shell.shutdown()
            desk.exit()
            _pump(app)

    assert not all_issues, "Layout/geometry clipping issues found:\n" + "\n".join(all_issues[:20])
    return {"pass": True, "dpi": dpi_tag, "workareas": summary, "clipping_issues": 0}


def check_group5_geometry_dpi_100_125(
    app: QApplication, assets: Assets, stand: Path, modal_guard: _ModalGuard
) -> dict:
    dpi_100 = _run_geometry_audit_pass(app, assets, "dpi100")

    env_125 = os.environ.copy()
    env_125["QT_SCALE_FACTOR"] = "1.25"
    env_125["QT_AUTO_SCREEN_SCALE_FACTOR"] = "0"
    proc = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()), str(stand), "--dpi-audit-only"],
        env=env_125,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert proc.returncode == 0, (
        f"DPI 125% geometry audit subprocess failed (rc={proc.returncode}):\n"
        f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    )
    stdout_lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    assert stdout_lines, f"Empty stdout from DPI 125% subprocess:\nSTDERR:\n{proc.stderr}"
    dpi_125 = json.loads(stdout_lines[-1])
    assert dpi_125.get("pass") is True

    modal_guard.assert_zero("group5")
    return {
        "pass": True,
        "modals": 0,
        "dpi_100": dpi_100,
        "dpi_125": dpi_125,
        "zero_technical_strings": True,
    }


def capture_screenshots(stand: Path, out_dir: Path) -> list[str]:
    """Capture crisp r2 verification PNGs for Core Stage (welcome, speaking spotlight, drawer, amber decision) & compact."""
    app = QApplication.instance() or QApplication([])
    assets = Assets(stand / "assets")
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []

    with _ModalGuard() as modal_guard, _isolated_stand(stand):
        now = [START_CLOCK]
        host, desk = _make_desktop(app, assets, "d094-shots-" + token()[:8], now)
        with closing(host), patch.object(desk.speech, "speak", return_value=True):
            shell = _open_modern(app, desk, workarea=QRect(0, 0, 1440, 860))
            shell.expanded.setMaximumSize(1280, 720)
            shell.expanded.resize(1280, 720)
            desk.set_spoken_mode("always")
            shell._apply_all()
            _pump(app, 6)

            # 1. Core Stage — Welcome in calm idle (radial glow, seamless header, 4 clean chips, floating bottom capsule)
            p1 = out_dir / "d094_r2_stage_welcome_idle_1280x720.png"
            shell.expanded.grab().save(str(p1))
            saved.append(str(p1))

            # 2. Core Stage — Svetlana speaking with Spotlight reply, media pill, centered quick actions & timer 04:58
            _enter(app, shell.expanded.cmd_input, "привет")
            _enter(app, shell.expanded.cmd_input, "поставь таймер на 5 минут")
            now[0] += 2
            _enter(app, shell.expanded.cmd_input, "напомни через 15 минут проверить релиз 0.9.4")
            # Attach realistic media subtitle pill on the newest Spotlight card to inspect its styling too
            top_e = shell.state.journal[0]
            shell.state.journal[0] = type(top_e)(
                top_e.timestamp,
                top_e.command,
                top_e.status,
                top_e.tone,
                top_e.detail,
                source="voice",
                subtitle="Яндекс Музыка · Кино — Группа крови",
            )
            shell.state.voice_state = VoiceState(Core.SPEAKING, Mic.OFF, False)
            shell.state.speech_level = 0.68
            shell.orb.set_state(shell.state.voice_state)
            shell.orb.set_level(0.85)
            shell._sync_stage_live_data()
            shell._apply_all()
            shell.expanded.resize(1280, 720)
            _pump(app, 6)
            p2 = out_dir / "d094_r2_stage_speaking_spotlight_1280x720.png"
            shell.expanded.grab().save(str(p2))
            saved.append(str(p2))

            # 3. Core Stage with slide-out StageDrawer (История и таймер) open
            shell.expanded.set_drawer_open(True)
            _pump(app, 6)
            p3 = out_dir / "d094_r2_stage_drawer_open_1280x720.png"
            shell.expanded.grab().save(str(p3))
            saved.append(str(p3))
            shell.expanded.set_drawer_open(False)

            # 4. Core Stage in DecisionCard mode with warm amber radial halo
            shell.state.voice_state = VoiceState(Core.CONFIRMING, Mic.OFF, False)
            shell.orb.set_state(shell.state.voice_state)
            shell.orb.set_level(None)
            shell.inject_pending_decision(
                PendingDecision(
                    nonce="shot-amber-094",
                    code="windows",
                    until=now[0] + 60,
                    skill="CLOSE_APP",
                    command="закрой блокнот",
                    action_label="Закрыть окно",
                    target_full="Блокнот — заметки к релизу 0.9.4.txt",
                    preview_text="Закрыть окно: Блокнот — заметки к релизу 0.9.4.txt",
                    params_text="Одноразовое подтверждение действия · скажите «подтверждаю» или «отмена»",
                )
            )
            shell.expanded.resize(1280, 720)
            _pump(app, 6)
            p4 = out_dir / "d094_r2_stage_decision_amber_1280x720.png"
            shell.expanded.grab().save(str(p4))
            saved.append(str(p4))
            shell.state.pending_decision = None

            # 5. Transparent floating 74x74 CompactCompanion sphere (verified alpha == 0 in all 4 corners!)
            shell.state.voice_state = VoiceState(Core.STANDBY, Mic.ADDRESS, False)
            shell.return_to_compact(collapse_to_orb=True)
            _pump(app, 6)
            img_sphere = _render_transparent_argb32(shell.compact)
            for cx, cy in ((2, 2), (71, 2), (2, 71), (71, 71)):
                assert QColor.fromRgba(img_sphere.pixel(cx, cy)).alpha() == 0, (
                    f"Screenshot sphere corner ({cx},{cy}) must have alpha == 0!"
                )
            p5 = out_dir / "d094_r2_compact_sphere_74x74_transparent.png"
            assert img_sphere.save(str(p5))
            saved.append(str(p5))

            # 6. Expanded 324px CompactCompanion card with transparent 16px rounded corners & vector icons
            shell.open_compact_card()
            _pump(app, 6)
            img_card = _render_transparent_argb32(shell.compact)
            p6 = out_dir / "d094_r2_compact_card_transparent.png"
            assert img_card.save(str(p6))
            saved.append(str(p6))

            desk.exit()
            _pump(app)
        modal_guard.assert_zero("screenshots")

    return saved


def run_suite(stand: Path) -> dict:
    app = QApplication.instance() or QApplication([])
    assets = Assets(stand / "assets")
    results: dict[str, dict] = {}

    with _ModalGuard() as modal_guard, _isolated_stand(stand):
        results["group1_transparent_compact_companion"] = check_group1_transparent_compact_companion(
            app, assets, modal_guard
        )
        results["group2_core_stage_and_single_orb"] = check_group2_core_stage_and_single_orb(
            app, assets, modal_guard
        )
        results["group3_live_speech_pulsation_and_r40"] = check_group3_live_speech_pulsation_and_r40(
            app, assets, modal_guard
        )
        results["group4_stage_drawer_and_timer_pill"] = check_group4_stage_drawer_and_timer_pill(
            app, assets, modal_guard
        )
        results["group5_geometry_dpi_100_125"] = check_group5_geometry_dpi_100_125(
            app, assets, stand, modal_guard
        )
        modal_guard.assert_zero("entire_suite")

    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.4 UI 3.0 Core Stage & transparent sphere checks")
    parser.add_argument("stand", nargs="?", type=Path, default=Path("D:/SkynetVS-Lab/B16-afe96736"))
    parser.add_argument("--stand", dest="stand_opt", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--screenshots", type=Path, default=None)
    parser.add_argument("--dpi-audit-only", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    stand = (args.stand_opt or args.stand).resolve(strict=True)
    check(stand.is_dir() and (skynet_profile.LAB in stand.parents or stand == skynet_profile.LAB), "stand")

    if args.dpi_audit_only:
        app = QApplication.instance() or QApplication([])
        assets = Assets(stand / "assets")
        with _ModalGuard() as modal_guard, _isolated_stand(stand):
            res = _run_geometry_audit_pass(app, assets, "dpi125")
            modal_guard.assert_zero("dpi125")
        print(json.dumps(res, ensure_ascii=False))
        return 0

    res = run_suite(stand)
    if args.screenshots is not None:
        res["screenshots"] = {
            "pass": True,
            "files": capture_screenshots(stand, args.screenshots),
        }
    summary = {"pass": all(v.get("pass") is True for v in res.values()), "groups": res}
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    assert summary["pass"]
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
