"""Comprehensive verification suite for SkynetVS Modern UI release features (0.9.0 Lab).

Verifies all 5 release features without opening physical audio devices, owner profiles,
or live network sockets:
1. Default Modern UI in installed Lab mode, stand Classic compatibility, Classic ui_mode save,
   configure_lab_context, reveal_active_ui, and F06/R39 session switch isolation.
2. LabUpdatePanel in scrollable DiagnosticsPage (1280x552 fit), quick jump from SettingsPage,
   non-blocking check/download/cancel, pre-flight busy guards, and supervisor WorkerLink install/rollback.
3. One-click 0.8.9 Import Wizard in SettingsPage with structured preview, R34 exclusions,
   100% byte-for-byte source immutability, idempotency, changed-data refresh, and active-profile switch.
4. "Обучить на этой фразе" button on CommandsPage (text unsupported + voice DRAFT), context/epoch/pending
   invalidation, draft non-overwrite protection, zero pre-selected meaning, and action-free LEARNED save.
5. Pure pcm_level(), AudioRun stream level lifecycle, and strict R40 microphone level gate across all
   VoiceState combinations (including ACK "Слушаю.", Core.SPEAKING, OPENING, REVOKING, CLOSING, ERROR, UNKNOWN).
"""
from __future__ import annotations

import argparse
import array
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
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

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from skynet import lab_release
from skynet import main as skynet_main
from skynet import profile as skynet_profile
from skynet import sound as skynet_sound
from skynet.assets import Assets
from skynet.chat import IMPLEMENTATION, SNAPSHOT, VERSION as CHAT_VERSION
from skynet.classifier import Classifier
from skynet.desk import DEFAULTS, Desktop, settings
from skynet.host import Host
from skynet.indication import Core, Mic, VoiceState
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check, home, token
from skynet.sound import AudioRun, pcm_level
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.service import HostCommandService, VoiceSourceAdapter
from skynet.ui.state import SurfaceMode

ZONE = timezone(timedelta(hours=3))
START_CLOCK = int(time.time())


def _pump(app: QApplication, rounds: int = 3) -> None:
    for _ in range(rounds):
        app.processEvents()


def _wait_until(app: QApplication, pred, timeout: float = 5.0, label: str = "condition") -> None:
    deadline = time.monotonic() + timeout
    while not pred() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    check(pred(), f"timeout waiting for {label}")


def _enter(app: QApplication, widget, text: str) -> None:
    widget.setFocus()
    widget.setText(text)
    widget.textEdited.emit(text)
    QTest.keyClick(widget, Qt.Key_Return)
    _pump(app)


def _click(app: QApplication, button) -> None:
    QTest.mouseClick(button, Qt.LeftButton)
    _pump(app)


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


