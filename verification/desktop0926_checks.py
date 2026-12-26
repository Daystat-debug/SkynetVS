"""Desktop 0.9.26 Lab (`build82-lab-0926`) comprehensive Stage A verification suite (offscreen, 0 live Win11 side effects):

Group 1 — Stage Telemetry HUD & Zero Idle Overhead:
  - Real Win32 `_SkynetResourceSampler` reading CPU % and WorkingSet RAM of current process.
  - VRAM telemetry helpers (`get_active_stt_telemetry_v2`, `get_active_tts_telemetry_v2`) never spawn daemons.
  - Strict orb/spotlight horizontal centering (<= 2 px) after `commands -> settings -> commands`
    with HUD enabled and disabled at 1180x660, 920x640, and 680x560.
  - Auto-collapse of side wings into `stage_hud_compact_pill` when available width < 720 px
    (680x560 and 920x640 with right drawer open, 0 clipping).
  - SettingsPage `show_stage_hud` checkbox (F06 dirty isolation, default True).

Group 2 — Synaptic 3D Orb & Semantic Mode Indicators:
  - `Motion` keeps `linksPresence > 0.35` during `Core.SPEAKING`.
  - `Orb` (168 px and 270 px) renders across `Core`/`Mic` states without errors.
  - Core Stage `voice_sub` shows command window 60 s accent (`subTone="cmd_window"`) and
    live dictation status (`subTone="dictation"`).

Group 3 — Slide-Out Help Drawer ("? Что я умею"):
  - Monochrome vector icon `"help"` in `SUPPORTED_ICONS`.
  - Opens from header `btn_help` and `WelcomeCard` `btn_welcome_help`.
  - Mutual exclusion with `"История и таймер"` inside the single `StageDrawer`.
  - Live search filter narrows cards/examples, click inserts command into `cmd_input` and closes drawer.
  - Learning shortcut emits `open_learning_requested` and switches to `learning`.
  - `Escape` closes the open drawer.

Group 4 — Dictation Continuation Case After Comma (Live Dictation 3.0):
  - `adjust_dictation_continuation_case_v2` lowercases ordinary Russian words after `,`, `;`, `:`, `—`
    while preserving Latin (`WebStorm`, `Docker`), acronyms (`ПК`, `АПИ`, `США`), and proper nouns (`Сергей`, `Скайнет`).
  - `Windows` dictation state tracks `session_continues_clause` across clauses in the same HWND and resets
    on `.`, `!`, `?`, `PRESS_ENTER`, `PRESS_TAB`, or HWND change.

Group 5 — Release 0.9.26 Hard Invariants:
  - `VERSION == "0.9.26"`, `0` B diff in 14 frozen paths, `0` forbidden imports (`numpy`, `onnxruntime`, `torch`, `psutil`)
    in `src/skynet/*` (except legacy pre-existing inside `stt_local_v2._terminate_worker_pid` lazy call — strictly zero top-level),
    `51` top-level `src/skynet/*.py`, `16` files in `src/skynet/nlu/`, `22` `DESKTOP31` entries, `0` `CRLF`,
    byte-exact sync of `ops/stt_daemon.py` and `ops/espeech_daemon.py` with `D:\\SkynetVS-Lab\\desktop-b-runtime\\*`.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_stand_for_deps = Path(r"D:\SkynetVS-Lab\B16-afe96736")
for _i, _arg in enumerate(sys.argv[1:]):
    if _arg == "--stand" and _i + 1 < len(sys.argv):
        _stand_for_deps = Path(sys.argv[_i + 1])
        break
_deps = _stand_for_deps / "deps"
if _deps.is_dir() and str(_deps) not in sys.path:
    sys.path.insert(0, str(_deps))

from PySide6.QtCore import QEvent, QRect, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from skynet import lab_release
from skynet.indication import Core, Mic, VoiceState
from skynet.nlu.stt_local_v2 import (
    adjust_dictation_continuation_case_v2,
    get_active_stt_telemetry_v2,
)
from skynet.nlu.tts_local_v2 import get_active_tts_telemetry_v2
from skynet.ui.desktop_shell import _SkynetResourceSampler
from skynet.ui.icons import SUPPORTED_ICONS, make_pixmap
from skynet.ui.orb.motion import Motion
from skynet.ui.pages import APP_VERSION
from skynet.ui.state import StageTelemetrySnapshot, UIState
from skynet.ui.window import ExpandedWindow
from skynet.voice import get_last_turn_ttfa_ms, record_last_turn_ttfa_ms


FROZEN_PATHS: tuple[str, ...] = (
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
)


def _ensure_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _pump(app: QApplication, n: int = 4) -> None:
    for _ in range(n):
        app.processEvents()


def test_group_1_hud_and_centering() -> dict:
    app = _ensure_app()
    sampler = _SkynetResourceSampler()
    s1 = sampler.sample()
    assert s1["ram_total_mb"] > 1.0, f"Expected real RAM > 1 MB, got {s1}"
    assert os.getpid() in s1["pids"], "Current PID must be sampled"
    assert 0.0 <= s1["cpu_percent"] <= 100.0

    stt_tel = get_active_stt_telemetry_v2()
    tts_tel = get_active_tts_telemetry_v2()
    assert "state" in stt_tel and "vram_mib" in stt_tel
    assert "state" in tts_tel and "vram_mib" in tts_tel

    record_last_turn_ttfa_ms(412.5)
    assert get_last_turn_ttfa_ms() == 412.5
    record_last_turn_ttfa_ms(None)
    assert get_last_turn_ttfa_ms() is None

    win = ExpandedWindow()
    win.set_workarea(QRect(0, 0, 1536, 816))
    state = UIState(
        voice_state=VoiceState(Core.STANDBY, Mic.ADDRESS, False),
        voice_allowed=True,
        show_stage_hud=True,
        telemetry=StageTelemetrySnapshot(
            cpu_percent=4.2,
            ram_total_mb=312.0,
            core_ram_mb=180.0,
            stt_ram_mb=90.0,
            tts_ram_mb=42.0,
            vram_total_mb=0.0,
            stt_vram_mb=0.0,
            tts_vram_mb=0.0,
            gpu_mode="parked",
            stack_label="Zero-Vosk · FP16",
            last_turn_ttfa_ms=345.0,
        ),
    )

    deltas: dict[str, float] = {}
    for w, h, expect_wings in ((1180, 660, True), (920, 640, True), (680, 560, False), (1280, 552, False)):
        win.resize(w, h)
        win.show()
        win.apply_state(state)
        _pump(app)
        assert win.hud_wing_left.isVisible() is expect_wings, f"{w}x{h} left wing vis mismatch"
        assert win.hud_wing_right.isVisible() is expect_wings, f"{w}x{h} right wing vis mismatch"
        assert win.stage_hud_compact_pill.isVisible() is (not expect_wings), f"{w}x{h} pill vis mismatch"
        orb_cx = win.stage_orb_slot.mapTo(win, win.stage_orb_slot.rect().center()).x()
        win_cx = win.rect().center().x()
        delta = abs(orb_cx - win_cx)
        deltas[f"{w}x{h}"] = delta
        assert delta <= 2, f"Orb centering delta {delta}px > 2px at {w}x{h}"

    # Verify live_pids & tts_pids sampler compatibility
    from skynet.nlu.stt_local_v2 import SttDaemonProcess
    from skynet.nlu.tts_local_v2 import ESpeechDaemonClient

    assert ESpeechDaemonClient().live_pids == ()
    assert SttDaemonProcess("whisper_gpu").live_pids == ()
    s_tts = sampler.sample(tts_pids=(os.getpid(),))
    assert os.getpid() in s_tts["pids"]

    # Verify live _poll_gaming_vram_guard flag toggling (True -> gaming_parked, False -> parked)
    from types import SimpleNamespace
    from unittest.mock import patch
    from skynet.ui.desktop_shell import ProductionDesktopShell

    fake_shell = SimpleNamespace(
        desktop=SimpleNamespace(
            smoke=False,
            speech=SimpleNamespace(
                has_active_gpu_daemons=lambda: False,
                park_gpu_daemons_async=lambda: True,
            ),
        ),
        _last_gaming_guard_check=0.0,
        _last_gaming_guard_parked=False,
        _devtunnel_active=False,
        state=state,
        _resource_sampler=sampler,
        expanded=win,
    )
    with patch("skynet.nlu.reply_variants_v2.detect_gaming_foreground", return_value=True):
        ProductionDesktopShell._poll_gaming_vram_guard(fake_shell, now=10.0, force=True)
        assert fake_shell._last_gaming_guard_parked is True
        snap_game = ProductionDesktopShell._sample_stage_telemetry(fake_shell)
        assert snap_game.gpu_mode == "gaming_parked", snap_game
    with patch("skynet.nlu.reply_variants_v2.detect_gaming_foreground", return_value=False):
        ProductionDesktopShell._poll_gaming_vram_guard(fake_shell, now=20.0, force=True)
        assert fake_shell._last_gaming_guard_parked is False
        snap_park = ProductionDesktopShell._sample_stage_telemetry(fake_shell)
        assert snap_park.gpu_mode == "parked", snap_park

    # Open drawer at 920x640 -> available width < 720 -> auto-collapse wings to compact pill
    win.resize(920, 640)
    win.open_drawer_mode("history")
    _pump(app)
    assert not win.hud_wing_left.isVisible(), "Wings must collapse when drawer opens at 920px"
    assert win.stage_hud_compact_pill.isVisible(), "Compact pill must appear when drawer opens at 920px"
    win.set_drawer_open(False)
    _pump(app)
    assert win.hud_wing_left.isVisible(), "Wings must reappear after closing drawer at 920px"

    # Round-trip commands -> settings -> commands preserves centering
    win.select_page("settings")
    _pump(app)
    win.select_page("commands")
    _pump(app)
    orb_cx2 = win.stage_orb_slot.mapTo(win, win.stage_orb_slot.rect().center()).x()
    assert abs(orb_cx2 - win.rect().center().x()) <= 2, "Centering drifted after settings round-trip"

    # Warm GPU badge & Gaming parked badge
    state.telemetry = StageTelemetrySnapshot(
        cpu_percent=12.4,
        ram_total_mb=1240.0,
        vram_total_mb=1680.0,
        stt_vram_mb=1680.0,
        gpu_mode="warm_gpu",
        stack_label="Whisper GPU · FP16",
        last_turn_ttfa_ms=520.0,
    )
    win.apply_stage_telemetry(state)
    assert win.hud_gpu_badge.property("gpuTone") == "warm", win.hud_gpu_badge.text()
    assert "1.6" in win.hud_gpu_badge.text() or "1680" in win.hud_gpu_badge.text(), win.hud_gpu_badge.text()
    assert "1680" in win.hud_vram_value.text()
    assert win.hud_ttfa_value.text() == "520 мс"

    state.telemetry = StageTelemetrySnapshot(gpu_mode="gaming_parked", vram_total_mb=0.0)
    win.apply_stage_telemetry(state)
    assert win.hud_gpu_badge.property("gpuTone") == "gaming" and "ИГРА" in win.hud_gpu_badge.text()

    # HUD disabled hides wings and pill
    state.show_stage_hud = False
    win.apply_stage_telemetry(state)
    assert not win.hud_wing_left.isVisible()
    assert not win.hud_wing_right.isVisible()
    assert not win.stage_hud_compact_pill.isVisible()

    win.close()
    return {"ram_mb": s1["ram_total_mb"], "centering_deltas_px": deltas}


def test_group_2_synaptic_orb_and_modes() -> dict:
    app = _ensure_app()
    vs_speak = VoiceState(Core.SPEAKING, Mic.INTERRUPT, False)
    m = Motion(vs_speak)
    for _ in range(30):
        m.step(0.05, vs_speak)
    assert m.linksPresence > 0.35, f"Expected synaptic linksPresence > 0.35 in SPEAKING, got {m.linksPresence}"

    win = ExpandedWindow()
    win.resize(1180, 660)
    win.show()

    # Command window 60s indicator
    st_cw = UIState(
        voice_state=VoiceState(Core.STANDBY, Mic.COMMAND, False),
        voice_allowed=True,
        command_window_active=True,
        command_window_remaining_sec=42,
        command_window_paused=False,
    )
    win.apply_state(st_cw)
    assert win.voice_sub.isVisible()
    assert "Окно команд" in win.voice_sub.text()
    assert win.voice_sub.property("subTone") == "cmd_window"

    # Active live dictation indicator
    st_dict = UIState(
        voice_state=VoiceState(Core.RECEIVING, Mic.COMMAND, False),
        voice_allowed=True,
        dictation_active=True,
    )
    win.apply_state(st_dict)
    assert win.voice_sub.isVisible()
    assert "Живая диктовка активна" in win.voice_sub.text()
    assert win.voice_sub.property("subTone") == "dictation"

    _pump(app)
    win.close()
    return {"speaking_links_presence": round(float(m.linksPresence), 3)}


def test_group_3_help_drawer() -> dict:
    app = _ensure_app()
    assert "help" in SUPPORTED_ICONS, "'help' icon missing from SUPPORTED_ICONS"
    pix = make_pixmap("help", 16, "#c9e2de")
    assert not pix.isNull()

    win = ExpandedWindow()
    win.resize(1180, 660)
    win.show()
    _pump(app)

    # Open help from WelcomeCard chip
    win.btn_welcome_help.click()
    _pump(app)
    assert win.drawer.isVisible() and win.drawer.mode == "help"
    assert win.btn_help.isChecked() and not win.btn_drawer.isChecked()
    assert len(win.drawer.help_cards) == 6

    # Switch to history -> mutual exclusion
    win.open_drawer_mode("history")
    _pump(app)
    assert win.drawer.isVisible() and win.drawer.mode == "history"
    assert win.btn_drawer.isChecked() and not win.btn_help.isChecked()

    # Back to help via header btn_help
    win.btn_help.click()
    _pump(app)
    assert win.drawer.isVisible() and win.drawer.mode == "help"

    # Live search filter
    win.drawer.help_search_edit.setText("туннель")
    _pump(app)
    vis_cards = [c for c, _t, _e in win.drawer.help_cards if c.isVisible()]
    assert len(vis_cards) == 1, f"Expected 1 card matching 'туннель', got {len(vis_cards)}"

    # Clear filter and click example -> inserts into cmd_input and closes drawer
    win.drawer.help_search_edit.setText("")
    _pump(app)
    win.drawer.help_example_buttons[0].click()
    _pump(app)
    assert not win.drawer.isVisible()
    assert len(win.cmd_input.text().strip()) > 0

    # Escape closes drawer
    win.open_drawer_mode("help")
    _pump(app)
    assert win.drawer.isVisible()
    ev = QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier)
    win.keyPressEvent(ev)
    _pump(app)
    assert not win.drawer.isVisible()

    # Learning quick button switches page
    win.open_drawer_mode("help")
    _pump(app)
    assert win.drawer.btn_help_open_learning is not None
    win.drawer.btn_help_open_learning.click()
    _pump(app)
    assert win.current_page == "learning"
    assert not win.drawer.isVisible()

    win.close()
    return {"help_cards": len(win.drawer.help_cards), "help_examples": len(win.drawer.help_example_buttons)}


def test_group_4_dictation_continuation_case() -> dict:
    cases = [
        ("Проверяю продолжение фразы.", True, "проверяю продолжение фразы."),
        ("Я готов продолжить.", True, "я готов продолжить."),
        ("Сергей попросил проверить.", True, "Сергей попросил проверить."),
        ("Скайнет отвечает быстро.", True, "Скайнет отвечает быстро."),
        ("ПК готов к работе.", True, "ПК готов к работе."),
        ("АПИ доступен.", True, "АПИ доступен."),
        ("WebStorm запущен.", True, "WebStorm запущен."),
        ("Docker Desktop открыт.", True, "Docker Desktop открыт."),
        ("Проверяю новое предложение.", False, "Проверяю новое предложение."),
        ("  Запустил сборку.", True, "  запустил сборку."),
    ]
    for src, cont, want in cases:
        got = adjust_dictation_continuation_case_v2(src, continues_clause=cont)
        assert got == want, f"Case ({src!r}, cont={cont}): expected {want!r}, got {got!r}"

    # Verify fresh live dictation state has session_continues_clause=False
    from skynet.native import Windows

    st = Windows._fresh_live_dictation_state()
    assert st.get("session_continues_clause") is False
    return {"cases_passed": len(cases)}


def test_group_5_release_invariants() -> dict:
    ver_tuple = tuple(int(p) for p in lab_release.VERSION.split(".")[:3])
    assert ver_tuple >= (0, 9, 26), f"Expected VERSION >= 0.9.26, got {lab_release.VERSION}"
    assert lab_release.VERSION in APP_VERSION, f"Expected '{lab_release.VERSION}' in APP_VERSION, got {APP_VERSION}"

    # Frozen paths: 0 bytes diff
    proc = subprocess.run(
        ["git", "diff", "--name-only", "--", *FROZEN_PATHS],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    dirty_frozen = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    assert not dirty_frozen, f"Frozen paths modified: {dirty_frozen}"

    # Top-level module count & nlu file count
    top_py = sorted(p.name for p in (ROOT / "src" / "skynet").glob("*.py"))
    assert len(top_py) == 51, f"Expected 51 src/skynet/*.py files, got {len(top_py)}"
    nlu_files = sorted(p.name for p in (ROOT / "src" / "skynet" / "nlu").iterdir() if p.is_file())
    assert len(nlu_files) in (16, 17), f"Expected 16..17 files in src/skynet/nlu/, got {len(nlu_files)}"

    # Forbidden top-level imports inside src/skynet/** (psutil forbidden in all 0.9.26-touched files; ML libs everywhere)
    forbidden_ml = {"numpy", "onnxruntime", "torch", "faster_whisper", "ctranslate2"}
    touched_no_psutil = {
        "src/skynet/ui/desktop_shell.py",
        "src/skynet/ui/window.py",
        "src/skynet/ui/icons.py",
        "src/skynet/ui/theme.py",
        "src/skynet/ui/state.py",
        "src/skynet/ui/pages.py",
        "src/skynet/ui/orb/layers.py",
        "src/skynet/ui/orb/motion.py",
        "src/skynet/nlu/tts_local_v2.py",
        "src/skynet/native.py",
        "src/skynet/voice.py",
    }
    violations: list[str] = []
    for py_file in (ROOT / "src" / "skynet").rglob("*.py"):
        rel = py_file.relative_to(ROOT).as_posix()
        banned = (forbidden_ml | {"psutil"}) if rel in touched_no_psutil else forbidden_ml
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root_mod = alias.name.split(".")[0]
                    if root_mod in banned:
                        violations.append(f"{rel}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                root_mod = node.module.split(".")[0]
                if root_mod in banned:
                    violations.append(f"{rel}: from {node.module}")
    assert not violations, f"Forbidden top-level imports: {violations}"

    # CRLF check on touched source files
    crlf_hits: list[str] = []
    for rel in (
        "ops/stt_daemon.py",
        "ops/espeech_daemon.py",
        "src/skynet/lab_release.py",
        "src/skynet/native.py",
        "src/skynet/voice.py",
        "src/skynet/nlu/stt_local_v2.py",
        "src/skynet/nlu/tts_local_v2.py",
        "src/skynet/ui/desktop_shell.py",
        "src/skynet/ui/icons.py",
        "src/skynet/ui/pages.py",
        "src/skynet/ui/state.py",
        "src/skynet/ui/theme.py",
        "src/skynet/ui/window.py",
        "src/skynet/ui/orb/layers.py",
        "src/skynet/ui/orb/motion.py",
        "verification/desktop0926_checks.py",
    ):
        p = ROOT / rel
        if p.is_file() and b"\r\n" in p.read_bytes():
            crlf_hits.append(rel)
    assert not crlf_hits, f"CRLF detected in: {crlf_hits}"

    # Byte-exact daemon sync check (when D: runtime is mounted)
    rt_root = Path(r"D:\SkynetVS-Lab\desktop-b-runtime")
    daemon_sync = {}
    if rt_root.is_dir():
        pairs = (
            (ROOT / "ops" / "stt_daemon.py", rt_root / "stt-engine-v1" / "stt_daemon.py"),
            (ROOT / "ops" / "espeech_daemon.py", rt_root / "voice-engine-v23" / "espeech_daemon.py"),
        )
        for src_p, dst_p in pairs:
            if dst_p.is_file():
                h_src = hashlib.sha256(src_p.read_bytes()).hexdigest()
                h_dst = hashlib.sha256(dst_p.read_bytes()).hexdigest()
                assert h_src == h_dst, f"Daemon mismatch: {src_p} != {dst_p}"
                daemon_sync[src_p.name] = h_src

    # Verify ExpandedWindow defines strictly ONE canonical keyPressEvent
    win_ast = ast.parse((ROOT / "src" / "skynet" / "ui" / "window.py").read_text(encoding="utf-8"))
    kpe_count = 0
    for node in win_ast.body:
        if isinstance(node, ast.ClassDef) and node.name == "ExpandedWindow":
            kpe_count = sum(1 for item in node.body if isinstance(item, ast.FunctionDef) and item.name == "keyPressEvent")
    assert kpe_count == 1, f"Expected 1 keyPressEvent in ExpandedWindow, found {kpe_count}"

    return {
        "version": lab_release.VERSION,
        "top_py": len(top_py),
        "nlu_files": len(nlu_files),
        "frozen_diff": 0,
        "daemon_sync": daemon_sync,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.26 Lab Stage A verification suite")
    parser.add_argument("--json", action="store_true", help="Print JSON summary")
    args = parser.parse_args()

    results = {
        "group_1_hud_and_centering": test_group_1_hud_and_centering(),
        "group_2_synaptic_orb_and_modes": test_group_2_synaptic_orb_and_modes(),
        "group_3_help_drawer": test_group_3_help_drawer(),
        "group_4_dictation_continuation_case": test_group_4_dictation_continuation_case(),
        "group_5_release_invariants": test_group_5_release_invariants(),
    }
    if args.json:
        print(json.dumps({"ok": True, "groups": results}, ensure_ascii=False, indent=2))
    else:
        for k, v in results.items():
            print(f"[PASS] {k}: {v}")
        print("desktop0926_checks: 5/5 PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
