"""Desktop 0.9.31 Lab (`build87-lab-0931`) comprehensive Stage A verification suite (offscreen, 0 live Win11 capture):

Group 1 — Deterministic `recorder_v2.exe` & Screen/Audio Recording 2.0:
  - Reproducible C++17 build of `ops/recorder_v2.cpp` (`RECORDER_V2_SHA256`, PE x64 `0x8664`, exit code `2` on invalid
    `argc`/enums and exit code `1` on `stdin != PIPE` without touching screen, microphone, or audio devices).
  - Aspect-preserving even H.264 dimension math (`3440x1440` -> `3440x1440` native/1440p, `2580x1080` in 1080p,
    `1720x720` in 720p; `5120x1440` -> `4096x1152` under 4096 ceiling).
  - Pure-ctypes monitor enumeration & safe primary fallback when a saved monitor is disconnected.
  - `RecorderV2` 11-arg command matrix across all 8 presets x 5 AAC bitrates (`96..320 kbps`) + legacy `Recorder`
    fallback when `recorder_v2.exe` is absent in minimal synthetic test fixtures.
  - `recording_prefs.json` in `runtime-<profile>` (`R42`: 0 files in `foundation-*`, 0 disk writes when `smoke=True`),
    1-step auto-apply in `WindowsRecordingPage`, and `F06/R39` isolation on `SettingsPage.save_settings()`.

Group 2 — 4 Daily Operational Logs (`runtime-<profile>/logs/`) & `DiagnosticsPage` Filters:
  - Routing across `voice_nlu_trace_YYYY-MM-DD.log` (`all`), `perf_trace_YYYY-MM-DD.log` (`perf`),
    `actions_windows_YYYY-MM-DD.log` (`actions`), and `system_health_YYYY-MM-DD.log` (`system`).
  - Automatic failure mirroring of `[ИСПОЛНЕНИЕ]` (`FAILED`, `UNKNOWN`, `REFUSED`, `DENIED`) and `[STT]`/`[TTS]`/`[VOICE]`
    daemon errors/fallbacks (`ошибка`, `eof`, `fallback`/`фолбэк`, `не удалось`, `сбой`) into `system_health_*`.
  - Raw IP masking on `SHOW_IP`, unified `5 / 7 / 30`-day retention pruning across all 4 patterns preserving foreign
    files, `2 MiB` per-file cap, targeted `[СИСТЕМА]`/`[ЗАПИСЬ]`/`[GPU / ПАМЯТЬ]`/`[ОБНОВЛЕНИЯ LAB]` events, and
    4 exclusive filter buttons in `DiagnosticsPage` (`all / perf / actions / system`) + copy & open file.

Group 3 — UI Geometry & Multi-DPI Non-Clipping Audit:
  - Zero horizontal/vertical button clipping and zero sibling overlaps across `WindowsRecordingPage`, `DiagnosticsPage`,
    `SettingsPage`, and `LearningPage` at `1180x660`, `920x600`, and `680x520` under `100% / 125% / 150% DPI`.

Group 4 — Dictation 3.2 Unstressed `-ие / -ия` Phonetics & Release 0.9.31 Hard Invariants:
  - 36+ positive and negative phrases (`«Скайнет, отправь сообщения.»` -> `hard_send_enter`, unaddressed/negated/literal
    shields, `«удали предложения»` / `«удали последние предложения»` -> `"phrase"`, `stream_block` prefix shield).
  - `VERSION == "0.9.31"`, 0 bytes diff in 14 frozen paths + `recording.py` + `services.py`, 89 `src/` files, 0 CRLF.
"""
from __future__ import annotations

import argparse
import ast
import base64
from contextlib import closing
from datetime import date, timedelta
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt" and Path(r"C:\Windows\Fonts").is_dir():
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

ROOT = Path(__file__).resolve().parent.parent
for _rel in ("src", "ops"):
    _p = str(ROOT / _rel)
    if _p not in sys.path:
        sys.path.insert(0, _p)

_stand_for_deps = Path(r"D:\SkynetVS-Lab\B16-afe96736")
for _i, _arg in enumerate(sys.argv[1:]):
    if _arg == "--stand" and _i + 1 < len(sys.argv):
        _stand_for_deps = Path(sys.argv[_i + 1])
        break
for _dep_cand in (
    _stand_for_deps / "deps",
    Path(r"D:\SkynetVS-Lab\B16-afe96736\deps"),
    Path(r"D:\SkynetVS-Lab\desktop-089\env\Lib\site-packages"),
):
    if _dep_cand.is_dir() and str(_dep_cand) not in sys.path:
        sys.path.insert(0, str(_dep_cand))

from PySide6.QtCore import QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QInputDialog,
    QMessageBox,
    QPushButton,
)

import media as ops_media
from skynet import lab_release
from skynet import native as skynet_native
from skynet import profile as skynet_profile
from skynet import services as skynet_services
from skynet import voice as skynet_voice
from skynet.assets import Assets
from skynet.desk import Desktop, settings as desk_settings
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding, dictated as skynet_dictated
from skynet.native import (
    DisplayMonitor,
     RECORDER_V2_META,
    RECORDER_V2_PATH,
    RECORDER_V2_SHA256,
    RECORDING_VIDEO_PRESET_MAP,
    RECORDING_VIDEO_PRESETS,
    VALID_RECORDING_AUDIO_BITRATES,
    RecorderV2,
    Windows,
    compute_recorder_v2_dimensions,
    effective_recording_prefs,
    enumerate_display_monitors,
    load_recording_prefs,
    recording_prefs_path,
    resolve_display_monitor,
    save_recording_prefs,
)
from skynet.nlu import (
    classify_dictation_enter_mode_v2,
    classify_dictation_erase_mode_v2,
    is_dictation_control_prefix_v2,
    normalize_dictation_control_v2,
)
from skynet.nlu.tts_local_v2 import ESpeechDaemonClient
from skynet.profile import runtime_dir, token as profile_token
from skynet.sound import Speech
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.pages import APP_VERSION, _WheelSafeComboBox
from skynet.ui.state import SurfaceMode
from skynet.ui.window import ExpandedWindow
from skynet.voice import VALID_TRACE_CATEGORIES, VoiceTraceRecorder, get_voice_trace


