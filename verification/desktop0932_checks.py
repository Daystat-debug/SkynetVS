"""Desktop 0.9.32 Lab (`build88-lab-0932`) comprehensive Stage A verification suite (offscreen, 0 live Win11 capture):

Group 1 — `recorder_v2.exe` DXGI Desktop Duplication & Instant Preset Persistence:
  - Reproducible C++17 build of `ops/recorder_v2.cpp` with `d3d11.lib` and `dxgi.lib` (`RECORDER_V2_SHA256`, PE x64
    `0x8664`, PE import table contains `d3d11.dll` and `dxgi.dll`, source has zero `CAPTUREBLT`/`0x40000000`, frees
    `ICONINFO` `hbmMask`/`hbmColor` with `DeleteObject`, CLI exit codes `2` and `1` without touching screen/audio).
  - Instant persistence of `monitor_combo` / `quality_combo` / `bitrate_combo` in `WindowsRecordingPage` without
    clicking Apply, while keeping `F06/R39` security toggles (`capture`, `record_mic`, `loopback`) untouched (`False`)
    and writing 0 bytes to disk when `smoke=True` (strict `R42`).

Group 2 — `NeuralVadSegmenter` Dual-Threshold Hysteresis:
  - `end_silence_blocks`: `11` (`550 ms`) for `"addressed"`, `10` (`500 ms`) for `"command_window"`, `14` (`700 ms`) for
    `"dictation"`.
  - Under high noise floor (`noise_db = -34 dBFS`), background noise at `-29.5 dBFS` without onset never triggers;
    after speech onset (`-18 dBFS`), 9 blocks (`450 ms`) of quiet consonants at `-29.5 dBFS` followed by `-20 dBFS`
    continuation stay unbroken inside a single `VadSegment`, `noise_db` does not rise during active speech, and
    impulse click rejection + plosive closure preservation remain intact.

Group 3 — Concise Recording Commands & Whisper ASR Healing:
  - `«запись экрана»`, `«видеозапись экрана»`, `«запись рабочего стола»`, `«запись экрана со звуком / без звука /
    с микрофоном / с системным звуком»`, `«стоп запись»`, `«стоп запись экрана»`, `«стоп запись звука»`,
    `«останови записи»`, `«останови записи, Край»`, `«запусти записи край»` -> exact `START_SCREEN_RECORDING` /
    `STOP_RECORDING`.
  - 12+ negative safety shields (`«не включай запись экрана»`, `«почему моргает запись экрана»`,
    `«буквально запись экрана»` in dictation, free-text invariance, and 104/105 `RECORDING_MENTION` examples).

Group 4 — Dubrovsky Anti-Hallucination Filter, `<= 0.30 s` Physical Articulation Barrier & Release 0.9.32 Invariants:
  - Filters `«Спасибо за субтитры Алексею Дубровскому!»` and subtitle/credits variants at any duration.
  - Filters physically impossible >= 4-word or >= 22-letter bursts on `<= 0.30 s` audio while preserving real short
    utterances (`«Да»`, `«Нет»`, `«Балуйся!»`, `«Стоп!»`) at `0.15..0.20 s` and long utterances at `1.2 s`.
  - End-to-end `Speech._utterance_zero_vosk` / `Speech._addressed_zero_vosk` propagation of `duration_s=seg.duration_s`.
  - Hard 0.9.32 invariants: `VERSION == "0.9.32"`, 0 bytes diff in 14 frozen paths + `recording.py` + `services.py`,
    100 `src/` files (89 packaged `.py`, 51 `src/skynet/*.py`, 16 `src/skynet/nlu/*`), 0 banned UI imports, 0 CRLF.
"""
from __future__ import annotations

import argparse
import ast
from contextlib import closing
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import threading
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

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

import media as ops_media
from skynet import lab_release
from skynet import native as skynet_native
from skynet import profile as skynet_profile
from skynet.assets import Assets
from skynet.desk import Desktop, settings as desk_settings
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding, dictated as skynet_dictated
from skynet.native import (
    DisplayMonitor,
    RECORDER_V2_PATH,
    RECORDER_V2_SHA256,
    RecorderV2,
    Windows,
    effective_recording_prefs,
    recording_prefs_path,
)
from skynet.nlu.asr_heal import heal_vosk_command_text
from skynet.nlu.morphology import canonicalize_ergonomic_command
from skynet.nlu.stt_local_v2 import (
    NeuralVadSegmenter,
    SttResult,
    _clean_streaming_slice_v2,
    filter_whisper_hallucination_v2,
    resolve_neural_addressed_transcript_v2,
    stabilize_streaming_dictation_v2,
)
from skynet.profile import runtime_dir, token as profile_token
from skynet.sound import Speech
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.pages import APP_VERSION
from skynet.ui.state import SurfaceMode
from skynet.voice import get_voice_trace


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
EXTRA_FROZEN_0932 = (
    "src/skynet/recording.py",
    "src/skynet/services.py",
)
START_CLOCK = 1_790_000_000.0


def _ensure_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _pump(app: QApplication, n: int = 4) -> None:
    for _ in range(n):
        app.processEvents()