def _tree_hashes(root: Path, *, exclude_top: set[str] | None = None) -> dict[str, str]:
    excluded = exclude_top or set()
    snap: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if rel.parts and rel.parts[0] in excluded:
            continue
        if p.is_file():
            snap[rel.as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return snap


def _build_synthetic_089_profile(folder: Path, now_epoch: int) -> None:
    """Create a realistic synthetic 0.8.9 profile folder with chat DB, reminders, settings, and unimported files."""
    (folder / "data" / "logs").mkdir(parents=True, exist_ok=True)
    (folder / "cognitive-lab-chat").mkdir(parents=True, exist_ok=True)

    (folder / "desktop-input.json").write_text(
        json.dumps({"microphone": "Микрофон стенда", "large": False}, ensure_ascii=False),
        "utf-8",
    )
    (folder / "desktop-voice.json").write_text(
        json.dumps({"voice": "pavel", "speed": 112, "volume": 45}, ensure_ascii=False),
        "utf-8",
    )
    # Include microphone=True, system=True, and external folder to verify R34 strips permissions & folder!
    (folder / "recording.json").write_text(
        json.dumps(
            {
                "folder": "C:/Users/Owner/Videos/Old089",
                "video": 1,
                "audio": 192000,
                "microphone": True,
                "system": True,
            },
            ensure_ascii=False,
        ),
        "utf-8",
    )

    reminders_doc = {
        "version": 1,
        "reminders": [
            {
                "id": "rem-ok-1",
                "text": "проверить поставку канала Lab",
                "created_at_epoch": now_epoch - 300,
                "due_at_epoch": now_epoch + 3600,
            },
            {
                "id": "rem-ok-2",
                "text": "сверить резервный слот отката",
                "created_at_epoch": now_epoch - 200,
                "due_at_epoch": now_epoch + 7200,
            },
            {
                "id": "rem-past",
                "text": "старое напоминание из прошлого",
                "created_at_epoch": now_epoch - 9000,
                "due_at_epoch": now_epoch - 60,
            },
            {
                "id": "rem-far",
                "text": "слишком далёкое напоминание",
                "created_at_epoch": now_epoch - 100,
                "due_at_epoch": now_epoch + 40 * 86400,
            },
            {
                "id": "rem-dup",
                "text": "проверить поставку канала Lab",
                "created_at_epoch": now_epoch - 50,
                "due_at_epoch": now_epoch + 3600,
            },
        ],
    }
    (folder / "data" / "reminders.json").write_text(
        json.dumps(reminders_doc, ensure_ascii=False),
        "utf-8",
    )

    # Unimported sensitive/log files that MUST NOT be copied and MUST remain untouched
    (folder / ".env").write_text("SECRET_TOKEN=never_copy_me\n", "utf-8")
    (folder / "data" / "logs" / "desktop-errors.log").write_text("Traceback: secret local path\n", "utf-8")

    chat_db_path = folder / "cognitive-lab-chat" / "history.sqlite3"
    db = sqlite3.connect(chat_db_path)
    try:
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("CREATE TABLE dialogs (id INTEGER PRIMARY KEY, created TEXT NOT NULL)")
        db.execute(
            """CREATE TABLE turns (id INTEGER PRIMARY KEY, dialog INTEGER NOT NULL,
                version TEXT, implementation TEXT, snapshot TEXT, question TEXT, reply TEXT,
                state TEXT, answer TEXT, diagnostic TEXT)"""
        )
        with db:
            db.execute("INSERT INTO dialogs(id, created) VALUES (1, '15.12 18:30')")
            proved_diag = json.dumps(
                {
                    "mode": "independent",
                    "reading": {"question": "Что проверяет A2?", "reply": None, "state": "unique"},
                    "proof": {
                        "state": "proved",
                        "certificate": {"public": {"claims": [{"text": "Однократное исполнение по квитанции"}]}},
                    },
                },
                ensure_ascii=False,
            )
            db.execute(
                "INSERT INTO turns VALUES (1, 1, ?, ?, ?, ?, ?, 'proved', ?, ?)",
                (
                    CHAT_VERSION,
                    IMPLEMENTATION,
                    SNAPSHOT,
                    "Что проверяет A2?",
                    None,
                    "Квитанции однократности A2.",
                    proved_diag,
                ),
            )
            tech_err_diag = json.dumps(
                {"traceback": "C:/secret/internal/traceback.py:99"},
                ensure_ascii=False,
            )
            db.execute(
                "INSERT INTO turns VALUES (2, 1, ?, ?, ?, ?, ?, 'technical_error', ?, ?)",
                (
                    CHAT_VERSION,
                    IMPLEMENTATION,
                    SNAPSHOT,
                    "Сбойный запрос",
                    None,
                    "C:/secret/internal/traceback.py:99",
                    tech_err_diag,
                ),
            )
    finally:
        db.close()


@dataclass
class _FakeRelease:
    version: str
    digest: str
    size: int
    channel: str = "lab"


class _FakeUpdateClient:
    def __init__(self, *, offered: _FakeRelease, out_dir: Path, block_download: threading.Event | None = None):
        self.offered = offered
        self.out_dir = out_dir
        self.block_download = block_download
        self.stopped = threading.Event()

    def stop(self) -> None:
        self.stopped.set()
        if self.block_download is not None:
            self.block_download.set()

    def check(self) -> _FakeRelease:
        if self.stopped.is_set():
            raise InterruptedError("cancelled")
        return self.offered

    def download(self, offered: _FakeRelease, progress=None) -> Path:
        total = max(1, offered.size)
        for step in (1, 2, 3, 4):
            if self.stopped.is_set():
                raise InterruptedError("cancelled")
            if self.block_download is not None and step == 2:
                self.block_download.wait(2.0)
                if self.stopped.is_set():
                    raise InterruptedError("cancelled")
            if progress:
                progress(total * step // 4, total)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        pkg = self.out_dir / f"SkynetVS-{offered.version}-{offered.digest[:16]}.zip"
        pkg.write_bytes(b"PK\x03\x04synthetic-verified-package")
        return pkg


class _FakeWorkerLink:
    def __init__(self, *, rollback: bool = True, notice: str = ""):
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


def _test_feature1_ui_defaults_and_classic_save(app: QApplication, assets: Assets, td: Path) -> dict:
    """Feature 1: Stand default Classic vs Installed default Modern + Classic ui_mode save + reveal_active_ui."""
    check(DEFAULTS["ui_mode"] == "classic", "DEFAULTS['ui_mode'] must remain 'classic' for stand packaged-apps")

    now = [START_CLOCK]
    pname = "desk-rel-f1-" + token()[:10]
    host, desk = _make_desktop(app, assets, pname, now, create=True)
    try:
        check("ui_mode" in desk.widgets, "Classic Settings must expose widgets['ui_mode']")
        check(desk.lab_installed is False and desk.lab_link is None and desk.handoff_exit is False, "init lab attrs")

        # Configure lab context before and after opening modern UI
        fake_link = _FakeWorkerLink(rollback=True, notice="Слот проверен")
        desk.configure_lab_context(installed=True, link=fake_link, outer_profile=td / "outer0", install_dir=td)
        check(desk.lab_installed is True and desk.lab_link is fake_link, "configure_lab_context saved")

        check(desk.open_modern_ui(orb_backend="cpu", animated=False) is True, "open modern")
        shell = desk.modern_shell
        check(shell is not None and desk.modern_active is True, "modern active")

        # reveal_active_ui brings up Expanded or Compact when Modern is active, and Classic when Classic is active
        shell.hide_surfaces()
        desk.reveal_active_ui()
        _pump(app)
        check(shell.expanded.isVisible(), "reveal_active_ui restored expanded")

        shell.return_to_compact(collapse_to_orb=False)
        _pump(app)
        shell.compact.hide()
        desk.reveal_active_ui()
        _pump(app)
        check(shell.compact.isVisible(), "reveal_active_ui restored compact")

        # Manual switch to Classic MUST NOT save settings.json (F06)
        cfg_file = host.profile.path / "settings.json"
        desk.open_classic_ui()
        _pump(app)
        check(not desk.modern_active and desk.isVisible(), "switched to classic")
        check(not cfg_file.exists(), "manual UI switch must not write settings.json")

        # In Classic Settings, explicitly select "classic" and save; then select "modern" and save
        ui_cb = desk.widgets["ui_mode"]
        ui_cb.setCurrentIndex(ui_cb.findData("modern"))
        desk.save(recording=False)
        saved_modern = json.loads(cfg_file.read_bytes())
        check(saved_modern["ui_mode"] == "modern", "Classic save persisted modern")

        ui_cb.setCurrentIndex(ui_cb.findData("classic"))
        desk.save(recording=False)
        saved_classic = json.loads(cfg_file.read_bytes())
        check(saved_classic["ui_mode"] == "classic", "Classic save persisted classic")
        desk.exit()
        _pump(app)
    finally:
        host.close()

    # Verify installed mode (`run_installed_worker` via `--update-lab`) defaults to Modern when settings.json lacks ui_mode,
    # and respects saved "classic" when settings.json has ui_mode="classic"!
    fake_local = td / "fake_localappdata"
    (fake_local / "SkynetVS-Profiles" / "lab" / "Default").mkdir(parents=True, exist_ok=True)
    (fake_local / "SkynetVS-Models" / "lab").mkdir(parents=True, exist_ok=True)
    outer_prof = fake_local / "SkynetVS-Profiles" / "lab" / "Default"

    opened_modes: list[str] = []
    old_lab = skynet_profile.LAB
    old_models = getattr(skynet_profile, "INSTALLED_MODELS_ROOT", None)
    try:
        with (
            patch.dict(os.environ, {"LOCALAPPDATA": str(fake_local)}),
            patch("PySide6.QtWidgets.QApplication", return_value=app),
            patch.object(app, "exec", return_value=0),
            patch.object(Desktop, "open_modern_ui", lambda self: (opened_modes.append("modern"), True)[1]),
            patch.object(Desktop, "show", lambda self: opened_modes.append("classic")),
        ):
            # 1) Fresh installed profile (no settings.json) -> MUST default to "modern"!
            worker_args = argparse.Namespace(
                assets=assets.root,
                no_classifier=True,
                ui=None,
            )
            skynet_main.run_installed_worker(worker_args, outer_prof, assets.root.parent, link=None)
            check(opened_modes == ["modern"], f"installed fresh default must be modern, got {opened_modes}")

            # 2) Write ui_mode="classic" in installed B profile settings.json -> MUST launch Classic!
            b_cfg = outer_prof / "desktop-b" / "foundation-desk-default" / "settings.json"
            b_cfg.write_text(json.dumps({"ui_mode": "classic"}), "utf-8")
            opened_modes.clear()
            skynet_main.run_installed_worker(worker_args, outer_prof, assets.root.parent, link=None)
            check(opened_modes == ["classic"], f"installed saved classic must open classic, got {opened_modes}")
    finally:
        skynet_profile.LAB = old_lab
        if hasattr(skynet_profile, "INSTALLED_MODELS_ROOT"):
            skynet_profile.INSTALLED_MODELS_ROOT = old_models

    return {"pass": True}


def _test_feature2_lab_update_panel(app: QApplication, assets: Assets, td: Path) -> dict:
    """Feature 2: LabUpdatePanel check/download/cancel, 1280x552 scroll fit, busy guards, and WorkerLink IPC."""
    now = [START_CLOCK]
    pname = "desk-rel-f2-" + token()[:10]
    host, desk = _make_desktop(app, assets, pname, now, create=True)
    try:
        # Start in stand mode (lab_link=None) at low height 1280x552
        shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 552))
        shell.activate(surface=SurfaceMode.EXPANDED, page="settings")
        _pump(app)

        # Quick jump from SettingsPage -> DiagnosticsPage
        _click(app, shell.settings_page.btn_open_updates)
        diag_idx = shell.expanded._page_indices["diagnostics"]
        check(shell.expanded.stack.currentIndex() == diag_idx, "quick jump opened diagnostics")
        check(shell.expanded.height() <= 502, f"1280x552 height budget respected: {shell.expanded.height()}")

        panel = shell.diagnostics_page.update_panel
        panel.auto_confirm = True
        check("Стендовый" in panel.meta_label.text() and lab_release.VERSION in panel.meta_label.text(), "stand mode meta")
        check(not panel.btn_rollback.isVisible() and not panel.btn_install.isVisible(), "slot buttons hidden in stand mode")

        # 1. Server offers current VERSION (same version) -> up-to-date, download stays disabled
        same_rel = _FakeRelease(lab_release.VERSION, "a" * 64, 190_000_000)
        panel.set_client_factory(lambda: _FakeUpdateClient(offered=same_rel, out_dir=td / "dl"))
        _click(app, panel.btn_check)
        _wait_until(app, lambda: panel.job is None, label="check same version")
        check("актуальная версия" in panel.status_label.text().lower(), f"same ver status: {panel.status_label.text()}")
        check(not panel.btn_download.isEnabled(), "download disabled when up-to-date")

        # 2. Switch to installed slot mode with supervisor notice & rollback=True
        link = _FakeWorkerLink(rollback=True, notice="Предыдущий запуск восстановлен после проверки.")
        desk.configure_lab_context(installed=True, link=link, outer_profile=td / "outer", install_dir=td)
        _pump(app)
        check("Установленный слот Lab" in panel.meta_label.text(), "installed mode meta")
        check(panel.notice_label.isVisible() and "восстановлен" in panel.notice_label.text(), "supervisor notice shown")
        check(panel.btn_rollback.isVisible() and panel.btn_rollback.isEnabled(), "rollback button enabled")

        # 3. Server offers newer 0.9.40 -> enables download; test cancel mid-download first!
        new_digest = "b7" * 32
        new_rel = _FakeRelease("0.9.40", new_digest, 188 * 1024 * 1024)
        hold_dl = threading.Event()
        panel.set_client_factory(lambda: _FakeUpdateClient(offered=new_rel, out_dir=td / "dl", block_download=hold_dl))
        _click(app, panel.btn_check)
        _wait_until(app, lambda: panel.job is None, label="check 0.9.40")
        check("0.9.40" in panel.status_label.text() and new_digest[:16] in panel.status_label.text(), "0.9.40 offered")
        check(panel.btn_download.isEnabled(), "download enabled for 0.9.40")

        _click(app, panel.btn_download)
        _pump(app)
        check(panel.btn_cancel.isVisible(), "cancel visible during download")
        _click(app, panel.btn_cancel)
        _wait_until(app, lambda: panel.job is None, label="cancelled download")
        check("отменено" in panel.status_label.text().lower(), f"cancel status: {panel.status_label.text()}")
        check(panel.verified_path is None, "cancelled download produced no verified_path")

        # 4. Full download & verification -> 100% progress, verified package ready, install button visible
        panel.set_client_factory(lambda: _FakeUpdateClient(offered=new_rel, out_dir=td / "dl"))
        _click(app, panel.btn_download)
        _wait_until(app, lambda: panel.job is None, label="full download")
        check(panel.progress_bar.value() == 100 and panel.verified_path is not None, "verified package downloaded")
        check(panel.btn_install.isVisible() and panel.btn_install.isEnabled(), "install button ready")

        # 5. Pre-flight busy guards MUST block both install and rollback!
        desk.standby = True
        try:
            check(panel.confirm_and_apply(rollback=False) is False, "blocked install during standby")
            check("дежурный режим" in panel.status_label.text().lower(), "standby warning shown")
            check(panel.confirm_and_apply(rollback=True) is False, "blocked rollback during standby")
            check(len(link.sent) == 0, "0 IPC requests sent while busy")
        finally:
            desk.standby = False

        # Also test busy guard when Host has pending decision
        shell.open_expanded("commands")
        _enter(app, shell.expanded.cmd_input, "Напомни завтра в 10:00 проверить слот")
        check(shell.state.has_active_decision(), "pending decision active")
        shell.open_expanded("diagnostics")
        check(panel.confirm_and_apply(rollback=False) is False, "blocked install during pending decision")
        check(len(link.sent) == 0, "0 IPC requests during pending decision")
        shell.open_expanded("commands")
        _click(app, shell.expanded.btn_reject)
        shell.open_expanded("diagnostics")

        # 6. Clean install handoff -> WorkerLink receives ("install", new_digest); test supervisor refusal recovery!
        check(panel.confirm_and_apply(rollback=False) is True, "install request sent")
        check(link.sent == [("install", new_digest)] and not panel.btn_install.isEnabled(), "waiting on supervisor")
        link.push_refusal("Пакет не прошёл холодную проверку слота.")
        panel.poll_supervisor()
        check("отказ супервизора" in panel.status_label.text().lower(), "supervisor refusal displayed")
        check(panel.btn_install.isEnabled() and panel.btn_rollback.isEnabled(), "buttons unlocked after refusal")

        # 7. Clean rollback handoff -> WorkerLink receives ("rollback", None)
        check(panel.confirm_and_apply(rollback=True) is True, "rollback request sent")
        check(link.sent[-1] == ("rollback", None), "rollback IPC sent")

        shell.shutdown()
        desk.exit()
        _pump(app)
    finally:
        host.close()
    return {"pass": True}