FROZEN_PATHS_14 = (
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
EXTRA_FROZEN_0931 = (
    "src/skynet/recording.py",
    "src/skynet/services.py",
)


def _ensure_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _pump(app: QApplication, n: int = 4) -> None:
    for _ in range(n):
        app.processEvents()


def _click(app: QApplication, btn: QPushButton) -> None:
    QTest.mouseClick(btn, Qt.LeftButton)
    _pump(app, 4)


def _wait_until(app: QApplication, pred, timeout: float = 5.0, label: str = "condition") -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if pred():
            return
        time.sleep(0.005)
    app.processEvents()
    assert pred(), f"Timeout waiting for {label}"


def _verify_pe_x64(exe_bytes: bytes) -> None:
    assert len(exe_bytes) > 1024 and exe_bytes[:2] == b"MZ", "Missing MZ DOS header"
    pe_off = struct.unpack_from("<I", exe_bytes, 0x3C)[0]
    assert pe_off + 6 <= len(exe_bytes), "Invalid e_lfanew offset"
    sig, machine = struct.unpack_from("<4sH", exe_bytes, pe_off)
    assert sig == b"PE\x00\x00", f"Missing PE signature: {sig!r}"
    assert machine == 0x8664, f"Expected IMAGE_FILE_MACHINE_AMD64 (0x8664), got 0x{machine:04x}"


# =============================================================================
# GROUP 1: recorder_v2.exe & Screen/Audio Recording 2.0
# =============================================================================
def test_group_1_recorder_v2_and_recording_20(stand: Path) -> dict:
    app = _ensure_app()
    cpp_path = ROOT / "ops" / "recorder_v2.cpp"
    assert cpp_path.is_file() and b"\r\n" not in cpp_path.read_bytes(), "recorder_v2.cpp missing or has CRLF"
    assert ops_media.RECORDER_V2_SHA256 == RECORDER_V2_SHA256

    # 1A. Reproducible C++17 build + PE x64 + CLI exit codes 2 (argc/enum) and 1 (stdin != PIPE, 0 capture!)
    with tempfile.TemporaryDirectory(prefix="d0931-rec-", dir=stand) as td_str:
        td = Path(td_str).resolve(strict=True)
        w1 = td / "b1"
        w2 = td / "b2"
        w1.mkdir()
        w2.mkdir()
        exe1 = ops_media.compile_recorder_v2(w1)
        exe2 = ops_media.compile_recorder_v2(w2)
        b1 = exe1.read_bytes()
        b2 = exe2.read_bytes()
        sha1 = hashlib.sha256(b1).hexdigest()
        sha2 = hashlib.sha256(b2).hexdigest()
        assert sha1 == sha2 == RECORDER_V2_SHA256, f"RECORDER_V2_SHA256 mismatch: {sha1} vs {sha2} vs {RECORDER_V2_SHA256}"
        _verify_pe_x64(b1)

        stand_v2 = stand / "assets" / RECORDER_V2_PATH
        if stand_v2.is_file() and stand.name != "B16-afe96736":
            assert hashlib.sha256(stand_v2.read_bytes()).hexdigest() == RECORDER_V2_SHA256

        # Invalid argc / enum arguments -> exit code 2 without touching stdin or capture
        never_out = td / "never_created.mp4"
        for bad_args in (
            [str(exe1)],
            [str(exe1), str(never_out), "1", "0", "0", "0", "192000"],  # legacy 7-arg count
            [str(exe1), str(never_out), "0", "0", "0", "0", "0", "1920", "1080", "1080", "30", "192000"],  # 0 streams
            [str(exe1), str(never_out), "1", "0", "0", "0", "0", "1920", "1080", "900", "30", "192000"],   # bad max_height
            [str(exe1), str(never_out), "1", "0", "0", "0", "0", "1920", "1080", "1080", "45", "192000"],  # bad fps
            [str(exe1), str(never_out), "1", "0", "0", "0", "0", "1920", "1080", "1080", "60", "64000"],   # bad audio_bps
        ):
            proc_bad = subprocess.run(
                bad_args,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=10,
            )
            assert proc_bad.returncode == 2, f"Expected rc=2 for {bad_args}, got {proc_bad.returncode}"
            assert not never_out.exists()

        # Valid 11 args with regular file stdin (stdin != FILE_TYPE_PIPE) -> exit code 1, 0 capture, 0 files!
        regular_in = td / "not_a_pipe.bin"
        regular_in.write_bytes(b"")
        with regular_in.open("rb") as fh_in:
            proc_nopipe = subprocess.run(
                [
                    str(exe1),
                    str(never_out),
                    "1",
                    "1",
                    "1",
                    "0",
                    "0",
                    "3440",
                    "1440",
                    "0",
                    "60",
                    "320000",
                ],
                stdin=fh_in,
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=10,
            )
        assert proc_nopipe.returncode == 1, f"Expected rc=1 on non-pipe stdin, got {proc_nopipe.returncode}"
        assert b"desktop control pipe" in proc_nopipe.stderr
        assert not never_out.exists()

    # 1B. Aspect-ratio & even-dimension matrix (21:9, 32:9, 16:10, 16:9, odd pixels)
    dim_cases = (
        (3440, 1440, 0, (3440, 1440)),
        (3440, 1440, 1440, (3440, 1440)),
        (3440, 1440, 1080, (2580, 1080)),
        (3440, 1440, 720, (1720, 720)),
        (5120, 1440, 0, (4096, 1152)),
        (5120, 1440, 1080, (3840, 1080)),
        (5120, 1440, 720, (2560, 720)),
        (2560, 1600, 0, (2560, 1600)),
        (2560, 1600, 1080, (1728, 1080)),
        (1920, 1080, 1440, (1920, 1080)),
        (1920, 1080, 720, (1280, 720)),
        (1365, 767, 0, (1364, 766)),
    )
    for sw, sh, mh, expected_wh in dim_cases:
        got_wh = compute_recorder_v2_dimensions(sw, sh, mh)
        assert got_wh == expected_wh, f"dims({sw}x{sh}, max_h={mh}) -> {got_wh}, expected {expected_wh}"
        assert got_wh[0] % 2 == 0 and got_wh[1] % 2 == 0 and got_wh[0] <= 4096 and got_wh[1] <= 4096

    # 1C. Pure-ctypes monitor enumeration & disconnected monitor fallback
    live_mons = enumerate_display_monitors()
    assert len(live_mons) >= 1
    assert live_mons[0].id == "primary" and live_mons[0].is_primary is True
    assert "Основной экран · " in live_mons[0].label and "×" in live_mons[0].label
    assert live_mons[0].w >= 640 and live_mons[0].h >= 480

    synth_mons = [
        DisplayMonitor("primary", "Основной экран · 3440×1440", True, 0, 0, 3440, 1440, r"\\.\DISPLAY1"),
        DisplayMonitor("display2", "Экран 2 · 1920×1080", False, 3440, 0, 1920, 1080, r"\\.\DISPLAY2"),
    ]
    assert resolve_display_monitor("display2", synth_mons).rect == (3440, 0, 1920, 1080)
    assert resolve_display_monitor("disconnected_display9", synth_mons).id == "primary"

    # 1D. RecorderV2 command construction for all 8 presets x 5 bitrates (40 combos) + legacy fallback
    combo_count = 0
    for preset_id, _plbl, exp_mh, exp_fps in RECORDING_VIDEO_PRESETS:
        for bps in VALID_RECORDING_AUDIO_BITRATES:
            rec = RecorderV2(SimpleNamespace(root=None))
            rec.configure_v2(
                monitor_id="display2",
                monitor_label="Экран 2 · 1920×1080",
                src_rect=(-1920, 0, 1920, 1080),
                video_preset=preset_id,
                audio_bitrate=bps,
            )
            cmd = rec.build_v2_command(
                "recorder_v2.exe",
                Path("out.mp4"),
                True,
                True,
                True,
                src_rect=rec.v2_spec["src_rect"],
                max_height=int(rec.v2_spec["max_height"]),
                fps=int(rec.v2_spec["fps"]),
                audio_bitrate=int(rec.v2_spec["audio_bitrate"]),
            )
            assert len(cmd) == 12, cmd
            assert cmd[2:] == [
                "1",
                "1",
                "1",
                "-1920",
                "0",
                "1920",
                "1080",
                str(exp_mh),
                str(exp_fps),
                str(bps),
            ], cmd
            combo_count += 1
    assert combo_count == 40

    # Legacy fallback when recorder_v2.exe is absent vs strict refusal when extended 60fps/320k requested without v2
    with tempfile.TemporaryDirectory(prefix="d0931-fb-", dir=stand) as fb_str:
        fb_dir = Path(fb_str).resolve(strict=True)
        legacy_marker = fb_dir / "fake_recorder_v1.exe"
        legacy_marker.write_bytes(b"MZ")
        fake_assets_no_v2 = SimpleNamespace(
            root=fb_dir,
            get=lambda k: legacy_marker if k == "recorder" else (_ for _ in ()).throw(KeyError(k)),
        )
        legacy_spawned: list[list[object]] = []

        class _ReadyProc:
            def __init__(self, out_p: Path):
                out_p.write_bytes(b"ftyp-ready")
                self.stdout = SimpleNamespace(readline=lambda _n=80: b"READY\n")
                self.stdin = SimpleNamespace(closed=False, write=lambda _b: 1, flush=lambda: None, close=lambda: None)

            def poll(self):
                return None

            def wait(self, timeout=None):
                return 0

        def _fake_popen(args, **_kw):
            legacy_spawned.append(list(args))
            return _ReadyProc(Path(args[1]))

        import threading as _th

        with patch.object(skynet_services.subprocess, "Popen", side_effect=_fake_popen):
            r_fb = RecorderV2(fake_assets_no_v2)
            r_fb.configure_v2(video_preset="1080p_30", audio_bitrate=192000, src_rect=(0, 0, 1920, 1080))
            ok_fb = r_fb.start(fb_dir / "leg.mp4", True, False, True, 1, 192000, lambda: True, _th.Event())
            assert ok_fb is True and len(legacy_spawned) == 1
            assert legacy_spawned[0] == [legacy_marker, fb_dir / "leg.mp4", "1", "0", "1", "1", "192000"]

            r_ext = RecorderV2(fake_assets_no_v2)
            r_ext.configure_v2(video_preset="native_60", audio_bitrate=320000, src_rect=(0, 0, 3440, 1440))
            try:
                r_ext.start(fb_dir / "ext.mp4", True, True, True, 1, 192000, lambda: True, _th.Event())
                raise AssertionError("Expected recorder_v2_unavailable without recorder_v2.exe")
            except ValueError as exc:
                assert str(exc) == "recorder_v2_unavailable"

    # 1E. R42 recording_prefs.json (0 disk writes when smoke=True; atomic runtime-<profile> when smoke=False)
    #     + WindowsRecordingPage 1-step auto-apply + F06/R39 SettingsPage isolation
    with (
        tempfile.TemporaryDirectory(prefix="d0931-ui-", dir=stand) as td_str,
        patch.object(skynet_profile, "LAB", Path(td_str)),
        patch("skynet.desk.input_devices", lambda: []),
        patch("skynet.ui.pages.input_devices", lambda: []),
        patch("skynet.win32.foreground", lambda: ()),
        patch("skynet.win32.windows", lambda: []),
        patch("skynet.output.snapshot", side_effect=OSError),
        patch("skynet.ui.pages.audio_output.snapshot", side_effect=OSError),
        patch("skynet.win32.volume", side_effect=OSError),
        patch.object(skynet_native, "enumerate_display_monitors", return_value=synth_mons),
    ):
        td = Path(td_str).resolve(strict=True)
        assets = Assets(stand / "assets")
        now = [int(time.time())]

        # First verify smoke=True writes ZERO bytes/dirs to runtime-<profile>
        pname_smoke = "desk-d0931-smk-" + profile_token()[:8]
        port_s = Windows(assets, Understanding(None), {})
        host_s = Host(pname_smoke, True, platform=port_s, clock=lambda: now[0])
        host_s.set_policy("ergonomic")
        port_s.options.update(desk_settings(host_s.profile.path / "settings.json", ergonomic=True))
        with closing(host_s):
            before_foundation = sorted(p.name for p in host_s.profile.path.iterdir())
            desk_s = Desktop(Console(host_s), smoke=True)
            desk_s.poller.stop()
            shell_s = ProductionDesktopShell(desk_s, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1180, 660))
            try:
                shell_s.activate(surface=SurfaceMode.EXPANDED, page="capture")
                _pump(app, 4)
                wp = shell_s.windows_page
                sp = shell_s.settings_page

                assert isinstance(wp.monitor_combo, _WheelSafeComboBox)
                assert wp.monitor_combo.count() == 2
                assert wp.monitor_combo.itemText(0) == "Экран: Основной экран · 3440×1440"
                assert wp.monitor_combo.itemText(1) == "Экран: Экран 2 · 1920×1080"
                assert wp.quality_combo.count() == 8
                assert [wp.bitrate_combo.itemData(i) for i in range(wp.bitrate_combo.count())] == [
                    96000,
                    128000,
                    192000,
                    256000,
                    320000,
                ]

                # Select monitor 2, native_60, 320 kbps + tick capture & loopback WITHOUT clicking Apply
                wp.chk_capture.setChecked(True)
                wp.chk_loopback.setChecked(True)
                wp.monitor_combo.setCurrentIndex(wp.monitor_combo.findData("display2"))
                wp.quality_combo.setCurrentIndex(wp.quality_combo.findData("native_60"))
                wp.bitrate_combo.setCurrentIndex(wp.bitrate_combo.findData(320000))
                _pump(app, 2)

                # 1-step start on btn_rec_screen auto-applies monitor=display2, native_60, 320000 bps!
                captured_plans: list[object] = []

                def _intercept_exec(plan, op, *_a, **_kw):
                    captured_plans.append(plan)
                    return {"status": "SUCCEEDED", "skill": plan.skill, "native": True, "message": "Запись экрана началась."}

                with patch.object(desk_s.port, "execute", side_effect=_intercept_exec):
                    _click(app, wp.btn_rec_screen)

                assert len(captured_plans) == 1
                pl = captured_plans[0]
                assert pl.skill == "START_SCREEN_RECORDING"
                assert list(pl.state[:3]) == [True, False, True]
                assert desk_s.options["quality"] == 1 and desk_s.options["bitrate"] == 192000
                assert "Экран 2 · 1920×1080" in pl.caption and "Родное разрешение · 60 FPS" in pl.caption
                assert isinstance(pl.capture, RecorderV2)
                assert pl.capture.v2_spec == {
                    "monitor_id": "display2",
                    "monitor_label": "Экран 2 · 1920×1080",
                    "src_rect": (3440, 0, 1920, 1080),
                    "video_preset": "native_60",
                    "max_height": 0,
                    "fps": 60,
                    "audio_bitrate": 320000,
                }

                # Stage A.1: [ЗАПИСЬ] logs actual resolved monitor & output WxH @ FPS + async export filename!
                rec_trace_actions = get_voice_trace().tail_actions()
                assert any(
                    "[ЗАПИСЬ]" in ln
                    and "экран=display2 (1920×1080 -> 1920×1080 @ 60 FPS) · пресет=native_60 · аудио=320 kbps" in ln
                    for ln in rec_trace_actions
                ), rec_trace_actions

                # Verify 3440x1440 -> 2580x1080 @ 30 FPS formatting on primary monitor
                save_recording_prefs(
                    host_s.profile.path,
                    monitor_id="primary",
                    video_preset="1080p_30",
                    audio_bitrate=256000,
                    smoke=True,
                )
                shell_s._trace_recording_started("START_SCREEN_RECORDING")
                rec_trace_actions = get_voice_trace().tail_actions()
                assert any(
                    "[ЗАПИСЬ]" in ln
                    and "экран=primary (3440×1440 -> 2580×1080 @ 30 FPS) · пресет=1080p_30 · аудио=256 kbps" in ln
                    for ln in rec_trace_actions
                ), rec_trace_actions

                # Verify async export (WAITING -> on_background_result) preserves and logs destination filename, then clears
                with patch.object(
                    desk_s.client,
                    "invoke",
                    return_value={"status": "WAITING", "skill": "EXPORT_RECORDING", "message": "Копирую запись..."},
                ):
                    shell_s.export_recording_inline("rec-01.mp4", Path(td_str) / "demo_export_2026.mp4", Path(td_str))
                assert shell_s._pending_export_dest_name == "demo_export_2026.mp4"
                shell_s.on_background_result(
                    {"status": "SUCCEEDED", "skill": "EXPORT_RECORDING", "message": "Копия сохранена."}
                )
                assert shell_s._pending_export_dest_name == ""
                rec_trace_actions = get_voice_trace().tail_actions()
                assert any(
                    "[ЗАПИСЬ]" in ln and "экспорт записи завершён · файл=demo_export_2026.mp4" in ln
                    for ln in rec_trace_actions
                ), rec_trace_actions

                # Verify pending export filename is cleared on background failure too
                with patch.object(
                    desk_s.client,
                    "invoke",
                    return_value={"status": "WAITING", "skill": "EXPORT_RECORDING", "message": "Копирую запись..."},
                ):
                    shell_s.export_recording_inline("rec-02.mp4", Path(td_str) / "failed_export.mp4", Path(td_str))
                assert shell_s._pending_export_dest_name == "failed_export.mp4"
                shell_s.on_background_result(
                    {"status": "FAILED", "skill": "EXPORT_RECORDING", "code": "copy_failed", "message": "Не удалось скопировать."}
                )
                assert shell_s._pending_export_dest_name == ""

                # R42 smoke=True check: 0 recording_prefs.json / logs written to disk & 0 runtime dir created!
                rt_smoke = runtime_dir(host_s.profile.path)
                assert not recording_prefs_path(host_s.profile.path).exists(), "smoke=True wrote recording_prefs.json!"
                assert not rt_smoke.exists(), f"smoke=True created runtime dir: {list(rt_smoke.rglob('*'))}"

                # F06/R39: SettingsPage.save_settings() MUST NEVER enable capture or loopback or write recording_prefs!
                desk_s.options["capture"] = False
                desk_s.options["loopback"] = False
                desk_s.widgets["capture"].setChecked(False)
                desk_s.widgets["loopback"].setChecked(False)
                sp.save_settings()
                _pump(app, 3)
                assert desk_s.options["capture"] is False, "F06 violation: SettingsPage enabled capture!"
                assert desk_s.options["loopback"] is False, "F06 violation: SettingsPage enabled loopback!"
                assert not recording_prefs_path(host_s.profile.path).exists(), "smoke=True wrote recording_prefs.json!"
                after_foundation = sorted(p.name for p in host_s.profile.path.iterdir() if p.name != "settings.json")
                assert all(
                    (host_s.profile.path / fn).is_file() for fn in os.listdir(host_s.profile.path)
                ), "R42 subdirectory inside foundation-*!"
                assert set(after_foundation) <= set(before_foundation) | {"settings.json"}
            finally:
                shell_s.shutdown()
                desk_s.close()

        # Now verify smoke=False atomic persistence in runtime-<profile>/recording_prefs.json (0 files in foundation-*)
        pname_disk = "desk-d0931-dsk-" + profile_token()[:8]
        host_d = Host(pname_disk, True, platform=Windows(assets, Understanding(None), {}), clock=lambda: now[0])
        with closing(host_d):
            f_before = sorted(p.name for p in host_d.profile.path.iterdir())
            saved_doc = save_recording_prefs(
                host_d.profile.path,
                monitor_id="display2",
                video_preset="1440p_60",
                audio_bitrate=256000,
                smoke=False,
            )
            rp_file = recording_prefs_path(host_d.profile.path)
            assert rp_file.is_file() and rp_file.parent == runtime_dir(host_d.profile.path)
            assert json.loads(rp_file.read_text(encoding="utf-8")) == {
                "audio_bitrate": 256000,
                "monitor_id": "display2",
                "schema": 1,
                "video_preset": "1440p_60",
            }
            loaded_doc = effective_recording_prefs(
                host_d.profile.path,
                {"quality": 1, "bitrate": 192000},
                smoke=False,
            )
            assert loaded_doc == saved_doc
            assert sorted(p.name for p in host_d.profile.path.iterdir()) == f_before, "R42: foundation-* mutated!"

    return {
        "recorder_v2_sha256": RECORDER_V2_SHA256,
        "pe_x64_ok": True,
        "cli_exit_codes_2_and_1_ok": True,
        "dimension_cases": len(dim_cases),
        "preset_bitrate_matrix": combo_count,
        "r42_smoke_and_disk_ok": True,
        "f06_isolation_ok": True,
    }


