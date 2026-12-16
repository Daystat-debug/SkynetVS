"""Independent before/after user-action checks for all Desktop 3.1 v2 fixes (#1-#5, #7).

Designed to run identically against parent c08f51f9 (where every check fails)
and against the fixed child commit (where every check passes) via the same
real Qt events, real Console/Host, real Desktop.voice_state(), and real CLI process.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Event
from time import perf_counter
from unittest.mock import patch

from PySide6.QtCore import QEvent, QRect, Qt
from PySide6.QtGui import QFont, QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton


def _type_text(widget, text: str) -> None:
    for ch in text:
        press = QKeyEvent(QEvent.KeyPress, 0, Qt.NoModifier, ch)
        release = QKeyEvent(QEvent.KeyRelease, 0, Qt.NoModifier, ch)
        QApplication.sendEvent(widget, press)
        QApplication.sendEvent(widget, release)
    QApplication.processEvents()


def _enter(widget, text: str) -> None:
    widget.setFocus()
    widget.selectAll()
    _type_text(widget, text)
    QTest.keyClick(widget, Qt.Key_Return)
    QApplication.processEvents()
    QApplication.processEvents()


def _click(widget) -> None:
    QTest.mouseClick(widget, Qt.LeftButton)
    QApplication.processEvents()
    QApplication.processEvents()


def _wait(predicate, timeout: float = 4.0) -> None:
    end = perf_counter() + timeout
    while not predicate() and perf_counter() < end:
        QTest.qWait(8)
    assert predicate(), "Wait predicate timed out"


def _nrows(host) -> int:
    return len(host.read("LIST_REMINDERS")["value"])


def run_v2_suite(repo: Path, lab: Path) -> dict:
    repo = repo.resolve(strict=True)
    lab = lab.resolve(strict=True)
    sys.path[:0] = [str(repo / "verification"), str(repo / "src")]

    import desktop31_review as rev
    from skynet import profile as skynet_profile
    from skynet import vosk_pack
    from skynet.clockwork import Reader as TimerReader
    from skynet.desk import Desktop
    from skynet.indication import Core, Mic, VoiceState
    from skynet.interface import Console
    from skynet.profile import token
    from skynet.ui import (
        DesktopShellCoordinator,
        HostCommandService,
        PendingDecision,
        VoiceSourceAdapter,
    )
    from skynet.ui_lab import attach_to_existing_desktop, create_lab_session

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)

    report: dict[str, dict] = {}

    def record(name: str, fn):
        try:
            detail = fn()
            report[name] = {"pass": True, "detail": detail}
        except BaseException as exc:
            report[name] = {"pass": False, "error": f"{type(exc).__name__}: {exc}"}

    with tempfile.TemporaryDirectory(prefix="d31-v2-", dir=str(lab)) as tmp_s:
        tmp = Path(tmp_s)

        def _make_coord(now_list, *, vs_box=None, wa="1280x600"):
            host = rev._make_host(tmp, f"d31v2-{token()[:12]}", now_list)
            console = Console(host)
            box = vs_box if vs_box is not None else {"vs": VoiceState(Core.IDLE, Mic.OFF, False)}
            co = DesktopShellCoordinator(
                HostCommandService(console),
                VoiceSourceAdapter(lambda: box["vs"]),
                orb_backend="cpu",
                animated=False,
                workarea=rev.WORKAREAS[wa],
            )
            co.commands._recording_status_fn = co.recording_status_summary
            co.open_expanded("commands")
            app.processEvents()
            return host, co, box

        # ------------------------------------------------------------------
        # FIX 1: Speech (speaking/unknown/true & normal speaking & unconf-only)
        #        separated from pending decision; strictly 1 Desktop interrupt!
        # ------------------------------------------------------------------
        def check_fix1():
            with (
                patch.object(skynet_profile, "LAB", tmp),
                patch("skynet.desk.input_devices", lambda: []),
                patch("skynet.win32.foreground", lambda: ()),
                patch("skynet.output.snapshot", side_effect=OSError),
                patch("skynet.win32.volume", side_effect=OSError),
                closing(rev._make_host(tmp, f"d31f1-{token()[:10]}", [rev.START_CLOCK])) as h,
            ):
                desk = Desktop(Console(h), smoke=True)
                desk.poller.stop()
                co = attach_to_existing_desktop(desk, orb_backend="cpu", workarea=rev.WORKAREAS["1280x600"])
                co.orb.set_animated(False)
                co.open_expanded("commands")
                app.processEvents()
                gate = Event()

                def fake_speak(cancel):
                    cancel.activity.playing = True
                    gate.wait(8)
                    return True

                interrupt_calls = [0]
                orig_int = desk.interrupt_reply

                def spy_interrupt():
                    interrupt_calls[0] += 1
                    return orig_int()

                desk.interrupt_reply = spy_interrupt
                try:
                    # 1a: normal speaking (unconf=False)
                    desk.uncertain_input = False
                    desk.audio("speak", fake_speak)
                    _wait(lambda: desk.voice_state().core == Core.SPEAKING)
                    co.poll_voice(force=True)
                    app.processEvents()
                    assert co.orb.state.core == Core.SPEAKING
                    assert co.expanded.btn_interrupt.isVisible() and co.expanded.btn_interrupt.isEnabled()
                    assert not co.expanded.warning_banner.isVisible()

                    # 1b: flip ONLY uncertain_input -> True during speaking
                    desk.uncertain_input = True
                    changed = co.poll_voice()
                    app.processEvents()
                    assert changed is True
                    assert co.state.voice_state == VoiceState(Core.SPEAKING, Mic.UNKNOWN, True)
                    assert co.expanded.warning_banner.isVisible()

                    # 1c: submit reminder while speaking/unknown/true -> pending decision appears
                    _enter(co.expanded.cmd_input, "Напомни завтра в девять утра купить хлеб")
                    assert co.state.has_active_decision()
                    orig_target = co.state.pending_decision.target_full
                    orig_until = co.state.pending_decision.until
                    assert co.orb.state == VoiceState(Core.SPEAKING, Mic.UNKNOWN, True), f"Orb overwritten: {co.orb.state}"
                    assert co.expanded.voice_title.text() == "Озвучивание", f"Title overwritten: {co.expanded.voice_title.text()}"
                    assert co.expanded.warning_banner.isVisible()
                    assert co.expanded.btn_interrupt.isVisible() and co.expanded.btn_interrupt.isEnabled(), "Expanded interrupt vanished!"

                    # Switch to Compact: warning & interrupt MUST remain available!
                    _click(co.expanded.btn_to_compact)
                    assert co.compact.warning_banner.isVisible()
                    assert co.compact.btn_interrupt.isVisible() and co.compact.btn_interrupt.isEnabled(), "Compact interrupt vanished!"

                    # Click interrupt in Compact -> strictly ONE Desktop.interrupt_reply(), plan intact!
                    _click(co.compact.btn_interrupt)
                    assert interrupt_calls[0] == 1, f"Expected 1 interrupt call, got {interrupt_calls[0]}"
                    assert desk.stop_event.is_set()
                    assert co.state.has_active_decision()
                    assert co.state.pending_decision.target_full == orig_target
                    assert co.state.pending_decision.until == orig_until
                    return {
                        "interrupt_calls": interrupt_calls[0],
                        "orb_core_during_decision": "speaking",
                        "target_and_until_preserved": True,
                    }
                finally:
                    gate.set()
                    _wait(lambda: desk.worker is None)
                    co.close_all()
                    desk.close()

        # ------------------------------------------------------------------
        # FIX 2: Nested DENIED followup (ask_reminder), window switch,
        #        expired followup, honest immediate-start timer unit button
        # ------------------------------------------------------------------
        def check_fix2():
            with patch.object(skynet_profile, "LAB", tmp):
                # 2a: Two reminders + "второе" + reject -> 2 rows; then "номер два" after window switch + approve -> only 1st stays
                now = [rev.START_CLOCK]
                host, co, _ = _make_coord(now)
                with closing(host):
                    try:
                        for hr in (12, 16):
                            _enter(co.expanded.cmd_input, f"Напомни завтра в {hr}:00 купить хлеб")
                            _click(co.expanded.btn_approve)
                        initial_rows = sorted(host.read("LIST_REMINDERS")["value"], key=lambda r: r["deadline"])
                        first_id = initial_rows[0]["id"]
                        assert len(initial_rows) == 2

                        _enter(co.expanded.cmd_input, "Отмени напоминание про хлеб")
                        assert co.state.pending_clarification is not None, "DENIED followup not captured!"
                        assert co.state.pending_clarification.code == "ask_reminder"
                        _enter(co.expanded.cmd_input, "второе")
                        assert co.state.has_active_decision(), "Followup reply 'второе' did not produce CANCEL_REMINDER offer!"
                        assert co.state.pending_decision.skill == "CANCEL_REMINDER"
                        assert "16:00" in co.state.pending_decision.target_full
                        assert _nrows(host) == 2, "Reminder deleted before approval!"
                        _click(co.expanded.btn_reject)
                        assert _nrows(host) == 2, "Reject modified reminders!"

                        # Second pass: switch Expanded -> Compact preserving nonce, answer "номер два", approve once!
                        _enter(co.expanded.cmd_input, "Отмени напоминание про хлеб")
                        assert co.state.pending_clarification is not None
                        saved_nonce = co.state.pending_clarification.nonce
                        _click(co.expanded.btn_to_compact)
                        assert co.state.pending_clarification is not None and co.state.pending_clarification.nonce == saved_nonce
                        _enter(co.compact.cmd_input, "номер два")
                        assert co.state.has_active_decision() and co.state.pending_decision.skill == "CANCEL_REMINDER"
                        assert "16:00" in co.state.pending_decision.target_full
                        assert _nrows(host) == 2
                        if not co.compact.btn_approve.isEnabled():
                            _click(co.compact.btn_full_decision)
                            _click(co.expanded.btn_approve)
                        else:
                            _click(co.compact.btn_approve)
                        left = host.read("LIST_REMINDERS")["value"]
                        assert len(left) == 1 and left[0]["id"] == first_id, f"Expected only 1st (12:00) reminder left, got {left}"
                    finally:
                        co.close_all()

                # 2b: Stale/expired followup reply
                now2 = [rev.START_CLOCK]
                host2, co2, _ = _make_coord(now2)
                with closing(host2):
                    try:
                        for hr in (12, 16):
                            _enter(co2.expanded.cmd_input, f"Напомни завтра в {hr}:00 купить хлеб")
                            _click(co2.expanded.btn_approve)
                        _enter(co2.expanded.cmd_input, "Отмени напоминание про хлеб")
                        assert co2.state.pending_clarification is not None
                        now2[0] = int(co2.state.pending_clarification.until)
                        co2.poll_voice(force=True)
                        app.processEvents()
                        assert co2.state.pending_clarification is None, "Expired followup not cleared at now == until!"
                        assert _nrows(host2) == 2
                    finally:
                        co2.close_all()

                # 2c: Honest immediate-start timer unit choice (short clear buttons + dedicated consequence line!)
                now3 = [rev.START_CLOCK]
                host3, co3, _ = _make_coord(now3)
                with closing(host3):
                    try:
                        _enter(co3.expanded.cmd_input, "поставь таймер на 7")
                        btns = [b for b in co3.expanded.clarify_opts_box.findChildren(QPushButton) if b.isVisible()]
                        assert len(co3.expanded.clarify_opts_box.findChildren(QPushButton)) == 3, "Stale buttons left!"
                        labels_idle = [b.text() for b in btns]
                        hint_idle = co3.expanded.clarify_hint.text()
                        assert labels_idle == ["7 минут", "7 секунд", "7 часов"], f"Unexpected idle labels: {labels_idle}"
                        assert "сразу запустит таймер" in hint_idle.lower(), f"Hint hides immediate start: {hint_idle}"
                        _click(btns[0])
                        t = TimerReader(host3.profile).read()
                        assert t.state == "active" and (t.deadline - now3[0]) == 420

                        # With active timer already running: consequence line warns replacement & Host asks replace!
                        _enter(co3.expanded.cmd_input, "поставь таймер на 9")
                        btns2 = [b for b in co3.expanded.clarify_opts_box.findChildren(QPushButton) if b.isVisible()]
                        assert len(co3.expanded.clarify_opts_box.findChildren(QPushButton)) == 3, "Stale buttons left!"
                        labels_active = [b.text() for b in btns2]
                        hint_active = co3.expanded.clarify_hint.text()
                        assert labels_active == ["9 минут", "9 секунд", "9 часов"], f"Unexpected active labels: {labels_active}"
                        assert "замен" in hint_active.lower() and "подтвержден" in hint_active.lower(), f"Hint hides replacement: {hint_active}"
                        _click(btns2[0])
                        assert co3.state.has_active_decision() and co3.state.pending_decision.code == "replace"
                        return {
                            "labels_idle": labels_idle,
                            "hint_idle": hint_idle,
                            "labels_active": labels_active,
                            "hint_active": hint_active,
                        }
                    finally:
                        co3.close_all()

        # ------------------------------------------------------------------
        # FIX 3: System status 4 recording states (no contradiction, immutable
        #        past entries, 0 real device reads, stop visible when collapsed)
        # ------------------------------------------------------------------
        def check_fix3():
            with (
                patch.object(skynet_profile, "LAB", tmp),
                patch("skynet.output.snapshot", side_effect=OSError("stub")) as mock_out,
                patch("skynet.win32.volume", side_effect=OSError("stub")) as mock_vol,
            ):
                now = [rev.START_CLOCK]
                host, co, _ = _make_coord(now)
                with closing(host):
                    try:
                        statuses = []
                        # State 1: disabled
                        _enter(co.expanded.cmd_input, "состояние системы")
                        statuses.append(co.state.last_result_text)
                        j1_snapshot = co.state.journal[0].detail

                        # State 2: allowed, idle
                        co.set_recording_allowed(True)
                        _enter(co.expanded.cmd_input, "состояние системы")
                        statuses.append(co.state.last_result_text)

                        # State 3: active simulation
                        co.start_recording()
                        app.processEvents()
                        _enter(co.expanded.cmd_input, "состояние системы")
                        s_active = co.state.last_result_text
                        statuses.append(s_active)
                        assert "Запись остановлена." not in s_active, "Contradictory 'Запись остановлена.' present!"
                        assert "Имитация записи" in s_active and "реальный захват" in s_active.lower()
                        assert mock_out.call_count == 0, f"output.snapshot called {mock_out.call_count} times!"
                        assert mock_vol.call_count == 0, f"win32.volume called {mock_vol.call_count} times!"

                        # Collapse to compact sphere while recording active -> Stop & indicator STAY visible!
                        _click(co.expanded.btn_to_compact)
                        assert co.compact.rec_bar.isVisible() and co.compact.btn_stop_rec.isVisible()
                        assert co.compact.btn_stop_rec.visibleRegion().boundingRect().contains(co.compact.btn_stop_rec.contentsRect())
                        _click(co.compact.btn_stop_rec)
                        assert not co.state.recording_active

                        # State 4: stopped simulation
                        co.open_expanded("commands")
                        app.processEvents()
                        _enter(co.expanded.cmd_input, "состояние системы")
                        statuses.append(co.state.last_result_text)

                        assert len(set(statuses)) == 4, "4 recording states did not produce 4 distinct system statuses!"
                        # Oldest journal entry must be unchanged (immutable!)
                        assert co.state.journal[-1].detail == j1_snapshot, "Old system status entry was rewritten!"
                        return {"distinct_4": True, "output_reads": mock_out.call_count, "volume_reads": mock_vol.call_count}
                    finally:
                        co.close_all()

        # ------------------------------------------------------------------
        # FIX 4: Exact Host clock expiry boundary (now == until), draft kept,
        #        no auto-submit, no stale approve / global cancel of new plan!
        # ------------------------------------------------------------------
        def check_fix4():
            with patch.object(skynet_profile, "LAB", tmp):
                now = [rev.START_CLOCK]
                host, co, _ = _make_coord(now)
                with closing(host):
                    try:
                        _enter(co.expanded.cmd_input, "Напомни завтра в девять утра купить хлеб")
                        assert co.state.has_active_decision()
                        until = int(co.state.pending_decision.until)
                        # User types draft before expiry
                        co.expanded.cmd_input.setFocus()
                        _type_text(co.expanded.cmd_input, "мой сохранённый черновик")
                        # Exact Host boundary: now == until (expired!)
                        now[0] = until
                        co.poll_voice(force=True)
                        app.processEvents()
                        assert not co.state.has_active_decision(), "Decision still active at now == until!"
                        assert not co.expanded.btn_approve.isEnabled(), "Approve still enabled after expiry!"
                        assert co.expanded.cmd_input.text() == "мой сохранённый черновик", "Draft lost on expiry!"
                        # Draft was NOT auto-submitted (no new journal entry for draft)
                        assert all(e.command != "мой сохранённый черновик" for e in co.state.journal), "Draft auto-submitted!"

                        # Sending a new command is NOT blocked
                        _enter(co.expanded.cmd_input, "Привет")
                        assert not co.expanded.blocked_notice.isVisible()
                        assert "Здравствуйте" in co.state.last_result_text
                        assert _nrows(host) == 0
                        return {"expired_at_exact_until": True, "draft_preserved_no_autosend": True}
                    finally:
                        co.close_all()

        # ------------------------------------------------------------------
        # FIX 5: Actual overflow guard on 111-char real target, scroll kept
        #        across voice & recording ticks, middle vs tail diff across
        #        2 fonts, Esc keyboard cancel, no technical strings in main UI
        # ------------------------------------------------------------------
        def check_fix5():
            with patch.object(skynet_profile, "LAB", tmp):
                now = [rev.START_CLOCK]
                host, co, box = _make_coord(now)
                with closing(host):
                    try:
                        # 5a: Real 111-char reminder target overflowing in Compact blocks Approve!
                        _enter(
                            co.expanded.cmd_input,
                            "Напомни завтра в 09:00 " + ("подготовить материалы для отчёта " * 2) + "49",
                        )
                        _click(co.expanded.btn_to_compact)
                        assert co.compact.target_view.verticalScrollBar().maximum() > 0
                        assert not co.compact.btn_approve.isEnabled(), "Compact Approve enabled on overflowing 111-char target!"
                        assert co.compact.btn_reject.isVisible() and co.compact.btn_reject.isEnabled()

                        # Keyboard Escape cancels in Compact
                        QTest.keyClick(co.compact, Qt.Key_Escape)
                        app.processEvents()
                        assert not co.state.has_active_decision(), "Escape failed to cancel decision in Compact!"

                        # 5b: Middle diff vs tail diff across 2 fonts + scroll preservation across voice & recording ticks!
                        orig_font = co.expanded.target_view.font()
                        scroll_results = {}
                        for fsize in (9, 12):
                            f = QFont(orig_font)
                            f.setPointSize(fsize)
                            co.expanded.target_view.setFont(f)
                            co.compact.target_view.setFont(f)

                            mid_target = ("Отчёт про архив " * 17) + "49 " + ("общая часть " * 27)
                            co.inject_pending_decision(
                                PendingDecision(
                                    nonce=f"mid-{fsize}",
                                    code="windows",
                                    until=now[0] + 60,
                                    skill="CLOSE_APP",
                                    command="Тест длинной цели",
                                    action_label="Закрыть окно",
                                    target_full=mid_target,
                                    preview_text="Проба без Windows",
                                )
                            )
                            co.open_expanded("commands")
                            app.processEvents()
                            bar = co.expanded.target_view.verticalScrollBar()
                            assert bar.maximum() > 0
                            mid_pos = max(1, bar.maximum() // 2)
                            bar.setValue(mid_pos)
                            app.processEvents()
                            box["vs"] = VoiceState(Core.RECEIVING, Mic.COMMAND, True)
                            co.poll_voice(force=True)
                            app.processEvents()
                            assert bar.value() == mid_pos, f"Scroll reset on voice change ({fsize}pt): {bar.value()} != {mid_pos}"
                            co.set_recording_allowed(True)
                            co.start_recording()
                            co._tick_recording()
                            app.processEvents()
                            assert bar.value() == mid_pos, f"Scroll reset on recording tick ({fsize}pt): {bar.value()} != {mid_pos}"
                            co.stop_recording()
                            assert "49" in co.expanded.target_view.toPlainText()
                            scroll_results[f"{fsize}pt"] = {"max": bar.maximum(), "kept": bar.value()}
                            QTest.keyClick(co.expanded, Qt.Key_Escape)
                            app.processEvents()
                            assert not co.state.has_active_decision()

                        # 5c: Main Commands view contains NO raw technical strings
                        co.open_expanded("commands")
                        _enter(co.expanded.cmd_input, "Напомни завтра в девять утра купить хлеб")
                        visible_texts = [
                            lb.text()
                            for lb in co.expanded.findChildren(QLabel)
                            if lb.isVisible() and lb.text()
                        ] + [
                            b.text()
                            for b in co.expanded.findChildren(QPushButton)
                            if b.isVisible() and b.text()
                        ]
                        joined = " | ".join(visible_texts)
                        for forbidden in ("Host/A2", "CREATE_REMINDER", "CANCEL_REMINDER", "CLOSE_APP", "R40"):
                            assert forbidden not in joined, f"Technical string {forbidden!r} leaked into main UI!"
                        return {"scroll_by_font": scroll_results, "no_technical_strings": True}
                    finally:
                        co.close_all()

        # ------------------------------------------------------------------
        # FIX 7: Published CLI with --workarea & external TEMP, Pack guard
        #        preserved, normal & abnormal own-temp cleanup, sibling intact!
        # ------------------------------------------------------------------
        def check_fix7():
            # 7a: Published CLI command with external TEMP outside D:\SkynetVS-Lab!
            ext_temp = Path(tempfile.gettempdir())
            env = os.environ.copy()
            env["PYTHONPATH"] = str(repo / "src")
            env["QT_QPA_PLATFORM"] = "offscreen"
            env["TEMP"] = str(ext_temp)
            env["TMP"] = str(ext_temp)
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "skynet.ui_lab",
                    "--surface",
                    "expanded",
                    "--workarea",
                    "1280x720",
                    "--backend",
                    "cpu",
                    "--smoke-exit",
                ],
                cwd=str(repo),
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert proc.returncode == 0, f"CLI failed (rc={proc.returncode}): {proc.stderr}"

            # 7b: Pack restriction NOT weakened (outside LAB must raise pack_stand!)
            from skynet import vosk_pack
            lab_root = vosk_pack.LAB.resolve()
            outside_candidate = ext_temp.resolve()
            if outside_candidate == lab_root or lab_root in outside_candidate.parents:
                outside_candidate = lab_root.parent / "_skynet_outside_pack_probe"
            outside_rejected = False
            try:
                h_bad, _, c_bad, _ = create_lab_session(profile_root=outside_candidate, backend="cpu")
                c_bad.close_all()
                h_bad.close()
            except ValueError as exc:
                outside_rejected = "pack_stand" in str(exc)
            assert outside_rejected, "Pack stand restriction was weakened!"

            # 7c: Normal exit + sibling sentinel & pre-existing profile preserved
            with tempfile.TemporaryDirectory(prefix="d31-cli-", dir=str(lab)) as sbase_s:
                sbase = Path(sbase_s)
                sentinel = sbase / "sibling-sentinel.txt"
                sentinel.write_text("do-not-touch", "utf-8")
                old_prof = sbase / "preexisting-profile"
                old_prof.mkdir()
                (old_prof / "keep.txt").write_text("keep", "utf-8")

                host, _, entry, _ = create_lab_session(profile_root=sbase, backend="cpu")
                run_dir = host._lab_run_dir
                p_path = host.profile.path
                assert p_path.is_relative_to(sbase) and p_path.is_relative_to(run_dir)
                entry.close_all()
                host.close()
                assert not run_dir.exists(), "Own run dir leaked after normal close!"
                assert sentinel.exists() and sentinel.read_text("utf-8") == "do-not-touch"
                assert (old_prof / "keep.txt").exists()

                # 7d: Unhandled exception BEFORE any explicit close() -> atexit closes Host & deletes ONLY own run_dir!
                crash_code = (
                    "import sys; from pathlib import Path; "
                    "from PySide6.QtWidgets import QApplication; "
                    "app = QApplication([]); "
                    "from skynet.ui_lab import create_lab_session; "
                    f"h, _, c, _ = create_lab_session(profile_root=Path(r'{sbase}'), backend='cpu'); "
                    "print('RUN_DIR=' + str(h._lab_run_dir), flush=True); "
                    "raise RuntimeError('unhandled_before_close')"
                )
                cproc = subprocess.run(
                    [sys.executable, "-c", crash_code],
                    cwd=str(repo),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                assert cproc.returncode != 0
                lines = [ln for ln in cproc.stdout.splitlines() if ln.startswith("RUN_DIR=")]
                assert lines, f"Missing RUN_DIR in stdout: {cproc.stdout} / {cproc.stderr}"
                crashed_dir = Path(lines[0].split("=", 1)[1].strip())
                assert not crashed_dir.exists(), f"Unhandled-exception run dir leaked on Windows: {crashed_dir}"
                assert sentinel.exists() and (old_prof / "keep.txt").exists()

                # 7e: Hard exit os._exit(23) measured separately & reported honestly (atexit cannot run on hard kill)
                hard_code = (
                    "import os, sys; from pathlib import Path; "
                    "from PySide6.QtWidgets import QApplication; "
                    "app = QApplication([]); "
                    "from skynet.ui_lab import create_lab_session; "
                    f"h, _, c, _ = create_lab_session(profile_root=Path(r'{sbase}'), backend='cpu'); "
                    "print('RUN_DIR=' + str(h._lab_run_dir), flush=True); "
                    "os._exit(23)"
                )
                hproc = subprocess.run(
                    [sys.executable, "-c", hard_code],
                    cwd=str(repo),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                hlines = [ln for ln in hproc.stdout.splitlines() if ln.startswith("RUN_DIR=")]
                assert hlines
                hard_dir = Path(hlines[0].split("=", 1)[1].strip())
                hard_dir_remained = hard_dir.exists()
                assert sentinel.exists() and (old_prof / "keep.txt").exists()

            return {
                "cli_published_cmd_rc": proc.returncode,
                "pack_stand_enforced": outside_rejected,
                "normal_cleanup_sibling_intact": True,
                "unhandled_exception_before_close_cleaned": True,
                "hard_exit_rc": hproc.returncode,
                "hard_exit_dir_remained_expected": hard_dir_remained,
            }

        record("fix1_speech_and_decision_separated", check_fix1)
        record("fix2_followup_and_honest_timer_button", check_fix2)
        record("fix3_recording_status_and_device_isolation", check_fix3)
        record("fix4_host_clock_expiry_and_draft", check_fix4)
        record("fix5_overflow_scroll_keyboard_clean_labels", check_fix5)
        record("fix7_cli_pack_and_strict_cleanup", check_fix7)

    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("lab", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--expect-pass", action="store_true")
    args = parser.parse_args()

    res = run_v2_suite(args.repo, args.lab)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(res, ensure_ascii=False, indent=2), "utf-8")
    passed = sum(1 for v in res.values() if v["pass"])
    print(f"V2_CHECKS: {passed}/{len(res)} passed -> {args.out}")
    for k, v in res.items():
        print(f"  {k}: {'PASS' if v['pass'] else 'FAIL (' + v.get('error', '') + ')'}")
    if args.expect_pass and passed != len(res):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