def _test_feature3_import_089_wizard(app: QApplication, assets: Assets, td: Path) -> dict:
    """Feature 3: One-click 0.8.9 Import Wizard preview, R34 safety, source immutability, and idempotency."""
    now = [START_CLOCK]
    outer_089 = td / "outer-089-profile"
    _build_synthetic_089_profile(outer_089, START_CLOCK)
    before_hashes = _tree_hashes(outer_089, exclude_top={"desktop-b"})
    check(len(before_hashes) == 7, f"expected 7 source files in synthetic 0.8.9 profile, got {len(before_hashes)}")

    pname = "desk-default"
    host, desk = _make_desktop(app, assets, pname, now, create=True)
    try:
        # First check clean Zero-Vosk profile without 0.8.9 sources: c4_card is completely hidden (3 clean cards visible),
        # and switching to vosk_only reveals c4_card.
        with patch("skynet.ui.pages.Import089Wizard._discover_sources", return_value=[]):
            shell_clean = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
            shell_clean.activate(surface=SurfaceMode.EXPANDED, page="settings")
            _pump(app)
            sp_clean = shell_clean.settings_page
            check(not sp_clean._c4_card.isVisible(), "clean Zero-Vosk profile must hide c4_card completely")
            stt_cb = sp_clean._controls["stt_engine"]
            stt_cb.setCurrentIndex(stt_cb.findData("vosk_only"))
            _pump(app)
            check(sp_clean._c4_card.isVisible(), "switching to vosk_only must show c4_card")
            stt_cb.setCurrentIndex(stt_cb.findData("auto_hybrid"))
            _pump(app)
            check(not sp_clean._c4_card.isVisible(), "switching back to Zero-Vosk hides c4_card again")
            shell_clean.shutdown()
            _pump(app)

        desk.configure_lab_context(installed=True, link=None, outer_profile=outer_089, install_dir=td)
        shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
        shell.activate(surface=SurfaceMode.EXPANDED, page="settings")
        _pump(app)

        wiz = shell.settings_page.import_wizard
        check(not shell.settings_page._c4_card.isVisible(), "Zero-Vosk hides c4_card by default even with 0.8.9 profile")
        shell.settings_page._expand_import_wizard()
        _pump(app)
        check(shell.settings_page._c4_card.isVisible(), "explicit expand shows c4_card for 0.8.9 profile")
        plan = wiz.current_plan
        check(plan is not None and plan.name.startswith("desk-089-"), "auto-preview built for outer 0.8.9 profile")
        check("Новый профиль" in wiz.target_label.text(), f"target label: {wiz.target_label.text()}")
        check("Настройки к переносу (7)" in wiz.settings_summary_label.text(), wiz.settings_summary_label.text())
        check("К переносу: 2" in wiz.reminders_summary_label.text(), wiz.reminders_summary_label.text())
        check("Исключено: 3" in wiz.reminders_summary_label.text(), wiz.reminders_summary_label.text())
        check("Диалогов: 1 · Сообщений: 2" in wiz.archive_summary_label.text(), wiz.archive_summary_label.text())
        check("Исходные файлы 0.8.9 не изменяются" in wiz.r34_badge.text(), "R34 safety badge visible")

        # Simulate ValueError("changed") on first click -> wizard auto-refreshes preview without crashing!
        with patch.object(wiz, "_install_plan", side_effect=ValueError("changed")):
            _click(app, wiz.btn_import)
        check("список обновлён" in wiz.status_label.text().lower(), f"changed notice: {wiz.status_label.text()}")
        check(wiz.current_plan == plan, "preview refreshed cleanly")

        # Real 1-click import!
        _click(app, wiz.btn_import)
        imported_dir = home(plan.name)
        check(imported_dir.is_dir() and (imported_dir / "ready").read_bytes() == b"SV-LAB-1", "imported profile ready")
        check("Уже импортирован и проверен" in wiz.target_label.text(), "status updated to imported")
        check(wiz.btn_restart_imported.isVisible(), "restart into imported profile button shown")

        # Verify active-profile.json pointer updated in <outer_089>/desktop-b/active-profile.json
        active_ptr = json.loads((outer_089 / "desktop-b" / "active-profile.json").read_text("utf-8"))
        check(active_ptr == {"profile": plan.name}, f"active-profile.json={active_ptr}")

        # Verify R34 exclusions in imported profile
        imp_settings = settings(imported_dir / "settings.json")
        check(
            imp_settings["voice"] == "pavel"
            and imp_settings["speed"] == 112
            and imp_settings["gain"] == 45
            and imp_settings["quality"] == 1
            and imp_settings["bitrate"] == 192000,
            "benign preferences imported",
        )
        check(
            not imp_settings["capture"]
            and not imp_settings["record_mic"]
            and not imp_settings["loopback"]
            and not imp_settings["network"],
            "R34 session/recording permissions stripped",
        )
        check(not (imported_dir / ".env").exists(), "R34 .env excluded")
        check(not list(imported_dir.rglob("*.log")), "R34 logs excluded")
        check(not (imported_dir / "history.sqlite3").exists(), "raw history.sqlite3 not attached")
        arch_json = json.loads((imported_dir / "chat-089.json").read_text("utf-8"))
        check(len(arch_json) == 1 and len(arch_json[0][2]) == 2, "2 archived chat turns projected")
        check("secret" not in json.dumps(arch_json, ensure_ascii=False), "R34 technical_error traceback stripped")

        # Second click on "Импортировать из 0.8.9" -> 100% idempotent!
        _click(app, wiz.btn_import)
        check("уже импортирован и проверен" in wiz.status_label.text().lower(), f"idempotent status: {wiz.status_label.text()}")

        # Verify 100% byte-for-byte immutability of source 0.8.9 files!
        after_hashes = _tree_hashes(outer_089, exclude_top={"desktop-b"})
        check(after_hashes == before_hashes, "0.8.9 source files 100% byte-for-byte unchanged!")

        # Pre-flight busy guard blocks restart_into_imported when busy, allows when idle
        desk.standby = True
        _click(app, wiz.btn_restart_imported)
        check(not desk.restart and not desk.exiting, "restart blocked while standby active")
        desk.standby = False
        _click(app, wiz.btn_restart_imported)
        check(desk.restart is True and desk.exiting is True, "restart triggered cleanly when idle")
        _pump(app)
    finally:
        host.close()
    return {"pass": True}