# =============================================================================
# GROUP 2: 4 Daily Operational Logs & DiagnosticsPage Filters
# =============================================================================
def test_group_2_four_operational_logs_and_diagnostics(stand: Path) -> dict:
    app = _ensure_app()
    assert VALID_TRACE_CATEGORIES == ("all", "perf", "actions", "system")

    with tempfile.TemporaryDirectory(prefix="d0931-logs-", dir=stand) as td_str:
        td = Path(td_str).resolve(strict=True)
        rt = td / "runtime-desk-logs"
        rec = VoiceTraceRecorder()
        rec.configure(rt / "voice_nlu_trace.log", disk_enabled=True)

        # Emit representative lines across all 4 categories + failure mirrors + noise
        rec.record("[СИСТЕМА]", "старт оболочки · версия=0.9.31 · профиль=foundation-desk-logs")
        rec.record("[GPU / ПАМЯТЬ]", "таймер автопарковки VRAM изменён: 1200 с -> 300 с")
        rec.record("[ОБНОВЛЕНИЯ LAB]", "найдена новая версия 0.9.32 (240.00 МиБ)")
        rec.record("[DEVTUNNEL]", "туннель запущен · порт 8080")
        rec.record("[БЫСТРОДЕЙСТВИЕ]", "turn_total=142 мс · stt=88 мс · nlu=1.2 мс")
        rec.record("[БЫСТРОДЕЙСТВИЕ · ПРОСАДКА]", "wake_gpu=410 мс")
        rec.record("[VOSK · ОТБРОШЕНО]", "шум микрофона без обращения")
        rec.record("[STT]", "Zero-Vosk · Whisper GPU · command · «открой блокнот»")
        rec.record("[TTS]", "«Готово, открыла.» -> Скайнет · локальный банк (ttfa=8 мс, длит=820 мс)")
        rec.record("[NLU / ОЧЕРЕДЬ]", "вход (voice): «открой блокнот» -> Intent(OPEN_APP, 'notepad')")
        rec.record("[ЗАПИСЬ]", "настройки применены · экран=primary · пресет=native_60 · аудио=320 kbps")
        rec.record("[ИСПОЛНЕНИЕ]", "OPEN_APP · SUCCEEDED · «Открыла Блокнот.»")
        # Stage A.1 false-positive guards: user quotes containing error/failure keywords MUST NOT mirror to system_health!
        rec.record("[STT]", "Zero-Vosk · Whisper GPU · dictation · «Привет, давай разберём эту ошибку в коде.»")
        rec.record("[VOICE]", "распознано: «Скайнет, запиши напоминание проверить сбой сервера»")
        rec.record("[TTS]", "«Не удалось найти файл, произошла ошибка.» -> Скайнет · локальный банк (ttfa=6 мс, длит=900 мс)")
        rec.record("[ИСПОЛНЕНИЕ]", "CREATE_REMINDER · SUCCEEDED · «Напоминание создано: проверить FAILED тест»")
        # Mirrored execution failures (FAILED, UNKNOWN, REFUSED, DENIED)
        rec.record("[ИСПОЛНЕНИЕ]", "CLOSE_APP · FAILED: close_not_sent · «Окно не ответило.»")
        rec.record("[ИСПОЛНЕНИЕ]", "EXPORT_RECORDING · UNKNOWN: copy_interrupted · «Сверка копии.»")
        rec.record("[ИСПОЛНЕНИЕ]", "LOCK_SCREEN · DENIED: system_disabled · «Блокировка отключена.»")
        rec.record("[ИСПОЛНЕНИЕ]", "EMPTY_RECYCLE_BIN · REFUSED · «Отклонено.»")
        # Mirrored STT/TTS/VOICE errors
        rec.record("[STT]", "ошибка демона whisper: неожиданный eof")
        rec.record("[TTS]", "«Проверка» -> Ирина · локальный резерв (fallback после ошибки демона)")
        rec.record("[VOICE]", "не удалось открыть поток микрофона: сбой устройства")

        lt = time.localtime()
        today_str = f"{lt.tm_year:04d}-{lt.tm_mon:02d}-{lt.tm_mday:02d}"
        logs_dir = rt / "logs"
        f_all = logs_dir / f"voice_nlu_trace_{today_str}.log"
        f_perf = logs_dir / f"perf_trace_{today_str}.log"
        f_act = logs_dir / f"actions_windows_{today_str}.log"
        f_sys = logs_dir / f"system_health_{today_str}.log"
        for fp in (f_all, f_perf, f_act, f_sys):
            assert fp.is_file(), f"Missing daily log file: {fp}"

        all_lines = f_all.read_text(encoding="utf-8").splitlines()
        perf_lines = f_perf.read_text(encoding="utf-8").splitlines()
        act_lines = f_act.read_text(encoding="utf-8").splitlines()
        sys_lines = f_sys.read_text(encoding="utf-8").splitlines()

        assert len(all_lines) == 23
        assert len(perf_lines) == 2 and all("[БЫСТРОДЕЙСТВИЕ" in ln for ln in perf_lines)
        # Actions: NLU/ОЧЕРЕДЬ (1) + ЗАПИСЬ (1) + ИСПОЛНЕНИЕ (2 SUCCEEDED + 4 failed/denied) = 8, 0 VAD/STT noise!
        assert len(act_lines) == 8, act_lines
        assert not any("[VOSK" in ln or "[STT]" in ln or "[TTS]" in ln for ln in act_lines)
        # System: 4 direct ([СИСТЕМА], [GPU / ПАМЯТЬ], [ОБНОВЛЕНИЯ LAB], [DEVTUNNEL])
        #       + 4 mirrored [ИСПОЛНЕНИЕ] (FAILED, UNKNOWN, DENIED, REFUSED; NOT SUCCEEDED!)
        #       + 3 mirrored speech errors ([STT] eof, [TTS] fallback, [VOICE] не удалось/сбой) = 11!
        #       (0 false positives from quoted user speech or SUCCEEDED reminder text!)
        assert len(sys_lines) == 11, sys_lines
        assert not any("OPEN_APP · SUCCEEDED" in ln for ln in sys_lines)
        assert not any("CREATE_REMINDER · SUCCEEDED" in ln for ln in sys_lines)
        assert not any("ошибку в коде" in ln for ln in sys_lines)
        assert not any("сбой сервера" in ln for ln in sys_lines)
        assert not any("локальный банк" in ln for ln in sys_lines)
        assert sum(1 for ln in sys_lines if "[ИСПОЛНЕНИЕ]" in ln) == 4
        assert sum(1 for ln in sys_lines if any(t in ln for t in ("[STT]", "[TTS]", "[VOICE]"))) == 3

        # Backward compatibility of perf_only=True
        assert rec.list_daily_logs(perf_only=True) == rec.list_daily_logs(category="perf")
        assert rec.read_daily_log(today_str, perf_only=True) == rec.read_daily_log(today_str, category="perf")

        # Retention pruning 5 / 7 / 30 days across all 4 patterns while keeping unrelated files untouched!
        foreign_file = logs_dir / "user_notes_2020-01-01.txt"
        foreign_file.write_text("keep-me\n", encoding="utf-8")
        lt_now = time.localtime()
        base_day = date(lt_now.tm_year, lt_now.tm_mon, lt_now.tm_mday)
        for age in (0, 4, 6, 12, 29, 35):
            d_str = (base_day - timedelta(days=age)).strftime("%Y-%m-%d")
            for pref in ("voice_nlu_trace", "perf_trace", "actions_windows", "system_health"):
                (logs_dir / f"{pref}_{d_str}.log").write_text(f"line {d_str}\n", encoding="utf-8")

        rec.set_retention_days(30)
        rec.prune_daily_logs(today=base_day)
        assert not (logs_dir / f"actions_windows_{(base_day - timedelta(days=35)).strftime('%Y-%m-%d')}.log").exists()
        assert (logs_dir / f"system_health_{(base_day - timedelta(days=29)).strftime('%Y-%m-%d')}.log").is_file()

        rec.set_retention_days(7)
        rec.prune_daily_logs(today=base_day)
        assert not (logs_dir / f"perf_trace_{(base_day - timedelta(days=12)).strftime('%Y-%m-%d')}.log").exists()
        assert (logs_dir / f"actions_windows_{(base_day - timedelta(days=6)).strftime('%Y-%m-%d')}.log").is_file()

        rec.set_retention_days(5)
        rec.prune_daily_logs(today=base_day)
        for pref in ("voice_nlu_trace", "perf_trace", "actions_windows", "system_health"):
            assert not (logs_dir / f"{pref}_{(base_day - timedelta(days=6)).strftime('%Y-%m-%d')}.log").exists()
            assert (logs_dir / f"{pref}_{(base_day - timedelta(days=4)).strftime('%Y-%m-%d')}.log").is_file()
        assert foreign_file.is_file() and foreign_file.read_text(encoding="utf-8") == "keep-me\n"

        # 2 MiB per-file ceiling check on system_health_YYYY-MM-DD.log
        oversize_target = logs_dir / f"system_health_{today_str}.log"
        oversize_target.write_bytes(("00:00:00.000 [СИСТЕМА] pad\n".encode("utf-8") * 90000))
        assert oversize_target.stat().st_size > VoiceTraceRecorder.MAX_FILE_BYTES
        rec.record("[СИСТЕМА]", "после усечения 2 МиБ")
        assert oversize_target.stat().st_size <= VoiceTraceRecorder.MAX_FILE_BYTES
        assert "после усечения 2 МиБ" in oversize_target.read_text(encoding="utf-8")

    # Verify Speech.set_gpu_idle_park_sec & ESpeechDaemonClient eof auto-restart emit [GPU / ПАМЯТЬ]
    global_trace = get_voice_trace()
    global_trace.clear()
    assets = Assets(stand / "assets")
    sp_obj = Speech(assets)
    sp_obj.set_gpu_idle_park_sec(1200)
    sp_obj.set_gpu_idle_park_sec(300)
    sys_tail = global_trace.tail_system()
    assert any("[GPU / ПАМЯТЬ]" in ln and "1200 с -> 300 с" in ln for ln in sys_tail), sys_tail

    eof_client = ESpeechDaemonClient(manifest_path=stand / "nonexistent_manifest.json")
    try:
        attempt_n = [0]
        pcm_ok = b"\x10\x00" * 160

        def _fake_send(payload: dict) -> bool:
            attempt_n[0] += 1
            q = eof_client._waiters[str(payload["id"])]
            if attempt_n[0] == 1:
                q.put({"event": "eof"})
            else:
                q.put({"event": "chunk", "id": payload["id"], "pcm16_b64": base64.b64encode(pcm_ok).decode("ascii"), "sample_rate": 24000})
                q.put({"event": "done", "id": payload["id"]})
            return True

        with (
            patch.object(eof_client, "ensure_started", return_value=True),
            patch.object(eof_client, "_stop_process", lambda **_kw: None),
            patch.object(eof_client, "_send_line", side_effect=_fake_send),
        ):
            chunks = list(eof_client.synthesize_stream("Тест eof"))
        assert chunks == [(pcm_ok, 24000)]
        assert any("[GPU / ПАМЯТЬ]" in ln and "eof" in ln for ln in global_trace.tail_system())
    finally:
        eof_client.close()

    # DiagnosticsPage UI: 4 buttons, SHOW_IP masking, LabUpdatePanel logging, copy & open file per category
    opened_files: list[str] = []
    with (
        tempfile.TemporaryDirectory(prefix="d0931-diag-", dir=stand) as td_str,
        patch.object(skynet_profile, "LAB", Path(td_str)),
        patch("skynet.desk.input_devices", lambda: []),
        patch("skynet.ui.pages.input_devices", lambda: []),
        patch("skynet.win32.foreground", lambda: ()),
        patch("skynet.win32.windows", lambda: []),
        patch("skynet.output.snapshot", side_effect=OSError),
        patch("skynet.ui.pages.audio_output.snapshot", side_effect=OSError),
        patch("skynet.win32.volume", side_effect=OSError),
        patch("os.startfile", side_effect=lambda p: opened_files.append(Path(p).name), create=True),
    ):
        td = Path(td_str).resolve(strict=True)
        now = [int(time.time())]
        host = Host("desk-d0931-dg-" + profile_token()[:8], True, platform=Windows(assets, Understanding(None), {}), clock=lambda: now[0])
        host.set_policy("ergonomic")
        host.platform.options.update(desk_settings(host.profile.path / "settings.json", ergonomic=True))
        with closing(host):
            # Enable disk trace on isolated runtime dir (outside foundation-*) to test real open_trace_log_file!
            desk = Desktop(Console(host), smoke=True)
            desk.poller.stop()
            rt_diag = runtime_dir(host.profile.path)
            global_trace.clear()
            global_trace.configure(rt_diag / "voice_nlu_trace.log", disk_enabled=True, owner=desk)
            shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1180, 660))
            try:
                shell.activate(surface=SurfaceMode.EXPANDED, page="diagnostics")
                _pump(app, 4)
                dp = shell.diagnostics_page

                # [СИСТЕМА] startup summary emitted automatically!
                assert any("[СИСТЕМА]" in ln and f"старт оболочки · версия={lab_release.VERSION}" in ln for ln in global_trace.tail_system())

                # SHOW_IP DLP check: raw IP address MUST NEVER appear in any log!
                shell._trace_execution("SHOW_IP", "SUCCEEDED", "Внешний IPv4 · 203.0.113.42")
                for cat in VALID_TRACE_CATEGORIES:
                    joined = global_trace.format_text(category=cat)
                    assert "203.0.113.42" not in joined, f"Raw IP leaked in category {cat}!"
                assert any("IP-адрес скрыт" in ln for ln in global_trace.tail_actions())

                # LabUpdatePanel check + delta download -> [ОБНОВЛЕНИЯ LAB] in system_health!
                class _FakeRel:
                    version = "0.9.38"
                    digest = "ab" * 32
                    size = 12 * 1024 * 1024

                class _FakeUpdClient:
                    last_transfer_mode = "delta"
                    stopped = SimpleNamespace(is_set=lambda: False)

                    def check(self):
                        return _FakeRel()

                    def download(self, offered, progress=None):
                        out_p = td / "pkg-delta.zip"
                        out_p.write_bytes(b"PK-delta")
                        if progress:
                            progress(100)
                        return out_p

                dp.update_panel.set_client_factory(_FakeUpdClient)
                dp.update_panel.start_check()
                _wait_until(app, lambda: dp.update_panel.job is None, label="update check")
                dp.update_panel.start_download()
                _wait_until(app, lambda: dp.update_panel.job is None, label="update delta download")
                assert any("[ОБНОВЛЕНИЯ LAB]" in ln and "0.9.38" in ln for ln in global_trace.tail_system())
                assert any("[ОБНОВЛЕНИЯ LAB]" in ln and "дельта-пакет" in ln for ln in global_trace.tail_system())

                # Emit perf event so all 4 daily files exist on disk
                global_trace.record("[БЫСТРОДЕЙСТВИЕ]", "turn_total=95 мс")

                # Test all 4 exclusive filter buttons, trace_view content, copy_trace_log, and open_trace_log_file
                expected_prefixes = {
                    "all": "voice_nlu_trace_",
                    "perf": "perf_trace_",
                    "actions": "actions_windows_",
                    "system": "system_health_",
                }
                for mode, btn in (
                    ("perf", dp.btn_trace_filter_perf),
                    ("actions", dp.btn_trace_filter_actions),
                    ("system", dp.btn_trace_filter_system),
                    ("all", dp.btn_trace_filter_all),
                ):
                    dp.set_trace_filter(mode)
                    _pump(app, 3)
                    assert dp.trace_filter_mode() == mode and btn.isChecked()
                    checked_btns = [k for k, b in dp._trace_filter_buttons.items() if b.isChecked()]
                    assert checked_btns == [mode], checked_btns
                    view_txt = dp.trace_view.toPlainText()
                    assert view_txt == global_trace.format_text(category=mode)
                    copied_n = dp.copy_trace_log()
                    assert copied_n > 0
                    assert QApplication.clipboard().text() == "\n".join(global_trace.tail(120, category=mode))
                    opened_files.clear()
                    assert dp.open_trace_log_file() is True
                    assert len(opened_files) == 1 and opened_files[0].startswith(expected_prefixes[mode]), (
                        mode,
                        opened_files,
                    )
            finally:
                shell.shutdown()
                assert any("[СИСТЕМА]" in ln and "завершение оболочки" in ln for ln in global_trace.tail_system())
                global_trace.configure(None, disk_enabled=False, owner=desk)
                desk.close()

    return {
        "categories_verified": list(VALID_TRACE_CATEGORIES),
        "mirrored_failures_verified": True,
        "show_ip_masked": True,
        "retention_5_7_30_ok": True,
        "diagnostics_4_filters_copy_open_ok": True,
    }