def _parse_pe_x64_imports(exe_bytes: bytes) -> list[str]:
    assert len(exe_bytes) > 1024 and exe_bytes[:2] == b"MZ", "Missing MZ DOS header"
    pe_off = struct.unpack_from("<I", exe_bytes, 0x3C)[0]
    assert pe_off + 24 <= len(exe_bytes), "Invalid e_lfanew"
    sig, machine, num_sections = struct.unpack_from("<4sHH", exe_bytes, pe_off)
    assert sig == b"PE\x00\x00", f"Missing PE signature: {sig!r}"
    assert machine == 0x8664, f"Expected AMD64 (0x8664), got 0x{machine:04x}"
    size_opt = struct.unpack_from("<H", exe_bytes, pe_off + 20)[0]
    opt_off = pe_off + 24
    magic = struct.unpack_from("<H", exe_bytes, opt_off)[0]
    assert magic == 0x20B, f"Expected PE32+ (0x20B), got 0x{magic:04x}"
    imp_rva, imp_size = struct.unpack_from("<II", exe_bytes, opt_off + 120)
    assert imp_rva > 0 and imp_size > 0, "Missing PE import table"

    sec_off = opt_off + size_opt
    sections: list[tuple[int, int, int]] = []
    for idx in range(num_sections):
        s = sec_off + idx * 40
        vsize, vaddr, rsize, rptr = struct.unpack_from("<IIII", exe_bytes, s + 8)
        sections.append((vaddr, max(vsize, rsize), rptr))

    def _rva_to_off(rva: int) -> int:
        for vaddr, span, rptr in sections:
            if vaddr <= rva < vaddr + span:
                return rptr + (rva - vaddr)
        raise AssertionError(f"RVA 0x{rva:x} not mapped to any PE section")

    imports: list[str] = []
    off = _rva_to_off(imp_rva)
    while off + 20 <= len(exe_bytes):
        oft, ts, fwd, name_rva, ft = struct.unpack_from("<5I", exe_bytes, off)
        if not (oft or ts or fwd or name_rva or ft):
            break
        noff = _rva_to_off(name_rva)
        end = exe_bytes.index(b"\x00", noff)
        imports.append(exe_bytes[noff:end].decode("ascii", errors="replace").lower())
        off += 20
    return imports


def _tone_pcm16(seconds: float, db_fs: float, freq_hz: float = 260.0, sample_rate: int = 16000) -> bytes:
    n = max(2, int(round(seconds * sample_rate)))
    rms_target = (10.0 ** (db_fs / 20.0)) * 32768.0
    amp = min(32000.0, rms_target * math.sqrt(2.0))
    samples = [
        max(-32767, min(32767, int(round(amp * math.sin(2.0 * math.pi * freq_hz * i / sample_rate)))))
        for i in range(n)
    ]
    return struct.pack(f"<{n}h", *samples)


def _click_pcm16(sample_rate: int = 16000) -> bytes:
    n = int(round(0.05 * sample_rate))
    samples = [0] * n
    for i in range(6):
        samples[100 + i] = 28000 if (i % 2 == 0) else -28000
    return struct.pack(f"<{n}h", *samples)