def _test_feature4_teachable_phrase(app: QApplication, assets: Assets) -> dict:
    """Feature 4: 'Обучить на этой фразе' button, draft protection, zero pre-selection, and LEARNED without action."""
    now = [START_CLOCK]
    model = Classifier(assets.get("nlu").read_bytes())
    pname = "desk-rel-f4-" + token()[:10]
    host, desk = _make_desktop(app, assets, pname, now, create=True, model=model)
    try:
        shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
        shell.activate(surface=SurfaceMode.EXPANDED, page="commands")
        _pump(app)

        # 1. Negative, command, single-word, and search-protected phrases MUST NOT offer teach button
        for ineligible in ("не надо громче", "найди мне рецепт пирога", "скайнет открой блокнот", "слово"):
            _enter(app, shell.expanded.cmd_input, ineligible)
            check(
                shell.state.teachable_phrase is None and not shell.expanded.teach_bar.isVisible(),
                f"ineligible phrase {ineligible!r} must not be teachable",
            )

        # 2. Eligible unsupported phrase "можно потише" -> shows button!
        phrase = "можно потише"
        _enter(app, shell.expanded.cmd_input, phrase)
        check(shell.state.teachable_phrase is not None, "eligible phrase captured")
        check(shell.expanded.teach_bar.isVisible() and shell.expanded.btn_teach_phrase.isVisible(), "teach button visible")

        # 3. Context change immediately invalidates button on poll_voice / click!
        host.admin("context", "work")
        shell.poll_voice(force=True)
        check(shell.state.teachable_phrase is None and not shell.expanded.teach_bar.isVisible(), "cleared on context change")
        host.admin("context", "home")

        # 4. Non-empty draft on LearningPage MUST NEVER be overwritten!
        shell.learning_page.phrase_input.setText("осталось в поле")
        _enter(app, shell.expanded.cmd_input, phrase)
        check(shell.expanded.teach_bar.isVisible(), "teach button shown again")
        _click(app, shell.expanded.btn_teach_phrase)
        learn_idx = shell.expanded._page_indices["learning"]
        check(shell.expanded.stack.currentIndex() == learn_idx, "switched to learning page")
        check(shell.learning_page.phrase_input.text() == "осталось в поле", "existing draft preserved untouched!")
        check(
            "завершите или очистите текущий черновик" in shell.learning_page.note_label.text().lower(),
            f"draft protection note: {shell.learning_page.note_label.text()}",
        )
        check(shell.state.teachable_phrase is None, "teachable snapshot consumed")

        # 5. Voice DRAFT synchronization enables "Обучить на этой фразе" on SuggestionBar without duplicating TeachBar
        shell.learning_page.phrase_input.clear()
        shell.open_expanded("commands")
        shell.notify_voice_draft(phrase, "тише")
        check(
            shell.state.teachable_phrase is not None
            and shell.expanded.suggestion_bar.isVisible()
            and shell.expanded.btn_suggestion_teach.isVisible()
            and not shell.expanded.teach_bar.isVisible(),
            "voice DRAFT teachable without duplicate bar",
        )

        # 6. Click "Обучить на этой фразе" -> transfers phrase WITHOUT pre-selecting meaning!
        _click(app, shell.expanded.btn_suggestion_teach)
        lp = shell.learning_page
        check(shell.expanded.stack.currentIndex() == learn_idx, "on learning page")
        check(lp.phrase_input.text() == phrase, f"phrase filled: {lp.phrase_input.text()!r}")
        check(
            lp.meaning_combo.currentIndex() == 0 and lp.meaning_combo.currentData() is None,
            "STRICT INVARIANT: meaning_combo MUST NOT be pre-selected!",
        )
        check(
            "Возможный смысл по оценке NLU:" in lp.note_label.text()
            and "Убавить громкость" in lp.note_label.text()
            and "Выберите действие вручную" in lp.note_label.text(),
            f"NLU hint text only: {lp.note_label.text()!r}",
        )

        # 7. Editing phrase_input preserves manual meaning selection in meaning_combo
        lp.meaning_combo.setCurrentIndex(lp.meaning_combo.findData("VOLUME_DOWN"))
        check(lp.meaning_combo.currentData() == "VOLUME_DOWN", "manual selection works")
        lp.phrase_input.setText("другая личная фраза")
        check(lp.meaning_combo.currentData() == "VOLUME_DOWN", "edit preserves meaning")

        # 8. Bind phrase -> ASK (code="learn") -> Approve -> LEARNED, 0 external effects, phrase_input cleared!
        lp.phrase_input.setText(phrase)
        lp.meaning_combo.setCurrentIndex(lp.meaning_combo.findData("VOLUME_DOWN"))
        _click(app, lp.btn_bind_phrase)
        check(
            shell.state.has_active_decision() and shell.state.pending_decision.code == "learn",
            "ASK decision code='learn' created",
        )
        check(len(host.memory.records()) == 0, "not saved before owner approval")
        _click(app, shell.expanded.btn_approve)
        recs = host.memory.records()
        check(len(recs) == 1 and recs[0]["name"] == phrase and recs[0]["value"] == "VOLUME_DOWN", "LEARNED saved")
        check(lp.phrase_input.text() == "", "phrase_input cleared after LEARNED approval")
        check(
            not host.profile.db.execute("SELECT 1 FROM external").fetchone(),
            "0 external actions executed on lesson save!",
        )

        shell.shutdown()
        desk.exit()
        _pump(app)
    finally:
        host.close()
    return {"pass": True}