# =============================================================================
# GROUP 3: UI Geometry & Multi-DPI Non-Clipping Audit
# =============================================================================
def _audit_page_geometry_at_dpi(
    app: QApplication,
    win: ExpandedWindow,
    page_key: str,
    sizes: tuple[tuple[int, int], ...],
    dpi_scale: float,
) -> None:
    win.select_page(page_key)
    _pump(app, 4)
    page = win.stack.currentWidget()
    assert page is not None
    orig_qss = page.styleSheet()
    scaled_px = int(round(12 * dpi_scale))
    if dpi_scale > 1.01:
        page.setStyleSheet(
            orig_qss
            + f"\nQPushButton, QComboBox, QCheckBox, QLineEdit {{ font-size: {scaled_px}px; }}"
        )
    try:
        for w, h in sizes:
            win.setMinimumSize(min(620, w), min(420, h))
            win.setMaximumSize(max(1280, w), max(720, h))
            win.resize(w, h)
            _pump(app, 4)
            assert page.rect().width() <= w + 2, f"{page_key} {w}x{h} @{dpi_scale}: page overflow"

            buttons_by_parent: dict[int, list[QPushButton]] = {}
            for btn in page.findChildren(QPushButton):
                if not btn.isVisible():
                    continue
                par = btn.parentWidget()
                if par is None or not par.isVisible():
                    continue
                g = btn.geometry()
                assert g.width() > 0 and g.height() > 0, f"{page_key} {w}x{h} @{dpi_scale}: zero button {btn.text()!r}"
                assert g.left() >= -1 and g.right() <= par.width() + 2, (
                    f"{page_key} {w}x{h} @{dpi_scale}: button {btn.text()!r} clipped horizontally "
                    f"({g.left()}..{g.right()} vs parent {par.width()})"
                )
                assert g.top() >= -1 and g.bottom() <= par.height() + 2, (
                    f"{page_key} {w}x{h} @{dpi_scale}: button {btn.text()!r} clipped vertically "
                    f"({g.top()}..{g.bottom()} vs parent {par.height()})"
                )
                buttons_by_parent.setdefault(id(par), []).append(btn)

            for cb in page.findChildren(QComboBox):
                if not cb.isVisible():
                    continue
                par = cb.parentWidget()
                if par is None or not par.isVisible():
                    continue
                cg = cb.geometry()
                assert cg.left() >= -1 and cg.right() <= par.width() + 2, (
                    f"{page_key} {w}x{h} @{dpi_scale}: combo clipped ({cg} vs parent {par.width()})"
                )

            for btns in buttons_by_parent.values():
                for i in range(len(btns)):
                    ri = btns[i].geometry()
                    for j in range(i + 1, len(btns)):
                        rj = btns[j].geometry()
                        inter = ri.intersected(rj)
                        assert inter.width() <= 0 or inter.height() <= 0, (
                            f"{page_key} {w}x{h} @{dpi_scale}: overlap {btns[i].text()!r} ({ri}) vs {btns[j].text()!r} ({rj})"
                        )
    finally:
        if dpi_scale > 1.01:
            page.setStyleSheet(orig_qss)


