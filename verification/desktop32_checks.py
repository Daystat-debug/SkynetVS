"""Production Desktop 3.2 & I06 integration checks on real Host/Console/Desktop/ProductionDesktopShell.

Runs strictly inside an isolated temporary profile directory on D:/SkynetVS-Lab.
Zero changes to owner data, real devices, or production installation.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QProcess, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from skynet import profile as skynet_profile
from skynet.assets import Assets
from skynet.clockwork import Reader as TimerReader
from skynet.desk import Desktop, settings
from skynet.examples import Example
from skynet.host import Host
from skynet.indication import Core, Mic, VoiceState
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check, token
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.state import BehaviorMode, SurfaceMode

ZONE = timezone(timedelta(hours=3))
START_CLOCK = int(datetime(2026, 12, 16, 14, 0, tzinfo=ZONE).timestamp())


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


def run_suite(stand: Path) -> dict:
    app = QApplication.instance() or QApplication([])
    assets = Assets(stand / "assets")
    results: dict[str, dict] = {}

    with (
        tempfile.TemporaryDirectory(prefix="d32-check-", dir=stand) as td,
        patch.object(skynet_profile, "LAB", Path(td)),
        patch("skynet.desk.input_devices", lambda: []),
        patch("skynet.ui.pages.input_devices", lambda: []),
        patch("skynet.win32.foreground", lambda: ()),
        patch("skynet.win32.windows", lambda: []),
        patch("skynet.output.snapshot", Mock(side_effect=OSError)),
        patch("skynet.ui.pages.audio_output.snapshot", Mock(side_effect=OSError)),
        patch("skynet.win32.volume", Mock(side_effect=OSError)),
    ):
        # 1. Production I06 calendar reminder revision across surfaces + 14s accept + restart durability
        now = [START_CLOCK]
        pname = "desk-d32-i06-" + token()[:12]
        host, desk = _make_desktop(app, assets, pname, now, create=True)
        with closing(host):
            shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
            shell.activate(surface=SurfaceMode.EXPANDED, page="commands")
            _pump(app)

            _enter(app, shell.expanded.cmd_input, "Напомни завтра в девять утра позвонить Сергею")
            assert shell.state.has_active_decision()
            d1 = shell.state.pending_decision
            assert d1 is not None and d1.skill == "CREATE_REMINDER" and d1.version == 1
            assert d1.literal == "позвонить Сергею"
            until_0 = d1.until
            assert len(_reminder_rows(host)) == 0

            # Edit hour in expanded window
            now[0] = START_CLOCK + 4
            _enter(app, shell.expanded.cmd_input, "Нет, давай в десять")
            d2 = shell.state.pending_decision
            assert d2 is not None and d2.version == 2 and d2.nonce != d1.nonce and d2.until == until_0
            assert "10:00" in d2.target_full and len(_reminder_rows(host)) == 0

            # Unclear edit keeps draft & blocks stale approval
            now[0] = START_CLOCK + 7
            _enter(app, shell.expanded.cmd_input, "может быть вечером или утром")
            assert shell.state.pending_decision is d2
            assert shell.state.draft_text == "может быть вечером или утром"
            _click(app, shell.expanded.btn_approve)
            assert shell.state.pending_decision is d2 and len(_reminder_rows(host)) == 0

            # Clear draft, switch to compact, edit day to after-tomorrow, approve at second 14
            shell.set_draft("")
            shell.return_to_compact(collapse_to_orb=False)
            _pump(app)
            now[0] = START_CLOCK + 10
            _enter(app, shell.compact.cmd_input, "И лучше послезавтра")
            d3 = shell.state.pending_decision
            assert d3 is not None and d3.version == 3 and d3.until == until_0
            assert "18.12.2026 10:00" in d3.target_full and len(_reminder_rows(host)) == 0

            now[0] = START_CLOCK + 14
            if not shell.compact.btn_approve.isEnabled():
                _click(app, shell.compact.btn_full_decision)
                _click(app, shell.expanded.btn_approve)
            else:
                _click(app, shell.compact.btn_approve)
            assert shell.state.pending_decision is None
            rows_now = _reminder_rows(host)
            assert len(rows_now) == 1
            expected_ts = int(datetime(2026, 12, 18, 10, 0, tzinfo=ZONE).timestamp())
            assert rows_now[0]["deadline"] == expected_ts and rows_now[0]["body"] == "позвонить сергею"

            # Verify 15s expiry & idle auto-clear without click + cancel + task switch (0 extra rows)
            shell.open_expanded("commands")
            _pump(app)
            now[0] = START_CLOCK + 20
            _enter(app, shell.expanded.cmd_input, "Напомни завтра в 11:00 купить молоко")
            assert shell.state.has_active_decision()
            now[0] = START_CLOCK + 35  # exact 15s deadline -> expires
            shell.poll_voice(force=True)
            assert shell.state.pending_decision is None
            # Next command succeeds immediately without clicking old expired card!
            _enter(app, shell.expanded.cmd_input, "Напомни завтра в 12:00 закрыть отчёт")
            assert shell.state.has_active_decision()
            # Task switch cancels reminder and preserves draft WITHOUT starting timer!
            _enter(app, shell.expanded.cmd_input, "Поставь таймер на 5 минут")
            assert shell.state.pending_decision is None
            assert shell.state.draft_text == "Поставь таймер на 5 минут"
            assert not TimerReader(host.profile).read().active(now[0])
            assert len(_reminder_rows(host)) == 1

            # Concurrent edit vs approve race on production Host (at-most-once!)
            shell.set_draft("")
            now[0] = START_CLOCK + 40
            _enter(app, shell.expanded.cmd_input, "Напомни завтра в 15:00 проверить почту")
            d_race = shell.state.pending_decision
            assert d_race is not None and d_race.version == 1
            cap = host.capture_edit(d_race.nonce, d_race.version, "Нет, в 16:00")
            assert cap["status"] == "CAPTURED"
            race_out: dict[str, str] = {}
            barrier = threading.Barrier(2)

            def t_edit():
                barrier.wait()
                race_out["edit"] = host.apply_edit(cap["ticket"])["status"]

            def t_approve():
                barrier.wait()
                race_out["approve"] = host.confirm(d_race.nonce)["status"]

            th1, th2 = threading.Thread(target=t_edit), threading.Thread(target=t_approve)
            th1.start()
            th2.start()
            th1.join(timeout=5)
            th2.join(timeout=5)
            assert race_out in (
                {"edit": "ASK", "approve": "DENIED"},
                {"edit": "DENIED", "approve": "SUCCEEDED"},
            ), f"Unexpected race outcome: {race_out}"
            if race_out["edit"] == "ASK":
                host.cancel()
            else:
                # Cancel the second reminder cleanly to test exact count
                assert len(_reminder_rows(host)) == 2
            expected_after_race = 2 if race_out["approve"] == "SUCCEEDED" else 1

            shell.shutdown()
            desk.exit()

        # Reopen profile and confirm persistence!
        host2, desk2 = _make_desktop(app, assets, pname, [START_CLOCK + 60], create=False)
        with closing(host2):
            reopened = _reminder_rows(host2)
            assert len(reopened) == expected_after_race
            assert any(r["deadline"] == expected_ts and r["body"] == "позвонить сергею" for r in reopened)
            desk2.exit()
        results["i06_production_and_restart"] = {
            "pass": True,
            "persisted_rows": len(reopened),
            "race_outcome": race_out,
        }

        # 2. Reminders & Timer page (real timer, expired alert, explicit mark_read, Host removal)
        now = [START_CLOCK]
        pname2 = "desk-d32-rem-" + token()[:12]
        host, desk = _make_desktop(app, assets, pname2, now, create=True)
        with closing(host):
            shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
            shell.activate(surface=SurfaceMode.EXPANDED, page="commands")
            _enter(app, shell.expanded.cmd_input, "поставь таймер на 7 секунд")
            assert TimerReader(host.profile).read().active(now[0])
            # Advance past 7 seconds -> expired unread timer alert blocks new timer
            now[0] = START_CLOCK + 10
            _enter(app, shell.expanded.cmd_input, "поставь таймер на 5 секунд")
            assert "прочитан" in shell.state.last_result_text.lower()
            # Open Reminders page: unread timer alert is visible and NOT auto-read
            shell.open_expanded("reminders")
            _pump(app)
            assert shell.reminders_page.list_widget.count() == 1
            assert shell.state.unread_count == 1
            shell.reminders_page.list_widget.setCurrentRow(0)
            _click(app, shell.reminders_page.btn_mark_read)
            assert shell.state.unread_count == 0
            # Now a new timer can start cleanly!
            shell.open_expanded("commands")
            _enter(app, shell.expanded.cmd_input, "поставь таймер на 5 секунд")
            assert TimerReader(host.profile).read().active(now[0])
            # Create a reminder and remove it from RemindersPage via Host confirmation
            _enter(app, shell.expanded.cmd_input, "Напомни завтра в 10:00 купить кофе")
            _click(app, shell.expanded.btn_approve)
            assert len(_reminder_rows(host)) == 1
            shell.open_expanded("reminders")
            _pump(app)
            # Select the reminder row (not timer)
            rem_idx = next(
                i
                for i in range(shell.reminders_page.list_widget.count())
                if not shell.reminders_page.list_widget.item(i).data(Qt.UserRole).timer
            )
            shell.reminders_page.list_widget.setCurrentRow(rem_idx)
            _click(app, shell.reminders_page.btn_remove)
            assert shell.state.has_active_decision() and shell.state.pending_decision.skill == "CANCEL_REMINDER"
            _click(app, shell.expanded.btn_approve)
            assert len(_reminder_rows(host)) == 0
            shell.shutdown()
            desk.exit()
        results["reminders_and_timer_page"] = {"pass": True}

        # 3. Core Chat page (per-dialog drafts, failed send keeps draft, zero Host command execution)
        now = [START_CLOCK]
        pname3 = "desk-d32-chat-" + token()[:12]
        host, desk = _make_desktop(app, assets, pname3, now, create=True)
        with closing(host):
            shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
            shell.activate(surface=SurfaceMode.EXPANDED, page="chat")
            _pump(app)
            cp = shell.chat_page
            cp.input.setPlainText("черновик-1")
            cp.new_dialog()
            assert cp.input.toPlainText() == ""
            cp.input.setPlainText("черновик-2")
            # Switch back to dialog 0 -> draft-1 restored
            cp.dialogs.setCurrentIndex(0)
            _pump(app)
            assert cp.input.toPlainText() == "черновик-1"
            # Switch page away and back -> draft still intact
            shell.open_expanded("commands")
            shell.open_expanded("chat")
            assert cp.input.toPlainText() == "черновик-1"
            # Failed send preserves draft and writes 0 turns
            with patch.object(QProcess, "start"):
                cp.submit()
                cp.active[0].errorOccurred.emit(QProcess.FailedToStart)
                _pump(app)
                assert cp.input.toPlainText() == "черновик-1"
                assert cp.db.execute("SELECT COUNT(*) FROM turns").fetchone()[0] == 0
                # Successful Core reply that looks like a command NEVER executes on Host
                cp.input.setPlainText("поставь таймер на 5 минут")
                cp.submit()
                worker = cp.active[0]
                reply = {
                    "mode": "independent",
                    "reading": {"question": "поставь таймер на 5 минут", "reply": None, "state": "unsupported"},
                    "proof": {},
                }
                with patch.object(worker, "readAllStandardOutput", return_value=json.dumps(reply).encode()):
                    worker.finished.emit(0, QProcess.NormalExit)
                _pump(app)
                assert cp.db.execute("SELECT COUNT(*) FROM turns").fetchone()[0] == 1
                assert not TimerReader(host.profile).read().active(now[0])
            shell.shutdown()
            desk.exit()
        results["core_chat_page"] = {"pass": True}

        # 4. Learning page (short alias, personal phrase, examples queue, revocation, zero weight writes)
        now = [START_CLOCK]
        pname4 = "desk-d32-learn-" + token()[:12]
        host, desk = _make_desktop(app, assets, pname4, now, create=True)
        with closing(host):
            shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
            shell.activate(surface=SurfaceMode.EXPANDED, page="learning")
            lp = shell.learning_page
            # Editing phrase text preserves selected meaning in meaning_combo
            lp.phrase_input.setText("солнечного утра")
            idx_greet = lp.meaning_combo.findData("GREET")
            lp.meaning_combo.setCurrentIndex(idx_greet)
            lp.phrase_input.setText("доброго солнечного утра")
            assert lp.meaning_combo.currentData() == "GREET"
            # Bind phrase -> Host confirmation -> LEARNED -> recall
            lp.meaning_combo.setCurrentIndex(idx_greet)
            _click(app, lp.btn_bind_phrase)
            assert shell.state.has_active_decision() and shell.state.pending_decision.code == "learn"
            _click(app, shell.expanded.btn_approve)
            assert len(host.memory.records()) == 1
            recalled = desk.client.invoke("text", "доброго солнечного утра")
            assert recalled["status"] == "ANSWER" and recalled["skill"] == "GREET"
            # Queue an example directly in storage and activate/withdraw via LearningPage
            ex = Example(token(), "home", "прекрасного утра", "GREET", "voice")
            host.memory.examples.add(ex, token(), now[0])
            shell.open_expanded("learning")
            _pump(app)
            assert lp.queue_list.count() == 1
            lp.queue_list.setCurrentRow(0)
            _click(app, lp.btn_withdraw_example)
            assert shell.state.has_active_decision() and shell.state.pending_decision.code == "withdraw_example"
            _click(app, shell.expanded.btn_approve)
            assert len(host.memory.examples.rows("home")) == 0
            shell.shutdown()
            desk.exit()
        results["learning_page"] = {"pass": True}

        # 5. Settings & Windows/Recording isolation (F06/R39/R40) + reload persistence
        now = [START_CLOCK]
        pname5 = "desk-d32-cfg-" + token()[:12]
        host, desk = _make_desktop(app, assets, pname5, now, create=True)
        with closing(host):
            shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
            shell.activate(surface=SurfaceMode.EXPANDED, page="capture")
            wp = shell.windows_page
            sp = shell.settings_page
            # Check capture checkbox WITHOUT clicking Apply -> must NOT be active!
            wp.chk_capture.setChecked(True)
            assert not desk.options["capture"]
            # Switch to Settings, change speed & ui_mode, save -> capture MUST stay False!
            shell.open_expanded("settings")
            sp._controls["speed"].setValue(108)
            sp._controls["ui_mode"].setCurrentIndex(sp._controls["ui_mode"].findData("modern"))
            assert sp.dirty_badge.isVisible()
            # Verify R40: header mic warning survives settings save
            desk.uncertain_input = True
            shell.poll_voice(force=True)
            assert shell.expanded.warning_banner.isVisible()
            _click(app, sp.btn_save)
            assert not sp.dirty_badge.isVisible()
            assert desk.options["speed"] == 108 and desk.options["ui_mode"] == "modern"
            assert not desk.options["capture"]
            assert shell.expanded.warning_banner.isVisible()
            # R39: failed os.replace preserves previous settings.json & leaves no temp file
            before_bytes = (host.profile.path / "settings.json").read_bytes()
            sp._controls["speed"].setValue(130)
            with patch("skynet.desk.os.replace", side_effect=OSError("disk_full")):
                _click(app, sp.btn_save)
            assert (host.profile.path / "settings.json").read_bytes() == before_bytes
            assert desk.options["speed"] == 108
            assert "Ошибка сохранения" in sp.settings_feedback.text()
            assert not list(host.profile.path.glob("*.tmp"))
            # Applying recording settings activates capture in session (not on disk) without applying speed=130
            shell.open_expanded("capture")
            _click(app, wp.btn_apply_recording)
            assert desk.options["capture"] is True
            assert desk.options["speed"] == 108
            disk_cfg = json.loads((host.profile.path / "settings.json").read_bytes())
            assert disk_cfg["speed"] == 108 and disk_cfg["ui_mode"] == "modern" and disk_cfg["capture"] is False
            # Unchecking capture revokes immediately
            wp.chk_capture.setChecked(False)
            assert desk.options["capture"] is False
            shell.shutdown()
            desk.exit()

        # Reopen profile: speed=108, ui_mode=modern persisted; session options reset to False!
        host3, desk3 = _make_desktop(app, assets, pname5, [START_CLOCK + 10], create=False)
        with closing(host3):
            assert desk3.options["speed"] == 108 and desk3.options["ui_mode"] == "modern"
            assert not desk3.options["capture"] and not desk3.options["network"]
            desk3.exit()
        results["settings_and_recording_isolation"] = {"pass": True}

        # 6. Classic <-> Modern switching, Diagnostics, hidden orb stop, fallback on init failure
        now = [START_CLOCK]
        pname6 = "desk-d32-life-" + token()[:12]
        host, desk = _make_desktop(app, assets, pname6, now, create=True)
        with closing(host):
            # Simulate init failure -> must fall back safely to Classic without crash!
            with patch("skynet.ui.desktop_shell.ProductionDesktopShell", side_effect=RuntimeError("gpu_boom")):
                ok = desk.open_modern_ui(orb_backend="cpu", animated=False)
                assert ok is False and desk.modern_active is False and desk.isVisible()
            # Normal open -> switch to Diagnostics -> switch back to Classic -> switch back to Modern
            assert desk.open_modern_ui(orb_backend="cpu", animated=False) is True
            assert desk.modern_active is True and not desk.isVisible()
            shell = desk.modern_shell
            assert shell is not None
            shell.open_expanded("diagnostics")
            _pump(app)
            diag_txt = shell.diagnostics_page.version_label.text()
            assert ("0.9." in diag_txt or "RC 3.2" in diag_txt) and pname6 in diag_txt
            # Switch back to Classic -> orb timer stopped, surfaces hidden, same Host still open!
            desk.open_classic_ui()
            _pump(app)
            assert not desk.modern_active and desk.isVisible()
            assert not shell.expanded.isVisible() and not shell.compact.isVisible()
            assert not shell.orb.timer.isActive() and not host.closed
            # Switch back to Modern -> same single Host & Orb reused!
            orb_id = id(shell.orb)
            assert desk.open_modern_ui(orb_backend="cpu", animated=False) is True
            assert id(desk.modern_shell.orb) == orb_id
            # Exit cleanly closes everything
            desk.exit()
            _pump(app)
            assert desk.exiting and desk.modern_shell is None
        results["lifecycle_switch_and_fallback"] = {"pass": True}

    return results


def capture_screenshots(stand: Path, out_dir: Path) -> list[str]:
    """Capture real Windows QPA screenshots of Desktop 3.2 pages and compact view (readable Cyrillic)."""
    app = QApplication.instance() or QApplication([])
    assets = Assets(stand / "assets")
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []

    with (
        tempfile.TemporaryDirectory(prefix="d32-shots-", dir=stand) as td,
        patch.object(skynet_profile, "LAB", Path(td)),
        patch("skynet.desk.input_devices", lambda: []),
        patch("skynet.ui.pages.input_devices", lambda: []),
        patch("skynet.win32.foreground", lambda: ()),
        patch("skynet.win32.windows", lambda: []),
        patch("skynet.output.snapshot", Mock(side_effect=OSError)),
        patch("skynet.ui.pages.audio_output.snapshot", Mock(side_effect=OSError)),
        patch("skynet.win32.volume", Mock(side_effect=OSError)),
    ):
        now = [START_CLOCK]
        host, desk = _make_desktop(app, assets, "desk-d32-shots-" + token()[:10], now, create=True)
        with closing(host):
            shell = ProductionDesktopShell(desk, orb_backend="auto", animated=False, workarea=QRect(0, 0, 1280, 720))
            shell.activate(surface=SurfaceMode.EXPANDED, page="commands")
            _pump(app)

            # 1. Expanded Commands with live I06 reminder revision card + mic warning
            desk.uncertain_input = True
            shell.poll_voice(force=True)
            _enter(app, shell.expanded.cmd_input, "Напомни завтра в девять утра позвонить Сергею")
            _enter(app, shell.expanded.cmd_input, "Нет, давай в десять")
            _enter(app, shell.expanded.cmd_input, "И лучше послезавтра")
            _pump(app)
            p1 = out_dir / "d32_expanded_i06_1280x720.png"
            shell.expanded.grab().save(str(p1))
            saved.append(str(p1))

            # 2. Compact card at 1280x600 (552 workarea height) with I06 card + mic warning
            shell.set_workarea(QRect(0, 0, 1280, 552))
            shell.return_to_compact(collapse_to_orb=False)
            _pump(app)
            p2 = out_dir / "d32_compact_i06_1280x552.png"
            shell.compact.grab().save(str(p2))
            saved.append(str(p2))

            # 3. Approve reminder and capture Reminders, Core Chat, Learning, Windows, Settings, Diagnostics at 1280x720
            shell.set_workarea(QRect(0, 0, 1280, 720))
            shell.open_expanded("commands")
            _pump(app)
            _click(app, shell.expanded.btn_approve)
            _enter(app, shell.expanded.cmd_input, "поставь таймер на 5 минут")
            _pump(app)
            desk.uncertain_input = False
            shell.poll_voice(force=True)

            for page_key in ("reminders", "chat", "learning", "capture", "settings", "diagnostics"):
                shell.open_expanded(page_key)
                _pump(app)
                pf = out_dir / f"d32_page_{page_key}_1280x720.png"
                shell.expanded.grab().save(str(pf))
                saved.append(str(pf))

            shell.shutdown()
            desk.exit()
    return saved


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("stand", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    res = run_suite(args.stand.resolve(strict=True))
    if args.screenshots:
        res["screenshots"] = {"pass": True, "files": capture_screenshots(args.stand.resolve(strict=True), args.screenshots)}
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(res, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    assert all(v.get("pass") for v in res.values())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