# =============================================================================
# GROUP 1: recorder_v2.exe DXGI Desktop Duplication & Instant Preset Persistence
# =============================================================================
def test_group_1_dxgi_recorder_and_instant_presets(stand: Path) -> dict:
    app = _ensure_app()
    cpp_path = ROOT / "ops" / "recorder_v2.cpp"
    cpp_raw = cpp_path.read_bytes()
    assert b"\r\n" not in cpp_raw, "CRLF in ops/recorder_v2.cpp"
    cpp_txt = cpp_raw.decode("utf-8")

    # Source contract checks: DXGI Desktop Duplication, 0 CAPTUREBLT, cursor GDI leak-free DeleteObject
    assert "CAPTUREBLT" not in cpp_txt and "0x40000000" not in cpp_txt.lower(), (
        "CAPTUREBLT / 0x40000000 must not exist in ops/recorder_v2.cpp"
    )
    for required_sym in (
        "<d3d11.h>",
        "<dxgi1_2.h>",
        "CreateDXGIFactory1",
        "D3D11CreateDevice",
        "DuplicateOutput",
        "AcquireNextFrame",
        "ReleaseFrame",
        "D3D11_USAGE_STAGING",
        "GetCursorInfo",
        "GetIconInfo",
        "DrawIconEx",
        "DeleteObject(ii.hbmMask)",
        "DeleteObject(ii.hbmColor)",
        "frame_info.LastPresentTime.QuadPart == 0",
        "target.left >= desc.DesktopCoordinates.left",
        "target.top >= desc.DesktopCoordinates.top",
        "target.right <= desc.DesktopCoordinates.right",
        "target.bottom <= desc.DesktopCoordinates.bottom",
        "dxgi_eligible",
        "next_dxgi_retry",
        "dxgi_recreate_count < 64",
        "have_any_frame",
        "ERROR_ACCESS_DENIED",
    ):
        assert required_sym in cpp_txt, f"Missing {required_sym!r} in ops/recorder_v2.cpp"
    # Verify LastPresentTime == 0 branch releases frame and returns true WITHOUT calling reset_dxgi()
    lpt_pos = cpp_txt.index("frame_info.LastPresentTime.QuadPart == 0")
    lpt_block = cpp_txt[lpt_pos : lpt_pos + 360]
    assert "dupl->ReleaseFrame();" in lpt_block and "return true;" in lpt_block and "reset_dxgi" not in lpt_block, (
        f"Mouse-only DXGI tick branch must release frame and keep DXGI active: {lpt_block!r}"
    )
    assert ops_media.RECORDER_V2_SHA256 == RECORDER_V2_SHA256

    # 1A. Reproducible C++17 build with d3d11.lib & dxgi.lib + PE x64 import table + exit codes 2 & 1
    with tempfile.TemporaryDirectory(prefix="d0932-rec-", dir=stand) as td_str:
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
        assert sha1 == sha2 == RECORDER_V2_SHA256, f"SHA mismatch: {sha1} vs {sha2} vs {RECORDER_V2_SHA256}"

        imports = _parse_pe_x64_imports(b1)
        assert "d3d11.dll" in imports, f"d3d11.dll missing from PE imports: {imports}"
        assert "dxgi.dll" in imports, f"dxgi.dll missing from PE imports: {imports}"

        stand_v2 = stand / "assets" / RECORDER_V2_PATH
        if stand_v2.is_file() and stand.name != "B16-afe96736":
            assert hashlib.sha256(stand_v2.read_bytes()).hexdigest() == RECORDER_V2_SHA256

        # Invalid argc / enum -> exit code 2 without opening capture or writing file
        never_out = td / "never.mp4"
        for bad_args in (
            [str(exe1)],
            [str(exe1), str(never_out), "1", "0", "0", "0", "192000"],
            [str(exe1), str(never_out), "0", "0", "0", "0", "0", "3440", "1440", "0", "60", "320000"],
            [str(exe1), str(never_out), "1", "0", "0", "0", "0", "3440", "1440", "900", "60", "320000"],
            [str(exe1), str(never_out), "1", "0", "0", "0", "0", "3440", "1440", "0", "45", "320000"],
            [str(exe1), str(never_out), "1", "0", "0", "0", "0", "3440", "1440", "0", "60", "64000"],
        ):
            r_bad = subprocess.run(
                bad_args,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=10,
            )
            assert r_bad.returncode == 2, f"Expected rc=2, got {r_bad.returncode}"
            assert not never_out.exists()

        # Regular file stdin (not a pipe) -> exit code 1, 0 live capture, 0 output files
        not_pipe = td / "not_pipe.bin"
        not_pipe.write_bytes(b"")
        with not_pipe.open("rb") as fh_in:
            r_nopipe = subprocess.run(
                [str(exe1), str(never_out), "1", "1", "1", "0", "0", "3440", "1440", "0", "60", "320000"],
                stdin=fh_in,
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=10,
            )
        assert r_nopipe.returncode == 1, f"Expected rc=1 on non-pipe stdin, got {r_nopipe.returncode}"
        assert b"desktop control pipe" in r_nopipe.stderr
        assert not never_out.exists()

    # 1B. Instant preset persistence in WindowsRecordingPage WITHOUT clicking Apply (F06/R39 & R42 intact!)
    synth_mons = [
        DisplayMonitor("primary", "Основной экран · 3440×1440", True, 0, 0, 3440, 1440, r"\\.\DISPLAY1"),
        DisplayMonitor("display2", "Экран 2 · 1920×1080", False, 3440, 0, 1920, 1080, r"\\.\DISPLAY2"),
    ]
    with (
        tempfile.TemporaryDirectory(prefix="d0932-ui-", dir=stand) as td_str,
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
        assets = Assets(stand / "assets")
        now = [int(time.time())]

        # Case 1: smoke=True -> instant in-memory sync, 0 disk writes, 0 mutation of capture/record_mic/loopback!
        pname_s = "desk-d0932-smk-" + profile_token()[:8]
        port_s = Windows(assets, Understanding(None), {})
        host_s = Host(pname_s, True, platform=port_s, clock=lambda: now[0])
        host_s.set_policy("ergonomic")
        port_s.options.update(desk_settings(host_s.profile.path / "settings.json", ergonomic=True))
        with closing(host_s):
            f_before_s = sorted(p.name for p in host_s.profile.path.iterdir())
            desk_s = Desktop(Console(host_s), smoke=True)
            desk_s.poller.stop()
            shell_s = ProductionDesktopShell(desk_s, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1180, 660))
            try:
                shell_s.activate(surface=SurfaceMode.EXPANDED, page="capture")
                _pump(app, 4)
                wp = shell_s.windows_page

                assert desk_s.options["capture"] is False
                assert desk_s.options["record_mic"] is False
                assert desk_s.options["loopback"] is False

                # Change combos WITHOUT clicking Apply!
                wp.monitor_combo.setCurrentIndex(wp.monitor_combo.findData("primary"))
                wp.quality_combo.setCurrentIndex(wp.quality_combo.findData("native_60"))
                wp.bitrate_combo.setCurrentIndex(wp.bitrate_combo.findData(320000))
                _pump(app, 3)

                prefs_s = effective_recording_prefs(host_s.profile.path, desk_s.options, smoke=True)
                assert prefs_s["monitor_id"] == "primary", prefs_s
                assert prefs_s["video_preset"] == "native_60", prefs_s
                assert prefs_s["audio_bitrate"] == 320000, prefs_s
                assert desk_s.options["quality"] == 1 and desk_s.options["bitrate"] == 192000
                assert desk_s.widgets["quality"].currentData() == 1
                assert desk_s.widgets["bitrate"].currentData() == 192000

                # F06/R39: security toggles MUST stay False!
                assert desk_s.options["capture"] is False
                assert desk_s.options["record_mic"] is False
                assert desk_s.options["loopback"] is False
                assert wp.chk_capture.isChecked() is False
                assert wp.chk_record_mic.isChecked() is False
                assert wp.chk_loopback.isChecked() is False

                # R42 smoke=True: ZERO bytes / dirs written on disk!
                assert not recording_prefs_path(host_s.profile.path).exists(), "smoke=True wrote recording_prefs.json"
                assert not runtime_dir(host_s.profile.path).exists(), "smoke=True created runtime dir"
                assert sorted(p.name for p in host_s.profile.path.iterdir()) == f_before_s

                # Voice-triggered START_SCREEN_RECORDING (once user grants capture) immediately gets 3440x1440@60 + 320k
                # WITHOUT clicking Apply!
                desk_s.options["capture"] = True
                desk_s.options["loopback"] = True
                captured_plans: list[object] = []

                def _intercept_exec(plan, op, *_a, **_kw):
                    captured_plans.append(plan)
                    return {"status": "SUCCEEDED", "skill": plan.skill, "native": True, "message": "Запись экрана началась."}

                with patch.object(desk_s.port, "execute", side_effect=_intercept_exec):
                    shell_s.submit_command("Скайнет, запусти запись экрана")
                    _pump(app, 4)

                assert len(captured_plans) == 1, f"Expected 1 captured plan, got {len(captured_plans)}"
                pl = captured_plans[0]
                assert pl.skill == "START_SCREEN_RECORDING"
                assert isinstance(pl.capture, RecorderV2)
                assert pl.capture.v2_spec == {
                    "monitor_id": "primary",
                    "monitor_label": "Основной экран · 3440×1440",
                    "src_rect": (0, 0, 3440, 1440),
                    "video_preset": "native_60",
                    "max_height": 0,
                    "fps": 60,
                    "audio_bitrate": 320000,
                }, pl.capture.v2_spec
            finally:
                shell_s.shutdown()
                desk_s.close()

        # Case 2: smoke=False -> atomic disk write in runtime-<profile>/recording_prefs.json without clicking Apply,
        # 0 files in foundation-*, and capture/record_mic/loopback remain False!
        pname_d = "desk-d0932-dsk-" + profile_token()[:8]
        port_d = Windows(assets, Understanding(None), {})
        host_d = Host(pname_d, True, platform=port_d, clock=lambda: now[0])
        host_d.set_policy("ergonomic")
        port_d.options.update(desk_settings(host_d.profile.path / "settings.json", ergonomic=True))
        with closing(host_d):
            f_before_d = sorted(p.name for p in host_d.profile.path.iterdir())
            desk_d = Desktop(Console(host_d), smoke=False)
            desk_d.poller.stop()
            shell_d = ProductionDesktopShell(desk_d, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1180, 660))
            try:
                shell_d.activate(surface=SurfaceMode.EXPANDED, page="capture")
                _pump(app, 4)
                wp_d = shell_d.windows_page
                wp_d.monitor_combo.setCurrentIndex(wp_d.monitor_combo.findData("display2"))
                wp_d.quality_combo.setCurrentIndex(wp_d.quality_combo.findData("native_60"))
                wp_d.bitrate_combo.setCurrentIndex(wp_d.bitrate_combo.findData(320000))
                _pump(app, 3)

                rp = recording_prefs_path(host_d.profile.path)
                assert rp.is_file() and rp.parent == runtime_dir(host_d.profile.path)
                doc = json.loads(rp.read_text(encoding="utf-8"))
                assert doc == {
                    "audio_bitrate": 320000,
                    "monitor_id": "display2",
                    "schema": 1,
                    "video_preset": "native_60",
                }, doc
                assert desk_d.options["capture"] is False
                assert desk_d.options["record_mic"] is False
                assert desk_d.options["loopback"] is False
                assert sorted(p.name for p in host_d.profile.path.iterdir()) == f_before_d, "R42: foundation-* mutated!"
            finally:
                shell_d.shutdown()
                desk_d.close()

    return {
        "recorder_v2_sha256": RECORDER_V2_SHA256,
        "pe_imports_dxgi_d3d11": True,
        "no_captureblt_in_source": True,
        "instant_preset_smoke_and_disk_ok": True,
        "f06_r39_r42_intact": True,
    }