def _make_pcm_sine(amplitude: int, samples_n: int = 800) -> bytes:
    buf = array.array(
        "h",
        (max(-32768, min(32767, int(amplitude * math.sin(2.0 * math.pi * i / 32.0)))) for i in range(samples_n)),
    )
    return buf.tobytes()


def _test_feature5_pcm_level_and_r40_gate(app: QApplication, assets: Assets) -> dict:
    """Feature 5: Pure pcm_level(), synthetic stream lifecycle, and exhaustive R40 gate across all VoiceStates."""
    # 1. Pure pcm_level() checks (zero audio devices!)
    check(pcm_level(b"") == (0.0, -60.0), "empty block")
    check(pcm_level(b"\x00") == (0.0, -60.0), "1-byte block")
    check(pcm_level(b"\x00" * 1600) == (0.0, -60.0), "zero block")
    check(pcm_level(_make_pcm_sine(10)) == (0.0, -60.0), "sub-60dBFS noise clamped")

    quiet_lvl, quiet_db = pcm_level(_make_pcm_sine(300))
    mid_lvl, mid_db = pcm_level(_make_pcm_sine(4500))
    loud_lvl, loud_db = pcm_level(_make_pcm_sine(28000))
    check(0.0 < quiet_lvl < mid_lvl < loud_lvl <= 1.0, f"monotonic norm: {quiet_lvl}, {mid_lvl}, {loud_lvl}")
    check(-60.0 < quiet_db < mid_db < loud_db <= 0.0, f"monotonic dB: {quiet_db}, {mid_db}, {loud_db}")

    # 2. Synthetic stream lifecycle on sound.blocks() + device_stream() (NO physical sounddevice!)
    run = AudioRun("listen")
    observed_during_open: list[tuple[Mic, float, float]] = []

    class _SyntheticInputStream:
        def __init__(self, *, callback, **kwargs):
            self._cb = callback
            self.closed = False

        def start(self):
            check(run.level == 0.0 and run.db_fs == -60.0, "level 0 before stream.start()")
            for _ in range(3):
                self._cb(_make_pcm_sine(6000), 800, None, 0)

        def close(self, ignore_errors=False):
            self.closed = True

    fake_sd = Mock()
    fake_sd.RawInputStream = _SyntheticInputStream
    fake_sd.CallbackStop = RuntimeError
    fake_sd.CallbackAbort = RuntimeError
    with patch.dict(sys.modules, {"sounddevice": fake_sd}):
        gen = skynet_sound.blocks(1, run, device=None)
        first_chunk = next(gen)
        check(len(first_chunk) == 1600, "received synthetic chunk")
        observed_during_open.append((run.activity.mic, run.level, run.db_fs))
        gen.close()
    check(
        observed_during_open[0][0] == Mic.COMMAND and observed_during_open[0][1] > 0.5,
        f"level active while open: {observed_during_open}",
    )
    check(
        run.activity.mic == Mic.OFF and run.level == 0.0 and run.db_fs == -60.0,
        "device_stream finally reset level to (0.0, -60.0)",
    )

    # Also verify AudioRun.set() and AudioRun.finish() reset level immediately
    run2 = AudioRun("speak", monitor=True)
    run2.set_level(0.7, -15.0)
    run2.monitor.set_level(0.8, -12.0)
    run2.set()
    check(run2.level == 0.0 and run2.monitor.level == 0.0, "AudioRun.set() resets both run and monitor")

    # 3. Exhaustive R40 gate on Desktop.mic_level() across every Mic & Core state!
    now = [START_CLOCK]
    pname = "desk-rel-f5-" + token()[:10]
    host, desk = _make_desktop(app, assets, pname, now, create=True)
    try:
        # Even if stop_event holds stale non-zero floats, Desktop.mic_level() MUST return (0.0, -60.0)
        # whenever worker is None OR vs.mic not in (ADDRESS, COMMAND, INTERRUPT)!
        fake_thread = object()
        for mic_state, ack_flag, should_pass in [
            (Mic.OFF, False, False),
            (Mic.OFF, True, False),        # ACK "Слушаю." (Core.SPEAKING + Mic.OFF)!
            (Mic.OPENING, False, False),
            (Mic.REVOKING, False, False),
            (Mic.CLOSING, False, False),
            (Mic.ERROR, False, False),
            (Mic.UNKNOWN, False, False),
            (Mic.ADDRESS, False, True),
            (Mic.COMMAND, False, True),
            (Mic.INTERRUPT, False, True),
        ]:
            ev = AudioRun("speak" if mic_state == Mic.INTERRUPT or ack_flag else "listen", monitor=(mic_state == Mic.INTERRUPT))
            ev.activity.mic = mic_state
            ev.activity.playing = (mic_state == Mic.INTERRUPT or ack_flag)
            ev.activity.ack = ack_flag
            ev.level, ev.db_fs = 0.76, -14.0
            if ev.monitor is not None:
                ev.monitor.level, ev.monitor.db_fs = 0.76, -14.0
            if mic_state == Mic.REVOKING:
                ev.activity.mic = Mic.COMMAND
                ev.set()  # snapshot() maps open stream + cancel.is_set() -> Mic.REVOKING!
                ev.level, ev.db_fs = 0.76, -14.0  # force non-zero to test Desktop.mic_level gate itself
            desk.stop_event = ev
            desk.worker = None
            check(desk.mic_level() == (0.0, -60.0), f"worker=None must force 0 for {mic_state}")
            desk.worker = fake_thread
            got_lvl, got_db = desk.mic_level()
            if should_pass:
                check(got_lvl > 0.7 and got_db > -20.0, f"expected live level for {mic_state}, got {(got_lvl, got_db)}")
            else:
                check((got_lvl, got_db) == (0.0, -60.0), f"R40 gate violated for mic={mic_state} ack={ack_flag}: {(got_lvl, got_db)}")
        desk.worker = None
        desk.stop_event = None

        # 4. UI Coordinator 40ms fast-path & Orb TTS animation protection + R40 warning banner preservation!
        cur_vs = [VoiceState(Core.SPEAKING, Mic.OFF, False)]
        cur_lvl = [(0.85, -10.0)]  # noisy float that MUST be ignored when Mic.OFF!
        adapter = VoiceSourceAdapter(
            snapshot_fn=lambda: cur_vs[0],
            voice_allowed_fn=lambda: True,
            level_fn=lambda: cur_lvl[0],
        )
        coord = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
        coord.voice = adapter
        coord.activate(surface=SurfaceMode.EXPANDED, page="diagnostics")
        _pump(app)

        # Core.SPEAKING + Mic.OFF (e.g. ACK "Слушаю." or normal TTS):
        # Meter MUST be 0.0 / inactive AND orb.motion.level MUST be None (so TTS wave is NOT muted!)
        coord.poll_voice(force=True)
        check(coord.state.mic_level == 0.0 and coord.state.mic_db == -60.0, "SPEAKING+OFF level is 0")
        check(coord.orb.motion.level is None, "Orb level MUST be None during SPEAKING+OFF so TTS wave animates!")
        check(not coord.expanded.mic_meter.active and coord.expanded.mic_meter.level == 0.0, "header meter off")
        check(not coord.diagnostics_page.mic_meter.active, "diagnostics meter off")

        # Enter Core.RECEIVING + Mic.COMMAND with unconfirmed prior input release (R40 warning active!)
        cur_vs[0] = VoiceState(Core.RECEIVING, Mic.COMMAND, True)
        cur_lvl[0] = (0.45, -24.0)
        coord.poll_voice()
        check(coord.expanded.warning_banner.isVisible(), "R40 warning banner visible")
        pill_before = coord.expanded.mic_pill.text()
        warn_before = coord.expanded.warning_label.text()
        check(abs(coord.expanded.mic_meter.level - 0.45) < 1e-3 and coord.expanded.mic_meter.active, "meter at 0.45")
        check(abs(coord.orb.motion.level - 0.45) < 1e-3, "orb level at 0.45")

        # Fast-path 40ms level update (same VoiceState, new level 0.82) -> NO _apply_all(), warning untouched!
        apply_calls = [0]
        orig_apply = coord._apply_all
        with patch.object(coord, "_apply_all", side_effect=lambda *a, **kw: (apply_calls.__setitem__(0, apply_calls[0] + 1), orig_apply(*a, **kw))[1]):
            cur_lvl[0] = (0.82, -10.5)
            changed = coord.poll_voice()
            check(changed is False and apply_calls[0] == 0, "fast-path level tick must not call _apply_all()")
        check(abs(coord.expanded.mic_meter.level - 0.82) < 1e-3, "header meter updated on fast path")
        check(abs(coord.diagnostics_page.mic_meter.level - 0.82) < 1e-3, "diagnostics meter updated on fast path")
        check(coord.expanded.mic_pill.text() == pill_before, "mic_pill untouched")
        check(coord.expanded.warning_banner.isVisible() and coord.expanded.warning_label.text() == warn_before, "R40 warning untouched")

        # Transition to Mic.UNKNOWN -> level immediately drops to (0.0, -60.0), Orb level -> None, R40 warning shown!
        cur_vs[0] = VoiceState(Core.ERROR, Mic.UNKNOWN, True)
        coord.poll_voice()
        check(coord.state.mic_level == 0.0 and not coord.expanded.mic_meter.active, "Mic.UNKNOWN forces meter 0")
        check(coord.orb.motion.level is None, "Mic.UNKNOWN resets Orb level to None")
        check(coord.expanded.warning_banner.isVisible(), "Mic.UNKNOWN banner visible")

        coord.shutdown()
        desk.exit()
        _pump(app)
    finally:
        host.close()
    return {"pass": True}


