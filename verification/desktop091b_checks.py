"""Desktop 0.9.1 Step 1B (UI 2.0) comprehensive verification suite on real Host/Console/Desktop/ProductionDesktopShell.

Covers all 6 mandatory verification groups:
1. Persistent "user_prefs" & Out-of-the-Box Voice:
   - settings(path) default ergonomic=False stand/migration compat (all SESSION_OPTIONS False, ignores user_prefs).
   - settings(path, ergonomic=True) & full Desktop restart preserves all 13 ergonomic prefs + clamped compact_pos,
     while recycle ALWAYS resets to False.
   - Quick toggles (btn_spoken_mode / cycle_spoken_mode, set_behavior_code, compact sphere drag+release)
     immediately atomically persist user_prefs to settings.json without cancelling active state.
   - run_installed_worker fresh profile enables spoken_mode=="always" & spoken==True out of the box;
     explicitly saved spoken_mode=="off" stays "off" after restart.
2. In-Place Tab Work (0 jumps to "commands") + Modalless Pages:
   - RemindersPage: timer presets, custom timer + Start, inline timer replacement confirmation bar,
     quick reminder creator (chip & free phrase), inline delete + restore undo, Qt.UserRole preserved.
   - LearningPage: direct ergonomic alias/duration & personal phrase save (LEARNED, 0 ASK, stays on "learning"),
     modalless erase_selected -> "Привязка отозвана" + inline [↩ Восстановить] -> restores binding cleanly.
   - WindowsRecordingPage: Profile Recordings Library lists seeded finalized recording, inline export to folder
     (port.export_* -> WAITING -> receive_background -> SUCCEEDED, 0 modals, exact bytes verified),
     dictation/screenshot/folder buttons stay on "capture" and update recording_feedback.
3. Modalless LabUpdatePanel & DiagnosticsPage:
   - LabUpdatePanel (auto_confirm=False): btn_install / btn_rollback open inline confirm_bar (0 QMessageBox),
     Cancel aborts cleanly, Confirm sends IPC to fake WorkerLink.
   - DiagnosticsPage: seeded UNKNOWN reminder queue dispute (world.pending()) + uncertain Windows op
     (port.uncertain()) -> btn_review opens inline review_card (0 QDialog/QMessageBox), close button disabled
     until checkbox checked, closes both disputes cleanly; reserve btn_classic_ui switches to Classic UI.
4. UI 2.0 CommandFeed, CoreChatPage Bubbles + F05, Collapsible Import089Wizard:
   - Header cleanup: btn_interrupt hidden at rest, btn_mode not visible in header, btn_classic_ui hidden in sidebar.
   - CommandFeed: Welcome card with 4 clickable example chips; clicking "👋 Привет" replaces welcome card with
     FeedCard (⌨ + badge + selectable QLabel, 0 visible QPlainTextEdit, hidden last_result_view synced);
     voice command shows 🎤; quick_actions_bar & teach_bar visible on top card.
   - CoreChatPage: bubble widgets in self.messages with [Копировать ответ] (clipboard verified),
     "▸ Доказательство и сертификат" collapsed by default & toggles open showing pages[0..3];
     F05 two-draft preservation + swap + 0 rows on malformed JSON.
   - Import089Wizard in 4-card SettingsPage: 4 section cards, collapse/expand bar, imported_089: True persists
     across restart and auto-collapses wizard.
5. Compact Sphere Context Menu & Global Hotkey Ctrl+Shift+Space:
   - compact.build_context_menu() (collapsed sphere & expanded card header): all required actions/submenus
     present and trigger cleanly (spoken mode/behavior persist to user_prefs, Reminders opens "reminders").
   - GlobalHotkeyManager: clean register() / nativeEventFilter(WM_HOTKEY) -> reveals compact without stealing
     focus + triggers PTT / unregister(); conflict handling (RegisterHotKey returning 0 -> registered=False,
     non-empty last_error, 0 crash); SettingsPage global_hotkey checkbox toggle.
6. Layout & Geometry Audit (1280x720 and 1280x552, DPI 100% and 125%):
   - All 7 pages + Compact sphere/card at 1280x720 and 1280x552 (both 100% and 125% scale):
     expanded.height() <= 502 and expanded.minimumSizeHint().height() <= 494 on 1280x552;
     no visible QPushButton or interactive control clips outside visible parent viewport or has zero/truncated size;
     zero forbidden technical strings in visible Commands/Compact widgets.
   - Optional --screenshots <dir> saving 4 crisp 1280x720 full-window screenshots.

Runs strictly inside isolated temporary profiles inside the stand directory with mocked OS boundaries.
Zero changes to owner profile, real devices, recycle bin, windows, or live port 38742.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack, closing, contextmanager, nullcontext
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QEvent, QPoint, QPointF, QProcess, QRect, Qt
from PySide6.QtGui import QContextMenuEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
)

from skynet import assets as skynet_assets
from skynet import background as skynet_bg
from skynet import main as skynet_main
from skynet import profile as skynet_profile
from skynet import recording as skynet_recording
from skynet import recycle as skynet_recycle
from skynet import snapshots as skynet_snapshots
from skynet import win32 as skynet_win32
from skynet.assets import Assets
from skynet.chat import IMPLEMENTATION, SNAPSHOT, VERSION as CHAT_VERSION
from skynet.clockwork import Reader as TimerReader
from skynet.desk import (
    DEFAULTS,
    Desktop,
    SESSION_OPTIONS,
    has_explicit_spoken_mode,
    load_ergonomic_prefs,
    settings,
)
from skynet.host import Host
from skynet.indication import Core, Mic, VoiceState
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check, token
from skynet.sound import AudioRun
from skynet.ui.compact import EDGE_PAD, ORB_COLLAPSED_SIDE
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.hotkey import (
    HOTKEY_ID,
    MOD_CONTROL,
    MOD_NOREPEAT,
    MOD_SHIFT,
    VK_SPACE,
    WM_HOTKEY,
    GlobalHotkeyManager,
)
from skynet.ui.state import BehaviorMode, SurfaceMode

ZONE = timezone(timedelta(hours=3))
START_CLOCK = int(datetime(2026, 12, 16, 14, 0, tzinfo=ZONE).timestamp())
FORBIDDEN_TECH_STRINGS = ("Host/A2", "CREATE_REMINDER", "CANCEL_REMINDER", "CLOSE_APP", "R40")
ALL_PAGES = ("commands", "reminders", "chat", "learning", "capture", "settings", "diagnostics")


class _ModalGuard:
    """Global spy enforcing zero QMessageBox / QDialog / QInputDialog calls across UI 2.0 scenarios."""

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


def _make_desktop(
    app: QApplication,
    assets: Assets,
    name: str,
    now_box: list[int],
    *,
    create: bool = True,
    ergonomic_load: bool = False,
    model=None,
):
    port = Windows(assets, Understanding(model), {})
    host = Host(name, create, platform=port, clock=lambda: now_box[0])
    port.options.update(settings(host.profile.path / "settings.json", ergonomic=ergonomic_load))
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


def _poll_background_to_completion(app: QApplication, desk: Desktop, *, timeout: float = 5.0) -> list[dict]:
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


def _emit_core_json(proc, record: dict, code: int = 0, status=QProcess.NormalExit) -> None:
    raw = json.dumps(record, ensure_ascii=False).encode("utf-8")
    with (
        patch.object(proc, "readAllStandardOutput", return_value=raw),
        patch.object(proc, "readAllStandardError", return_value=b""),
    ):
        proc.finished.emit(code, status)


class _FakeEmptyRecycle:
    """Boundary mock for skynet.recycle.Empty (never touches real Recycle Bin)."""

    def __init__(self, port) -> None:
        check(port.options.get("recycle") is True, "recycle_disabled")
        self.port = port
        self.caption = "Очистить корзину (2 элемента · 8 байт · тест)"
        self.before = ["item-1", "item-2"]
        self.sent = False

    def fresh(self) -> bool:
        return self.port.options.get("recycle") is True

    def dispatch(self, valid) -> None:
        assert valid(False)
        self.sent = True

    def verify(self) -> bool:
        return self.sent


class _FakeSnapshot:
    """Boundary mock for skynet.snapshots.Snapshot (never captures real desktop screens)."""

    captured: list[tuple[str, Path]] = []

    def __init__(self, port, mode: str, dest: Path) -> None:
        check(port.screens is True, "screens_disabled")
        self.port = port
        self.mode = mode
        self.dest = Path(dest)
        self.caption = f"Снимок ({mode}) · {self.dest.name}"
        self.state = (mode, str(self.dest))
        self.written = False

    def fresh(self) -> bool:
        return self.port.screens is True

    def apply(self) -> None:
        self.dest.write_bytes(b"\x89PNG\r\n\x1a\n" + b"MOCKPNGDATA091B" * 8)
        self.written = True
        _FakeSnapshot.captured.append((self.mode, self.dest))

    def verify(self) -> bool:
        return self.written and self.dest.is_file() and self.dest.stat().st_size > 16


@dataclass
class _FakeRelease:
    version: str
    digest: str
    size: int
    channel: str = "lab"


class _FakeUpdateClient:
    def __init__(self, *, offered: _FakeRelease, out_dir: Path) -> None:
        self.offered = offered
        self.out_dir = out_dir
        self.stopped = threading.Event()

    def stop(self) -> None:
        self.stopped.set()

    def check(self) -> _FakeRelease:
        return self.offered

    def download(self, offered: _FakeRelease, progress=None) -> Path:
        total = max(1, offered.size)
        for step in (1, 2, 3, 4):
            if self.stopped.is_set():
                raise InterruptedError("cancelled")
            if progress:
                progress(total * step // 4, total)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        pkg = self.out_dir / f"SkynetVS-{offered.version}-{offered.digest[:16]}.zip"
        pkg.write_bytes(b"PK\x03\x04synthetic-verified-package-091b")
        return pkg


class _FakeWorkerLink:
    def __init__(self, *, rollback: bool = True, notice: str = "") -> None:
        self.rollback = rollback
        self.notice = notice
        self.waiting = False
        self.sent: list[tuple[str, str | None]] = []
        self._reply: str | None = None

    def read_info(self) -> dict:
        return {"rollback": self.rollback, "notice": self.notice}

    def send(self, operation: str, digest: str | None = None) -> None:
        self.sent.append((operation, digest))
        self.waiting = True

    def push_refusal(self, msg: str) -> None:
        self._reply = msg

    def receive(self) -> str | None:
        if self._reply is None:
            return None
        msg, self._reply = self._reply, None
        self.waiting = False
        return msg


class _FakeUser32:
    """Injectable mock Win32 user32 for GlobalHotkeyManager unit & integration checks."""

    def __init__(self, *, allow_register: bool = True) -> None:
        self.allow_register = allow_register
        self.register_calls: list[tuple] = []
        self.unregister_calls: list[tuple] = []

    def RegisterHotKey(self, hwnd, ident, mods, vk):
        self.register_calls.append((hwnd, ident, mods, vk))
        return 1 if self.allow_register else 0

    def UnregisterHotKey(self, hwnd, ident):
        self.unregister_calls.append((hwnd, ident))
        return 1


def _build_synthetic_089_profile(folder: Path, now_epoch: int) -> None:
    """Create a realistic isolated synthetic 0.8.9 profile for Import089Wizard checks."""
    (folder / "data" / "logs").mkdir(parents=True, exist_ok=True)
    (folder / "cognitive-lab-chat").mkdir(parents=True, exist_ok=True)
    (folder / "desktop-input.json").write_text(
        json.dumps({"microphone": "Микрофон стенда", "large": False}, ensure_ascii=False),
        "utf-8",
    )
    (folder / "desktop-voice.json").write_text(
        json.dumps({"voice": "pavel", "speed": 108, "volume": 55}, ensure_ascii=False),
        "utf-8",
    )
    (folder / "recording.json").write_text(
        json.dumps({"folder": "C:/Old089", "video": 1, "audio": 128000, "microphone": True, "system": True}),
        "utf-8",
    )
    (folder / "data" / "reminders.json").write_text(
        json.dumps(
            {
                "version": 1,
                "reminders": [
                    {
                        "id": "rem-089-1",
                        "text": "проверить UI 2.0 перенос",
                        "created_at_epoch": now_epoch - 120,
                        "due_at_epoch": now_epoch + 3600,
                    }
                ],
            },
            ensure_ascii=False,
        ),
        "utf-8",
    )
    chat_db = sqlite3.connect(folder / "cognitive-lab-chat" / "history.sqlite3")
    try:
        chat_db.execute("PRAGMA journal_mode=DELETE")
        chat_db.execute("CREATE TABLE dialogs (id INTEGER PRIMARY KEY, created TEXT NOT NULL)")
        chat_db.execute(
            """CREATE TABLE turns (id INTEGER PRIMARY KEY, dialog INTEGER NOT NULL,
                version TEXT, implementation TEXT, snapshot TEXT, question TEXT, reply TEXT,
                state TEXT, answer TEXT, diagnostic TEXT)"""
        )
        with chat_db:
            chat_db.execute("INSERT INTO dialogs(id, created) VALUES (1, '16.12 10:00')")
            diag = json.dumps(
                {
                    "mode": "independent",
                    "reading": {"question": "Что проверяет 0.9.1?", "reply": None, "state": "unique"},
                    "proof": {"state": "proved", "certificate": {"public": {"claims": [{"text": "UI 2.0"}]}}},
                },
                ensure_ascii=False,
            )
            chat_db.execute(
                "INSERT INTO turns VALUES (1, 1, ?, ?, ?, ?, ?, 'proved', ?, ?)",
                (CHAT_VERSION, IMPLEMENTATION, SNAPSHOT, "Что проверяет 0.9.1?", None, "UI 2.0.", diag),
            )
    finally:
        chat_db.close()


@contextmanager
def _base_isolation(stand: Path):
    """Mandatory base OS isolation patches (temp profile dir inside stand, zero real devices/windows/audio)."""
    with (
        tempfile.TemporaryDirectory(prefix="d091b-check-", dir=stand) as td,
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
# GROUP 1: Persistent "user_prefs" & Out-of-the-Box Voice
# =============================================================================
def check_group1_user_prefs_and_oob_voice(
    app: QApplication, assets: Assets, stand: Path, td: Path, modal_guard: _ModalGuard
) -> dict:
    # --- 1A. settings(path) ergonomic=False vs ergonomic=True (stand/migration compat + recycle reset) ---
    cfg_unit = td / "unit-prefs-settings.json"
    cfg_unit.write_text(
        json.dumps(
            {
                **DEFAULTS,
                "network": True,
                "capture": True,
                "recycle": True,
                "system": True,
                "user_prefs": {
                    "spoken_mode": "voice_only",
                    "spoken": True,
                    "network": True,
                    "interrupt": True,
                    "finish_phrase": True,
                    "system": True,
                    "capture": True,
                    "record_mic": True,
                    "loopback": True,
                    "tray": True,
                    "compact_mode": "A",
                    "compact_pos": [320, 180],
                    "global_hotkey": False,
                    "imported_089": True,
                    "recycle": True,  # MUST NEVER be restored!
                },
            }
        ),
        "utf-8",
    )
    loaded_classic = settings(cfg_unit)
    for key in SESSION_OPTIONS:
        assert loaded_classic[key] is False, f"ergonomic=False leaked SESSION_OPTION {key}: {loaded_classic[key]}"
    assert "user_prefs" not in loaded_classic
    assert "compact_pos" not in loaded_classic
    assert "global_hotkey" not in loaded_classic
    assert "imported_089" not in loaded_classic

    loaded_ergo = settings(cfg_unit, ergonomic=True)
    assert loaded_ergo["spoken_mode"] == "voice_only"
    assert loaded_ergo["spoken"] is True
    assert loaded_ergo["network"] is True
    assert loaded_ergo["interrupt"] is True
    assert loaded_ergo["finish_phrase"] is True
    assert loaded_ergo["system"] is True
    assert loaded_ergo["capture"] is True
    assert loaded_ergo["record_mic"] is True
    assert loaded_ergo["loopback"] is True
    assert loaded_ergo["tray"] is True
    assert loaded_ergo["compact_mode"] == "A"
    assert loaded_ergo["compact_pos"] == [320, 180]
    assert loaded_ergo["global_hotkey"] is False
    assert loaded_ergo["imported_089"] is True
    assert loaded_ergo["recycle"] is False, "recycle MUST ALWAYS reset to False even if injected in user_prefs!"

    direct_prefs = load_ergonomic_prefs(cfg_unit)
    assert direct_prefs["spoken_mode"] == "voice_only" and "recycle" not in direct_prefs
    assert has_explicit_spoken_mode(td / "nonexistent-settings.json") is False
    assert has_explicit_spoken_mode(cfg_unit) is True

    # --- 1B. Full Desktop save + quick toggles + full Desktop restart ---
    now = [START_CLOCK]
    pname = "d091b-g1-" + token()[:10]
    host, desk = _make_desktop(app, assets, pname, now, create=True)
    cfg_path = host.profile.path / "settings.json"
    with closing(host), patch.object(skynet_recycle, "Empty", _FakeEmptyRecycle):
        shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
        sp = shell.settings_page
        wp = shell.windows_page

        # Save all general ergonomic settings + recycle=True (recycle must NOT persist!)
        shell.open_expanded("settings")
        sp._controls["spoken_mode"].setCurrentIndex(sp._controls["spoken_mode"].findData("always"))
        sp._controls["network"].setChecked(True)
        sp._controls["interrupt"].setChecked(True)
        sp._controls["finish_phrase"].setChecked(True)
        sp._controls["system"].setChecked(True)
        sp._controls["tray"].setChecked(True)
        sp._controls["compact_mode"].setCurrentIndex(sp._controls["compact_mode"].findData("A"))
        sp._controls["global_hotkey"].setChecked(False)
        sp._controls["recycle"].setChecked(True)
        _click(app, sp.btn_save)
        assert sp.settings_feedback.text().startswith("Сохранено.")
        assert desk.options["recycle"] is True  # active in current session

        # Save recording prefs separately (F06 isolation)
        shell.open_expanded("capture")
        wp.chk_capture.setChecked(True)
        wp.chk_record_mic.setChecked(True)
        wp.chk_loopback.setChecked(True)
        _click(app, wp.btn_apply_recording)
        assert desk.options["capture"] is True
        assert desk.options["record_mic"] is True
        assert desk.options["loopback"] is True

        disk_after_save = json.loads(cfg_path.read_bytes())
        # Top-level SESSION_OPTIONS MUST stay False on disk for stand compat!
        for key in SESSION_OPTIONS:
            assert disk_after_save[key] is False, f"Top-level settings.json[{key!r}] must remain False!"
        assert "recycle" not in disk_after_save.get("user_prefs", {})
        assert disk_after_save["user_prefs"]["network"] is True
        assert disk_after_save["user_prefs"]["capture"] is True

        # Create active Tier-2 pending decision to verify quick toggles NEVER cancel active state!
        shell.open_expanded("commands")
        _enter(app, shell.expanded.cmd_input, "очисти корзину")
        assert shell.state.has_active_decision()
        active_nonce = host.pending[0]

        # Quick toggle 1: btn_spoken_mode click -> always -> voice_only -> persisted atomically, pending preserved!
        _click(app, shell.expanded.btn_spoken_mode)
        assert desk.get_spoken_mode() == "voice_only"
        assert host.pending is not None and host.pending[0] == active_nonce
        disk1 = json.loads(cfg_path.read_bytes())
        assert disk1["user_prefs"]["spoken_mode"] == "voice_only" and disk1["user_prefs"]["spoken"] is True

        # Quick toggle 2: set_behavior_code("B") -> persisted atomically, pending preserved!
        shell.set_behavior_code("B")
        _pump(app)
        assert desk.options["compact_mode"] == "B"
        assert host.pending is not None and host.pending[0] == active_nonce
        disk2 = json.loads(cfg_path.read_bytes())
        assert disk2["user_prefs"]["compact_mode"] == "B"
        # Switch back to "A" so restart test checks non-default "A"
        shell.set_behavior_code("A")
        _pump(app)

        # Reject active Tier-2 decision cleanly before collapsing compact sphere to 74x74
        # (active decisions intentionally keep compact expanded so the owner sees the decision card)
        shell.open_expanded("commands")
        _click(app, shell.expanded.btn_reject)
        assert not shell.state.has_active_decision()

        # Quick toggle 3: drag compact sphere + release -> persists compact_pos atomically!
        shell.return_to_compact(collapse_to_orb=True)
        _pump(app)
        comp = shell.compact
        assert comp._collapsed is True
        start_pt = comp.pos()
        # Drag to (240, 180), safely inside every workarea (including 640x480 offscreen & 1280x720)
        target_x = 240 if start_pt.x() != 240 else 300
        target_y = 180 if start_pt.y() != 180 else 220
        local_pt = QPointF(36.0, 36.0)
        g_start = QPointF(start_pt.x() + 36.0, start_pt.y() + 36.0)
        g_end = QPointF(g_start.x() + (target_x - start_pt.x()), g_start.y() + (target_y - start_pt.y()))
        comp.mousePressEvent(
            QMouseEvent(QEvent.MouseButtonPress, local_pt, g_start, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        )
        comp.mouseMoveEvent(
            QMouseEvent(QEvent.MouseMove, local_pt, g_end, Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
        )
        comp.mouseReleaseEvent(
            QMouseEvent(QEvent.MouseButtonRelease, local_pt, g_end, Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
        )
        _pump(app)
        dragged_pos = [comp.x(), comp.y()]
        assert dragged_pos == [target_x, target_y], f"Expected dragged pos {[target_x, target_y]}, got {dragged_pos}"
        disk3 = json.loads(cfg_path.read_bytes())
        assert disk3["user_prefs"]["compact_pos"] == dragged_pos

        # Exit Desktop #1
        desk.exit()
        _pump(app)

    # Full Desktop #2 restart on SAME profile (even without ergonomic_load at Host creation -> open_modern_ui loads!)
    host2, desk2 = _make_desktop(app, assets, pname, now, create=False, ergonomic_load=False)
    with closing(host2):
        shell2 = _open_modern(app, desk2, workarea=QRect(0, 0, 1280, 720))
        assert desk2.get_spoken_mode() == "voice_only" and desk2.options["spoken"] is True
        assert desk2.options["network"] is True
        assert desk2.options["interrupt"] is True
        assert desk2.options["finish_phrase"] is True
        assert desk2.options["system"] is True
        assert desk2.options["capture"] is True
        assert desk2.options["record_mic"] is True
        assert desk2.options["loopback"] is True
        assert desk2.options["tray"] is True
        assert desk2.options["compact_mode"] == "A"
        assert shell2.state.behavior == BehaviorMode.AUTO_EXPAND
        assert desk2.options["global_hotkey"] is False
        assert shell2.state.global_hotkey is False
        assert list(shell2.state.compact_pos) == dragged_pos
        assert desk2.options["recycle"] is False, "recycle MUST reset to False after full Desktop restart!"
        desk2.exit()
        _pump(app)

    # Verify out-of-bounds compact_pos on disk is clamped inside workarea on restart!
    disk_oob = json.loads(cfg_path.read_bytes())
    disk_oob["user_prefs"]["compact_pos"] = [99999, -500]
    cfg_path.write_text(json.dumps(disk_oob), "utf-8")
    host3, desk3 = _make_desktop(app, assets, pname, now, create=False, ergonomic_load=True)
    with closing(host3):
        wa = QRect(0, 0, 1280, 720)
        host3.set_policy("ergonomic")
        shell3 = ProductionDesktopShell(desk3, orb_backend="cpu", animated=False, workarea=wa)
        desk3.modern_active = True
        shell3.activate(surface=SurfaceMode.COMPACT, page="commands")
        shell3.stop_polling()
        _pump(app)
        cx, cy = shell3.state.compact_pos
        assert cx == wa.right() - ORB_COLLAPSED_SIDE - EDGE_PAD + 1, f"Unclamped x={cx}"
        assert cy == wa.top() + EDGE_PAD, f"Unclamped y={cy}"
        shell3.shutdown()
        desk3.exit()
        _pump(app)

    # --- 1C. run_installed_worker: fresh profile -> spoken_mode=="always" & spoken==True; saved "off" -> stays "off" ---
    fake_local = td / "fake_localappdata_g1"
    outer_prof = fake_local / "SkynetVS-Profiles" / "lab" / "Default"
    outer_prof.mkdir(parents=True, exist_ok=True)
    (fake_local / "SkynetVS-Models" / "lab").mkdir(parents=True, exist_ok=True)

    captured_runs: list[dict] = []
    old_lab = skynet_profile.LAB
    old_models = getattr(skynet_profile, "INSTALLED_MODELS_ROOT", None)
    save_off_on_first = [False]

    def _spy_open_modern(self):
        captured_runs.append(
            {
                "spoken_mode": self.options.get("spoken_mode"),
                "spoken": self.options.get("spoken"),
                "ui_mode": self.options.get("ui_mode"),
                "policy": getattr(self.host, "policy", ""),
            }
        )
        if save_off_on_first[0]:
            self.modern_active = True
            self.set_spoken_mode("off")
            self.modern_active = False
        return True

    try:
        with (
            patch.dict(os.environ, {"LOCALAPPDATA": str(fake_local)}),
            patch("PySide6.QtWidgets.QApplication", return_value=app),
            patch.object(app, "exec", return_value=0),
            patch.object(Desktop, "open_modern_ui", _spy_open_modern),
            patch.object(Desktop, "show", lambda self: captured_runs.append({"ui_mode": "classic"})),
        ):
            worker_args = argparse.Namespace(assets=assets.root, no_classifier=True, ui=None)
            # 1) Fresh installed profile -> spoken_mode=="always", spoken==True out of the box!
            save_off_on_first[0] = True
            skynet_main.run_installed_worker(worker_args, outer_prof, assets.root.parent, link=None)
            assert len(captured_runs) == 1
            assert captured_runs[0]["spoken_mode"] == "always", f"Expected OOB 'always', got {captured_runs[0]}"
            assert captured_runs[0]["spoken"] is True, f"Expected OOB spoken=True, got {captured_runs[0]}"
            assert captured_runs[0]["ui_mode"] == "modern"

            # Verify explicit save of spoken_mode="off" wrote settings.json
            b_cfg = outer_prof / "desktop-b" / "foundation-desk-default" / "settings.json"
            assert b_cfg.exists() and has_explicit_spoken_mode(b_cfg) is True

            # 2) Restart installed worker -> explicit "off" MUST stay "off"!
            save_off_on_first[0] = False
            skynet_main.run_installed_worker(worker_args, outer_prof, assets.root.parent, link=None)
            assert len(captured_runs) == 2
            assert captured_runs[1]["spoken_mode"] == "off", f"Explicit 'off' overwritten: {captured_runs[1]}"
            assert captured_runs[1]["spoken"] is False
    finally:
        skynet_profile.LAB = old_lab
        if hasattr(skynet_profile, "INSTALLED_MODELS_ROOT"):
            skynet_profile.INSTALLED_MODELS_ROOT = old_models

    modal_guard.assert_zero("group1")
    return {
        "pass": True,
        "modals": 0,
        "stand_compat_ergonomic_false": True,
        "all_13_prefs_persisted_recycle_reset": True,
        "compact_pos_clamped": [cx, cy],
        "quick_toggles_preserve_pending": True,
        "installed_oob_voice": [captured_runs[0]["spoken_mode"], captured_runs[1]["spoken_mode"]],
    }


# =============================================================================
# GROUP 2: In-Place Tab Work (0 Jumps to "commands") + Modalless Pages
# =============================================================================
def check_group2_inplace_tabs_and_modalless_pages(
    app: QApplication, assets: Assets, stand: Path, modal_guard: _ModalGuard
) -> dict:
    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "d091b-g2-" + token()[:10], now)
    with closing(host):
        shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))

        # --- 2A. RemindersPage (0 jumps to "commands", presets, custom, inline replace, quick creator, cards, undo) ---
        shell.open_expanded("reminders")
        _pump(app)
        rp = shell.reminders_page
        rem_idx = shell.expanded._page_indices["reminders"]
        assert shell.expanded.stack.currentIndex() == rem_idx

        # Quick timer preset [5 мин]
        _click(app, rp.timer_preset_buttons[5])
        assert shell.expanded.stack.currentIndex() == rem_idx, "Preset jumped away from reminders!"
        assert not shell.state.has_active_decision()
        snap = TimerReader(host.profile).read()
        assert snap.active(now[0]) and snap.deadline == now[0] + 5 * 60
        assert rp.timer_hero.text() == "05:00"

        # Cancel timer and start custom timer "7 мин" + [Старт]
        _click(app, rp.btn_cancel_timer)
        assert shell.expanded.stack.currentIndex() == rem_idx
        assert not TimerReader(host.profile).read().active(now[0])
        rp.timer_custom_input.setText("7 мин")
        _click(app, rp.btn_start_timer)
        assert shell.expanded.stack.currentIndex() == rem_idx, "Custom timer jumped away from reminders!"
        snap = TimerReader(host.profile).read()
        assert snap.active(now[0]) and snap.deadline == now[0] + 7 * 60
        assert rp.timer_hero.text() == "07:00"
        assert rp.timer_custom_input.text() == ""

        # Replace active timer via inline [Заменить активный таймер] confirmation bar (0 jump to commands!)
        _click(app, rp.timer_preset_buttons[15])
        assert shell.expanded.stack.currentIndex() == rem_idx, "Timer replace jumped to commands!"
        assert rp.timer_replace_bar.isVisible(), "Inline timer_replace_bar not shown!"
        assert rp.btn_replace_timer_confirm.isVisible() and rp.btn_replace_timer_cancel.isVisible()

        # Cancel replace first -> keeps 7 min timer
        _click(app, rp.btn_replace_timer_cancel)
        assert not rp.timer_replace_bar.isVisible()
        assert shell.expanded.stack.currentIndex() == rem_idx
        assert TimerReader(host.profile).read().deadline == now[0] + 7 * 60

        # Trigger replace again -> confirm via [Заменить активный таймер] -> 15 min timer active!
        _click(app, rp.timer_preset_buttons[15])
        assert rp.timer_replace_bar.isVisible()
        _click(app, rp.btn_replace_timer_confirm)
        assert not rp.timer_replace_bar.isVisible()
        assert shell.expanded.stack.currentIndex() == rem_idx
        assert host.pending is None and not shell.state.has_active_decision()
        assert TimerReader(host.profile).read().deadline == now[0] + 15 * 60
        assert rp.timer_hero.text() == "15:00"

        # Quick reminder creation with chip "Через 15 мин"
        _click(app, rp.reminder_chips["15m"])
        assert rp.reminder_chips["15m"].isChecked() is True
        rp.reminder_text_input.setText("позвонить врачу")
        _click(app, rp.btn_create_reminder)
        assert shell.expanded.stack.currentIndex() == rem_idx, "Quick chip reminder jumped away!"
        assert rp.reminder_text_input.text() == ""
        rows1 = _reminder_rows(host)
        assert len(rows1) == 1 and rows1[0]["body"] == "позвонить врачу" and rows1[0]["deadline"] == now[0] + 15 * 60

        # Uncheck chip and create reminder via free-form phrase
        _click(app, rp.reminder_chips["15m"])
        assert rp.reminder_chips["15m"].isChecked() is False
        rp.reminder_text_input.setText("завтра в 14:30 сдать отчёт")
        _click(app, rp.btn_create_reminder)
        assert shell.expanded.stack.currentIndex() == rem_idx, "Free-phrase reminder jumped away!"
        rows2 = _reminder_rows(host)
        assert len(rows2) == 2

        # Rich item cards: verify item.data(Qt.UserRole) preserved on EVERY item + inline [✕ Удалить] + [↩ Восстановить]
        assert rp.list_widget.count() == 2
        del_btn = None
        deleted_body = ""
        deleted_deadline = 0
        for i in range(rp.list_widget.count()):
            it = rp.list_widget.item(i)
            row_data = it.data(Qt.UserRole)
            assert row_data is not None and hasattr(row_data, "uid") and hasattr(row_data, "body")
            card = rp.list_widget.itemWidget(it)
            assert card is not None, "Rich card widget missing on RemindersPage item!"
            if row_data.body == "позвонить врачу":
                deleted_body = row_data.body
                deleted_deadline = row_data.deadline
                del_btn = next(b for b in card.findChildren(QPushButton) if "Удалить" in b.text())
        assert del_btn is not None, "Inline [✕ Удалить] button not found on rich reminder card!"

        _click(app, del_btn)
        assert shell.expanded.stack.currentIndex() == rem_idx, "Inline delete jumped away from reminders!"
        assert len(_reminder_rows(host)) == 1
        assert rp.undo_bar.isVisible() and rp.btn_restore_deleted.isVisible()

        _click(app, rp.btn_restore_deleted)
        assert shell.expanded.stack.currentIndex() == rem_idx
        assert not rp.undo_bar.isVisible()
        rows_restored = _reminder_rows(host)
        assert len(rows_restored) == 2
        assert any(r["body"] == deleted_body and r["deadline"] == deleted_deadline for r in rows_restored)

        # --- 2B. LearningPage (ergonomic direct save: 0 ASK, stays on "learning"; modalless erase + restore) ---
        shell.open_expanded("learning")
        _pump(app)
        lp = shell.learning_page
        learn_idx = shell.expanded._page_indices["learning"]
        assert shell.expanded.stack.currentIndex() == learn_idx

        # Short duration binding directly in place -> LEARNED, 0 ASK
        lp.kind_combo.setCurrentIndex(lp.kind_combo.findData("duration"))
        lp.short_name.setText("чай")
        lp.short_secs.setValue(240)
        _click(app, lp.btn_add_short)
        assert shell.expanded.stack.currentIndex() == learn_idx, "Short binding jumped away from learning!"
        assert host.pending is None and not shell.state.has_active_decision()
        assert lp.short_name.text() == ""
        assert any(f["kind"] == "duration" and f["name"] == "чай" and f["value"] == "240" for f in host.memory.records())

        # Personal phrase binding directly in place -> LEARNED, 0 ASK
        lp.phrase_input.setText("пора заваривать ароматный чай")
        lp.meaning_combo.setCurrentIndex(lp.meaning_combo.findData("GREET"))
        _click(app, lp.btn_bind_phrase)
        assert shell.expanded.stack.currentIndex() == learn_idx, "Phrase binding jumped away from learning!"
        assert host.pending is None and not shell.state.has_active_decision()
        assert lp.phrase_input.text() == ""
        assert any(f["kind"] == "phrase" and f["name"] == "пора заваривать ароматный чай" for f in host.memory.records())

        # Revoke via erase_selected -> 0 QMessageBox, shows "Привязка отозвана" + [↩ Восстановить] -> restores cleanly!
        count_before_erase = len(host.memory.records())
        assert count_before_erase == 2
        lp.facts_list.setCurrentRow(0)
        _click(app, lp.btn_erase)
        assert shell.expanded.stack.currentIndex() == learn_idx
        assert len(host.memory.records()) == count_before_erase - 1
        assert lp.note_label.text() == "Привязка отозвана"
        assert lp.btn_restore_fact.isVisible() and lp.btn_restore_fact.text() == "Восстановить"
        assert not lp.btn_restore_fact.icon().isNull()

        _click(app, lp.btn_restore_fact)
        assert shell.expanded.stack.currentIndex() == learn_idx
        assert not lp.btn_restore_fact.isVisible()
        assert len(host.memory.records()) == count_before_erase

        # --- 2C. WindowsRecordingPage: Profile Recordings Library + Modalless Export + In-Place Buttons ---
        rec_name = token() + ".mp4"
        rec_bytes = b"MOCK-FINALIZED-MP4-RECORDING-091B-" * 64
        rec_path = host.profile.path / rec_name
        rec_path.write_bytes(rec_bytes)
        stamp = skynet_recording.identity(rec_path)
        checksum = skynet_assets.sha(rec_path)
        rec_vals = (rec_name, json.dumps(stamp), 0, checksum)
        with host.profile.db:
            host.profile.db.execute(
                "INSERT INTO recordings VALUES(?,?,?,?,?)",
                (*rec_vals, skynet_recording.entry(host.profile, *rec_vals)),
            )

        shell.open_expanded("capture")
        _pump(app)
        wp = shell.windows_page
        cap_idx = shell.expanded._page_indices["capture"]
        assert shell.expanded.stack.currentIndex() == cap_idx

        assert wp.recordings_list.count() == 1
        assert not wp.recordings_empty_label.isVisible()
        rec_item = wp.recordings_list.item(0)
        assert rec_item.data(Qt.UserRole) == rec_name
        rec_label = rec_item.text()
        assert rec_name in rec_label and "МиБ" in rec_label and "." in rec_label
        assert wp.export_name_input.text() == Path(rec_name).stem

        # Export to stand export folder: WAITING -> receive_background -> SUCCEEDED, 0 modals, exact bytes!
        wp.export_name_input.setText("export-copy-091b")
        expected_dest = host.profile.path.parent / ("exports-" + host.profile.path.name) / "export-copy-091b.mp4"
        fake_media_report = {
            "ms": 1500,
            "tracks": [{"codec": "H264", "samples": 24, "first_ms": 0, "last_ms": 1500, "width": 1280, "height": 720}],
        }
        with patch.object(skynet_recording, "inspect_media", return_value=fake_media_report):
            _click(app, wp.btn_export_stand)
            assert shell.expanded.stack.currentIndex() == cap_idx, "Export jumped away from capture!"
            assert desk.port.background is not None, "Expected background WAITING transfer job"
            stages = _poll_background_to_completion(app, desk)
            assert len(stages) >= 1
            assert shell.expanded.stack.currentIndex() == cap_idx
            assert not wp.export_waiting_bar.isVisible()
            assert expected_dest.is_file(), f"Exported file missing: {expected_dest}"
            assert expected_dest.read_bytes() == rec_bytes, "Exported bytes mismatch!"
            ext_exp = [r[0] for r in host.profile.db.execute("SELECT state FROM external WHERE skill='EXPORT_RECORDING'")]
            assert ext_exp == ["SUCCEEDED"], f"Expected EXPORT_RECORDING SUCCEEDED, got {ext_exp}"

        # Dictation ON/OFF buttons stay on "capture" and update recording_feedback
        fake_target = [441001, 88201, 5001, "Notepad", "Блокнот"]
        fake_field = [441002, "Edit", "Поле"]
        fake_binding = (1, fake_target, fake_field, "Блокнот")
        desk.port.target = fake_target
        desk.port.field = fake_field
        with (
            patch.object(desk.port, "binding", return_value=fake_binding),
            patch.object(skynet_win32, "field_name", return_value="Поле"),
            patch.object(skynet_win32, "editor", return_value=("", 0, 0)),
        ):
            wp.recording_feedback.clear()
            _click(app, wp.btn_dict_on)
            assert shell.expanded.stack.currentIndex() == cap_idx, "Dictation ON jumped away from capture!"
            assert host.dictating() is True
            assert wp.recording_feedback.text().strip() != ""

            wp.recording_feedback.clear()
            _click(app, wp.btn_dict_off)
            assert shell.expanded.stack.currentIndex() == cap_idx, "Dictation OFF jumped away from capture!"
            assert host.dictating() is False
            assert wp.recording_feedback.text().strip() != ""

        # Screenshot button stays on "capture" and updates recording_feedback (mocked Snapshot, 0 real capture!)
        _FakeSnapshot.captured = []
        wp.chk_screens.setChecked(True)
        with patch.object(skynet_snapshots, "Snapshot", _FakeSnapshot):
            wp.recording_feedback.clear()
            _click(app, wp.btn_shot_main)
            assert shell.expanded.stack.currentIndex() == cap_idx, "Screenshot jumped away from capture!"
            assert len(_FakeSnapshot.captured) == 1
            assert wp.recording_feedback.text().strip() != ""
        wp.chk_screens.setChecked(False)

        # Open folder button stays on "capture" and updates recording_feedback (mocked Shell.Application + os.startfile!)
        opened_folders: list[str] = []

        class _FakeShellWindows:
            @property
            def Count(self):
                return len(opened_folders)

            def Item(self, idx):
                return SimpleNamespace(Document=SimpleNamespace(Folder=SimpleNamespace(Self=SimpleNamespace(Path=opened_folders[idx]))))

        fake_comtypes_client = SimpleNamespace(
            CreateObject=lambda prog_id, dynamic=True: SimpleNamespace(Windows=lambda: _FakeShellWindows())
        )
        fake_comtypes = SimpleNamespace(client=fake_comtypes_client)
        with (
            patch.dict(sys.modules, {"comtypes": fake_comtypes, "comtypes.client": fake_comtypes_client}),
            patch.object(os, "startfile", side_effect=lambda p: opened_folders.append(str(p))),
        ):
            wp.recording_feedback.clear()
            _click(app, wp.btn_open_folder)
            assert shell.expanded.stack.currentIndex() == cap_idx, "Open folder jumped away from capture!"
            assert len(opened_folders) == 1 and Path(opened_folders[0]) == host.profile.path
            assert wp.recording_feedback.text().strip() != ""

        desk.exit()
        _pump(app)

    modal_guard.assert_zero("group2")
    return {
        "pass": True,
        "modals": 0,
        "reminders_inplace_zero_jumps": True,
        "learning_direct_and_undo": True,
        "capture_export_dictation_shot_folder_inplace": True,
    }


# =============================================================================
# GROUP 3: Modalless LabUpdatePanel & DiagnosticsPage
# =============================================================================
def _seed_interrupted_queue_profile(assets: Assets, now_box: list[int]) -> str:
    """Create a profile with a genuine UNKNOWN reminder queue dispute + uncertain Windows op."""
    pname = "d091b-g3-" + token()[:10]
    port = Windows(assets, Understanding(), {})
    host = Host(pname, True, platform=port, clock=lambda: now_box[0])
    with closing(host):
        # First create one valid reminder so revision=1
        q0 = host.submit(host.event("напомни через час чай"))
        assert q0["code"] == "action" and host.confirm(q0["nonce"])["status"] == "SUCCEEDED"

        # Interrupt the next reminder creation right after ARMED -> UNKNOWN on reopen!
        def _cut(place: str) -> None:
            if place == "armed":
                raise OSError("synthetic_interruption_091b")

        host.world.step = _cut
        q1 = host.submit(host.event("напомни через час встреча", uid="dispute-op-091b"))
        assert q1["code"] == "action"
        res = host.confirm(q1["nonce"])
        assert res["status"] == "UNKNOWN"
        profile_db_path = host.profile.path / "control.db"

    # Seed an uncertain Windows op in external table AFTER host closed cleanly on UNKNOWN
    with closing(sqlite3.connect(profile_db_path)) as db:
        with db:
            db.execute(
                "INSERT INTO external VALUES (?,?,?,?,?)",
                ("uncertain-win-091b", "CLOSE_APP", "mock-bind", "UNKNOWN", now_box[0]),
            )
    return pname


def check_group3_modalless_updates_and_diagnostics(
    app: QApplication, assets: Assets, stand: Path, td: Path, modal_guard: _ModalGuard
) -> dict:
    now = [START_CLOCK]
    pname = _seed_interrupted_queue_profile(assets, now)
    host, desk = _make_desktop(app, assets, pname, now, create=False)
    with closing(host):
        fake_link = _FakeWorkerLink(rollback=True, notice="")
        desk.configure_lab_context(installed=True, link=fake_link, outer_profile=td / "outer-g3", install_dir=td)
        shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
        shell.open_expanded("diagnostics")
        _pump(app)

        dp = shell.diagnostics_page
        panel = dp.update_panel
        assert panel.auto_confirm is False, "LabUpdatePanel default auto_confirm must be False!"

        # --- 3A. LabUpdatePanel modalless inline confirm_bar (install & rollback) ---
        new_digest = "c4" * 32
        new_rel = _FakeRelease("0.9.99", new_digest, 180 * 1024 * 1024)
        panel.set_client_factory(lambda: _FakeUpdateClient(offered=new_rel, out_dir=td / "dl-g3"))
        _click(app, panel.btn_check)
        _wait_until(app, lambda: panel.job is None, label="g3 update check")
        assert panel.btn_download.isEnabled()
        _click(app, panel.btn_download)
        _wait_until(app, lambda: panel.job is None, label="g3 update download")
        assert panel.btn_install.isVisible() and panel.btn_install.isEnabled()
        assert panel.btn_rollback.isVisible() and panel.btn_rollback.isEnabled()

        # Install click -> inline confirm_bar (0 QMessageBox!), Cancel aborts cleanly
        _click(app, panel.btn_install)
        assert panel.confirm_bar.isVisible()
        assert "0.9.99" in panel.confirm_label.text() and new_digest[:16] in panel.confirm_label.text()
        assert len(fake_link.sent) == 0
        _click(app, panel.btn_confirm_cancel)
        assert not panel.confirm_bar.isVisible()
        assert "отменено" in panel.status_label.text().lower()
        assert len(fake_link.sent) == 0

        # Install click -> Confirm sends IPC ("install", new_digest) to fake WorkerLink!
        _click(app, panel.btn_install)
        assert panel.confirm_bar.isVisible()
        _click(app, panel.btn_confirm_apply)
        assert not panel.confirm_bar.isVisible()
        assert fake_link.sent == [("install", new_digest)]

        # Unlock via refusal so we can also verify rollback inline confirmation!
        fake_link.push_refusal("Тестовая пауза слота")
        panel.poll_supervisor()
        _pump(app)
        assert panel.btn_rollback.isEnabled()

        # Rollback click -> inline confirm_bar (0 QMessageBox!), Cancel -> Confirm sends ("rollback", None)
        _click(app, panel.btn_rollback)
        assert panel.confirm_bar.isVisible()
        assert "откатить" in panel.confirm_label.text().lower()
        _click(app, panel.btn_confirm_cancel)
        assert not panel.confirm_bar.isVisible()
        assert len(fake_link.sent) == 1

        _click(app, panel.btn_rollback)
        assert panel.confirm_bar.isVisible()
        _click(app, panel.btn_confirm_apply)
        assert not panel.confirm_bar.isVisible()
        assert fake_link.sent[-1] == ("rollback", None)
        fake_link.push_refusal("Завершено")
        panel.poll_supervisor()
        _pump(app)

        # --- 3B. DiagnosticsPage inline review_card for BOTH queue dispute & uncertain Windows op ---
        assert host.world.pending() is not None, "Seeded UNKNOWN queue dispute missing!"
        assert len(desk.port.uncertain()) == 1, "Seeded uncertain Windows op missing!"

        # 1) Queue dispute review: open -> check disabled -> cancel -> open -> check -> close
        _click(app, dp.btn_review)
        assert dp.review_card.isVisible()
        assert "Сверка очереди напоминаний" in dp.review_title.text()
        assert dp.review_confirm_chk.isChecked() is False
        assert dp.btn_close_dispute.isEnabled() is False

        _click(app, dp.btn_cancel_dispute)
        assert not dp.review_card.isVisible()
        assert host.world.pending() is not None, "Cancel dispute must preserve lock!"

        _click(app, dp.btn_review)
        assert dp.review_card.isVisible() and not dp.btn_close_dispute.isEnabled()
        dp.review_confirm_chk.setChecked(True)
        _pump(app)
        assert dp.btn_close_dispute.isEnabled() is True
        _click(app, dp.btn_close_dispute)
        assert not dp.review_card.isVisible()
        assert host.world.pending() is None, "Queue dispute was not closed!"
        assert "Спор по напоминанию закрыт" in dp.health_note.text()

        # 2) Uncertain Windows op review (0.9.7 human Russian label, no hex UID, no checkbox, 1-click clear)
        assert len(desk.port.uncertain()) == 1
        _click(app, dp.btn_review)
        assert dp.review_card.isVisible()
        assert "CLOSE_APP" not in dp.review_title.text()
        assert "Закрытие приложения" in dp.review_body.toPlainText()
        assert "uncertain-win-091b" not in dp.review_body.toPlainText()
        assert not dp.review_confirm_chk.isVisible()
        assert dp.btn_close_dispute.isEnabled() is True
        assert dp.btn_close_dispute.text() == "Очистить уведомления"
        _click(app, dp.btn_close_dispute)
        assert not dp.review_card.isVisible()
        assert desk.port.uncertain() == [], "Uncertain Windows op was not cleared!"
        assert "очищены" in dp.health_note.text().lower()

        # 3) No disputes remaining
        _click(app, dp.btn_review)
        assert not dp.review_card.isVisible()
        assert "Спорных операций нет" in dp.health_note.text()

        # --- 3C. Reserve btn_classic_ui at bottom of DiagnosticsPage switches to Classic UI ---
        assert dp.btn_classic_ui.isVisible()
        _click(app, dp.btn_classic_ui)
        assert desk.modern_active is False
        assert desk.isVisible() is True
        assert host.policy == "strict_lab"

        desk.exit()
        _pump(app)

    modal_guard.assert_zero("group3")
    return {
        "pass": True,
        "modals": 0,
        "update_panel_inline_confirm_and_ipc": fake_link.sent,
        "diagnostics_inline_queue_and_windows_review": True,
        "diagnostics_reserve_classic_switch": True,
    }


# =============================================================================
# GROUP 4: UI 2.0 CommandFeed, CoreChatPage Bubbles + F05, Collapsible Import089Wizard
# =============================================================================
def check_group4_feed_chat_bubbles_and_settings_wizard(
    app: QApplication, assets: Assets, stand: Path, td: Path, modal_guard: _ModalGuard
) -> dict:
    now = [START_CLOCK]
    pname = "d091b-g4-" + token()[:10]
    outer_089 = td / "outer-089-g4"
    _build_synthetic_089_profile(outer_089, int(time.time()))

    host, desk = _make_desktop(app, assets, pname, now, create=True)
    with closing(host), patch.object(desk.speech, "speak", return_value=True):
        desk.configure_lab_context(installed=True, link=None, outer_profile=outer_089, install_dir=td)
        shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
        exp = shell.expanded

        # --- 4A. Header & Sidebar cleanup ---
        assert not exp.btn_interrupt.isVisible(), "btn_interrupt must be hidden at rest!"
        assert not exp.btn_mode.isVisible(), "btn_mode must not be visible in header!"
        assert not exp.btn_classic_ui.isVisible(), "btn_classic_ui must be hidden in sidebar!"
        # Verify btn_interrupt appears ONLY during Core.SPEAKING and hides again at rest
        prev_vs = shell.state.voice_state
        shell.state.voice_state = VoiceState(Core.SPEAKING, Mic.OFF, False)
        shell._apply_all()
        assert exp.btn_interrupt.isVisible() and exp.btn_interrupt.isEnabled()
        shell.state.voice_state = prev_vs
        shell._apply_all()
        assert not exp.btn_interrupt.isVisible()

        # --- 4B. CommandFeed: Welcome card (4 chips) -> FeedCard -> Voice source -> quick_actions_bar & teach_bar ---
        assert exp.welcome_card.isVisible()
        assert len(exp.example_buttons) == 4
        assert all(b.isVisible() for b in exp.example_buttons)
        assert exp.example_buttons[0].text() == "Привет"
        assert len(exp.feed_cards) == 0
        assert not exp.last_result_view.isVisible()
        assert not exp.journal_view.isVisible()

        # Click "Привет" chip -> executes & replaces welcome card with FeedCard
        _click(app, exp.example_buttons[0])
        assert not exp.welcome_card.isVisible(), "Welcome card must hide once journal has entries!"
        assert len(exp.feed_cards) == 1
        card0 = exp.feed_cards[0]
        assert card0.objectName() == "FeedCard"
        cmd_lbl = card0.findChild(QLabel, "FeedCommand")
        badge_lbl = card0.findChild(QLabel, "FeedBadge")
        detail_lbl = card0.findChild(QLabel, "FeedDetail")
        assert cmd_lbl is not None and cmd_lbl.property("source") == "text" and "привет" in cmd_lbl.text().lower()
        assert badge_lbl is not None and badge_lbl.text() == "Выполнено" and badge_lbl.property("tone") == "ok"
        assert detail_lbl is not None and bool(detail_lbl.textInteractionFlags() & Qt.TextSelectableByMouse)
        assert detail_lbl.text().strip() != ""
        # Zero visible QPlainTextEdit inside CommandFeed!
        visible_plain = [w for w in exp.command_feed.findChildren(QPlainTextEdit) if w.isVisible()]
        assert visible_plain == [], f"Unexpected visible QPlainTextEdit in CommandFeed: {visible_plain}"
        # Hidden last_result_view synced!
        assert not exp.last_result_view.isVisible()
        assert "привет" in exp.last_result_view.toPlainText().lower()
        assert detail_lbl.text() in exp.last_result_view.toPlainText()

        # Voice command -> marks source="voice" on newest FeedCard!
        _deliver_voice_listen(app, desk, "привет")
        assert len(exp.feed_cards) == 2
        voice_cmd_lbl = exp.feed_cards[0].findChild(QLabel, "FeedCommand")
        assert voice_cmd_lbl is not None and voice_cmd_lbl.property("source") == "voice", (
            f"Expected source='voice' on FeedCommand, got {voice_cmd_lbl.property('source') if voice_cmd_lbl else None!r}"
        )

        # quick_actions_bar mounted and visible on top FeedCard
        _enter(app, exp.cmd_input, "напомни через 15 минут проверить ленту")
        assert exp.quick_actions_bar.isVisible()
        assert exp.quick_actions_bar.parent() is exp.feed_cards[0]

        # teach_bar mounted and visible on top FeedCard for teachable unsupported phrase
        _enter(app, exp.cmd_input, "пора заваривать зелёный чай")
        assert exp.teach_bar.isVisible()
        assert exp.teach_bar.parent() is exp.feed_cards[0]

        # --- 4C. CoreChatPage Bubbles + Clipboard + Collapsible Proof + F05 ---
        shell.open_expanded("chat")
        _pump(app)
        cp = shell.chat_page

        def fake_start(proc, exe, args):
            proc.started.emit()

        def fake_write(proc, data):
            return len(data)

        with (
            patch.object(QProcess, "start", fake_start),
            patch.object(QProcess, "write", fake_write),
            patch.object(QProcess, "closeWriteChannel", lambda *a: None),
            patch.object(QProcess, "kill", lambda *a: None),
            patch.object(QProcess, "waitForFinished", lambda *a: True),
        ):
            # Details collapsed by default
            assert not cp.toggle_details.isChecked()
            assert not cp.tabs.isVisible()
            assert cp.toggle_details.text() == "Доказательство и сертификат" and not cp.toggle_details.icon().isNull()

            # Submit question and receive proved Core JSON
            cp.input.setPlainText("Что проверяет UI 2.0?")
            cp.submit()
            assert cp.active is not None
            proc0 = cp.active[0]
            _emit_core_json(
                proc0,
                {
                    "mode": "independent",
                    "reading": {
                        "question": "Что проверяет UI 2.0?",
                        "reply": None,
                        "state": "unique",
                        "canonical": "ui2_check",
                    },
                    "proof": {
                        "state": "proved",
                        "canonical": "ui2_check",
                        "certificate": {
                            "public": {
                                "application_fact": {
                                    "text": "Сертификат UI 2.0 подтверждён",
                                    "premises": ["Единый Host и A2 квитанции"],
                                },
                                "claims": [{"text": "Доказательство активно"}],
                            }
                        },
                    },
                },
            )
            _pump(app)

            assert cp.messages.count() == 1
            bubble = cp.messages.itemWidget(cp.messages.item(0))
            assert bubble is not None, "CoreChatPage bubble widget missing!"
            assert bubble.findChild(QFrame, "ChatBubbleUser") is not None
            assert bubble.findChild(QFrame, "ChatBubbleCore") is not None
            ans_lbl = getattr(bubble, "answer_label", None)
            assert ans_lbl is not None
            ans_need_h = ans_lbl.heightForWidth(max(120, ans_lbl.width()))
            assert ans_lbl.height() >= ans_need_h - 1, (
                f"CoreChatPage answer_label clipped: height={ans_lbl.height()} < need={ans_need_h}"
            )
            btn_copy = getattr(bubble, "btn_copy", None)
            assert btn_copy is not None and btn_copy.isVisible() and btn_copy.text() == "Копировать ответ"

            # Verify [Копировать ответ] copies exact answer text to clipboard!
            stored_answer = cp.db.execute("SELECT answer FROM turns ORDER BY id DESC LIMIT 1").fetchone()[0]
            QApplication.clipboard().setText("")
            _click(app, btn_copy)
            assert QApplication.clipboard().text() == stored_answer, (
                f"Clipboard mismatch: {QApplication.clipboard().text()!r} != {stored_answer!r}"
            )
            assert btn_copy.text() == "Скопировано"

            # Toggle "▸ Доказательство и сертификат" open -> shows pages[0..3] with proof!
            _click(app, cp.toggle_details)
            assert cp.toggle_details.isChecked() is True
            assert cp.tabs.isVisible() is True
            assert cp.toggle_details.text() == "Доказательство и сертификат" and not cp.toggle_details.icon().isNull()
            assert len(cp.pages) == 4
            assert "Что проверяет UI 2.0?" in cp.pages[0].toPlainText()
            assert "ui2_check" in cp.pages[1].toPlainText()
            assert "Единый Host" in cp.pages[2].toPlainText()
            assert "Сертификат UI 2.0 подтверждён" in cp.pages[3].toPlainText()
            _click(app, cp.toggle_details)
            assert not cp.tabs.isVisible()

            # F05: Two-draft preservation + swap + 0 rows on malformed JSON!
            cp.new_dialog()
            did = cp.dialogs.currentData()
            cp.input.setPlainText("f05-first-draft")
            cp.submit()
            timer_t1 = cp.active[5]["timer"]
            cp.input.setPlainText("f05-second-draft")
            timer_t1.timeout.emit()
            _pump(app)
            assert cp.active is None
            assert cp.input.toPlainText() == "f05-second-draft"
            assert cp.unsent_texts == ("f05-first-draft",)
            assert cp.unsent_bar.isVisible()

            _click(app, cp.btn_swap_unsent)
            assert cp.input.toPlainText() == "f05-first-draft"
            assert cp.unsent_texts == ("f05-second-draft",)
            _click(app, cp.btn_swap_unsent)
            assert cp.input.toPlainText() == "f05-second-draft"
            assert cp.unsent_texts == ("f05-first-draft",)
            cp.discard_unsent_draft()

            # Malformed JSON -> 0 rows written, draft preserved!
            rows_before_bad = cp.db.execute("SELECT COUNT(*) FROM turns WHERE dialog=?", (did,)).fetchone()[0]
            for bad_bytes in (b"{broken-json", b"\xff\xfe\xfd"):
                cp.input.setPlainText("draft-survives-bad-json")
                cp.submit()
                bad_proc = cp.active[0]
                with (
                    patch.object(bad_proc, "readAllStandardOutput", return_value=bad_bytes),
                    patch.object(bad_proc, "readAllStandardError", return_value=b""),
                ):
                    bad_proc.finished.emit(0, QProcess.NormalExit)
                _pump(app)
                rows_after_bad = cp.db.execute("SELECT COUNT(*) FROM turns WHERE dialog=?", (did,)).fetchone()[0]
                assert rows_after_bad == rows_before_bad, "Malformed JSON must write 0 rows!"
                assert cp.input.toPlainText() == "draft-survives-bad-json"

        # --- 4D. 4-Card SettingsPage: Zero-Vosk hides c4_card when clean/imported, shows on unimported 0.8.9 or vosk_only ---
        shell.open_expanded("settings")
        _pump(app)
        sp = shell.settings_page
        expected_caps = {
            "ГОЛОС И ОЗВУЧИВАНИЕ",
            "ИНТЕРФЕЙС И КОМПАКТНАЯ СФЕРА",
            "СЕТЬ, ЗВУК И СИСТЕМНЫЕ РАЗРЕШЕНИЯ",
            "ПЕРЕХОД С ВЕРСИИ 0.8.9 И МОДЕЛИ РЕЧИ",
        }
        found_caps = {
            lbl.text()
            for lbl in sp.findChildren(QLabel, "SectionCap")
            if lbl.parent() is not None and lbl.parent().objectName() == "PanelCard"
        }
        assert expected_caps <= found_caps, f"Missing SettingsPage section cards: {expected_caps - found_caps}"

        # Desktop 0.9.37+: Zero-Vosk hides c4_card by default even when external 0.8.9 profile exists;
        # opens cleanly via explicit _expand_import_wizard() (or DiagnosticsPage reserve button / vosk_only).
        wiz = sp.import_wizard
        assert wiz.current_plan is not None
        assert sp._c4_card.isVisible() is False
        sp._expand_import_wizard()
        _pump(app)
        assert sp._c4_card.isVisible() is True
        assert wiz.isVisible() and not sp.import_collapsed_bar.isVisible()

        # Collapse hides c4_card cleanly in Zero-Vosk; explicit expand brings it back
        _click(app, wiz.btn_collapse_import)
        assert sp._c4_card.isVisible() is False
        assert not wiz.isVisible()
        sp._expand_import_wizard()
        _pump(app)
        assert sp._c4_card.isVisible() is True
        assert wiz.isVisible() and not sp.import_collapsed_bar.isVisible()

        # Run real 0.8.9 import -> persists imported_089: True, stays open in same session, collapses & hides c4_card in Zero-Vosk!
        assert wiz.current_plan is not None and wiz.btn_import.isEnabled()
        _click(app, wiz.btn_import)
        assert wiz.imported_profile_name is not None
        assert sp._c4_card.isVisible() is True
        assert wiz.isVisible() and wiz.btn_restart_imported.isVisible()
        disk_imp = json.loads((host.profile.path / "settings.json").read_bytes())
        assert disk_imp["user_prefs"]["imported_089"] is True

        _click(app, wiz.btn_collapse_import)
        assert not wiz.isVisible()
        assert sp._c4_card.isVisible() is False, "After import collapse in Zero-Vosk, c4_card must hide completely!"
        assert sp.import_collapsed_label.text() == "✓ Данные из 0.8.9 перенесены"
        assert sp.btn_expand_import.text() == "Открыть мастер импорта"

        # Switching to vosk_only reveals c4_card with collapsed imported bar, allowing manual expand
        stt_cb = sp._controls["stt_engine"]
        stt_cb.setCurrentIndex(stt_cb.findData("vosk_only"))
        _pump(app)
        assert sp._c4_card.isVisible() is True
        assert sp.import_collapsed_bar.isVisible() is True
        _click(app, sp.btn_expand_import)
        assert wiz.isVisible() and not sp.import_collapsed_bar.isVisible()

        desk.exit()
        _pump(app)

    # Restart fresh Desktop on same profile -> imported_089: True hides c4_card completely in Zero-Vosk (3 clean cards visible)!
    host2, desk2 = _make_desktop(app, assets, pname, now, create=False)
    with closing(host2):
        shell2 = _open_modern(app, desk2, workarea=QRect(0, 0, 1280, 720))
        shell2.open_expanded("settings")
        _pump(app)
        sp2 = shell2.settings_page
        assert desk2.options.get("imported_089") is True
        assert sp2._c4_card.isVisible() is False, "c4_card must be hidden on restart for already-imported Zero-Vosk profile!"
        visible_caps2 = {
            lbl.text()
            for lbl in sp2.findChildren(QLabel, "SectionCap")
            if lbl.parent() is not None and lbl.parent().objectName() == "PanelCard" and lbl.isVisible()
        }
        assert visible_caps2 == {
            "ГОЛОС И ОЗВУЧИВАНИЕ",
            "ИНТЕРФЕЙС И КОМПАКТНАЯ СФЕРА",
            "СЕТЬ, ЗВУК И СИСТЕМНЫЕ РАЗРЕШЕНИЯ",
        }, f"Expected exactly 3 clean visible cards, got {visible_caps2}"
        assert sp2.import_collapsed_label.text() == "✓ Данные из 0.8.9 перенесены"
        assert sp2.import_wizard.isVisible() is False
        # Switching stt_engine to vosk_only brings c4_card back automatically
        stt_cb2 = sp2._controls["stt_engine"]
        stt_cb2.setCurrentIndex(stt_cb2.findData("vosk_only"))
        _pump(app)
        assert sp2._c4_card.isVisible() is True
        assert sp2.import_collapsed_bar.isVisible() is True
        _click(app, sp2.btn_expand_import)
        assert sp2.import_wizard.isVisible() is True
        desk2.exit()
        _pump(app)

    modal_guard.assert_zero("group4")
    return {
        "pass": True,
        "modals": 0,
        "header_sidebar_cleanup": True,
        "command_feed_cards_voice_and_bars": True,
        "chat_bubbles_copy_proof_f05": True,
        "settings_4cards_and_import_collapse_persist": True,
    }


# =============================================================================
# GROUP 5: Compact Sphere Context Menu & Global Hotkey Ctrl+Shift+Space
# =============================================================================
def check_group5_compact_menu_and_global_hotkey(
    app: QApplication, assets: Assets, stand: Path, modal_guard: _ModalGuard
) -> dict:
    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "d091b-g5-" + token()[:10], now)
    cfg_path = host.profile.path / "settings.json"
    with closing(host):
        shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))

        # --- 5A. Compact Sphere Context Menu (collapsed sphere & expanded card header) ---
        shell.return_to_compact(collapse_to_orb=True)
        _pump(app)
        comp = shell.compact

        # Test contextMenuEvent fires on collapsed sphere AND on expanded head_bar (but not card body)
        menu_exec_calls: list[int] = [0]
        orig_build_menu = comp.build_context_menu

        def _nonblocking_menu():
            m = orig_build_menu()
            m.exec = lambda *a, **kw: (menu_exec_calls.__setitem__(0, menu_exec_calls[0] + 1), None)[1]
            return m

        with patch.object(comp, "build_context_menu", side_effect=_nonblocking_menu):
            ev_orb = QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(36, 36), comp.mapToGlobal(QPoint(36, 36)))
            comp.contextMenuEvent(ev_orb)
            assert menu_exec_calls[0] == 1, "contextMenuEvent did not open menu on collapsed sphere!"

            shell.open_compact_card()
            _pump(app)
            hb_pt = comp.head_bar.geometry().center()
            ev_head = QContextMenuEvent(QContextMenuEvent.Mouse, hb_pt, comp.mapToGlobal(hb_pt))
            comp.contextMenuEvent(ev_head)
            assert menu_exec_calls[0] == 2, "contextMenuEvent did not open menu on expanded card header!"

            body_pt = comp.result_view.geometry().center()
            ev_body = QContextMenuEvent(QContextMenuEvent.Mouse, body_pt, comp.mapToGlobal(body_pt))
            comp.contextMenuEvent(ev_body)
            assert menu_exec_calls[0] == 2, "contextMenuEvent should not hijack card body right-click!"

        # Inspect ALL required items of build_context_menu() and trigger them cleanly
        menu = comp.build_context_menu()
        try:
            top_actions = [a for a in menu.actions() if not a.isSeparator()]
            by_text = {a.text(): a for a in top_actions}

            assert "Сказать команду (Push-to-Talk)" in by_text and not by_text["Сказать команду (Push-to-Talk)"].icon().isNull()
            assert "Дежурный микрофон" in by_text and by_text["Дежурный микрофон"].isCheckable()
            assert "Озвучивание ответов" in by_text and by_text["Озвучивание ответов"].menu() is not None
            assert "Режим спутника" in by_text and by_text["Режим спутника"].menu() is not None
            assert "Напоминания и таймер" in by_text
            assert "Открыть полное окно" in by_text
            assert "Скрыть в трей" in by_text
            assert "Выход" in by_text

            spoken_acts = {a.data(): a for a in by_text["Озвучивание ответов"].menu().actions()}
            assert set(spoken_acts.keys()) == {"always", "voice_only", "off"}
            assert all(a.isCheckable() for a in spoken_acts.values())

            beh_acts = {a.data(): a for a in by_text["Режим спутника"].menu().actions()}
            assert set(beh_acts.keys()) == {"B", "A"}
            assert all(a.isCheckable() for a in beh_acts.values())

            # Trigger PTT action
            ptt_hits = [0]
            with patch.object(shell.voice, "_push_to_talk_fn", lambda: ptt_hits.__setitem__(0, ptt_hits[0] + 1)):
                by_text["Сказать команду (Push-to-Talk)"].trigger()
                _pump(app)
            assert ptt_hits[0] == 1

            # Trigger checkable Дежурный микрофон
            standby_hits = [0]
            with patch.object(desk, "toggle_standby", side_effect=lambda: standby_hits.__setitem__(0, standby_hits[0] + 1)):
                by_text["Дежурный микрофон"].trigger()
                _pump(app)
            assert standby_hits[0] == 1

            # Trigger spoken mode -> "voice_only" -> persists to user_prefs!
            spoken_acts["voice_only"].trigger()
            _pump(app)
            assert desk.get_spoken_mode() == "voice_only"
            assert json.loads(cfg_path.read_bytes())["user_prefs"]["spoken_mode"] == "voice_only"

            # Trigger behavior -> "A" -> persists to user_prefs!
            beh_acts["A"].trigger()
            _pump(app)
            assert shell.state.behavior == BehaviorMode.AUTO_EXPAND
            assert desk.options["compact_mode"] == "A"
            assert json.loads(cfg_path.read_bytes())["user_prefs"]["compact_mode"] == "A"

            # Trigger "Напоминания и таймер" -> opens expanded window on "reminders" tab!
            by_text["Напоминания и таймер"].trigger()
            _pump(app)
            assert shell.state.surface == SurfaceMode.EXPANDED
            assert shell.expanded.stack.currentIndex() == shell.expanded._page_indices["reminders"]

            # Return to compact & trigger "Открыть полное окно"
            shell.return_to_compact(collapse_to_orb=True)
            _pump(app)
            by_text["Открыть полное окно"].trigger()
            _pump(app)
            assert shell.state.surface == SurfaceMode.EXPANDED

            # Trigger "Скрыть в трей"
            by_text["Скрыть в трей"].trigger()
            _pump(app)
            assert shell.state.surface == SurfaceMode.COMPACT or (
                not shell.expanded.isVisible() and not shell.compact.isVisible()
            )

            # Trigger "Выход" (spied so we continue to hotkey tests)
            exit_hits = [0]
            with patch.object(desk, "exit", side_effect=lambda: exit_hits.__setitem__(0, exit_hits[0] + 1)):
                by_text["Выход"].trigger()
                _pump(app)
            assert exit_hits[0] == 1
        finally:
            menu.deleteLater()

        # --- 5B. GlobalHotkeyManager unit & shell integration ---
        # 1) Standalone register / nativeEventFilter / unregister
        cb_hits = [0]
        fake_u32 = _FakeUser32(allow_register=True)
        mgr = GlobalHotkeyManager(lambda: cb_hits.__setitem__(0, cb_hits[0] + 1), user32=fake_u32)
        assert mgr.is_registered is False and mgr.last_error == ""
        assert mgr.register(app) is True
        assert mgr.is_registered is True and mgr.last_error == ""
        assert fake_u32.register_calls == [(None, HOTKEY_ID, MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, VK_SPACE)]
        # Idempotent re-register
        assert mgr.register(app) is True
        assert len(fake_u32.register_calls) == 1

        # Non-matching WM_HOTKEY ignored
        msg_other = wintypes.MSG()
        msg_other.message = WM_HOTKEY
        msg_other.wParam = 0x1111
        assert mgr.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(msg_other)) == (False, 0)
        _pump(app)
        assert cb_hits[0] == 0

        # Matching WM_HOTKEY dispatches callback cleanly
        msg_hit = wintypes.MSG()
        msg_hit.message = WM_HOTKEY
        msg_hit.wParam = HOTKEY_ID
        assert mgr.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(msg_hit)) == (True, 0)
        _pump(app)
        assert cb_hits[0] == 1

        assert mgr.unregister(app) is True
        assert mgr.is_registered is False
        assert fake_u32.unregister_calls == [(None, HOTKEY_ID)]
        assert mgr.unregister(app) is False  # idempotent

        # 2) Conflict handling: RegisterHotKey returning 0 -> registered=False, non-empty last_error, 0 crash
        conflict_u32 = _FakeUser32(allow_register=False)
        mgr_conflict = GlobalHotkeyManager(lambda: None, user32=conflict_u32)
        assert mgr_conflict.register(app) is False
        assert mgr_conflict.is_registered is False
        assert "Ctrl+Shift+Space" in mgr_conflict.last_error

        # 3) Shell WM_HOTKEY when hidden -> reveals compact WITHOUT stealing focus (0 activateWindow) + triggers PTT!
        shell_u32 = _FakeUser32(allow_register=True)
        shell.hotkey_manager._user32 = shell_u32
        assert shell.set_global_hotkey_enabled(True) is True
        assert shell.hotkey_manager.is_registered is True

        shell.hide_surfaces()
        _pump(app)
        assert not shell.expanded.isVisible() and not shell.compact.isVisible()

        ptt_hotkey_hits = [0]
        activate_hits = [0]
        with (
            patch.object(shell.voice, "_push_to_talk_fn", lambda: ptt_hotkey_hits.__setitem__(0, ptt_hotkey_hits[0] + 1)),
            patch.object(shell.compact, "activateWindow", side_effect=lambda: activate_hits.__setitem__(0, activate_hits[0] + 1)),
        ):
            handled, res = shell.hotkey_manager.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(msg_hit))
            assert handled is True and res == 0
            _pump(app)
        assert shell.compact.isVisible() is True, "Global hotkey did not reveal compact card when hidden!"
        assert activate_hits[0] == 0, "Global hotkey must NOT call compact.activateWindow() (focus steal)!"
        assert ptt_hotkey_hits[0] == 1, "Global hotkey did not trigger Push-to-Talk!"

        # 4) SettingsPage global_hotkey checkbox toggle (False -> Save -> unregister, True -> Save -> register)
        shell.open_expanded("settings")
        _pump(app)
        sp = shell.settings_page
        hk_chk = sp._controls["global_hotkey"]
        assert hk_chk.isChecked() is True

        hk_chk.setChecked(False)
        _click(app, sp.btn_save)
        assert desk.options["global_hotkey"] is False
        assert shell.state.global_hotkey is False
        assert shell.hotkey_manager.is_registered is False
        assert json.loads(cfg_path.read_bytes())["user_prefs"]["global_hotkey"] is False

        hk_chk.setChecked(True)
        _click(app, sp.btn_save)
        assert desk.options["global_hotkey"] is True
        assert shell.state.global_hotkey is True
        assert shell.hotkey_manager.is_registered is True
        assert json.loads(cfg_path.read_bytes())["user_prefs"]["global_hotkey"] is True

        # Shutdown cleanly unregisters hotkey
        desk.exit()
        _pump(app)
        assert shell.hotkey_manager.is_registered is False

    modal_guard.assert_zero("group5")
    return {
        "pass": True,
        "modals": 0,
        "compact_context_menu_all_items": True,
        "global_hotkey_register_dispatch_unregister": True,
        "global_hotkey_conflict_handled": mgr_conflict.last_error,
        "settings_global_hotkey_toggle": True,
    }


# =============================================================================
# GROUP 6: Layout & Geometry Audit (1280x720 and 1280x552, DPI 100% and 125%)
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
    """Check every visible interactive control for non-zero/untruncated size & parent viewport containment."""
    issues: list[str] = []
    seen_ids: set[int] = set()
    for cls in (QPushButton, QLineEdit, QComboBox, QCheckBox, QSpinBox):
        for w in root_widget.findChildren(cls):
            if id(w) in seen_ids or not w.isVisible():
                continue
            seen_ids.add(id(w))
            # Ignore internal child buttons/edits embedded inside Qt compound controls (e.g. QSpinBox/QLineEdit clear btn)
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
        host, desk = _make_desktop(app, assets, f"d091b-g6-{dpi_tag}-{wa_name}-" + token()[:6], now)
        with closing(host):
            host.set_policy("ergonomic")
            shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=rect)
            desk.modern_active = True
            shell.activate(surface=SurfaceMode.EXPANDED, page="commands")
            shell.stop_polling()
            _pump(app)

            # Populate Commands with 1 reminder card so FeedCard + quick_actions_bar are audited too
            _enter(app, shell.expanded.cmd_input, "напомни через 15 минут сверить геометрию")
            _pump(app)

            # Forbidden technical strings check on Commands
            cmd_texts = _collect_visible_texts(shell.expanded)
            for bad in FORBIDDEN_TECH_STRINGS:
                hits = [t for t in cmd_texts if bad in t]
                assert not hits, f"[{dpi_tag}/{wa_name}] Technical string {bad!r} leaked in Commands: {hits}"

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
            compact_texts = _collect_visible_texts(shell.compact)
            for bad in FORBIDDEN_TECH_STRINGS:
                hits = [t for t in compact_texts if bad in t]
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


def check_group6_layout_and_geometry(
    app: QApplication, assets: Assets, stand: Path, modal_guard: _ModalGuard
) -> dict:
    dpi_100 = _run_geometry_audit_pass(app, assets, "dpi100")

    # Run identical geometry audit in a clean child process at 125% DPI scaling (QT_SCALE_FACTOR=1.25)
    env_125 = os.environ.copy()
    env_125["QT_SCALE_FACTOR"] = "1.25"
    env_125["QT_AUTO_SCREEN_SCALE_FACTOR"] = "0"
    proc = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), str(stand), "--dpi-audit-only"],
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

    modal_guard.assert_zero("group6")
    return {
        "pass": True,
        "modals": 0,
        "dpi_100": dpi_100,
        "dpi_125": dpi_125,
        "zero_technical_strings": True,
    }


def capture_screenshots(stand: Path, out_dir: Path) -> list[str]:
    """Capture 4 crisp full-window (1280x720) screenshots of Desktop 0.9.1 Step 1B UI 2.0."""
    app = QApplication.instance() or QApplication([])
    assets = Assets(stand / "assets")
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []

    with _ModalGuard() as modal_guard, _base_isolation(stand):
        now = [START_CLOCK]
        host, desk = _make_desktop(app, assets, "d091b-shots-" + token()[:8], now)
        with closing(host), patch.object(desk.speech, "speak", return_value=True):
            # Use generous workarea so ExpandedWindow allows exact 1280x720 client geometry
            shell = _open_modern(app, desk, workarea=QRect(0, 0, 1440, 860))
            shell.expanded.setMaximumSize(1280, 720)
            shell.expanded.resize(1280, 720)
            _pump(app, 4)

            # 1. Commands Dialogue Feed (voice + text FeedCards + Quick Actions)
            desk.set_spoken_mode("always")
            _deliver_voice_listen(app, desk, "привет")
            _wait_worker_idle(app, desk)
            _enter(app, shell.expanded.cmd_input, "поставь таймер на 10 минут")
            _wait_worker_idle(app, desk)
            _enter(app, shell.expanded.cmd_input, "напомни через 15 минут позвонить Сергею")
            _wait_worker_idle(app, desk)
            shell.poll_voice(force=True)
            shell.expanded.resize(1280, 720)
            _pump(app, 5)
            p1 = out_dir / "d091b_commands_dialogue_feed_1280x720.png"
            shell.expanded.grab().save(str(p1))
            saved.append(str(p1))

            # 2. Reminders & Timer UI 2.0 (active TimerHero + quick chips + rich item cards)
            shell.open_expanded("reminders")
            shell.reminders_page.reminder_text_input.setText("завтра в 11:00 проверка релиза")
            _click(app, shell.reminders_page.btn_create_reminder)
            _wait_worker_idle(app, desk)
            shell.poll_voice(force=True)
            shell.reminders_page.reminder_chips["15m"].setChecked(True)
            shell.reminders_page._on_chip_toggled("15m", True)
            shell.expanded.resize(1280, 720)
            _pump(app, 5)
            p2 = out_dir / "d091b_reminders_timer_ui2_1280x720.png"
            shell.expanded.grab().save(str(p2))
            saved.append(str(p2))

            # 3. Core Chat Bubbles (User + Core bubbles + [Копировать ответ] + collapsible proof)
            shell.open_expanded("chat")
            cp = shell.chat_page

            def fake_start(proc, exe, args):
                proc.started.emit()

            with (
                patch.object(QProcess, "start", fake_start),
                patch.object(QProcess, "write", lambda p, d: len(d)),
                patch.object(QProcess, "closeWriteChannel", lambda *a: None),
                patch.object(QProcess, "kill", lambda *a: None),
                patch.object(QProcess, "waitForFinished", lambda *a: True),
            ):
                cp.input.setPlainText("Какие гарантии безопасности сохраняются в UI 2.0?")
                cp.submit()
                _emit_core_json(
                    cp.active[0],
                    {
                        "mode": "independent",
                        "reading": {
                            "question": "Какие гарантии безопасности сохраняются в UI 2.0?",
                            "reply": None,
                            "state": "unique",
                        },
                        "proof": {
                            "state": "proved",
                            "certificate": {
                                "public": {
                                    "application_fact": {
                                        "text": "Все действия проходят через единый Host и квитанции A2; ответы чата не исполняются."
                                    },
                                    "claims": [{"text": "Изоляция чата Core 0.53 подтверждена"}],
                                }
                            },
                        },
                    },
                )
            _pump(app, 5)
            shell.expanded.resize(1280, 720)
            _pump(app, 4)
            p3 = out_dir / "d091b_core_chat_bubbles_1280x720.png"
            shell.expanded.grab().save(str(p3))
            saved.append(str(p3))

            # 4. Settings 4-Card Layout (Voice, Interface + Hotkey, Network/System, Migration)
            shell.open_expanded("settings")
            shell.settings_page._collapse_import_wizard()
            shell.expanded.resize(1280, 720)
            _pump(app, 5)
            p4 = out_dir / "d091b_settings_4cards_1280x720.png"
            shell.expanded.grab().save(str(p4))
            saved.append(str(p4))

            desk.exit()
            _pump(app)
        modal_guard.assert_zero("screenshots")

    return saved


def run_suite(stand: Path) -> dict:
    app = QApplication.instance() or QApplication([])
    assets = Assets(stand / "assets")
    results: dict[str, dict] = {}

    with _ModalGuard() as modal_guard, _base_isolation(stand) as td:
        results["group1_user_prefs_and_oob_voice"] = check_group1_user_prefs_and_oob_voice(
            app, assets, stand, td, modal_guard
        )
        results["group2_inplace_tabs_and_modalless_pages"] = check_group2_inplace_tabs_and_modalless_pages(
            app, assets, stand, modal_guard
        )
        results["group3_modalless_updates_and_diagnostics"] = check_group3_modalless_updates_and_diagnostics(
            app, assets, stand, td, modal_guard
        )
        results["group4_feed_chat_bubbles_and_settings_wizard"] = check_group4_feed_chat_bubbles_and_settings_wizard(
            app, assets, stand, td, modal_guard
        )
        results["group5_compact_menu_and_global_hotkey"] = check_group5_compact_menu_and_global_hotkey(
            app, assets, stand, modal_guard
        )
        results["group6_layout_and_geometry"] = check_group6_layout_and_geometry(
            app, assets, stand, modal_guard
        )
        modal_guard.assert_zero("entire_suite")

    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.1 Step 1B (UI 2.0) verification checks")
    parser.add_argument("stand", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--dpi-audit-only", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    stand = args.stand.resolve(strict=True)

    if args.dpi_audit_only:
        app = QApplication.instance() or QApplication([])
        assets = Assets(stand / "assets")
        with _ModalGuard() as modal_guard, _base_isolation(stand):
            res = _run_geometry_audit_pass(app, assets, "dpi125")
            modal_guard.assert_zero("dpi125")
        print(json.dumps(res, ensure_ascii=False))
        return 0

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