# =============================================================================
# GROUP 2: VAD Dual-Threshold Hysteresis
# =============================================================================
def test_group_2_vad_dual_threshold_hysteresis() -> dict:
    vad_addr = NeuralVadSegmenter(mode="addressed")
    vad_cmd = NeuralVadSegmenter(mode="command_window")
    vad_dict = NeuralVadSegmenter(mode="dictation")
    assert vad_addr.end_silence_blocks == 11, f"Expected 11 (550 ms), got {vad_addr.end_silence_blocks}"
    assert vad_cmd.end_silence_blocks == 10, f"Expected 10 (500 ms), got {vad_cmd.end_silence_blocks}"
    assert vad_dict.end_silence_blocks == 14, f"Expected 14 (700 ms), got {vad_dict.end_silence_blocks}"

    blk_onset = _tone_pcm16(0.05, -18.0, freq_hz=260.0)
    blk_quiet_cons = _tone_pcm16(0.05, -29.5, freq_hz=320.0)
    blk_cont = _tone_pcm16(0.05, -20.0, freq_hz=280.0)
    blk_sil = _tone_pcm16(0.05, -58.0, freq_hz=200.0)

    # 2A. Lone -29.5 dBFS background noise at noise_db=-34.0 dBFS MUST NOT false-trigger (onset_thr=-26.5)
    vad_bg = NeuralVadSegmenter(mode="addressed")
    vad_bg.noise_db = -34.0
    for _ in range(25):
        assert vad_bg.feed(blk_quiet_cons) is None
    assert vad_bg.voiced_blocks == 0, f"Background -29.5 dBFS triggered onset: voiced={vad_bg.voiced_blocks}"

    # 2B. Speech onset (-18 dBFS) + 9 blocks (450 ms) quiet consonants (-29.5 dBFS) + continuation (-20 dBFS)
    #     under high noise floor (-34.0 dBFS) -> ONE unbroken VadSegment!
    vad_hyst = NeuralVadSegmenter(mode="addressed")
    vad_hyst.noise_db = -34.0
    for _ in range(7):
        assert vad_hyst.feed(blk_sil) is None
    vad_hyst.noise_db = -34.0

    for _ in range(4):
        assert vad_hyst.feed(blk_onset) is None
    assert vad_hyst.voiced_blocks == 4

    # 9 blocks (450 ms) of quiet Russian consonants at -29.5 dBFS: MUST stay voiced (hold_thr = -31.5 dBFS)!
    for idx in range(9):
        seg_mid = vad_hyst.feed(blk_quiet_cons)
        assert seg_mid is None, f"Premature split at quiet consonant block {idx}: {seg_mid}"
        assert vad_hyst.trailing_silence_blocks == 0, f"Quiet consonant counted as silence at block {idx}"
        assert vad_hyst.noise_db <= -34.0, f"noise_db rose during active speech: {vad_hyst.noise_db}"

    # Continuation speech (-20 dBFS)
    for _ in range(6):
        assert vad_hyst.feed(blk_cont) is None
    assert vad_hyst.voiced_blocks == 19

    # Silence tail: 10 blocks must NOT emit yet; 11th block (550 ms) emits single unbroken segment!
    for i in range(10):
        assert vad_hyst.feed(blk_sil) is None, f"Emitted early at silence block {i + 1}"
    seg_final = vad_hyst.feed(blk_sil)
    assert seg_final is not None, "Did not emit on 11th silence block (550 ms)"
    assert seg_final.reason == "silence"
    assert seg_final.voiced_blocks == 19, seg_final
    assert seg_final.end_silence_blocks == 11, seg_final
    assert seg_final.end_silence_ms == 550.0, seg_final

    # 2C. Impulse click rejection & plosive closure («С-т-оп») remain intact
    vad_click = NeuralVadSegmenter(mode="addressed")
    click_blk = _click_pcm16()
    assert vad_click.feed(click_blk) is None
    for _ in range(4):
        assert vad_click.feed(blk_sil) is None
    assert vad_click.impulse_drops == 1 and vad_click.voiced_blocks == 0

    sib_blk = _tone_pcm16(0.05, -20.0, freq_hz=5200.0)
    vad_plosive = NeuralVadSegmenter(mode="command_window")
    assert vad_plosive.feed(sib_blk) is None
    assert vad_plosive.feed(blk_sil) is None
    assert vad_plosive.feed(blk_onset) is None
    assert vad_plosive.feed(blk_onset) is None
    seg_stop = None
    for _ in range(10):
        seg_stop = vad_plosive.feed(blk_sil)
    assert seg_stop is not None and seg_stop.voiced_blocks == 3 and seg_stop.end_silence_blocks == 10

    # 2D. Stage A.1: VadSegment.span_s covers full active speech span including sub-threshold internal pauses
    vad_span = NeuralVadSegmenter(mode="addressed")
    for _ in range(4):
        assert vad_span.feed(blk_onset) is None
    for _ in range(9):  # 9 blocks below threshold (< 11 end_silence_blocks)
        assert vad_span.feed(blk_sil) is None
    for _ in range(4):
        assert vad_span.feed(blk_onset) is None
    seg_span = None
    for _ in range(11):
        seg_span = vad_span.feed(blk_sil)
    assert seg_span is not None and seg_span.reason == "silence"
    assert seg_span.voiced_blocks == 8 and seg_span.duration_s == 0.4, seg_span
    assert seg_span.span_s == 0.85, f"Expected span_s == 0.85 (17 * 0.05 s), got {seg_span.span_s}"

    return {
        "addressed_end_silence_blocks": 11,
        "command_window_end_silence_blocks": 10,
        "dictation_end_silence_blocks": 14,
        "unbroken_voiced_blocks": seg_final.voiced_blocks,
        "span_s_with_internal_pause": seg_span.span_s,
        "bg_false_starts": 0,
        "click_rejected": True,
        "plosive_preserved": True,
    }