def capture_release_screenshots(stand: Path, out_dir: Path) -> list[str]:
    """Capture 3 full-window 1280x720 screenshots of the release Modern UI features."""
    app = QApplication.instance() or QApplication([])
    assets = Assets(stand / "assets")
    model = Classifier(assets.get("nlu").read_bytes())
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []

    with (
        tempfile.TemporaryDirectory(prefix="rel-shots-", dir=stand) as td_str,
        patch.object(skynet_profile, "LAB", Path(td_str)),
        patch("skynet.desk.input_devices", lambda: []),
        patch("skynet.ui.pages.input_devices", lambda: []),
        patch("skynet.win32.foreground", lambda: ()),
        patch("skynet.win32.windows", lambda: []),
        patch("skynet.output.snapshot", Mock(side_effect=OSError)),
        patch("skynet.ui.pages.audio_output.snapshot", Mock(side_effect=OSError)),
        patch("skynet.win32.volume", Mock(side_effect=OSError)),
    ):
        td = Path(td_str)
        outer_089 = td / "Default"
        _build_synthetic_089_profile(outer_089, START_CLOCK)

        now = [START_CLOCK]
        host, desk = _make_desktop(app, assets, "desk-default", now, create=True, model=model)
        with closing(host):
            desk.options["ui_mode"] = "modern"
            link = _FakeWorkerLink(rollback=True, notice="")
            desk.configure_lab_context(installed=True, link=link, outer_profile=outer_089, install_dir=td)

            shell = ProductionDesktopShell(desk, orb_backend="auto", animated=False, workarea=QRect(0, 0, 1440, 900))
            shell.activate(surface=SurfaceMode.EXPANDED, page="commands")
            shell.expanded.setMinimumSize(1280, 720)
            shell.expanded.setMaximumSize(1280, 720)
            shell.expanded.resize(1280, 720)
            _pump(app, 5)

            def _save_shot(filename: str) -> str:
                _pump(app, 5)
                pix = shell.expanded.grab()
                img = pix.toImage().scaled(1280, 720, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
                dest = out_dir / filename
                check(img.save(str(dest)), f"save screenshot {dest}")
                loaded = QImage(str(dest))
                check(loaded.width() == 1280 and loaded.height() == 720, f"exact 1280x720 screenshot {dest}")
                return str(dest)

            # 1. CommandsPage with "Обучить на этой фразе" card on unsupported phrase
            _enter(app, shell.expanded.cmd_input, "можно потише")
            check(shell.expanded.teach_bar.isVisible(), "teach bar visible for screenshot")
            saved.append(_save_shot("modern_commands_teach_phrase_1280x720.png"))

            # 2. SettingsPage with 1-click 0.8.9 Import Wizard structured preview & R34 badge
            shell.open_expanded("settings")
            saved.append(_save_shot("modern_settings_import_089_1280x720.png"))

            # 3. DiagnosticsPage with LabUpdatePanel (verified 0.9.8 ready + rollback) & live MicLevelMeter
            live_vs = VoiceState(Core.RECEIVING, Mic.COMMAND, False)
            shell.voice = VoiceSourceAdapter(
                snapshot_fn=lambda: live_vs,
                voice_allowed_fn=lambda: True,
                level_fn=lambda: (0.74, -14.8),
            )
            shell.open_expanded("diagnostics")
            panel = shell.diagnostics_page.update_panel
            new_rel = _FakeRelease("0.9.40", "c4a8910e" * 8, 190_430_163)
            panel.set_client_factory(lambda: _FakeUpdateClient(offered=new_rel, out_dir=td / "dl"))
            panel.start_check()
            _wait_until(app, lambda: panel.job is None, label="shot check")
            panel.start_download()
            _wait_until(app, lambda: panel.job is None, label="shot download")
            shell.poll_voice(force=True)
            saved.append(_save_shot("modern_diagnostics_updates_mic_1280x720.png"))

            shell.shutdown()
            desk.exit()
            _pump(app)

    return saved


def run_suite(stand: Path) -> dict:
    app = QApplication.instance() or QApplication([])
    assets = Assets(stand / "assets")
    results: dict[str, dict] = {}

    with (
        tempfile.TemporaryDirectory(prefix="modern-rel-", dir=stand) as td_str,
        patch.object(skynet_profile, "LAB", Path(td_str)),
        patch("skynet.desk.input_devices", lambda: []),
        patch("skynet.ui.pages.input_devices", lambda: []),
        patch("skynet.win32.foreground", lambda: ()),
        patch("skynet.win32.windows", lambda: []),
        patch("skynet.output.snapshot", Mock(side_effect=OSError)),
        patch("skynet.ui.pages.audio_output.snapshot", Mock(side_effect=OSError)),
        patch("skynet.win32.volume", Mock(side_effect=OSError)),
    ):
        td = Path(td_str)
        results["feature1_installed_modern_default_and_classic_save"] = _test_feature1_ui_defaults_and_classic_save(
            app, assets, td
        )
        results["feature2_lab_update_panel_and_busy_guards"] = _test_feature2_lab_update_panel(app, assets, td)
        results["feature3_import_089_wizard_and_idempotency"] = _test_feature3_import_089_wizard(app, assets, td)
        results["feature4_teachable_phrase_and_invariants"] = _test_feature4_teachable_phrase(app, assets)
        results["feature5_pcm_level_and_r40_mic_gate"] = _test_feature5_pcm_level_and_r40_gate(app, assets)

    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Modern UI 0.9.0 release verification suite")
    parser.add_argument(
        "stand",
        nargs="?",
        type=Path,
        default=Path("D:/SkynetVS-Lab/B16-afe96736"),
        help="Stand directory on D:/SkynetVS-Lab",
    )
    parser.add_argument("--screenshots", type=Path, default=None, help="Output directory for 1280x720 screenshots")
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON report path")
    args = parser.parse_args()

    stand = args.stand.resolve(strict=True)
    res = run_suite(stand)
    if args.screenshots is not None:
        shots = capture_release_screenshots(stand, args.screenshots.resolve())
        res["screenshots"] = {"pass": True, "files": shots}
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(res, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    check(all(v.get("pass") for v in res.values()), "all suite checks must pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
