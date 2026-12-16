"""Comprehensive Desktop 3.1 v3 verification for timer unit choice, draft preservation,
unhandled-exception cleanup, keyboard+mouse activation, geometry/padding metrics,
readability alongside mic warnings, and before/after comparison vs parent e780c45c.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

from PySide6.QtCore import QEvent, QRect, Qt
from PySide6.QtGui import QImage, QKeyEvent, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton


def _type_text(widget, text: str) -> None:
    for ch in text:
        QApplication.sendEvent(widget, QKeyEvent(QEvent.KeyPress, 0, Qt.NoModifier, ch))
        QApplication.sendEvent(widget, QKeyEvent(QEvent.KeyRelease, 0, Qt.NoModifier, ch))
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


def _grab_rgb(widget) -> QImage:
    raw = widget.grab().toImage()
    out = QImage(raw.size(), QImage.Format_RGB32)
    out.setDevicePixelRatio(raw.devicePixelRatio())
    out.fill("#080d13")
    with QPainter(out) as p:
        p.drawImage(0, 0, raw)
    return out


def _inspect_option_buttons(box) -> tuple[int, list[dict]]:
    all_btns = box.findChildren(QPushButton)
    vis = [b for b in all_btns if b.isVisible()]
    rows = []
    for b in vis:
        text_w = b.fontMetrics().horizontalAdvance(b.text())
        vis_rect = b.visibleRegion().boundingRect()
        crect = b.contentsRect()
        rows.append(
            {
                "text": b.text(),
                "width": b.width(),
                "height": b.height(),
                "text_width": text_w,
                "hint_width": b.sizeHint().width(),
                "visible_width": vis_rect.width(),
                "in_view": vis_rect.contains(crect),
                "enabled": b.isEnabled(),
                "fits_text_with_padding": b.width() >= text_w + 12 and b.width() >= b.sizeHint().width(),
            }
        )
    return len(all_btns), rows


def run_v3_suite(
    repo: Path,
    lab: Path,
    *,
    screenshots_dir: Path | None = None,
    shot_prefix: str = "qt",
) -> dict:
    repo = repo.resolve(strict=True)
    lab = lab.resolve(strict=True)
    sys.path[:0] = [str(repo / "verification"), str(repo / "src")]

    import desktop31_review as rev
    from skynet import profile as skynet_profile
    from skynet.clockwork import Reader as TimerReader
    from skynet.indication import Core, Mic, VoiceState
    from skynet.interface import Console
    from skynet.profile import token
    from skynet.ui import DesktopShellCoordinator, HostCommandService, VoiceSourceAdapter

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)

    report: dict[str, dict] = {"platform": app.platformName(), "dpr": round(app.devicePixelRatio(), 3), "checks": {}, "screenshots": {}}

    def record(name: str, fn):
        try:
            report["checks"][name] = {"pass": True, "detail": fn()}
        except BaseException as exc:
            report["checks"][name] = {"pass": False, "error": f"{type(exc).__name__}: {exc}"}

    with tempfile.TemporaryDirectory(prefix="d31-v3-", dir=str(lab)) as tmp_s:
        tmp = Path(tmp_s)

        def _make(now_list, *, vs_box=None, wa_key="1280x600"):
            host = rev._make_host(tmp, f"d31v3-{token()[:12]}", now_list)
            console = Console(host)
            box = vs_box if vs_box is not None else {"vs": VoiceState(Core.IDLE, Mic.OFF, False)}
            co = DesktopShellCoordinator(
                HostCommandService(console),
                VoiceSourceAdapter(lambda: box["vs"]),
                orb_backend="cpu",
                animated=False,
                workarea=rev.WORKAREAS[wa_key],
            )
            co.commands._recording_status_fn = co.recording_status_summary
            co.open_expanded("commands")
            app.processEvents()
            return host, co, box

        # ------------------------------------------------------------------
        # 1. Idle timer unit choice: all 3 buttons tested individually (420, 7, 25200s)
        #    via BOTH mouse & keyboard, verifying geometry, padding, no stale buttons!
        # ------------------------------------------------------------------
        def check_idle_all_3_buttons():
            expected = [("7 минут", 420), ("7 секунд", 7), ("7 часов", 25200)]
            results = {}
            with patch.object(skynet_profile, "LAB", tmp):
                for idx, (exp_label, exp_secs) in enumerate(expected):
                    for mode in ("mouse", "keyboard"):
                        now = [rev.START_CLOCK]
                        host, co, _ = _make(now, wa_key="1280x600")
                        with closing(host):
                            try:
                                _enter(co.expanded.cmd_input, "Поставь таймер на 7")
                                tot_e, rows_e = _inspect_option_buttons(co.expanded.clarify_opts_box)
                                assert tot_e == 3 and len(rows_e) == 3, f"Expanded stale/missing buttons: {tot_e}/{len(rows_e)}"
                                for r in rows_e:
                                    assert r["in_view"] and r["fits_text_with_padding"], f"Expanded button clipped: {r}"

                                _click(co.expanded.btn_to_compact)
                                tot_c, rows_c = _inspect_option_buttons(co.compact.clarify_opts_box)
                                assert tot_c == 3 and len(rows_c) == 3, f"Compact stale/missing buttons: {tot_c}/{len(rows_c)}"
                                for r in rows_c:
                                    assert r["in_view"] and r["fits_text_with_padding"], f"Compact button clipped: {r}"
                                assert rows_c[idx]["text"] == exp_label

                                btns_c = [b for b in co.compact.clarify_opts_box.findChildren(QPushButton) if b.isVisible()]
                                if mode == "mouse":
                                    _click(btns_c[idx])
                                else:
                                    btns_c[idx].setFocus()
                                    QTest.keyClick(btns_c[idx], Qt.Key_Space)
                                    app.processEvents()
                                    app.processEvents()

                                snap = TimerReader(host.profile).read()
                                assert snap.state == "active" and (snap.deadline - now[0]) == exp_secs, (
                                    f"Expected {exp_secs}s, got state={snap.state} delta={snap.deadline - now[0]}"
                                )
                                assert not co.state.has_active_decision()
                                results[f"{exp_label}_{mode}"] = {
                                    "seconds": snap.deadline - now[0],
                                    "expanded_btn": rows_e[idx],
                                    "compact_btn": rows_c[idx],
                                }
                            finally:
                                co.close_all()
            return results

        # ------------------------------------------------------------------
        # 2. Active timer replacement (both reject & approve branches; old timer
        #    untouched before approval!) + active timer expiring during ask_unit (ack_timer_first)
        # ------------------------------------------------------------------
        def check_active_replace_and_ack_timer_first():
            with patch.object(skynet_profile, "LAB", tmp):
                # 2a: Reject replacement keeps old 240s timer intact
                now = [rev.START_CLOCK]
                host, co, _ = _make(now, wa_key="1280x600")
                with closing(host):
                    try:
                        _enter(co.expanded.cmd_input, "Поставь таймер на 4 минуты")
                        assert (TimerReader(host.profile).read().deadline - now[0]) == 240
                        _enter(co.expanded.cmd_input, "Поставь таймер на 7")
                        assert "замен" in co.expanded.clarify_hint.text().lower()
                        btns = [b for b in co.expanded.clarify_opts_box.findChildren(QPushButton) if b.isVisible()]
                        assert len(btns) == 3 and [b.text() for b in btns] == ["7 минут", "7 секунд", "7 часов"]
                        _click(btns[0])
                        assert co.state.has_active_decision() and co.state.pending_decision.code == "replace"
                        # Before approval old timer MUST still be 240s!
                        assert (TimerReader(host.profile).read().deadline - now[0]) == 240
                        _click(co.expanded.btn_reject)
                        assert (TimerReader(host.profile).read().deadline - now[0]) == 240

                        # 2b: Approve replacement updates to 420s
                        _enter(co.expanded.cmd_input, "Поставь таймер на 7")
                        btns2 = [b for b in co.expanded.clarify_opts_box.findChildren(QPushButton) if b.isVisible()]
                        _click(btns2[0])
                        assert co.state.has_active_decision() and co.state.pending_decision.code == "replace"
                        _click(co.expanded.btn_approve)
                        assert (TimerReader(host.profile).read().deadline - now[0]) == 420
                    finally:
                        co.close_all()

                # 2c: First timer (5s) expires while ask_unit is open -> hint refreshes + ack_timer_first friendly text!
                now2 = [rev.START_CLOCK]
                host2, co2, _ = _make(now2, wa_key="1280x600")
                with closing(host2):
                    try:
                        _enter(co2.expanded.cmd_input, "Поставь таймер на 5 секунд")
                        _enter(co2.expanded.cmd_input, "Поставь таймер на 7")
                        _click(co2.expanded.btn_to_compact)
                        now2[0] += 6
                        co2.poll_voice(force=True)
                        app.processEvents()
                        hint_after_exp = co2.compact.params_label.text()
                        assert "завершился" in hint_after_exp.lower(), f"Hint did not refresh on timer expiry: {hint_after_exp}"
                        btns3 = [b for b in co2.compact.clarify_opts_box.findChildren(QPushButton) if b.isVisible()]
                        _click(btns3[0])
                        msg = co2.state.last_result_text
                        assert "ack_timer_first" not in msg, f"Raw internal code leaked: {msg}"
                        assert "завершился" in msg.lower(), f"Unhelpful denial text: {msg}"
                        return {"hint_after_expiry": hint_after_exp, "friendly_ack_msg": msg}
                    finally:
                        co2.close_all()

        # ------------------------------------------------------------------
        # 3. Second command during active clarification preserves draft without
        #    auto-executing or resurrecting question; 'второе' still works!
        # ------------------------------------------------------------------
        def check_second_command_during_clarification():
            with patch.object(skynet_profile, "LAB", tmp):
                now = [rev.START_CLOCK]
                host, co, _ = _make(now, wa_key="1280x600")
                with closing(host):
                    try:
                        _enter(co.expanded.cmd_input, "Поставь таймер на 7")
                        _click(co.expanded.btn_to_compact)
                        _enter(co.compact.cmd_input, "Поставь таймер на 3 минуты")
                        assert co.state.pending_clarification is None, "Must NOT resurrect question dropped by Host!"
                        assert co.compact.cmd_input.text() == "Поставь таймер на 3 минуты", "Draft was lost!"
                        assert TimerReader(host.profile).read().state == "idle", "Second command auto-executed!"
                        assert "сохранён" in co.state.last_result_text.lower()

                        # Normal 'второе' answer on reminder disambiguation still works
                        co.open_expanded("commands")
                        app.processEvents()
                        for hr in (12, 16):
                            _enter(co.expanded.cmd_input, f"Напомни завтра в {hr}:00 купить хлеб")
                            _click(co.expanded.btn_approve)
                        _enter(co.expanded.cmd_input, "Отмени напоминание про хлеб")
                        assert co.state.pending_clarification is not None
                        _enter(co.expanded.cmd_input, "второе")
                        assert co.state.has_active_decision() and co.state.pending_decision.skill == "CANCEL_REMINDER"
                        assert co.expanded.cmd_input.text() == ""
                        return {"draft_preserved": True, "reminder_second_works": True}
                    finally:
                        co.close_all()

        # ------------------------------------------------------------------
        # 4. Readability with mic warning + screenshots in Compact & Expanded
        #    across 1280x600 (552px) and 1280x720 (normal)!
        # ------------------------------------------------------------------
        def check_mic_warning_and_screenshots():
            shot_meta = {}
            with patch.object(skynet_profile, "LAB", tmp):
                for wa_key in ("1280x600", "1280x720"):
                    now = [rev.START_CLOCK]
                    box = {"vs": VoiceState(Core.ERROR, Mic.UNKNOWN, True)}
                    host, co, _ = _make(now, vs_box=box, wa_key=wa_key)
                    with closing(host):
                        try:
                            _enter(co.expanded.cmd_input, "Поставь таймер на 7")
                            assert co.expanded.warning_banner.isVisible()
                            assert rev.WORKAREAS[wa_key].contains(co.expanded.frameGeometry())
                            tot_e, rows_e = _inspect_option_buttons(co.expanded.clarify_opts_box)
                            assert tot_e == 3 and all(r["in_view"] and r["fits_text_with_padding"] for r in rows_e)
                            if screenshots_dir is not None:
                                screenshots_dir.mkdir(parents=True, exist_ok=True)
                                p_exp = screenshots_dir / f"{shot_prefix}_timer_expanded_{wa_key}.png"
                                assert _grab_rgb(co.expanded).save(str(p_exp))
                                report["screenshots"][p_exp.name] = sha256(p_exp.read_bytes()).hexdigest()

                            _click(co.expanded.btn_to_compact)
                            assert co.compact.warning_banner.isVisible()
                            assert rev.WORKAREAS[wa_key].contains(co.compact.frameGeometry())
                            tot_c, rows_c = _inspect_option_buttons(co.compact.clarify_opts_box)
                            assert tot_c == 3 and all(r["in_view"] and r["fits_text_with_padding"] for r in rows_c)
                            if screenshots_dir is not None:
                                p_cmp = screenshots_dir / f"{shot_prefix}_timer_compact_{wa_key}.png"
                                assert _grab_rgb(co.compact).save(str(p_cmp))
                                report["screenshots"][p_cmp.name] = sha256(p_cmp.read_bytes()).hexdigest()
                            shot_meta[wa_key] = {"expanded": rows_e, "compact": rows_c}
                        finally:
                            co.close_all()
            return shot_meta

        # ------------------------------------------------------------------
        # 5. Unhandled exception BEFORE close() cleans own run_dir on Windows
        #    while preserving sibling sentinel; hard os._exit measured separately!
        # ------------------------------------------------------------------
        def check_windows_exception_cleanup():
            env = {**os.environ, "PYTHONPATH": str(repo / "src"), "QT_QPA_PLATFORM": "offscreen"}
            with tempfile.TemporaryDirectory(prefix="d31-v3-cln-", dir=str(lab)) as td_s:
                td = Path(td_s)
                marker = td / "sibling-marker.txt"
                marker.write_text("safe", "utf-8")
                results = {}
                for key, tail in (
                    ("normal", "c.close_all(); h.close()"),
                    ("exception_before_close", "raise RuntimeError('crash_before_close')"),
                    ("hard_exit", "os._exit(23)"),
                ):
                    code = (
                        f"import os, sys; sys.path.insert(0, r'{repo / 'src'}'); from pathlib import Path; "
                        "from PySide6.QtWidgets import QApplication; "
                        "app = QApplication([]); "
                        "from skynet.ui_lab import create_lab_session; "
                        f"h, _, c, _ = create_lab_session(profile_root=Path(r'{td}'), backend='cpu'); "
                        "print('RUN_DIR=' + str(h._lab_run_dir), flush=True); "
                        + tail
                    )
                    p = subprocess.run(
                        [sys.executable, "-I", "-B", "-X", "utf8", "-c", code],
                        cwd=str(repo),
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    lines = [ln for ln in p.stdout.splitlines() if ln.startswith("RUN_DIR=")]
                    assert lines, f"{key} missing RUN_DIR: {p.stderr}"
                    rdir = Path(lines[0].split("=", 1)[1].strip())
                    results[key] = {
                        "exit": p.returncode,
                        "directory_remains": rdir.exists(),
                        "sentinel_ok": marker.read_text("utf-8") == "safe",
                    }
                assert not results["normal"]["directory_remains"] and results["normal"]["sentinel_ok"]
                assert not results["exception_before_close"]["directory_remains"] and results["exception_before_close"]["sentinel_ok"]
                assert results["hard_exit"]["sentinel_ok"]
                return results

        record("v3_1_idle_all_3_buttons_mouse_and_keyboard", check_idle_all_3_buttons)
        record("v3_2_active_replace_and_ack_timer_first", check_active_replace_and_ack_timer_first)
        record("v3_3_second_command_during_clarification", check_second_command_during_clarification)
        record("v3_4_mic_warning_readability_and_workareas", check_mic_warning_and_screenshots)
        record("v3_5_windows_exception_cleanup", check_windows_exception_cleanup)

    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("lab", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--screenshots-dir", type=Path, default=None)
    parser.add_argument("--shot-prefix", default="qt")
    parser.add_argument("--expect-pass", action="store_true")
    args = parser.parse_args()

    res = run_v3_suite(args.repo, args.lab, screenshots_dir=args.screenshots_dir, shot_prefix=args.shot_prefix)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(res, ensure_ascii=False, indent=2), "utf-8")
    passed = sum(1 for v in res["checks"].values() if v["pass"])
    total = len(res["checks"])
    print(f"V3_CHECKS ({args.shot_prefix}): {passed}/{total} passed -> {args.out}")
    for k, v in res["checks"].items():
        print(f"  {k}: {'PASS' if v['pass'] else 'FAIL (' + v.get('error', '') + ')'}")
    if args.expect_pass and passed != total:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