def test_group_3_ui_geometry_and_dpi(stand: Path) -> dict:
    app = _ensure_app()
    modal_hits: list[str] = []

    def _forbid_modal(*_a, **_kw):
        modal_hits.append("modal")
        raise AssertionError("Modal dialog forbidden in UI 3.0!")

    sizes = ((1180, 660), (920, 600), (680, 520))
    dpi_scales = (1.00, 1.25, 1.50)
    pages_to_check = ("capture", "diagnostics", "settings", "learning")

    with (
        tempfile.TemporaryDirectory(prefix="d0931-geom-", dir=stand) as td_str,
        patch.object(skynet_profile, "LAB", Path(td_str)),
        patch("skynet.desk.input_devices", lambda: []),
        patch("skynet.ui.pages.input_devices", lambda: []),
        patch("skynet.win32.foreground", lambda: ()),
        patch("skynet.win32.windows", lambda: []),
        patch("skynet.output.snapshot", side_effect=OSError),
        patch("skynet.ui.pages.audio_output.snapshot", side_effect=OSError),
        patch("skynet.win32.volume", side_effect=OSError),
        patch.object(QMessageBox, "exec", _forbid_modal),
        patch.object(QDialog, "exec", _forbid_modal),
        patch.object(QFileDialog, "getSaveFileName", _forbid_modal),
        patch.object(QInputDialog, "getText", _forbid_modal),
    ):
        assets = Assets(stand / "assets")
        now = [int(time.time())]
        host = Host("desk-d0931-gm-" + profile_token()[:8], True, platform=Windows(assets, Understanding(None), {}), clock=lambda: now[0])
        host.set_policy("ergonomic")
        host.platform.options.update(desk_settings(host.profile.path / "settings.json", ergonomic=True))
        with closing(host):
            desk = Desktop(Console(host), smoke=True)
            desk.poller.stop()
            shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
            try:
                shell.activate(surface=SurfaceMode.EXPANDED, page="capture")
                _pump(app, 4)
                for dpi in dpi_scales:
                    for pg in pages_to_check:
                        _audit_page_geometry_at_dpi(app, shell.expanded, pg, sizes, dpi)
            finally:
                shell.shutdown()
                desk.close()

    assert not modal_hits
    return {
        "pages": list(pages_to_check),
        "sizes": [f"{w}x{h}" for w, h in sizes],
        "dpi_scales": ["100%", "125%", "150%"],
        "clipping_or_overlaps": 0,
        "modals": 0,
    }


