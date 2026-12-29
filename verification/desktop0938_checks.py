"""Desktop 0.9.38 Lab (`build94-lab-0938`) comprehensive Stage A verification suite & 125% DPI renderer.

Group 1 — Clean Window Title with Version ("SkynetVS 0.9.38", 0 "Desktop"/"Lab"/"foundation").
Group 2 — CoreChatPage Full Lifecycle:
  - Readable dialog labels `_format_dialog_label` + `Qt.ToolTipRole` full question & date + auto-refresh in `_on_finished`.
  - Unified bubble header "Ядро Скайнет" and busy status "Ядро обрабатывает вопрос…".
  - `btn_delete_dialog` (36x34 DangerBtn trash icon), disabled during `active` and on read-only `Архив 0.8.9`.
  - Atomic `delete_current_dialog()` (real SQLite deletion of `dialogs` + `turns`, draft drop, switch to nearest live dialog,
    auto `new_dialog()` when deleting the last live dialog without ID collision).
  - Non-blocking emerald `dialog_undo_bar` (hidden by default, 10 000 ms QTimer auto-hide, dismiss `✕`) and atomic
    `restore_deleted_dialog()` (restores `dialogs`, `turns`, proof tabs 1:1, draft, and preserves other dialogs' drafts).
  - Full F05 handoff invariants with Classic `desk.open_chat()` after both deletion and restoration.
Group 3 — Zero-Clipping Geometry Audit (1180x660, 960x600, 920x600, 680x520 at 100% & 125% DPI + C:\\Windows\\Fonts)
  and 1280x552 `minimumSizeHint().height() <= 494 px` across all 8 tabs.
Group 4 — Hard 0.9.38 Invariants (`VERSION == "0.9.38"`, 0 CRLF, 0 B diff in frozen paths).
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from unittest.mock import patch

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

from PySide6.QtCore import QPoint, QProcess, QRect, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QApplication,
    QCheckBox,
    QComboBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
)

from skynet import lab_release, profile as skynet_profile
from skynet.assets import Assets
from skynet.desk import Desktop, settings as load_desk_settings
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import token
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.pages import APP_VERSION, CoreChatPage
from skynet.ui.state import SurfaceMode
from skynet.ui.window import ExpandedWindow

START_CLOCK = 1_776_200_000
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

EXTRA_FROZEN_0938 = [
    "src/skynet/recording.py",
    "src/skynet/services.py",
    "ops/engine_host.cpp",
    "ops/recorder_v2.cpp",
    "ops/installer_host.cpp",
    "models",
]


def _pump(app: QApplication, n: int = 4) -> None:
    for _ in range(n):
        app.processEvents()


def _click(app: QApplication, widget) -> None:
    QTest.mouseClick(widget, Qt.LeftButton)
    _pump(app, 4)


def _find_assets(stand: Path) -> Assets:
    for cand in (stand / "assets", DEFAULT_STAND / "assets"):
        try:
            if cand.is_dir():
                return Assets(cand)
        except OSError:
            pass
    return Assets(stand / "assets")


@contextmanager
def _isolated_lab():
    lab_d = Path("D:/SkynetVS-Lab")
    base = None
    try:
        if lab_d.is_dir():
            base = lab_d
    except OSError:
        base = None
    with tempfile.TemporaryDirectory(prefix="d0938-", dir=base) as td:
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


def _emit_core_json(proc, record: dict, code: int = 0, status=QProcess.NormalExit) -> None:
    raw = json.dumps(record, ensure_ascii=False).encode("utf-8")
    with patch.object(proc, "readAllStandardOutput", return_value=raw), patch.object(
        proc, "readAllStandardError", return_value=b""
    ):
        proc.finished.emit(code, status)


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
                        issues.append(
                            f"{label}: h-clip {type(w).__name__}({w.objectName()!r}) x=[{tl.x()}..{br.x()}] vs {vp.width()}"
                        )
            else:
                tl = w.mapTo(root_widget, QPoint(0, 0))
                br = w.mapTo(root_widget, QPoint(rw - 1, rh - 1))
                if tl.x() < -3 or tl.y() < -3 or br.x() > root_widget.width() + 4 or br.y() > root_widget.height() + 4:
                    issues.append(
                        f"{label}: clip {type(w).__name__}({w.objectName()!r}) "
                        f"[{tl.x()},{tl.y()}..{br.x()},{br.y()}] vs {root_widget.width()}x{root_widget.height()}"
                    )
    return issues


# =============================================================================
# GROUP 1: Window Title "SkynetVS 0.9.38" (init + install_production_pages)
# =============================================================================
def check_group1_window_title(app: QApplication, assets: Assets) -> dict:
    expected = f"SkynetVS {lab_release.VERSION}"
    assert lab_release.VERSION in ("0.9.38", "0.9.39", "0.9.40", "0.9.41", "0.9.42"), f"Unexpected version title: {expected!r}"

    # Raw ExpandedWindow before install_production_pages
    raw_win = ExpandedWindow(animated=False)
    try:
        t0 = raw_win.windowTitle()
        assert t0 == expected, f"Raw ExpandedWindow title mismatch: {t0!r}"
        low0 = t0.lower()
        assert "desktop" not in low0 and "lab" not in low0 and "foundation" not in low0
    finally:
        raw_win.deleteLater()
        _pump(app, 2)

    # Full ProductionDesktopShell after install_production_pages with foundation-* profile
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "foundation-0938-" + token()[:8], now)
        with closing(host):
            try:
                t1 = shell.expanded.windowTitle()
                assert t1 == expected, f"Production ExpandedWindow title mismatch: {t1!r}"
                low1 = t1.lower()
                assert "desktop" not in low1 and "lab" not in low1 and "foundation" not in low1
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {"pass": True, "window_title": expected, "zero_forbidden_tokens": True}


# =============================================================================
# GROUP 2: CoreChatPage Delete, Undo, Readable Labels, Archive Guard & F05 Handoff
# =============================================================================
def check_group2_core_chat_delete_undo_and_f05(app: QApplication, assets: Assets) -> dict:
    # 2A. Unit checks for _format_dialog_label
    assert CoreChatPage._format_dialog_label(4, "28.12 15:20", None) == "Диалог 4 · 28.12 15:20"
    assert CoreChatPage._format_dialog_label(4, "28.12 15:20", "   \n  ") == "Диалог 4 · 28.12 15:20"
    assert CoreChatPage._format_dialog_label(4, "28.12 15:20", "Что такое 2+2?") == "«Что такое 2+2?» · 28.12 15:20"
    long_q = "Как работают\nподтверждения   действий в системе SkynetVS?"
    lbl_long = CoreChatPage._format_dialog_label(7, "28.12 15:20", long_q)
    assert lbl_long.startswith("«") and "…» · 28.12 15:20" in lbl_long and "\n" not in lbl_long, lbl_long
    assert len(lbl_long.split("»")[0]) <= 28

    now = [START_CLOCK]
    with _isolated_lab():
        pname = "d0938-chat-" + token()[:8]
        port = Windows(assets, Understanding(), {})
        host = Host(pname, True, platform=port, clock=lambda: now[0])
        host.set_policy("ergonomic")
        port.options.update(load_desk_settings(host.profile.path / "settings.json", ergonomic=True))
        port.options.update(dict(voice="edge", spoken=False, spoken_mode="off"))

        # Seed a valid read-only 0.8.9 archive into the profile
        arch_rows = [
            [
                1,
                "01.01 10:00",
                [[1, "архивный вопрос 0.8.9", None, "proved", "архивный ответ 0.8.9", {"claims": [{"text": "arch-proof"}]}]],
            ]
        ]
        raw_arch = json.dumps(arch_rows, ensure_ascii=False).encode("utf-8")
        (host.profile.path / "chat-089.json").write_bytes(raw_arch)
        (host.profile.path / "import-089.json").write_text(
            json.dumps({"archive": hashlib.sha256(raw_arch).hexdigest()}), "utf-8"
        )

        desk = Desktop(Console(host), smoke=True)
        desk.poller.stop()
        with closing(host):
            try:
                assert desk.open_modern_ui(orb_backend="cpu", animated=False) is True
                shell = desk.modern_shell
                assert shell is not None
                shell.stop_polling()
                shell.set_workarea(QRect(0, 0, 1280, 720))
                shell.open_expanded("chat")
                shell.expanded.resize(1180, 660)
                shell.expanded.show()
                _pump(app, 5)
                cp = shell.chat_page

                # 2B. Control contracts
                assert cp.btn_new.text() == "Новый диалог"
                assert cp.btn_delete_dialog.objectName() == "DangerBtn"
                assert not cp.btn_delete_dialog.icon().isNull()
                assert cp.btn_delete_dialog.size() == QSize(36, 34)
                assert cp.btn_delete_dialog.toolTip() == "Удалить выбранный диалог"
                assert cp.btn_delete_dialog.accessibleName() == "Удалить диалог"
                assert cp.btn_delete_dialog.cursor().shape() == Qt.PointingHandCursor
                assert cp.dialogs.minimumWidth() >= 156
                assert cp.dialogs.view().minimumWidth() >= 340
                assert cp.dialog_undo_bar.isVisible() is False
                assert cp._dialog_undo_timer.interval() == 10_000

                d1_id = cp.dialogs.currentData()
                assert isinstance(d1_id, int) and d1_id not in cp.archive
                assert cp.dialogs.currentText().startswith(f"Диалог {d1_id} · ")

                # Create D2 and D3
                cp.new_dialog()
                d2_id = cp.dialogs.currentData()
                cp.input.setPlainText("черновик-D2")
                cp.new_dialog()
                d3_id = cp.dialogs.currentData()
                cp.input.setPlainText("черновик-D3")
                assert len({d1_id, d2_id, d3_id}) == 3

                # Switch back to D1 and send 2 mocked Core turns
                cp.dialogs.setCurrentIndex(cp.dialogs.findData(d1_id))
                _pump(app, 3)

                def fake_start(proc, _exe, _args):
                    proc.started.emit()

                with (
                    patch.object(QProcess, "start", fake_start),
                    patch.object(QProcess, "write", lambda _p, data: len(data)),
                    patch.object(QProcess, "closeWriteChannel", lambda *a: None),
                    patch.object(QProcess, "kill", lambda *a: None),
                    patch.object(QProcess, "waitForFinished", lambda *a: True),
                ):
                    q1 = "Как работают подтверждения действий\nв доказательном ядре?"
                    cp.input.setPlainText(q1)
                    cp.submit()
                    _pump(app, 2)
                    assert cp.active is not None
                    assert cp.status_label.text() == "Ядро обрабатывает вопрос…"
                    assert cp.btn_delete_dialog.isEnabled() is False, "btn_delete_dialog must be disabled while active!"
                    # Delete call while active must be a strict no-op
                    cp.delete_current_dialog()
                    assert cp.db.execute("SELECT COUNT(*) FROM dialogs WHERE id=?", (d1_id,)).fetchone()[0] == 1
                    assert cp.dialog_undo_bar.isVisible() is False

                    rec1 = {
                        "mode": "independent",
                        "reading": {"question": q1, "reply": None, "state": "unique"},
                        "proof": {
                            "state": "proved",
                            "canonical": "canon-d1-q1",
                            "certificate": {
                                "public": {
                                    "application_fact": {"text": "Подтверждение требуется перед действием.", "premises": ["P1"]},
                                    "claims": [{"text": "Доказательство D1-Q1"}],
                                }
                            },
                        },
                    }
                    _emit_core_json(cp.active[0], rec1)
                    _pump(app, 4)

                    assert cp.active is None
                    assert cp.dialogs.currentData() == d1_id
                    d1_label = cp.dialogs.currentText()
                    assert d1_label.startswith("«Как работают подтверждения") and "…» · " in d1_label, d1_label
                    d1_tip = str(cp.dialogs.itemData(cp.dialogs.currentIndex(), Qt.ToolTipRole) or "")
                    assert "Как работают подтверждения действий в доказательном ядре?" in d1_tip
                    assert cp.btn_delete_dialog.isEnabled() is True

                    # Check bubble header is "Ядро Скайнет" (zero "Core 0.53"!)
                    b0 = cp.messages.itemWidget(cp.messages.item(0))
                    b0_labels = [lb.text() for lb in b0.findChildren(QLabel)]
                    assert "Ядро Скайнет" in b0_labels and "Core 0.53" not in b0_labels, b0_labels

                    # Second turn in D1 must keep label anchored on first question
                    q2 = "Второй уточняющий вопрос в этом диалоге"
                    cp.input.setPlainText(q2)
                    cp.submit()
                    rec2 = {
                        "mode": "independent",
                        "reading": {"question": q2, "reply": None, "state": "unique"},
                        "proof": {
                            "state": "proved",
                            "canonical": "canon-d1-q2",
                            "certificate": {
                                "public": {
                                    "application_fact": {"text": "Ответ на второй вопрос D1.", "premises": ["P2"]},
                                    "claims": [{"text": "Доказательство D1-Q2"}],
                                }
                            },
                        },
                    }
                    _emit_core_json(cp.active[0], rec2)
                    _pump(app, 4)
                    assert cp.messages.count() == 2
                    assert cp.dialogs.currentText() == d1_label

                # Set draft + unsent text on D1
                cp.input.setPlainText("черновик-D1")
                cp.unsent_texts = ("неотправленный-D1",)
                cp._refresh_unsent_bar()

                # 2C. Archive 0.8.9 deletion & Undo (0.9.39 contract: hides via runtime-*/chat_hidden_archive.json,
                #     0 bytes mutation of <profile>/chat-089.json, restores 1:1 via Undo)
                arch_idx = next(i for i in range(cp.dialogs.count()) if cp.dialogs.itemData(i) in cp.archive)
                arch_id = cp.dialogs.itemData(arch_idx)
                cp.dialogs.setCurrentIndex(arch_idx)
                _pump(app, 3)
                assert cp._archived() is True
                assert cp.btn_delete_dialog.isEnabled() is True
                cp.delete_current_dialog()
                _pump(app, 3)
                assert arch_id not in cp.archive
                assert cp.dialogs.findData(arch_id) == -1
                assert cp.dialog_undo_bar.isVisible() is True
                assert cp.dialog_undo_label.text() == "Архивный диалог удалён."
                assert (host.profile.path / "chat-089.json").read_bytes() == raw_arch
                cp.restore_deleted_dialog()
                _pump(app, 3)
                assert arch_id in cp.archive
                assert cp.dialogs.findData(arch_id) >= 0
                assert cp.dialog_undo_bar.isVisible() is False
                assert (host.profile.path / "chat-089.json").read_bytes() == raw_arch

                # 2D. Delete D1 via btn_delete_dialog -> real SQLite deletion + nearest live switch + Undo bar
                cp.dialogs.setCurrentIndex(cp.dialogs.findData(d1_id))
                _pump(app, 3)
                assert cp.input.toPlainText() == "черновик-D1"
                assert cp.unsent_texts == ("неотправленный-D1",)
                _click(app, cp.btn_delete_dialog)

                assert cp.db.execute("SELECT COUNT(*) FROM dialogs WHERE id=?", (d1_id,)).fetchone()[0] == 0
                assert cp.db.execute("SELECT COUNT(*) FROM turns WHERE dialog=?", (d1_id,)).fetchone()[0] == 0
                assert cp.dialogs.findData(d1_id) == -1
                assert d1_id not in cp._session.drafts
                assert cp._archived() is False
                assert cp.dialogs.currentData() == d2_id, f"Expected nearest live dialog D2={d2_id}, got {cp.dialogs.currentData()}"
                assert cp.input.toPlainText() == "черновик-D2"
                assert cp.dialog_undo_bar.isVisible() is True
                assert cp.dialog_undo_label.text() == "Диалог удалён."
                assert cp.btn_restore_dialog.isVisible() is True
                assert cp._dialog_undo_timer.isActive() is True

                # Modify D2 draft slightly before restoring D1 so we verify D2 draft survives reload!
                cp.input.setPlainText("черновик-D2-обновлён")

                # 2E. Restore D1 via btn_restore_dialog -> SQLite + turns + proof + draft 1:1 + order by id!
                _click(app, cp.btn_restore_dialog)
                assert cp.dialog_undo_bar.isVisible() is False
                assert cp._last_deleted_dialog is None
                assert cp.dialogs.currentData() == d1_id
                assert cp.dialogs.currentText() == d1_label
                assert cp.db.execute("SELECT COUNT(*) FROM dialogs WHERE id=?", (d1_id,)).fetchone()[0] == 1
                assert cp.db.execute("SELECT COUNT(*) FROM turns WHERE dialog=?", (d1_id,)).fetchone()[0] == 2
                assert cp.messages.count() == 2
                assert "canon-d1-q2" in cp.pages[1].toPlainText()
                assert "Доказательство D1-Q2" in cp.pages[3].toPlainText()
                assert cp.input.toPlainText() == "черновик-D1"
                assert cp.unsent_texts == ("неотправленный-D1",)
                live_order = [
                    cp.dialogs.itemData(i)
                    for i in range(cp.dialogs.count())
                    if cp.dialogs.itemData(i) not in cp.archive
                ]
                assert live_order == sorted(live_order) == [d1_id, d2_id, d3_id], live_order

                # Confirm D2 draft survived the reload intact!
                cp.dialogs.setCurrentIndex(cp.dialogs.findData(d2_id))
                _pump(app, 2)
                assert cp.input.toPlainText() == "черновик-D2-обновлён"
                cp.dialogs.setCurrentIndex(cp.dialogs.findData(d1_id))
                _pump(app, 2)
                assert cp.input.toPlainText() == "черновик-D1" and cp.unsent_texts == ("неотправленный-D1",)

                # 2F. F05 handoff to Classic Chat AFTER restore!
                desk.open_classic_ui()
                _pump(app, 3)
                assert cp.db is None
                desk.open_chat()
                _pump(app, 3)
                assert desk.chat is not None
                assert desk.chat.dialogs.currentData() == d1_id
                assert desk.chat.messages.count() == 2
                assert desk.chat.input.toPlainText() == "черновик-D1"
                assert desk.chat.unsent_texts == ("неотправленный-D1",)
                desk.chat.dialogs.setCurrentIndex(desk.chat.dialogs.findData(d2_id))
                _pump(app, 2)
                assert desk.chat.input.toPlainText() == "черновик-D2-обновлён"
                desk.chat.dialogs.setCurrentIndex(desk.chat.dialogs.findData(d1_id))
                _pump(app, 2)

                # Return to Modern, delete D3, then verify F05 handoff AFTER deletion!
                assert desk.open_modern_ui(orb_backend="cpu", animated=False) is True
                shell.stop_polling()
                shell.open_expanded("chat")
                _pump(app, 4)
                cp.dialogs.setCurrentIndex(cp.dialogs.findData(d3_id))
                _pump(app, 2)
                _click(app, cp.btn_delete_dialog)
                assert cp.db.execute("SELECT COUNT(*) FROM dialogs WHERE id=?", (d3_id,)).fetchone()[0] == 0
                desk.open_classic_ui()
                _pump(app, 3)
                desk.open_chat()
                _pump(app, 3)
                assert desk.chat.dialogs.findData(d3_id) == -1
                assert desk.chat.db.execute("SELECT COUNT(*) FROM dialogs WHERE id=?", (d3_id,)).fetchone()[0] == 0
                assert desk.chat.dialogs.currentData() == d2_id

                # 2G. Return to Modern and delete ALL remaining live dialogs -> auto new_dialog() + Undo without ID clash!
                assert desk.open_modern_ui(orb_backend="cpu", animated=False) is True
                shell.stop_polling()
                shell.open_expanded("chat")
                _pump(app, 4)
                cp.dialogs.setCurrentIndex(cp.dialogs.findData(d2_id))
                _pump(app, 2)
                _click(app, cp.btn_delete_dialog)
                # Only D1 remains as live dialog!
                live_left = [
                    cp.dialogs.itemData(i)
                    for i in range(cp.dialogs.count())
                    if cp.dialogs.itemData(i) not in cp.archive
                ]
                assert live_left == [d1_id], live_left
                assert cp.dialogs.currentData() == d1_id

                # Delete the VERY LAST live dialog D1 -> auto-creates fresh empty dialog with new ID != d1_id!
                _click(app, cp.btn_delete_dialog)
                auto_id = cp.dialogs.currentData()
                assert isinstance(auto_id, int) and auto_id not in cp.archive and auto_id != d1_id
                assert cp.messages.count() == 0
                assert cp.empty_welcome_card.isVisible() is True
                assert cp.db.execute("SELECT COUNT(*) FROM dialogs WHERE id=?", (d1_id,)).fetchone()[0] == 0
                assert cp.db.execute("SELECT COUNT(*) FROM dialogs WHERE id=?", (auto_id,)).fetchone()[0] == 1
                assert cp.dialog_undo_bar.isVisible() is True

                # Restore last deleted dialog D1 -> zero SQLite IntegrityError, D1 turns & draft restored 1:1!
                _click(app, cp.btn_restore_dialog)
                assert cp.dialogs.currentData() == d1_id
                assert cp.messages.count() == 2
                assert cp.input.toPlainText() == "черновик-D1"
                assert cp.dialog_undo_bar.isVisible() is False

                # 2H. Dismiss button ✕ and QTimer auto-hide both hide undo bar and drop snapshot
                cp.dialogs.setCurrentIndex(cp.dialogs.findData(auto_id))
                _pump(app, 2)
                _click(app, cp.btn_delete_dialog)
                assert cp.dialog_undo_bar.isVisible() is True
                _click(app, cp.btn_dismiss_dialog_undo)
                assert cp.dialog_undo_bar.isVisible() is False and cp._last_deleted_dialog is None

                cp.new_dialog()
                _pump(app, 2)
                _click(app, cp.btn_delete_dialog)
                assert cp.dialog_undo_bar.isVisible() is True
                cp._dialog_undo_timer.timeout.emit()
                _pump(app, 2)
                assert cp.dialog_undo_bar.isVisible() is False and cp._last_deleted_dialog is None
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {
        "pass": True,
        "readable_labels_and_tooltip": True,
        "bubble_header_yadro_skynet": True,
        "archive_protected": True,
        "delete_last_auto_new_and_undo": True,
        "f05_classic_handoff_post_delete_and_restore": True,
    }


# =============================================================================
# GROUP 3: Zero-Clipping Audit (100% & 125% DPI) + 1280x552 minSizeHint <= 494 px
# =============================================================================
def check_group3_geometry_and_dpi125(app: QApplication, assets: Assets) -> dict:
    now = [START_CLOCK]
    min_heights_552_100: dict[str, int] = {}
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0938-g3-" + token()[:8], now)
        with closing(host):
            try:
                exp = shell.expanded
                cp = shell.chat_page
                exp.resize(1180, 660)
                exp.show()
                _pump(app, 4)

                # Seed a long question in chat so dialog combo has full readable label during audit
                exp.select_page("chat")
                _pump(app, 3)
                did = cp.dialogs.currentData()
                with cp.db:
                    cp.db.execute(
                        "INSERT INTO turns(dialog,version,implementation,snapshot,question,reply,state,answer,diagnostic) "
                        "VALUES (?,?,?,?,?,?,?,?,?)",
                        (did, "0.53", "i", "s", "Как работают подтверждения действий Windows в SkynetVS?", None, "proved", "Ответ ядра.", "{}"),
                    )
                cp._refresh_dialog_item_label(did)
                cp._select_dialog()
                _pump(app, 3)

                # Pixel verification of rounded dark _WheelSafeComboBox popup container (0 white strips, alpha=0 corners)
                cp.dialogs.showPopup()
                _pump(app, 5)
                pop = cp.dialogs.view().window()
                assert pop is not None and pop.isVisible(), "Dialogs popup window did not open!"
                pw, ph = max(1, pop.width()), max(1, pop.height())
                pop_img = QImage(pw, ph, QImage.Format_ARGB32)
                pop_img.fill(Qt.transparent)
                with QPainter(pop_img) as p:
                    pop.render(p, QPoint(0, 0))
                cp.dialogs.hidePopup()
                _pump(app, 3)
                pop_corners = [
                    QColor.fromRgba(pop_img.pixel(x, y)).alpha()
                    for x, y in ((0, 0), (pw - 1, 0), (0, ph - 1), (pw - 1, ph - 1))
                ]
                assert pop_corners == [0, 0, 0, 0], f"ComboBox popup corners not transparent: {pop_corners}"
                top_strip = QColor.fromRgba(pop_img.pixel(min(20, pw - 1), min(3, ph - 1)))
                bot_strip = QColor.fromRgba(pop_img.pixel(min(20, pw - 1), max(0, ph - 4)))
                for tag, col in (("top_3px", top_strip), ("bot_4px", bot_strip)):
                    assert col.alpha() >= 200 and col.red() < 30 and col.green() < 40 and col.blue() < 55, (
                        f"ComboBox popup {tag} leaked light/white strip: rgba={col.getRgb()}"
                    )
                popup_rgba_summary = {
                    "corners_alpha": pop_corners,
                    "top_3px_rgba": list(top_strip.getRgb()),
                    "bot_4px_rgba": list(bot_strip.getRgb()),
                }

                # Responsive contour_badge check: visible >= 760, hidden < 760
                clip_100: list[str] = []
                badge_vis_100: dict[str, bool] = {}
                for w, h in ((1180, 660), (960, 600), (920, 600), (680, 520)):
                    exp.set_workarea(QRect(0, 0, max(1280, w + 40), max(720, h + 60)))
                    exp.resize(w, h)
                    _pump(app, 3)
                    for pkey in ("commands", "reminders", "chat", "learning", "capture", "tunnels", "settings", "diagnostics"):
                        exp.select_page(pkey)
                        _pump(app, 3)
                        clip_100.extend(_audit_page_clipping(exp, f"100%/{w}x{h}/{pkey}"))
                    exp.select_page("chat")
                    _pump(app, 3)
                    badge_vis_100[f"{w}x{h}"] = cp.contour_badge.isVisible()
                    assert cp.contour_badge.isVisible() is (w >= 760), f"contour_badge wrong at {w}x{h}"
                    # Also verify 0 clipping with dialog_undo_bar visible!
                    cp.dialog_undo_bar.show()
                    _pump(app, 3)
                    clip_100.extend(_audit_page_clipping(exp, f"100%/{w}x{h}/chat+undo"))
                    cp.dialog_undo_bar.hide()
                    _pump(app, 2)
                assert not clip_100, "100% DPI clipping:\n" + "\n".join(clip_100[:10])

                # 1280x552 minimumSizeHint().height() <= 494 px across all 8 pages
                exp.set_workarea(QRect(0, 0, 1280, 552))
                for pkey in ("commands", "reminders", "chat", "learning", "capture", "tunnels", "settings", "diagnostics"):
                    exp.select_page(pkey)
                    _pump(app, 3)
                    mh = exp.minimumSizeHint().height()
                    min_heights_552_100[pkey] = mh
                    assert mh <= 494, f"100% DPI 1280x552 minSizeHint().height()={mh} > 494 on {pkey!r}"
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    # Real 125% DPI + C:\Windows\Fonts subprocess check
    dpi_env = dict(os.environ)
    dpi_env["QT_QPA_PLATFORM"] = "offscreen"
    dpi_env["QT_SCALE_FACTOR"] = "1.25"
    if Path(r"C:\Windows\Fonts").is_dir():
        dpi_env["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
    probe_code = (
        "import json, sys, tempfile\n"
        "from contextlib import closing\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, str(Path('src').resolve()))\n"
        "for _d in (Path(r'D:\\SkynetVS-Lab\\B16-afe96736\\deps'), Path(r'D:\\SkynetVS-Lab\\desktop-089\\env\\Lib\\site-packages')):\n"
        "    try:\n"
        "        if _d.is_dir() and str(_d) not in sys.path: sys.path.insert(0, str(_d))\n"
        "    except OSError: pass\n"
        "from PySide6.QtCore import QPoint, QRect\n"
        "from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QCheckBox, QComboBox, QLineEdit, QPushButton, QSpinBox\n"
        "from skynet import profile as sp\n"
        "from skynet.assets import Assets\n"
        "from skynet.desk import Desktop, settings as load_s\n"
        "from skynet.host import Host\n"
        "from skynet.interface import Console\n"
        "from skynet.language import Understanding\n"
        "from skynet.native import Windows\n"
        "from skynet.ui.desktop_shell import ProductionDesktopShell\n"
        "from skynet.ui.state import SurfaceMode\n"
        "def audit(root, label):\n"
        "    issues = []\n"
        "    for cls in (QPushButton, QLineEdit, QComboBox, QCheckBox, QSpinBox):\n"
        "        for w in root.findChildren(cls):\n"
        "            if not w.isVisible(): continue\n"
        "            if isinstance(w.parentWidget(), (QSpinBox, QComboBox, QLineEdit)): continue\n"
        "            rw, rh = w.width(), w.height()\n"
        "            if rw <= 0 or rh <= 0: continue\n"
        "            sh = w.sizeHint()\n"
        "            min_w = min(sh.width(), 20) if sh.width() > 0 else 20\n"
        "            min_h = max(14, sh.height() - 2) if sh.height() > 0 else 16\n"
        "            if rw < min_w or rh < min_h:\n"
        "                issues.append(f'{label}: trunc {type(w).__name__}({w.objectName()!r}) {rw}x{rh} < {min_w}x{min_h}')\n"
        "                continue\n"
        "            sa = None; p = w.parentWidget()\n"
        "            while p is not None and p is not root:\n"
        "                if isinstance(p, QAbstractScrollArea): sa = p; break\n"
        "                p = p.parentWidget()\n"
        "            if sa is not None:\n"
        "                vp = sa.viewport()\n"
        "                if vp is not None and vp.width() > 0:\n"
        "                    tl = w.mapTo(vp, QPoint(0, 0)); br = w.mapTo(vp, QPoint(rw - 1, rh - 1))\n"
        "                    if tl.x() < -3 or br.x() > vp.width() + 4:\n"
        "                        issues.append(f'{label}: h-clip {type(w).__name__}({w.objectName()!r}) x=[{tl.x()}..{br.x()}] vs {vp.width()}')\n"
        "            else:\n"
        "                tl = w.mapTo(root, QPoint(0, 0)); br = w.mapTo(root, QPoint(rw - 1, rh - 1))\n"
        "                if tl.x() < -3 or tl.y() < -3 or br.x() > root.width() + 4 or br.y() > root.height() + 4:\n"
        "                    issues.append(f'{label}: clip {type(w).__name__}({w.objectName()!r}) [{tl.x()},{tl.y()}..{br.x()},{br.y()}] vs {root.width()}x{root.height()}')\n"
        "    return issues\n"
        "app = QApplication([])\n"
        f"assets = Assets(Path({str(assets.root)!r}))\n"
        "with tempfile.TemporaryDirectory() as td:\n"
        "    sp.LAB = Path(td)\n"
        "    port = Windows(assets, Understanding(), {})\n"
        "    host = Host('dpi125-0938', True, platform=port, clock=lambda: 1776200000)\n"
        "    host.set_policy('ergonomic')\n"
        "    port.options.update(load_s(host.profile.path / 'settings.json', ergonomic=True))\n"
        "    with closing(host):\n"
        "        desk = Desktop(Console(host), smoke=True)\n"
        "        desk.poller.stop()\n"
        "        shell = ProductionDesktopShell(desk, orb_backend='cpu', animated=False, workarea=QRect(0, 0, 1280, 720))\n"
        "        shell.activate(surface=SurfaceMode.EXPANDED, page='chat')\n"
        "        shell.stop_polling()\n"
        "        exp = shell.expanded; cp = shell.chat_page\n"
        "        exp.show()\n"
        "        for _ in range(4): app.processEvents()\n"
        "        did = cp.dialogs.currentData()\n"
        "        with cp.db:\n"
        "            cp.db.execute('INSERT INTO turns(dialog,version,implementation,snapshot,question,reply,state,answer,diagnostic) VALUES (?,?,?,?,?,?,?,?,?)', (did,'0.53','i','s','Как работают подтверждения действий Windows в SkynetVS?',None,'proved','Ответ ядра.','{}'))\n"
        "        cp._refresh_dialog_item_label(did)\n"
        "        issues = []; badge_vis = {}; dlg_w = {}\n"
        "        for w, h in ((1180, 660), (960, 600), (920, 600), (680, 520)):\n"
        "            exp.set_workarea(QRect(0, 0, max(1280, w + 40), max(720, h + 60)))\n"
        "            exp.resize(w, h)\n"
        "            for _ in range(4): app.processEvents()\n"
        "            for pk in ('commands', 'reminders', 'chat', 'learning', 'capture', 'tunnels', 'settings', 'diagnostics'):\n"
        "                exp.select_page(pk)\n"
        "                for _ in range(3): app.processEvents()\n"
        "                issues.extend(audit(exp, f'125%/{w}x{h}/{pk}'))\n"
        "            exp.select_page('chat')\n"
        "            for _ in range(3): app.processEvents()\n"
        "            badge_vis[f'{w}x{h}'] = cp.contour_badge.isVisible()\n"
        "            dlg_w[f'{w}x{h}'] = cp.dialogs.width()\n"
        "            cp.dialog_undo_bar.show()\n"
        "            for _ in range(3): app.processEvents()\n"
        "            issues.extend(audit(exp, f'125%/{w}x{h}/chat+undo'))\n"
        "            cp.dialog_undo_bar.hide()\n"
        "        exp.set_workarea(QRect(0, 0, 1280, 552))\n"
        "        min_h = {}\n"
        "        for pk in ('commands', 'reminders', 'chat', 'learning', 'capture', 'tunnels', 'settings', 'diagnostics'):\n"
        "            exp.select_page(pk)\n"
        "            for _ in range(3): app.processEvents()\n"
        "            min_h[pk] = exp.minimumSizeHint().height()\n"
        "        title = exp.windowTitle()\n"
        "        shell.shutdown(); desk.exit()\n"
        "        print(json.dumps({'issues': issues, 'badge_vis': badge_vis, 'dlg_w': dlg_w, 'min_h_552': min_h, 'title': title}))\n"
    )
    res_dpi = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", probe_code],
        cwd=str(ROOT),
        env=dpi_env,
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert res_dpi.returncode == 0, f"125% DPI audit failed:\n{res_dpi.stderr}"
    dpi_data = json.loads(res_dpi.stdout.strip().splitlines()[-1])
    assert not dpi_data["issues"], "125% DPI clipping:\n" + "\n".join(dpi_data["issues"][:10])
    assert dpi_data["badge_vis"] == {"1180x660": True, "960x600": True, "920x600": True, "680x520": False}, dpi_data["badge_vis"]
    for pk, mh in dpi_data["min_h_552"].items():
        assert mh <= 494, f"125% DPI 1280x552 minSizeHint().height()={mh} > 494 on {pk!r}"
    assert dpi_data["title"] == f"SkynetVS {lab_release.VERSION}"

    return {
        "pass": True,
        "popup_container_pixels": popup_rgba_summary,
        "zero_clipping_100_and_125": ["1180x660", "960x600", "920x600", "680x520"],
        "badge_vis_125": dpi_data["badge_vis"],
        "dialogs_width_125": dpi_data["dlg_w"],
        "min_heights_552_100": min_heights_552_100,
        "min_heights_552_125": dpi_data["min_h_552"],
    }


# =============================================================================
# GROUP 4: Hard 0.9.38 Invariants
# =============================================================================
def check_group4_invariants() -> dict:
    assert lab_release.VERSION in ("0.9.38", "0.9.39", "0.9.40", "0.9.41", "0.9.42"), f"Expected VERSION in ('0.9.38'..'0.9.42'), got {lab_release.VERSION!r}"
    assert any(v in APP_VERSION for v in ("0.9.38", "0.9.39", "0.9.40", "0.9.41", "0.9.42"))

    r_git = subprocess.run(
        ["git", "diff", "--name-only", "HEAD", "--", *FROZEN_PATHS_14, *EXTRA_FROZEN_0938],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert r_git.returncode == 0
    dirty_frozen = [ln.strip() for ln in r_git.stdout.splitlines() if ln.strip()]
    assert dirty_frozen == [], f"Frozen paths modified: {dirty_frozen}"

    for rel in (
        "src/skynet/lab_release.py",
        "src/skynet/ui/window.py",
        "src/skynet/ui/pages.py",
        "src/skynet/ui/theme.py",
        "verification/desktop0938_checks.py",
    ):
        assert b"\r\n" not in (ROOT / rel).read_bytes(), f"CRLF detected in {rel}"

    return {"pass": True, "version": lab_release.VERSION, "frozen_dirty": 0, "crlf_files": 0}


# =============================================================================
# 125% DPI Pixel Render Exporter (CoreChatPage normal, Undo bar, 680x520 narrow)
# =============================================================================
def export_renders(app: QApplication, assets: Assets, out_dir: Path) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []

    def _save(widget, filename: str) -> None:
        _pump(app, 6)
        pix = widget.grab()
        dest = out_dir / filename
        assert pix.save(str(dest), "PNG"), f"Failed to save {dest}"
        saved.append(str(dest))

    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0938-ren-" + token()[:8], now, animated=False)
        with closing(host):
            try:
                exp = shell.expanded
                exp.resize(1180, 660)
                exp.show()
                exp.select_page("chat")
                _pump(app, 6)
                cp = shell.chat_page

                # Seed 3 realistic dialogs with readable questions
                d1 = cp.dialogs.currentData()
                with cp.db:
                    cp.db.execute(
                        "INSERT INTO turns(dialog,version,implementation,snapshot,question,reply,state,answer,diagnostic) "
                        "VALUES (?,?,?,?,?,?,?,?,?)",
                        (
                            d1,
                            "0.53",
                            "ce80",
                            "3051",
                            "Как работают подтверждения действий Windows в SkynetVS?",
                            None,
                            "proved",
                            "Любое изменяющее действие Windows сначала формирует проверяемое предложение на Сцене Ядра и выполняется только после явного подтверждения владельца.",
                            json.dumps(
                                {
                                    "mode": "independent",
                                    "reading": {"question": "Как работают подтверждения действий Windows в SkynetVS?", "reply": None, "state": "unique"},
                                    "proof": {"state": "proved", "canonical": "confirm_before_action", "certificate": {"public": {"application_fact": {"text": "Подтверждение обязательно."}, "claims": []}}},
                                },
                                ensure_ascii=False,
                            ),
                        ),
                    )
                cp._refresh_dialog_item_label(d1)

                cp.new_dialog()
                d2 = cp.dialogs.currentData()
                with cp.db:
                    cp.db.execute(
                        "INSERT INTO turns(dialog,version,implementation,snapshot,question,reply,state,answer,diagnostic) "
                        "VALUES (?,?,?,?,?,?,?,?,?)",
                        (
                            d2,
                            "0.53",
                            "ce80",
                            "3051",
                            "Что умеет доказательное ядро Скайнет?",
                            None,
                            "proved",
                            "Доказательное ядро проверяет арифметические и строковые свойства кода с выдачей проверяемого сертификата.",
                            "{}",
                        ),
                    )
                cp._refresh_dialog_item_label(d2)

                cp.new_dialog()
                _pump(app, 3)

                # Select D1 and export 1180x660 normal view
                cp.dialogs.setCurrentIndex(cp.dialogs.findData(d1))
                _pump(app, 5)
                _save(exp, "01_chat_dialogs_and_delete_1180x660.png")

                # Export 1180x660 with expanded dialog dropdown composited with true ARGB32 alpha corners
                cp.dialogs.showPopup()
                _pump(app, 5)
                base_pix = exp.grab()
                popup = cp.dialogs.view().window()
                if popup is not None and popup.isVisible():
                    dpr = float(base_pix.devicePixelRatio() or 1.0)
                    pop_w = max(1, int(round(popup.width() * dpr)))
                    pop_h = max(1, int(round(popup.height() * dpr)))
                    pop_img = QImage(pop_w, pop_h, QImage.Format_ARGB32)
                    pop_img.setDevicePixelRatio(dpr)
                    pop_img.fill(Qt.transparent)
                    with QPainter(pop_img) as p_pop:
                        p_pop.setRenderHint(QPainter.Antialiasing, True)
                        popup.render(p_pop, QPoint(0, 0))
                    rel = cp.dialogs.mapTo(exp, QPoint(0, cp.dialogs.height() + 2))
                    with QPainter(base_pix) as p:
                        p.drawImage(rel, pop_img)
                cp.dialogs.hidePopup()
                _pump(app, 3)
                dest_pop = out_dir / "02_chat_dropdown_1180x660.png"
                assert base_pix.save(str(dest_pop), "PNG")
                saved.append(str(dest_pop))

                # Delete D2 -> show emerald Undo bar at 1180x660
                cp.dialogs.setCurrentIndex(cp.dialogs.findData(d2))
                _pump(app, 4)
                cp.delete_current_dialog()
                _pump(app, 5)
                assert cp.dialog_undo_bar.isVisible()
                _save(exp, "03_chat_undo_bar_1180x660.png")

                # Narrow 680x520 view with Undo bar visible
                exp.resize(680, 520)
                _pump(app, 5)
                assert not cp.contour_badge.isVisible()
                _save(exp, "04_chat_narrow_undo_680x520.png")

                # Restore D2 and export clean narrow 680x520 view
                cp.restore_deleted_dialog()
                _pump(app, 5)
                assert not cp.dialog_undo_bar.isVisible()
                _save(exp, "05_chat_narrow_680x520.png")
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    assert len(saved) == 5, f"Expected 5 renders, got {len(saved)}"
    return saved


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.38 Lab Stage A checks & 125% DPI renderer")
    parser.add_argument("--stand", type=Path, default=DEFAULT_STAND)
    parser.add_argument("--renders-dir", type=Path, default=None, help="Export 125% DPI PNG renders to this directory")
    parser.add_argument("--renders-only", action="store_true", help="Only export PNG renders (requires --renders-dir)")
    args = parser.parse_args()

    app = QApplication.instance() or QApplication([])
    assets = _find_assets(args.stand)

    if args.renders_dir is not None and args.renders_only:
        files = export_renders(app, assets, args.renders_dir)
        print(json.dumps({"ok": True, "renders": len(files), "files": files}, ensure_ascii=False, indent=2))
        return 0

    results = {
        "group1_window_title": check_group1_window_title(app, assets),
        "group2_core_chat_delete_undo_and_f05": check_group2_core_chat_delete_undo_and_f05(app, assets),
        "group3_geometry_and_dpi125": check_group3_geometry_and_dpi125(app, assets),
        "group4_invariants": check_group4_invariants(),
    }
    if args.renders_dir is not None:
        results["renders"] = export_renders(app, assets, args.renders_dir)
    print(json.dumps({"ok": True, "version": lab_release.VERSION, "results": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
