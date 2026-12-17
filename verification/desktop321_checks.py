"""Desktop 3.2.1 RC regression suite (F05 Core/drafts, ProfileBusyError vs PermissionError,
UI mode switching, and I06 in both window sizes).

Runs strictly inside disposable directories on D:/SkynetVS-Lab.
Zero changes to owner data, real devices, or production installation.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
import tempfile
import time
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QEvent, QProcess, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from skynet import chat as skynet_chat
from skynet import main as skynet_main
from skynet import profile as skynet_profile
from skynet.assets import Assets
from skynet.desk import Desktop, settings
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import ProfileBusyError, check, token
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.state import SurfaceMode

ZONE = timezone(timedelta(hours=3))
START_CLOCK = int(datetime(2026, 12, 16, 14, 0, tzinfo=ZONE).timestamp())
REAL_QUESTION = "В модуле hotword как получить очищенный текст для проверки префикса?"
REAL_REPLY = "из первого текста"


def _pump(app: QApplication) -> None:
    app.processEvents()
    app.processEvents()


def _enter(app: QApplication, widget, text: str) -> None:
    widget.setFocus()
    widget.setText(text)
    widget.textEdited.emit(text)
    QTest.keyClick(widget, Qt.Key_Return)
    _pump(app)


def _click(app: QApplication, button) -> None:
    QTest.mouseClick(button, Qt.LeftButton)
    _pump(app)


def _make_desktop(app: QApplication, assets: Assets, name: str, now_box: list[int], create: bool = True):
    port = Windows(assets, Understanding(), {})
    host = Host(name, create, platform=port, clock=lambda: now_box[0])
    port.options.update(settings(host.profile.path / "settings.json"))
    desktop = Desktop(Console(host), smoke=True)
    desktop.poller.stop()
    return host, desktop


def _reminder_rows(host: Host) -> list[dict]:
    return [r for r in host.read("LIST_REMINDERS")["value"]]


def _emit_core_json(proc, record: dict, code: int = 0, status=QProcess.NormalExit) -> None:
    raw = json.dumps(record, ensure_ascii=False).encode("utf-8")
    with patch.object(proc, "readAllStandardOutput", return_value=raw), patch.object(
        proc, "readAllStandardError", return_value=b""
    ):
        proc.finished.emit(code, status)


def _test_core_drafts_and_edge_cases(app: QApplication, assets: Assets, td: Path) -> dict:
    """Exhaustive F05 regression suite on Modern CoreChatPage and Classic Chat."""
    now = [START_CLOCK]
    pname = "desk-d321-f05-" + token()[:10]
    host, desk = _make_desktop(app, assets, pname, now, create=True)
    try:
        check(desk.open_modern_ui(orb_backend="cpu", animated=False) is True, "open modern")
        shell = desk.modern_shell
        check(shell is not None, "modern shell created")
        shell.set_workarea(QRect(0, 0, 1280, 720))
        shell.open_expanded("chat")
        _pump(app)
        cp = shell.chat_page

        # 1. Classic length (8000) & NUL limits + multiline preservation
        over_limit = "а" * 8001
        cp.input.setPlainText(over_limit)
        with patch.object(QProcess, "start") as m_start:
            cp.submit()
            check(not m_start.called and cp.active is None and "8000" in cp.status_label.text(), "len > 8000")
            cp.input.setPlainText("вопрос\0с нулём")
            cp.submit()
            check(not m_start.called and cp.active is None and "8000" in cp.status_label.text(), "nul char")

        exact_8000 = "б" * 8000
        sent_payloads: list[dict] = []
        started_cmds: list[tuple[str, list[str]]] = []

        def fake_start(proc, exe, args):
            started_cmds.append((exe, list(args)))
            proc.started.emit()

        def fake_write(proc, data):
            sent_payloads.append(json.loads(bytes(data).decode("utf-8")))
            return len(data)

        with (
            patch.object(QProcess, "start", fake_start),
            patch.object(QProcess, "write", fake_write),
            patch.object(QProcess, "closeWriteChannel", lambda *a: None),
            patch.object(QProcess, "kill", lambda *a: None),
            patch.object(QProcess, "waitForFinished", lambda *a: True),
        ):
            # Exact 8000 allowed + multiline preserved verbatim
            cp.input.setPlainText(exact_8000)
            cp.submit()
            check(len(sent_payloads) == 1 and sent_payloads[-1] == {"question": exact_8000, "reply": None}, "8000 ok")
            cp.cancel_request()

            multiline = "Первая строка\nВторая строка\n  Третья строка"
            cp.input.setPlainText(multiline)
            cp.submit()
            check(sent_payloads[-1] == {"question": multiline, "reply": None}, "multiline verbatim")
            proc_ml = cp.active[0]
            _emit_core_json(
                proc_ml,
                {"mode": "independent", "reading": {"question": multiline, "reply": None, "state": "unsupported"}, "proof": {}},
            )
            _pump(app)
            check(cp.db.execute("SELECT question FROM turns ORDER BY id DESC LIMIT 1").fetchone()[0] == multiline, "multiline stored")
            check(cp.input.toPlainText() == "", "cleared on success")

            # 2. Two simultaneously existing texts (T1 fails/cancels/times out while user typed T2)
            cp.new_dialog()
            cp.input.setPlainText("private-T1")
            cp.submit()
            proc_t1 = cp.active[0]
            timer_t1 = cp.active[5]["timer"]
            cp.input.setPlainText("private-T2")
            # Simulate timeout of T1 while T2 is in editor!
            timer_t1.timeout.emit()
            _pump(app)
            check(cp.active is None, "timeout cleared active")
            check(cp.input.toPlainText() == "private-T2", "fresh T2 preserved untouched")
            check(cp.unsent_texts == ("private-T1",), "failed T1 preserved separately")
            check(cp.unsent_bar.isVisible(), "unsent bar visible")
            check("private-T1" not in cp.input.toPlainText(), "no concatenation")

            # Swap T1 <-> T2 back and forth without losing either
            cp.swap_unsent_draft()
            check(cp.input.toPlainText() == "private-T1" and cp.unsent_texts == ("private-T2",), "swap 1")
            cp.swap_unsent_draft()
            check(cp.input.toPlainText() == "private-T2" and cp.unsent_texts == ("private-T1",), "swap 2")

            # Preserve BOTH across dialog switch, page switch, Compact <-> Expanded, Modern -> Classic -> Modern, tray hide!
            d_idx = cp.dialogs.currentIndex()
            cp.dialogs.setCurrentIndex(0)
            _pump(app)
            check(cp.input.toPlainText() == "" and not cp.unsent_texts, "other dialog isolated")
            cp.dialogs.setCurrentIndex(d_idx)
            _pump(app)
            check(cp.input.toPlainText() == "private-T2" and cp.unsent_texts == ("private-T1",), "A->B->A both preserved")

            shell.open_expanded("commands")
            shell.open_expanded("chat")
            check(cp.input.toPlainText() == "private-T2" and cp.unsent_texts == ("private-T1",), "page switch preserved")

            shell.return_to_compact(collapse_to_orb=False)
            _pump(app)
            shell.open_expanded("chat")
            _pump(app)
            check(cp.input.toPlainText() == "private-T2" and cp.unsent_texts == ("private-T1",), "compact<->expanded preserved")

            # Tray hide & reveal preserves drafts
            desk.options["tray"] = True
            shell.hide_surfaces()
            shell.reveal()
            _pump(app)
            check(cp.input.toPlainText() == "private-T2" and cp.unsent_texts == ("private-T1",), "tray hide/reveal preserved")

            # Modern -> Classic -> Modern handoff (strictly ONE active chat owner!)
            desk.open_classic_ui()
            _pump(app)
            check(cp.db is None, "modern db closed on classic switch")
            desk.open_chat()
            _pump(app)
            check(desk.chat is not None and cp.db is None, "single classic chat owner")
            check(desk.chat.input.toPlainText() == "private-T2" and desk.chat.unsent_texts == ("private-T1",), "modern->classic handoff")
            # Edit in Classic, then switch back to Modern
            desk.chat.input.setPlainText("private-T2-classic")
            desk.open_modern_ui(orb_backend="cpu", animated=False)
            _pump(app)
            check(desk.chat is None, "classic chat closed when entering modern")
            shell.open_expanded("chat")
            _pump(app)
            check(cp.db is not None and desk.chat is None, "single modern chat owner")
            check(cp.input.toPlainText() == "private-T2-classic" and cp.unsent_texts == ("private-T1",), "classic->modern handoff")

            # Verify zero draft bytes on disk!
            cp.discard_unsent_draft()
            cp.input.clear()
            cp.save_session_state()
            check(
                all(
                    b"private-" not in f.read_bytes()
                    for f in host.profile.path.rglob("*")
                    if f.is_file() and f.name != "owner.lock"
                ),
                "no drafts on disk",
            )

            # 3. Two consecutive requests with late finished / error / timeout from #1 while #2 is active
            cp.new_dialog()
            turns_before = cp.db.execute("SELECT COUNT(*) FROM turns").fetchone()[0]
            cp.input.setPlainText("вопрос-1")
            cp.submit()
            proc1, timer1 = cp.active[0], cp.active[5]["timer"]
            cp.cancel_request()
            cp.input.setPlainText("вопрос-2")
            cp.submit()
            proc2 = cp.active[0]
            # Late events from #1 MUST NOT affect #2 or write rows!
            _emit_core_json(
                proc1,
                {"mode": "independent", "reading": {"question": "вопрос-1", "reply": None, "state": "unsupported"}, "proof": {}},
            )
            proc1.errorOccurred.emit(QProcess.Crashed)
            timer1.timeout.emit()
            _pump(app)
            check(cp.active is not None and cp.active[0] is proc2, "req2 unaffected by late req1")
            check(cp.db.execute("SELECT COUNT(*) FROM turns").fetchone()[0] == turns_before, "0 rows from late req1")
            _emit_core_json(
                proc2,
                {"mode": "independent", "reading": {"question": "вопрос-2", "reply": None, "state": "unsupported"}, "proof": {}},
            )
            _pump(app)
            check(cp.active is None and cp.db.execute("SELECT COUNT(*) FROM turns").fetchone()[0] == turns_before + 1, "req2 saved once")

            # 4. Corrupted JSON, non-UTF8, technical_error -> 0 rows, draft preserved
            turns_before = cp.db.execute("SELECT COUNT(*) FROM turns").fetchone()[0]
            for label, payload_bytes in [
                ("bad_json", b"{not-json"),
                ("bad_utf8", b"\xff\xfe\xfd"),
                (
                    "tech_err",
                    json.dumps(
                        {
                            "mode": "independent",
                            "reading": {"question": "q-err", "reply": None, "state": "unique"},
                            "proof": {"state": "technical_error", "detail": "boom"},
                        }
                    ).encode("utf-8"),
                ),
            ]:
                cp.input.setPlainText("q-err")
                cp.submit()
                proc = cp.active[0]
                with patch.object(proc, "readAllStandardOutput", return_value=payload_bytes), patch.object(
                    proc, "readAllStandardError", return_value=b""
                ):
                    proc.finished.emit(0, QProcess.NormalExit)
                _pump(app)
                check(cp.db.execute("SELECT COUNT(*) FROM turns").fetchone()[0] == turns_before, f"{label} wrote row")
                check(cp.input.toPlainText() == "q-err", f"{label} lost draft")

            # 5. SQLite write refusal during BOTH first question AND clarification turn + clean manual retry!
            cp.new_dialog()
            d_sql = cp.dialogs.currentData()
            cp.input.setPlainText("вопрос-clarify")
            cp.submit()
            proc = cp.active[0]
            cp.db.execute("PRAGMA query_only=ON")
            _emit_core_json(
                proc,
                {
                    "mode": "independent",
                    "reading": {"question": "вопрос-clarify", "reply": None, "state": "missing", "prompt": "Уточните?"},
                    "proof": {},
                },
            )
            _pump(app)
            check(cp.pending is None and cp.input.toPlainText() == "вопрос-clarify", "sql fail q1 keeps state/draft")
            check(cp.db.execute("SELECT COUNT(*) FROM turns WHERE dialog=?", (d_sql,)).fetchone()[0] == 0, "sql fail q1 0 rows")

            # Recover DB -> 1 manual resend -> 1 row and pending set!
            cp.db.execute("PRAGMA query_only=OFF")
            cp.submit()
            _emit_core_json(
                cp.active[0],
                {
                    "mode": "independent",
                    "reading": {"question": "вопрос-clarify", "reply": None, "state": "missing", "prompt": "Уточните?"},
                    "proof": {},
                },
            )
            _pump(app)
            check(cp.pending == "вопрос-clarify" and cp.input.toPlainText() == "", "q1 succeeded after retry")
            check(cp.db.execute("SELECT COUNT(*) FROM turns WHERE dialog=?", (d_sql,)).fetchone()[0] == 1, "q1 1 row")

            # Now clarification turn fails SQLite write while user also types fresh text!
            cp.input.setPlainText("уточнение-1")
            cp.submit()
            proc_c = cp.active[0]
            cp.input.setPlainText("свежий-ввод-2")
            cp.db.execute("PRAGMA query_only=ON")
            _emit_core_json(
                proc_c,
                {
                    "mode": "independent",
                    "reading": {"question": "вопрос-clarify", "reply": "уточнение-1", "state": "unsupported"},
                    "proof": {},
                },
            )
            _pump(app)
            check(cp.pending == "вопрос-clarify", "pending preserved on sql fail during clarification")
            check(cp.input.toPlainText() == "свежий-ввод-2", "fresh input preserved on sql fail")
            check(cp.unsent_texts == ("уточнение-1",), "failed clarification preserved separately")
            check(cp.db.execute("SELECT COUNT(*) FROM turns WHERE dialog=?", (d_sql,)).fetchone()[0] == 1, "still 1 row")

            # Recover DB, swap clarification back into input, send once -> 2 rows, pending cleared, fresh input still saved!
            cp.db.execute("PRAGMA query_only=OFF")
            cp.swap_unsent_draft()
            check(cp.input.toPlainText() == "уточнение-1" and cp.unsent_texts == ("свежий-ввод-2",), "swap clarify")
            cp.submit()
            _emit_core_json(
                cp.active[0],
                {
                    "mode": "independent",
                    "reading": {"question": "вопрос-clarify", "reply": "уточнение-1", "state": "unsupported"},
                    "proof": {},
                },
            )
            _pump(app)
            check(cp.pending is None and cp.input.toPlainText() == "" and cp.unsent_texts == ("свежий-ввод-2",), "clarify retry ok")
            check(cp.db.execute("SELECT COUNT(*) FROM turns WHERE dialog=?", (d_sql,)).fetchone()[0] == 2, "exact 2 rows")

        # 6. Real verified Core 0.53 inside Modern CoreChatPage (no QProcess mock!)
        cp.new_dialog()
        d_live = cp.dialogs.currentData()
        for q_text, want_state in [(REAL_QUESTION, "missing"), (REAL_REPLY, "proved")]:
            cp.input.setPlainText(q_text)
            cp.btn_send.click()
            deadline = time.monotonic() + 36
            while cp.active and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.01)
            _pump(app)
            states = [r[0] for r in cp.db.execute("SELECT state FROM turns WHERE dialog=? ORDER BY id", (d_live,))]
            check(not cp.active and states[-1] == want_state, f"live core {want_state}")
        check(cp.messages.count() == 2, "2 visible real core turns")
        check(not host.profile.db.execute("SELECT 1 FROM external").fetchone(), "0 Host commands from Core")
    finally:
        desk.exit()
        _pump(app)
        host.close()

    # 7. Profile switch isolation + 0.8.9 archive read-only & damaged archive resilience
    pname_b = "desk-d321-arch-" + token()[:10]
    host_b, desk_b = _make_desktop(app, assets, pname_b, now, create=True)
    try:
        # Write valid 0.8.9 archive into profile B
        arch_rows = [
            [
                1,
                "01.01 10:00",
                [[1, "архивный вопрос", None, "proved", "архивный ответ", {"claims": [{"text": "proof-ok"}]}]],
            ]
        ]
        raw_arch = json.dumps(arch_rows, ensure_ascii=False).encode("utf-8")
        (host_b.profile.path / "chat-089.json").write_bytes(raw_arch)
        (host_b.profile.path / "import-089.json").write_text(
            json.dumps({"archive": hashlib.sha256(raw_arch).hexdigest()}), "utf-8"
        )
        shell_b = ProductionDesktopShell(desk_b, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
        shell_b.activate(surface=SurfaceMode.EXPANDED, page="chat")
        _pump(app)
        cp_b = shell_b.chat_page
        # No drafts leaked from profile A
        check(cp_b.input.toPlainText() == "" and not cp_b.unsent_texts and cp_b.pending is None, "profile isolation")
        # Archive is index 0, read-only, proof visible, submit blocked
        cp_b.dialogs.setCurrentIndex(0)
        _pump(app)
        check(cp_b._archived() and not cp_b.btn_send.isEnabled() and not cp_b.input.isEnabled(), "archive ro")
        check("proof-ok" in cp_b.pages[3].toPlainText(), "archive proof shown")
        cp_b.submit()
        check(cp_b.active is None and cp_b.db.execute("SELECT COUNT(*) FROM turns").fetchone()[0] == 0, "archive no write")
        check((host_b.profile.path / "chat-089.json").read_bytes() == raw_arch, "archive unchanged")

        # Damaged archive warns without blocking live chat
        cp_b.shutdown()
        (host_b.profile.path / "chat-089.json").write_bytes(b"corrupted")
        cp_b.ensure_open()
        _pump(app)
        check(cp_b.archive_warn.isVisible() and not cp_b._archived() and cp_b.btn_send.isEnabled(), "damaged archive non-blocking")
        shell_b.shutdown()
        desk_b.exit()
    finally:
        host_b.close()

    return {"pass": True}


def _test_launch_errors_and_ui_mode(app: QApplication, assets: Assets, stand: Path, td: Path) -> dict:
    """Verify ProfileBusyError (exit 2) vs PermissionError (exit 3) and UI mode persistence."""
    now = [START_CLOCK]
    pname = "desk-d321-lock-" + token()[:10]
    host, desk = _make_desktop(app, assets, pname, now, create=True)
    try:
        # 1. Busy profile raises ProfileBusyError (a subclass of PermissionError)
        try:
            Host(pname, False, platform=Windows(assets, Understanding(), {}))
        except ProfileBusyError as exc:
            check(isinstance(exc, PermissionError), "ProfileBusyError inherits PermissionError")
        else:
            raise AssertionError("Expected ProfileBusyError")

        # 2. main() exits with code 2 cleanly on busy profile
        argv_busy = ["SkynetVS", "--profile", pname, "--assets", str(assets.root), "--no-classifier"]
        buf_busy = io.StringIO()
        with (
            patch.object(sys, "argv", argv_busy),
            patch.object(sys, "stderr", buf_busy),
            patch("PySide6.QtWidgets.QApplication", return_value=app),
        ):
            try:
                skynet_main.main()
            except SystemExit as exc:
                busy_code = exc.code
            else:
                raise AssertionError("Expected SystemExit(2)")
        check(busy_code == 2 and buf_busy.getvalue() == "", f"busy rc={busy_code}")

        # 3. Controlled filesystem PermissionError -> distinct code 3, clean diagnostic, no fallback profile!
        pname_denied = "desk-d321-perm-" + token()[:10]
        before_dirs = {p.name for p in td.iterdir()}
        argv_denied = ["SkynetVS", "--profile", pname_denied, "--assets", str(assets.root), "--no-classifier"]
        buf_denied = io.StringIO()
        with (
            patch.object(sys, "argv", argv_denied),
            patch.object(sys, "stderr", buf_denied),
            patch("PySide6.QtWidgets.QApplication", return_value=app),
            patch.object(skynet_main, "Host", side_effect=PermissionError(13, "Access denied", "secret-path")),
        ):
            try:
                skynet_main.main()
            except SystemExit as exc:
                denied_code = exc.code
            else:
                raise AssertionError("Expected SystemExit(3)")
        diag = buf_denied.getvalue()
        after_dirs = {p.name for p in td.iterdir()}
        check(denied_code == 3, f"denied rc={denied_code}")
        check(pname_denied in diag and "отказано в доступе" in diag and "secret-path" not in diag, f"diag={diag!r}")
        check(after_dirs == before_dirs, "no fallback profile created")

        # 3b. Real OS PermissionError on read-only owner.lock (no mock on Host!) -> distinct exit 3, no reset
        pname_ro = "desk-d321-ro-" + token()[:10]
        h_ro = Host(pname_ro, True, platform=Windows(assets, Understanding(), {}))
        ro_dir = h_ro.profile.path
        h_ro.close()
        lock_file = ro_dir / "owner.lock"
        os.chmod(lock_file, stat.S_IREAD)
        try:
            argv_ro = ["SkynetVS", "--profile", pname_ro, "--assets", str(assets.root), "--no-classifier"]
            buf_ro = io.StringIO()
            with (
                patch.object(sys, "argv", argv_ro),
                patch.object(sys, "stderr", buf_ro),
                patch("PySide6.QtWidgets.QApplication", return_value=app),
            ):
                try:
                    skynet_main.main()
                except SystemExit as exc:
                    ro_code = exc.code
                else:
                    raise AssertionError("Expected SystemExit(3) on read-only owner.lock")
            check(ro_code == 3 and pname_ro in buf_ro.getvalue() and "отказано в доступе" in buf_ro.getvalue(), f"ro rc={ro_code}")
            check((ro_dir / "ready").read_bytes() == b"SV-LAB-1", "profile not auto-reset")
        finally:
            os.chmod(lock_file, stat.S_IWRITE | stat.S_IREAD)

        # 4. Manual UI switch does NOT save settings or recording; explicit save persists ui_mode without --ui!
        desk.open_modern_ui(orb_backend="cpu", animated=False)
        shell = desk.modern_shell
        check(shell is not None, "modern opened")
        shell.open_expanded("capture")
        shell.windows_page.chk_capture.setChecked(True)
        shell.open_expanded("settings")
        shell.settings_page._controls["speed"].setValue(119)
        shell.settings_page._controls["ui_mode"].setCurrentIndex(
            shell.settings_page._controls["ui_mode"].findData("modern")
        )
        # Switch manually to Classic WITHOUT clicking Save!
        desk.open_classic_ui()
        _pump(app)
        cfg_path = host.profile.path / "settings.json"
        check(not cfg_path.exists() and not desk.options["capture"] and desk.options["speed"] == 100, "switch no auto-save")

        # Switch back to Modern and explicitly save ui_mode=modern
        desk.open_modern_ui(orb_backend="cpu", animated=False)
        shell = desk.modern_shell
        shell.open_expanded("settings")
        shell.settings_page._controls["ui_mode"].setCurrentIndex(
            shell.settings_page._controls["ui_mode"].findData("modern")
        )
        _click(app, shell.settings_page.btn_save)
        disk = json.loads(cfg_path.read_bytes())
        check(disk["ui_mode"] == "modern" and disk["capture"] is False, "explicit save persisted ui_mode")
        desk.exit()
    finally:
        host.close()

    # Reopen WITHOUT --ui -> verify main() chooses modern from settings.json, and fallback works on failure!
    launched_ui: list[str] = []
    argv_auto = ["SkynetVS", "--profile", pname, "--assets", str(assets.root), "--no-classifier"]
    with (
        patch.object(sys, "argv", argv_auto),
        patch("PySide6.QtWidgets.QApplication", return_value=app),
        patch.object(app, "exec", return_value=0),
        patch.object(Desktop, "open_modern_ui", lambda self: (launched_ui.append("modern"), True)[1]),
        patch.object(Desktop, "show", lambda self: launched_ui.append("classic")),
    ):
        skynet_main.main()
    check(launched_ui == ["modern"], f"auto ui_mode={launched_ui}")

    # Modern init failure -> working Classic in same profile
    host2, desk2 = _make_desktop(app, assets, pname, now, create=False)
    try:
        with patch("skynet.ui.desktop_shell.ProductionDesktopShell", side_effect=RuntimeError("modern_init_fail")):
            ok = desk2.open_modern_ui(orb_backend="cpu", animated=False)
            check(ok is False and not desk2.modern_active and desk2.isVisible() and not host2.closed, "classic fallback")
            desk2.send("привет")
            check("Здравствуйте" in desk2.log.toPlainText(), "classic functional after fallback")
        desk2.exit()
    finally:
        host2.close()

    return {"pass": True, "busy_rc": busy_code, "denied_rc": denied_code, "auto_ui": launched_ui[0]}


def _test_i06_both_window_sizes(app: QApplication, assets: Assets) -> dict:
    """Verify exact I06 scenario in Expanded (1280x720) and Compact (1280x552), plus decline/expiry/unsupported."""
    outcomes = {}
    for label, surface, rect in [
        ("expanded_1280x720", SurfaceMode.EXPANDED, QRect(0, 0, 1280, 720)),
        ("compact_1280x552", SurfaceMode.COMPACT, QRect(0, 0, 1280, 552)),
    ]:
        now = [START_CLOCK]
        pname = f"desk-d321-i06-{label[:3]}-" + token()[:8]
        host, desk = _make_desktop(app, assets, pname, now, create=True)
        try:
            shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=rect)
            shell.activate(surface=surface, page="commands")
            if surface == SurfaceMode.COMPACT:
                shell.open_compact_card()
            _pump(app)
            view = shell.expanded if surface == SurfaceMode.EXPANDED else shell.compact

            # 1. Exact prompt: "напомни завтра в 10 проверить сборку"
            _enter(app, view.cmd_input, "напомни завтра в 10 проверить сборку")
            d1 = shell.state.pending_decision
            check(d1 is not None and d1.skill == "CREATE_REMINDER" and d1.version == 1, f"{label} d1")
            old_card_id = shell.state.card_id()
            old_nonce = d1.nonce
            until_0 = d1.until
            check(len(_reminder_rows(host)) == 0, f"{label} 0 before edit")

            # 2. Unsupported weekday edit "на пятницу в 11" must NOT be accepted or create rows
            now[0] = START_CLOCK + 3
            _enter(app, view.cmd_input, "на пятницу в 11")
            check(shell.state.pending_decision is d1 and len(_reminder_rows(host)) == 0, f"{label} friday unsupported")
            shell.set_draft("")

            # 3. Supported edit "послезавтра в 11:00" via normal input field before 15s
            now[0] = START_CLOCK + 6
            _enter(app, view.cmd_input, "послезавтра в 11:00")
            d2 = shell.state.pending_decision
            check(d2 is not None and d2.version == 2 and d2.nonce != old_nonce and d2.until == until_0, f"{label} d2")
            check("18.12.2026 11:00" in d2.target_full and len(_reminder_rows(host)) == 0, f"{label} target updated")

            # 4. Old approve button / old card_id / old nonce MUST be invalid!
            shell.approve_decision(old_card_id)
            check(shell.state.pending_decision is d2 and len(_reminder_rows(host)) == 0, f"{label} old card_id rejected")
            check(host.confirm(old_nonce)["status"] == "DENIED" and len(_reminder_rows(host)) == 0, f"{label} old nonce rejected")

            # 5. Explicit approval -> 1 row at exact date/time
            now[0] = START_CLOCK + 10
            if surface == SurfaceMode.COMPACT and not view.btn_approve.isEnabled():
                _click(app, view.btn_full_decision)
                _click(app, shell.expanded.btn_approve)
            else:
                _click(app, view.btn_approve)
            check(shell.state.pending_decision is None, f"{label} approved")
            rows = _reminder_rows(host)
            want_ts = int(datetime(2026, 12, 18, 11, 0, tzinfo=ZONE).timestamp())
            check(len(rows) == 1 and rows[0]["deadline"] == want_ts and rows[0]["body"] == "проверить сборку", f"{label} row")

            # 6. Decline branch -> 0 new rows
            if surface == SurfaceMode.COMPACT:
                shell.open_compact_card()
            now[0] = START_CLOCK + 20
            _enter(app, view.cmd_input, "напомни завтра в 10 проверить отмену")
            check(shell.state.has_active_decision(), f"{label} decline setup")
            _click(app, view.btn_reject)
            check(shell.state.pending_decision is None and len(_reminder_rows(host)) == 1, f"{label} decline 0 extra")

            # 7. Expiry branch (>= 15s) -> 0 new rows, auto-clears without click
            now[0] = START_CLOCK + 30
            _enter(app, view.cmd_input, "напомни завтра в 10 проверить просрочку")
            check(shell.state.has_active_decision(), f"{label} expiry setup")
            now[0] = START_CLOCK + 45
            shell.poll_voice(force=True)
            check(shell.state.pending_decision is None and len(_reminder_rows(host)) == 1, f"{label} expiry 0 extra")

            shell.shutdown()
            desk.exit()
        finally:
            host.close()

        # Reopen profile and verify exact persisted row!
        host2, desk2 = _make_desktop(app, assets, pname, [START_CLOCK + 60], create=False)
        try:
            rows2 = _reminder_rows(host2)
            check(len(rows2) == 1 and rows2[0]["deadline"] == want_ts and rows2[0]["body"] == "проверить сборку", f"{label} reopen")
            desk2.exit()
        finally:
            host2.close()
        outcomes[label] = {"pass": True, "deadline": want_ts, "rows_after_reopen": 1}

    return {"pass": True, "surfaces": outcomes}


def _test_f05_review_regressions(app: QApplication, assets: Assets, td: Path) -> dict:
    """Permanent regressions for F05.1 (new dialog while busy), F05.2 (repeated inactive shutdown),
    and F05.3 (malformed responses & damaged historical SQLite rows).
    """
    child_code = (
        "import json, sys, time\n"
        "r = json.load(sys.stdin)\n"
        "q, rep = r['question'], r['reply']\n"
        "if q.startswith('hold-') or rep == 'hold-reply':\n"
        "    time.sleep(20)\n"
        "state = 'missing' if q == 'clarify' and rep is None else 'unsupported'\n"
        "reading = dict(r, state=state, prompt='Уточните?')\n"
        "proof = {}\n"
        "if q == 'no_reply': reading.pop('reply')\n"
        "if q == 'proof_null': proof = None\n"
        "if q == 'bad_cert': proof = {'certificate': 'bad'}\n"
        "if q == 'public_null': proof = {'certificate': {'public': None}}\n"
        "if q == 'fact_null': proof = {'certificate': {'public': {'application_fact': None}}}\n"
        "if q == 'proved_ok':\n"
        "    reading['state'] = 'unique'\n"
        "    proof = {'state': 'proved', 'certificate': {'public': {'application_fact': {'text': 'ok-1'}, 'claims': []}}}\n"
        "print(json.dumps(dict(mode='independent', reading=reading, proof=proof), ensure_ascii=False))\n"
    )

    class ChildProc(QProcess):
        def start(self, program, args):
            super().start(sys.executable, ["-I", "-S", "-B", "-X", "utf8", "-c", child_code])

    def wait_until(pred, timeout=8.0):
        dl = time.monotonic() + timeout
        while not pred() and time.monotonic() < dl:
            app.processEvents()
            time.sleep(0.005)
        check(pred(), "timeout waiting for synthetic worker")

    now = [START_CLOCK]
    pname = "desk-d321-f05r-" + token()[:8]
    host, desk = _make_desktop(app, assets, pname, now, create=True)
    try:
        with patch.object(skynet_chat, "QProcess", ChildProc):
            # F05.1: Both Modern and Classic — busy request + fresh text + New Dialog -> return -> swap -> explicit resend!
            for mode in ("modern", "classic"):
                for kind in ("question", "clarify"):
                    if mode == "modern":
                        check(desk.open_modern_ui(orb_backend="cpu", animated=False), "f05.1 modern")
                        desk.modern_shell.open_expanded("chat")
                        view = desk.modern_shell.chat_page
                    else:
                        desk.open_classic_ui()
                        desk.open_chat()
                        view = desk.chat
                    view.new_dialog()
                    old_id = view.dialogs.currentData()
                    if kind == "clarify":
                        view.input.setPlainText("clarify")
                        view.submit()
                        wait_until(lambda: view.active is None)
                        check(view.pending == "clarify", f"{mode} {kind} setup")
                    sent_text = "hold-reply" if kind == "clarify" else "hold-question"
                    view.input.setPlainText(sent_text)
                    view.submit()
                    check(view.active is not None, f"{mode} {kind} started")
                    proc = view.active[0]
                    wait_until(lambda: proc.state() == QProcess.Running)
                    view.input.setPlainText("fresh-B")
                    btn_new = next(b for b in view.findChildren(QPushButton) if b.text() == "Новый диалог")
                    _click(app, btn_new)
                    check(view.dialogs.currentData() != old_id, f"{mode} {kind} moved to new")
                    check(not view.input.toPlainText() and not view.unsent_texts and view.pending is None, f"{mode} {kind} new empty")
                    view.dialogs.setCurrentIndex(view.dialogs.findData(old_id))
                    _pump(app)
                    rows_before = view.db.execute("SELECT COUNT(*) FROM turns WHERE dialog=?", (old_id,)).fetchone()[0]
                    check(rows_before == int(kind == "clarify"), f"{mode} {kind} 0 aborted rows")
                    check(view.input.toPlainText() == "fresh-B" and view.unsent_texts == (sent_text,), f"{mode} {kind} both kept")
                    check(view.pending == ("clarify" if kind == "clarify" else None), f"{mode} {kind} pending kept")
                    # Swap & perform ONE explicit resend (change text from hold-* to non-blocking so worker replies)
                    view.swap_unsent_draft()
                    check(view.input.toPlainText() == sent_text and view.unsent_texts == ("fresh-B",), f"{mode} {kind} swapped")
                    retry_text = "retry-reply" if kind == "clarify" else "retry-question"
                    view.input.setPlainText(retry_text)
                    view.submit()
                    wait_until(lambda: view.active is None)
                    rows_after = view.db.execute("SELECT COUNT(*) FROM turns WHERE dialog=?", (old_id,)).fetchone()[0]
                    check(rows_after == rows_before + 1 and view.unsent_texts == ("fresh-B",), f"{mode} {kind} single resend")
                    check(view.pending is None and view.input.toPlainText() == "", f"{mode} {kind} cleared after resend")

            # F05.2: Repeated shutdown of inactive Modern chat page across edit / clear / send & multiple cycles
            check(desk.open_modern_ui(orb_backend="cpu", animated=False), "f05.2 open modern")
            desk.modern_shell.open_expanded("chat")
            cp = desk.modern_shell.chat_page
            cp.new_dialog()
            cp.input.setPlainText("draft-A")
            desk.open_classic_ui()
            desk.open_chat()
            check(desk.chat.input.toPlainText() == "draft-A", "f05.2 initial handoff")
            for cycle_action in ("edit", "clear", "send"):
                if cycle_action == "edit":
                    desk.chat.input.setPlainText("draft-B")
                    expect = "draft-B"
                elif cycle_action == "clear":
                    desk.chat.input.clear()
                    expect = ""
                else:
                    desk.chat.input.setPlainText("send-C")
                    desk.chat.submit()
                    wait_until(lambda: desk.chat.active is None)
                    expect = ""
                # Two consecutive roundtrips through Modern commands page (NEVER opening Modern chat!)
                # Flush DeferredDelete so replaced 3.1 placeholder widgets are C++-deleted before re-activating Modern.
                app.sendPostedEvents(None, QEvent.DeferredDelete)
                _pump(app)
                for _ in range(2):
                    check(desk.open_modern_ui(orb_backend="cpu", animated=False), "f05.2 return modern")
                    check(cp.db is None, "f05.2 modern chat stays closed")
                    desk.open_classic_ui()
                    desk.open_chat()
                    _pump(app)
                check(desk.chat.input.toPlainText() == expect, f"f05.2 {cycle_action} got={desk.chat.input.toPlainText()!r}")

            # F05.3: Malformed new responses & damaged historical SQLite rows in both Modern and Classic
            for mode in ("modern", "classic"):
                if mode == "modern":
                    check(desk.open_modern_ui(orb_backend="cpu", animated=False), "f05.3 modern")
                    desk.modern_shell.open_expanded("chat")
                    view = desk.modern_shell.chat_page
                else:
                    desk.open_classic_ui()
                    desk.open_chat()
                    view = desk.chat
                view.new_dialog()
                did = view.dialogs.currentData()
                # First save a valid proved row so details tabs have non-empty proof
                view.input.setPlainText("proved_ok")
                view.submit()
                wait_until(lambda: view.active is None)
                check("ok-1" in view.pages[3].toPlainText(), f"{mode} valid proof shown")
                # Now send malformed variants -> 0 new rows, draft preserved, 0 Qt exceptions
                errs: list[str] = []
                with patch.object(sys, "excepthook", lambda t, v, tb: errs.append(t.__name__)):
                    for bad in ("no_reply", "proof_null", "bad_cert", "public_null", "fact_null"):
                        view.input.setPlainText(bad)
                        view.submit()
                        wait_until(lambda: view.active is None)
                        cnt = view.db.execute("SELECT COUNT(*) FROM turns WHERE dialog=?", (did,)).fetchone()[0]
                        check(cnt == 1 and view.input.toPlainText() == bad and not view.unsent_texts, f"{mode} {bad}")
                    # Insert a second row, corrupt its diagnostic on disk, select it -> local notice + cleared tabs 1..3
                    view.input.setPlainText("second_valid")
                    view.submit()
                    wait_until(lambda: view.active is None)
                    bad_row_id = view.db.execute("SELECT MAX(id) FROM turns WHERE dialog=?", (did,)).fetchone()[0]
                    corrupted_raw = '{"reading": {}, "proof": null}'
                    with view.db:
                        view.db.execute("UPDATE turns SET diagnostic=? WHERE id=?", (corrupted_raw, bad_row_id))
                    view.messages.setCurrentRow(0)
                    _pump(app)
                    check("ok-1" in view.pages[3].toPlainText(), f"{mode} good row still readable")
                    view.messages.setCurrentRow(1)
                    _pump(app)
                    check("повреждены" in view.pages[0].toPlainText(), f"{mode} damaged notice")
                    check(all(p.toPlainText() == "—" for p in view.pages[1:]), f"{mode} old proof cleared")
                    check(
                        view.db.execute("SELECT diagnostic FROM turns WHERE id=?", (bad_row_id,)).fetchone()[0]
                        == corrupted_raw,
                        f"{mode} disk row untouched",
                    )
                check(not errs, f"{mode} qt errors: {errs}")
    finally:
        desk.exit()
        _pump(app)
        host.close()
    return {"pass": True}


def run_suite(stand: Path, assets_dir: Path | None = None) -> dict:
    app = QApplication.instance() or QApplication([])
    assets = Assets((assets_dir or (stand / "assets")).resolve(strict=True))
    results: dict[str, dict] = {}
    with (
        tempfile.TemporaryDirectory(prefix="d321-check-", dir=stand) as td_str,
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
        results["f05_core_drafts_and_edges"] = _test_core_drafts_and_edge_cases(app, assets, td)
        results["f05_review_regressions"] = _test_f05_review_regressions(app, assets, td)
        results["launch_errors_and_ui_mode"] = _test_launch_errors_and_ui_mode(app, assets, stand, td)
        results["i06_both_window_sizes"] = _test_i06_both_window_sizes(app, assets)
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
    return results


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("stand", type=Path)
    parser.add_argument("--assets", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    res = run_suite(args.stand.resolve(strict=True), args.assets)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(res, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    assert all(v.get("pass") for v in res.values())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