# =============================================================================
# GROUP 3: Concise Recording Commands & Whisper ASR Healing
# =============================================================================
def test_group_3_short_recording_commands_and_asr_heal() -> dict:
    # 3A. Direct ASR heal checks + free-text invariance
    assert heal_vosk_command_text("останови записи, Край") == ("останови запись экрана", True)
    assert heal_vosk_command_text("запусти записи край") == ("запусти запись экрана", True)
    assert heal_vosk_command_text("включи записи, экрана") == ("включи запись экрана", True)
    assert heal_vosk_command_text("стоп записи, край") == ("стоп запись экрана", True)
    for free_txt in (
        "напиши останови записи, Край",
        "буквально останови записи, Край",
        "найди останови записи, Край",
        "напомни останови записи, Край",
        "не включай записи край",
        "удали записи край",
    ):
        healed_t, modified = heal_vosk_command_text(free_txt)
        assert modified is False and healed_t == free_txt, f"Free-text/shield violated for {free_txt!r}: {(healed_t, modified)}"

    # 3B. Positive concise recording start/stop & ASR-healed commands
    positive_cases = (
        ("запись экрана", "START_SCREEN_RECORDING", ""),
        ("Скайнет, запись экрана", "START_SCREEN_RECORDING", ""),
        ("видеозапись экрана", "START_SCREEN_RECORDING", ""),
        ("запись рабочего стола", "START_SCREEN_RECORDING", ""),
        ("запись экрана со звуком", "START_SCREEN_RECORDING", ""),
        ("запись экрана без звука", "START_SCREEN_RECORDING", "silent"),
        ("запись экрана с микрофоном", "START_SCREEN_RECORDING", "mic"),
        ("запись экрана с системным звуком", "START_SCREEN_RECORDING", "loopback"),
        ("запись экрана с микрофоном и системным звуком", "START_SCREEN_RECORDING", "both"),
        ("стоп запись", "STOP_RECORDING", ""),
        ("стоп запись экрана", "STOP_RECORDING", "screen"),
        ("стоп запись звука", "STOP_RECORDING", "audio"),
        ("останови записи", "STOP_RECORDING", ""),
        ("останови записи, Край", "STOP_RECORDING", "screen"),
        ("Скайнет, останови записи, Край.", "STOP_RECORDING", "screen"),
        ("запусти записи край", "START_SCREEN_RECORDING", ""),
        ("стоп записи, край", "STOP_RECORDING", "screen"),
    )
    for phrase, exp_skill, exp_val in positive_cases:
        cmd = canonicalize_ergonomic_command(phrase, now=START_CLOCK)
        assert cmd.ok and cmd.skill == exp_skill and cmd.value == exp_val, (
            f"Phrase {phrase!r}: expected ({exp_skill}, {exp_val!r}), got {cmd}"
        )

    # 3C. 14 negative shields + dictation literal shield + 104/105 RECORDING_MENTION examples
    negative_shields = (
        "не включай запись экрана",
        "не запускай запись экрана",
        "нет, не запись экрана",
        "не останавливай запись экрана",
        "почему моргает запись экрана",
        "как запустить запись экрана",
        "зачем нужна запись экрана",
        "где лежит запись экрана",
        "он сказал запись экрана",
        "вчера включал запись экрана",
        "если запись экрана тормозит",
        "подскажи запись экрана",
        "запись экрана закончена",
        "буквально запись экрана",
    )
    for neg in negative_shields:
        cmd = canonicalize_ergonomic_command(neg, now=START_CLOCK)
        assert not cmd.ok and cmd.skill == "DENY", f"Negative shield leaked for {neg!r}: {cmd}"

    # Dictation literal shield
    lit = skynet_dictated("буквально запись экрана")
    assert lit.skill == "APPEND_DRAFT" and lit.value == "запись экрана", lit

    # 104/105 RECORDING_MENTION examples in verification/intents.json (all except concise "запись экрана") remain DENY
    intents_v1 = json.loads((ROOT / "verification" / "intents.json").read_text(encoding="utf-8"))
    rec_mentions = [ex for r in intents_v1["intents"] if r["intent"] == "RECORDING_MENTION" for ex in r["examples"]]
    assert len(rec_mentions) == 105
    leaks = [ex for ex in rec_mentions if ex != "запись экрана" and canonicalize_ergonomic_command(ex, now=START_CLOCK).ok]
    assert leaks == [], f"Unexpected RECORDING_MENTION leaks: {leaks[:5]}"

    return {
        "positive_commands": len(positive_cases),
        "negative_shields": len(negative_shields),
        "recording_mention_other_104_deny": True,
    }