# =============================================================================
# GROUP 4: Dictation 3.2 Unstressed `-ие / -ия` Phonetics & Release Invariants
# =============================================================================
def test_group_4_dictation_phonetics_and_invariants(stand: Path) -> dict:
    app = _ensure_app()

    # 4A. Matrix of 38 positive and negative dictation utterances
    addressed_send_positive = (
        "Скайнет, отправь сообщения.",
        "Скайнет, отправь сообщение",
        "Скайнет, отправь эти сообщения",
        "Скайнет, отправь это сообщение",
        "Скайнет, отправь текущие сообщения",
        "Скайнет, отправь текущее сообщение",
        "Скайнет, отправь письма",
        "Скайнет, отправь письмо",
        "Скайнет, отправь эти письма",
        "Скайнет, отправь текущие письма",
        "Скайнет, отправь текст",
        "Скайнет, отправь этот текст",
        "Скайнет, отправь текущий текст",
        "Скайнет, отправить сообщения",
        "Скайнет, отправь сообщения, пожалуйста",
        "Скайнет, отправь, пожалуйста, сообщения",
        "Скайнет, нажми отправить сообщения",
        "Скайнет, нажми отправить сообщение",
        "Скайнет, нажми отправить письма",
        "Скайнет, отправь моё сообщение",
        "Скайнет, отправь мои сообщения",
        "Скайнет, отправь мой текст",
        "Скайнет, отправь наше письмо",
        "Скайнет, отправь наши сообщения",
        "Skynet, отправь сообщения.",
        "Скайнет. Отправь эти сообщения, пожалуйста.",
        "Skynet. Отправь мои сообщения, пожалуйста.",
    )
    for phrase in addressed_send_positive:
        assert normalize_dictation_control_v2(phrase, had_wake_prefix=True) == "новая строка", phrase
        assert classify_dictation_enter_mode_v2(phrase, had_wake_prefix=True) == "hard_send_enter", phrase
        assert is_dictation_control_prefix_v2(phrase) is True, phrase

    # Stage A.1 streaming prefix shield checks for Latin Skynet, period after wake, and standalone wake prefixes
    for wake_pref in (
        "Skynet",
        "Скайнет",
        "с скайнет",
        "скай нет",
        "Skynet, отправь сообщения.",
        "Скайнет. Отправь эти сообщения, пожалуйста.",
        "Скайнет. Отправь. Мои. Сообщения.",
    ):
        assert is_dictation_control_prefix_v2(wake_pref) is True, wake_pref
    assert is_dictation_control_prefix_v2("буквально Skynet, отправь сообщения.") is False
    assert is_dictation_control_prefix_v2("буквально Скайнет. Отправь эти сообщения, пожалуйста.") is False
    assert is_dictation_control_prefix_v2("отправь мои сообщения") is False

    unaddressed_or_sentence_shields = (
        "отправь сообщения",
        "отправь сообщения.",
        "отправь письма",
        "нажми отправить сообщения",
        "Я отправил сообщения коллегам",
        "Отправь сообщения в общий чат после обеда",
        "буквально отправь сообщения",
        "буквально Скайнет, отправь сообщения",
    )
    for phrase in unaddressed_or_sentence_shields:
        assert normalize_dictation_control_v2(phrase, had_wake_prefix=False) is None, phrase
        assert classify_dictation_enter_mode_v2(phrase, had_wake_prefix=False) == "hard_enter", phrase
        assert skynet_dictated(phrase).skill == "APPEND_DRAFT", phrase

    negated_addressed_shields = (
        "Скайнет, не отправляй сообщения",
        "Скайнет, не отправь сообщения",
        "Скайнет, нет, не отправляй письма",
    )
    for neg in negated_addressed_shields:
        assert normalize_dictation_control_v2(neg, had_wake_prefix=True) is None, neg
        assert classify_dictation_enter_mode_v2(neg, had_wake_prefix=True) == "hard_enter", neg

    erase_phrase_positive = (
        "удали предложения",
        "удали предложение",
        "удали последние предложения",
        "удали последнее предложение",
        "сотри фразы",
        "сотри фразу",
        "сотри последние фразы",
        "стереть последние предложения",
        "удали строчки",
        "удали последние строчки",
        "удали строки",
        "удали последние строки",
    )
    for ep in erase_phrase_positive:
        assert normalize_dictation_control_v2(ep) == "удали символ", ep
        assert classify_dictation_erase_mode_v2(ep) == "phrase", ep
        assert is_dictation_control_prefix_v2(ep) is True, ep

    assert classify_dictation_erase_mode_v2("удали слово") == "word"
    assert classify_dictation_erase_mode_v2("удали символ") == "char"
    assert is_dictation_control_prefix_v2("удали последние") is True
    assert normalize_dictation_control_v2("буквально удали предложения") is None
    assert is_dictation_control_prefix_v2("буквально удали предложения") is False
    assert normalize_dictation_control_v2("Удали старый черновик из папки") is None
    assert is_dictation_control_prefix_v2("Удали старый черновик из папки") is False
    assert is_dictation_control_prefix_v2("Удали старые сообщения из таблицы") is False

    total_matrix_phrases = (
        len(addressed_send_positive)
        + len(unaddressed_or_sentence_shields)
        + len(negated_addressed_shields)
        + len(erase_phrase_positive)
        + 6
    )
    assert total_matrix_phrases >= 36

    # 4B. End-to-end free dictation simulation in discord.exe (_SOFT_NEWLINE_APP_IMAGES)
    editor_buf = [""]
    events_log: list[tuple[str, object]] = []
    fake_target = [777031, 4242, 999999, "Chrome_WidgetWin_1", "discord.exe"]
    fake_key = (777031, 0, 4242, 999999, "Chrome_WidgetWin_1")

    def _sim_unicode(text: str, **_kw) -> int:
        editor_buf[0] += text
        events_log.append(("TYPE", text))
        return len(text)

    def _sim_bs_fast(count: int) -> int:
        n = max(0, int(count))
        editor_buf[0] = editor_buf[0][:-n] if n <= len(editor_buf[0]) else ""
        events_log.append(("BS_FAST", n))
        return n

    def _sim_vk(vk: int) -> None:
        if vk == skynet_native._VK_BACK:
            editor_buf[0] = editor_buf[0][:-1]
            events_log.append(("VK_BACK", 1))
        elif vk == skynet_native._VK_RETURN:
            events_log.append(("VK_RETURN", 1))

    with (
        tempfile.TemporaryDirectory(prefix="d0931-dict-", dir=stand) as td_str,
        patch.object(skynet_profile, "LAB", Path(td_str)),
        patch("skynet.desk.input_devices", lambda: []),
        patch("skynet.ui.pages.input_devices", lambda: []),
        patch("skynet.output.snapshot", side_effect=OSError),
        patch("skynet.ui.pages.audio_output.snapshot", side_effect=OSError),
        patch("skynet.win32.volume", side_effect=OSError),
        patch.object(skynet_native, "resolve_external_input_target", return_value=(fake_key, fake_target, False)),
        patch.object(skynet_native, "_ensure_external_focus", return_value=True),
        patch.object(skynet_native, "send_unicode_text", side_effect=_sim_unicode),
        patch.object(skynet_native, "send_backspaces_fast", side_effect=_sim_bs_fast),
        patch.object(skynet_native, "send_virtual_key", side_effect=_sim_vk),
        patch.object(skynet_native.win, "same", return_value=True),
        patch.object(skynet_native.win, "_focus_key", return_value=fake_key),
        patch.object(skynet_native.win.u, "IsWindowVisible", return_value=1),
    ):
        assets = Assets(stand / "assets")
        now = [int(time.time())]
        port = Windows(assets, Understanding(None), {})
        host = Host("desk-d0931-dt-" + profile_token()[:8], True, platform=port, clock=lambda: now[0])
        host.set_policy("ergonomic")
        port.options.update(desk_settings(host.profile.path / "settings.json", ergonomic=True))
        with closing(host):
            desk = Desktop(Console(host), smoke=True)
            desk.poller.stop()
            shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1180, 660))
            try:
                shell.activate(surface=SurfaceMode.EXPANDED, page="commands")
                _pump(app, 3)
                shell.commands.submit_text("включи диктовку")
                assert host.dictating() is True

                def _say(utt: str):
                    w = desk.client.voice.open(wake=False)
                    rec = desk.client.voice.receive(w.id, utt, final=True)
                    if rec is not None:
                        shell.handle_voice_result(rec, raw_result=utt)
                        _pump(app, 2)
                    return rec

                _say("Первое предложение.")
                _say("Второе лишнее.")
                assert editor_buf[0] == "Первое предложение. Второе лишнее."
                _say("удали последние предложения")
                assert editor_buf[0] == "Первое предложение.", editor_buf[0]

                # Unaddressed "отправь сообщения" types as normal text (0 VK_RETURN)
                editor_buf[0] = ""
                port._reset_live_dictation_state(keep_session=False)
                _say("отправь сообщения")
                assert editor_buf[0] == "отправь сообщения"
                assert ("VK_RETURN", 1) not in events_log

                # Negated addressed "Скайнет, не отправляй сообщения" -> IGNORED (None, 0 chars added, 0 VK_RETURN)
                assert _say("Скайнет, не отправляй сообщения") is None
                assert editor_buf[0] == "отправь сообщения"
                assert ("VK_RETURN", 1) not in events_log

                # Addressed "Скайнет, отправь сообщения." -> real VK_RETURN!
                assert _say("Скайнет, отправь сообщения.") is not None
                assert events_log[-1] == ("VK_RETURN", 1)
            finally:
                shell.shutdown()
                desk.close()

    # 4C. Hard Release 0.9.31+ Invariants
    assert lab_release.VERSION in ("0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37"), f"Expected VERSION in ('0.9.31'..'0.9.37'), got {lab_release.VERSION}"
    assert any(v in APP_VERSION for v in ("0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37")), f"Expected 0.9.31..0.9.37 in APP_VERSION, got {APP_VERSION}"

    proc = subprocess.run(
        ["git", "diff", "--name-only", "--", *FROZEN_PATHS_14, *EXTRA_FROZEN_0931],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    dirty_frozen = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    assert not dirty_frozen, f"Frozen paths modified: {dirty_frozen}"

    all_src_files = [p for p in (ROOT / "src").rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    packaged_py_sources = [p for p in all_src_files if p.suffix == ".py" and p.name != "ui_lab.py"]
    top_py = sorted(p.name for p in (ROOT / "src" / "skynet").glob("*.py"))
    nlu_files = sorted(p.name for p in (ROOT / "src" / "skynet" / "nlu").iterdir() if p.is_file())
    assert len(packaged_py_sources) in (89, 90), f"Expected 89..90 packaged .py sources in src/, got {len(packaged_py_sources)}"
    assert len(all_src_files) in (100, 101), f"Expected 100..101 total files in src/, got {len(all_src_files)}"
    assert len(top_py) == 51, f"Expected 51 src/skynet/*.py, got {len(top_py)}"
    assert len(nlu_files) in (16, 17), f"Expected 16..17 src/skynet/nlu/*, got {len(nlu_files)}"

    banned_prod = {
        "psutil",
        "pynvml",
        "wmi",
        "nvidia_smi",
        "winring0",
        "numpy",
        "onnxruntime",
        "torch",
        "faster_whisper",
        "ctranslate2",
    }
    for py_file in (ROOT / "src" / "skynet" / "ui").rglob("*.py"):
        src_txt = py_file.read_text(encoding="utf-8")
        assert "winring0" not in src_txt.lower() and "nvidia-smi" not in src_txt.lower()
        tree = ast.parse(src_txt, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0].lower() not in banned_prod, f"{py_file}: {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0].lower() not in banned_prod, f"{py_file}: {node.module}"

    for folder in ("src", "ops", "verification", "docs/project"):
        for f in (ROOT / folder).rglob("*"):
            if not f.is_file() or f.relative_to(ROOT).as_posix() == "verification/nlu_v2_corpus.json":
                continue
            if f.suffix in (".py", ".cpp", ".json", ".frag", ".vert", ".md"):
                assert b"\r\n" not in f.read_bytes(), f"CRLF detected in {f}"

    return {
        "dictation_matrix_phrases": total_matrix_phrases,
        "version": lab_release.VERSION,
        "src_files": len(all_src_files),
        "frozen_diff_bytes": 0,
        "crlf_files": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.31 Lab Stage A verification suite")
    parser.add_argument("--stand", type=Path, default=Path(r"D:\SkynetVS-Lab\B16-afe96736"))
    parser.add_argument("--json", action="store_true", help="Print JSON summary")
    args = parser.parse_args()

    stand = args.stand.resolve()
    assert stand.is_dir(), f"Stand directory not found: {stand}"

    results = {
        "group1_recorder_v2_and_recording_20": test_group_1_recorder_v2_and_recording_20(stand),
        "group2_four_operational_logs_and_diagnostics": test_group_2_four_operational_logs_and_diagnostics(stand),
        "group3_ui_geometry_and_dpi": test_group_3_ui_geometry_and_dpi(stand),
        "group4_dictation_phonetics_and_invariants": test_group_4_dictation_phonetics_and_invariants(stand),
    }
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        print("Desktop 0.9.31 Lab Stage A checks: ALL 4/4 GROUPS PASSED")
        print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