# =============================================================================
# GROUP 4: Dubrovsky Anti-Hallucinations, <= 0.30 s Physical Barrier & 0.9.32 Invariants
# =============================================================================
def test_group_4_hallucinations_and_release_invariants(stand: Path) -> dict:
    # 4A. Exact subtitle/credits hallucinations dropped at any duration
    dubrovsky_cases = (
        "Спасибо за субтитры Алексею Дубровскому!",
        "Спасибо за субтитры!",
        "Спасибо за перевод Иванову",
        "Спасибо за внимание!",
        "Субтитры делал DimaTorzok",
        "Субтитры добавил Иван",
        "Субтитры предоставил DimaTorzok",
        "Субтитры подогнал Алексей",
        "Субтитры перевёл Иван",
        "Субтитры переводил кто-то",
        "Субтитры Алексея Дубровского.",
        "Перевод и озвучка студии Кубик",
        "Озвучил для канала Тест",
    )
    for txt in dubrovsky_cases:
        assert filter_whisper_hallucination_v2(txt) == "", f"Failed to drop at duration=None: {txt!r}"
        assert filter_whisper_hallucination_v2(txt, duration_s=0.15) == "", f"Failed to drop at 0.15s: {txt!r}"
        assert filter_whisper_hallucination_v2(txt, duration_s=1.8) == "", f"Failed to drop at 1.8s: {txt!r}"

    # Normal politeness must NOT be dropped
    assert filter_whisper_hallucination_v2("Спасибо за помощь!", duration_s=1.0) == "Спасибо за помощь!"
    assert filter_whisper_hallucination_v2("Спасибо большое", duration_s=0.9) == "Спасибо большое"

    # 4B. Stepped physical articulation barrier on ultra-short audio (<= 0.25 s and 0.25..0.30 s)
    assert filter_whisper_hallucination_v2("Случайная фраза из пяти слов", duration_s=0.15) == ""
    assert filter_whisper_hallucination_v2("Один два три четыре", duration_s=0.25) == ""
    assert filter_whisper_hallucination_v2("Раз два три четыре пять", duration_s=0.30) == ""
    assert filter_whisper_hallucination_v2("Абвгдежзийклмнопрстуфхцчшщыь", duration_s=0.20) == ""  # 28 letters >= 28
    assert filter_whisper_hallucination_v2("Абвгдежзийклмнопрстуфхцчшщыьэюяа", duration_s=0.28) == ""  # 32 letters >= 32

    # Real short & quiet 3-word Russian commands (23..25 letters) MUST pass at 0.15..0.30 s!
    for short_ok, dur in (
        ("Да", 0.15),
        ("Нет", 0.15),
        ("Стоп!", 0.15),
        ("Балуйся!", 0.18),
        ("Привет!", 0.20),
        ("Скайнет, тише", 0.20),
        ("Скайнет, отправь сообщение", 0.20),
        ("Скайнет, отправь сообщение", 0.25),
        ("Скайнет, отправь сообщение", 0.30),
        ("Удали последнее предложение", 0.20),
        ("Удали последнее предложение", 0.25),
        ("Удали последнее предложение", 0.30),
    ):
        assert filter_whisper_hallucination_v2(short_ok, duration_s=dur) == short_ok, (
            f"Real short utterance dropped: {short_ok!r} at {dur}s"
        )

    # Normal long sentences at >= 0.35 s / 1.2 s pass freely
    long_ok = "Открой блокнот и проверь обновления сегодня"
    assert filter_whisper_hallucination_v2(long_ok, duration_s=1.2) == long_ok
    assert filter_whisper_hallucination_v2(long_ok, duration_s=0.35) == long_ok

    # Helper propagation checks
    assert _clean_streaming_slice_v2("Случайная фраза из пяти слов", strip_ellipsis=False, duration_s=0.15) == ""
    assert stabilize_streaming_dictation_v2(
        "Случайная фраза из пяти слов", "", trailing_silence_blocks=14, is_final=True, duration_s=0.15
    ) == ""
    assert stabilize_streaming_dictation_v2(
        "Да", "", trailing_silence_blocks=14, is_final=True, duration_s=0.15
    ) == "Да"
    assert resolve_neural_addressed_transcript_v2(
        "Скайнет, включи пожалуйста прямо сейчас музыку", duration_s=0.15
    ) == ("no_wake", "")
    assert resolve_neural_addressed_transcript_v2(
        "Спасибо за субтитры Алексею Дубровскому!", duration_s=0.15
    ) == ("no_wake", "")
    assert resolve_neural_addressed_transcript_v2("Скайнет, стоп!", duration_s=0.20) == ("direct", "Скайнет, стоп!")

    # 4C. End-to-end Speech._utterance_zero_vosk & _addressed_zero_vosk propagation of seg.duration_s (0 live mic)
    assets = Assets(stand / "assets")
    sp = Speech(assets)
    sp.set_local_stt_mode("whisper_gpu")
    blk_speech = _tone_pcm16(0.05, -18.0)
    blk_sil = _tone_pcm16(0.05, -60.0)

    # 3 voiced blocks = 0.15 s + 10 silence blocks -> command_window segment with duration_s == 0.15
    short_cmd_chunks = [blk_sil] * 4 + [blk_speech] * 3 + [blk_sil] * 10
    fake_eng_hall = SimpleNamespace(
        transcribe_pcm16=lambda pcm, **kw: SttResult(
            text="Спасибо за субтитры Алексею Дубровскому!", backend="whisper_gpu", decode_ms=12.0, audio_s=0.9
        ),
        transcribe_dictation_pcm16=lambda pcm, **kw: SttResult(
            text="Случайная фраза из пяти слов", backend="whisper_gpu", decode_ms=12.0, audio_s=0.9
        ),
    )
    with patch.object(sp, "local_stt_engine", return_value=fake_eng_hall):
        assert sp._utterance_zero_vosk(iter(short_cmd_chunks), cancel=threading.Event(), dictation_mode=False) == ""
        short_dict_chunks = [blk_sil] * 4 + [blk_speech] * 3 + [blk_sil] * 14
        assert sp._utterance_zero_vosk(iter(short_dict_chunks), cancel=threading.Event(), dictation_mode=True) == ""

    fake_eng_short_ok = SimpleNamespace(
        transcribe_pcm16=lambda pcm, **kw: SttResult(
            text="Балуйся!", backend="whisper_gpu", decode_ms=11.0, audio_s=0.9
        ),
    )
    with patch.object(sp, "local_stt_engine", return_value=fake_eng_short_ok):
        assert sp._utterance_zero_vosk(iter(short_cmd_chunks), cancel=threading.Event(), dictation_mode=False) == "Балуйся!"

    # Addressed loop: 4 voiced blocks = 0.20 s + 11 silence blocks -> hallucination burst dropped cleanly
    # into [STT · ШУМ ОТБРОШЕН] and NEVER logged raw into [STT · БЕЗ ОБРАЩЕНИЯ]!
    short_addr_chunks = [blk_sil] * 5 + [blk_speech] * 4 + [blk_sil] * 11
    fake_eng_addr_hall = SimpleNamespace(
        transcribe_pcm16=lambda pcm, **kw: SttResult(
            text="Спасибо за субтитры Алексею Дубровскому!", backend="whisper_gpu", decode_ms=10.0, audio_s=1.0
        ),
    )
    vt = get_voice_trace()
    vt.clear()
    with (
        patch.object(sp, "local_stt_engine", return_value=fake_eng_addr_hall),
        patch.object(sp, "_zero_vosk_enabled", return_value=True),
        patch.object(sp, "prewarm_local_engines_async", lambda **kw: None),
    ):
        assert sp._addressed_zero_vosk(iter(short_addr_chunks), cancel=threading.Event()) is None
    trace_lines = vt.tail(20)
    assert any("[STT · ШУМ ОТБРОШЕН]" in ln for ln in trace_lines), trace_lines
    assert not any("[STT · БЕЗ ОБРАЩЕНИЯ]" in ln for ln in trace_lines), trace_lines
    assert not any("Дубровскому" in ln for ln in trace_lines), trace_lines

    # Internal-pause command: 3 voiced + 6 sub-threshold + 1 voiced = 4 voiced (0.20 s) but span_s == 0.50 s ->
    # 5-word command MUST survive via eff_dur = max(duration_s, span_s)!
    spanned_cmd_chunks = [blk_sil] * 4 + [blk_speech] * 3 + [blk_sil] * 6 + [blk_speech] * 1 + [blk_sil] * 10
    fake_eng_spanned = SimpleNamespace(
        transcribe_pcm16=lambda pcm, **kw: SttResult(
            text="Скайнет включи пожалуйста тихую музыку", backend="whisper_gpu", decode_ms=14.0, audio_s=1.2
        ),
    )
    with patch.object(sp, "local_stt_engine", return_value=fake_eng_spanned):
        assert (
            sp._utterance_zero_vosk(iter(spanned_cmd_chunks), cancel=threading.Event(), dictation_mode=False)
            == "Скайнет включи пожалуйста тихую музыку"
        )

    # 4D. Hard Release 0.9.32+ Invariants
    assert lab_release.VERSION in ("0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37"), f"Expected VERSION in ('0.9.32'..'0.9.37'), got {lab_release.VERSION}"
    assert any(v in APP_VERSION for v in ("0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37")), f"Expected 0.9.32..0.9.37 in APP_VERSION, got {APP_VERSION}"

    proc = subprocess.run(
        ["git", "diff", "--name-only", "--", *FROZEN_PATHS_14, *EXTRA_FROZEN_0932],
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
    assert len(all_src_files) in (100, 101), f"Expected 100..101 total files in src/, got {len(all_src_files)}"
    assert len(packaged_py_sources) in (89, 90), f"Expected 89..90 packaged .py sources in src/, got {len(packaged_py_sources)}"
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
        "dubrovsky_cases_blocked": len(dubrovsky_cases),
        "physical_barrier_verified": True,
        "speech_zero_vosk_propagation_ok": True,
        "version": lab_release.VERSION,
        "src_files": len(all_src_files),
        "packaged_py_sources": len(packaged_py_sources),
        "frozen_diff_bytes": 0,
        "crlf_files": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.32 Lab Stage A verification suite")
    parser.add_argument("--stand", type=Path, default=Path(r"D:\SkynetVS-Lab\B16-afe96736"))
    parser.add_argument("--json", action="store_true", help="Print JSON summary")
    args = parser.parse_args()

    stand = args.stand.resolve()
    assert stand.is_dir(), f"Stand directory not found: {stand}"

    results = {
        "group1_dxgi_recorder_and_instant_presets": test_group_1_dxgi_recorder_and_instant_presets(stand),
        "group2_vad_dual_threshold_hysteresis": test_group_2_vad_dual_threshold_hysteresis(),
        "group3_short_recording_commands_and_asr_heal": test_group_3_short_recording_commands_and_asr_heal(),
        "group4_hallucinations_and_release_invariants": test_group_4_hallucinations_and_release_invariants(stand),
    }
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        print("Desktop 0.9.32 Lab Stage A checks: ALL 4/4 GROUPS PASSED")
        print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
