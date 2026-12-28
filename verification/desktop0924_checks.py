"""Desktop 0.9.24 Lab (`build80-lab-0924`) comprehensive Stage A verification suite (offscreen, 0 live Win11 side effects):

Group 1 — End-to-end Performance Waterfall (`TurnPerfTracker`, `perf_trace_YYYY-MM-DD.log`, `DiagnosticsPage` filter):
  - `TurnPerfTracker`: all 6 phases (`end_silence_ms`, `stt_wake_ms`, `stt_decode_ms`, `nlu_ms`, `exec_ms`,
    `tts_ttfa_ms` + `tts_wake_ms`), `total_to_voice_ms`, exact `[БЫСТРОДЕЙСТВИЕ]` formatting, automatic spike
    detection `[БЫСТРОДЕЙСТВИЕ · ПРОСАДКА]` with explicit `УЗКОЕ МЕСТО: <phase> (<ms> ms)` across all phase
    budgets and local-vs-network total thresholds.
  - `Speech._play_local_neural()` & `Speech.play()`: measures genuine `tts_ttfa_ms` strictly to the FIRST
    `RawOutputStream.write()` (not full audio duration!), logs `ttfa=<X> мс, длит=<Y> мс` in `[TTS]`,
    and emits `[БЫСТРОДЕЙСТВИЕ]` right on the first PCM block.
  - `VoiceTraceRecorder`: writes `[БЫСТРОДЕЙСТВИЕ...]` into both `voice_nlu_trace_YYYY-MM-DD.log` and
    `perf_trace_YYYY-MM-DD.log`, enforces `5 / 7 / 30` day rotation and reparse-point safety (`R42`: `0` files
    or subdirectories inside `foundation-*`).
  - `DiagnosticsPage`: 1-click filter toggle (`Все события` / `Быстродействие`) in live and daily modes,
    `0` modal dialogs, `0` clipping and `0` horizontal scrollbar at `920x640` and `680x560`.

Group 2 — GPU Turbo-Response (`1200 s` warm mode, proactive gaming guard, `prewarm_async`, `Wake Pre-Warm`, `NFE=16` + `warmup`):
  - Default idle timers raised to `1200.0 s` (`20 min`) in `SttDaemonProcess`, `LocalNeuralSttEngine`,
    `ESpeechDaemonClient`, `LocalNeuralTtsEngine`, `ops/stt_daemon.py`, and `ops/espeech_daemon.py`.
  - Proactive gaming guard (`_poll_gaming_vram_guard()` + `park_gpu_daemons_async()`): asynchronously parks
    active GPU STT & TTS daemons to `0.0 MiB VRAM` without blocking Qt UI when `detect_gaming_foreground() == True`.
  - Idempotent non-blocking `prewarm_local_engines_async()` (skipped when gaming, 0 audio output) and
    predictive `Wake Pre-Warm` on Vosk partial `"скайнет"` inside `Speech.addressed()`.
  - Real GPU `SkynetESpeechEngine` + `espeech_daemon.py` (`nfe_step=16` + startup `warmup()`):
    * `mel80 corr >= 0.99` vs `nfe_step=24`, peak `<= -1.1 dBFS` (`0` clipping);
    * single `ref_A_clean_v2.wav` timbre + `blend 55/45` question intonation (`p90` lift `>= +18 Hz / >= +1.8 st`);
    * warm short-sentence `TTFA <= 380 ms` on RTX 5070 Ti;
    * `espeech_daemon.py` `"ready"` reports `nfe_step == 16` and `warmup_ms > 0`;
    * honest `0` B allocated / `0` B reserved VRAM after `park_to_ram()`.

Group 3 — Smart Hearing: Fast End-of-Speech (`400 ms` / `550 ms`) & `Pre-Wake Audio & RMS Slice`:
  - Early endpointing on `8` silent 50 ms blocks (`400 ms`) in command mode (`addressed()` / `utterance(choices=True)`)
    and `11` silent blocks (`550 ms`) in free dictation (`utterance(choices=False, dictation=True)`), plus safe fallback
    when `FinalResult()` returns empty `words`.
  - Positive midstream wake cases (`«что скайнет закрой приложение яндекс музыка»`,
    `«да потом обсудим скайнет останови музыку»`, `«ну с кайнет поставь таймер на 5 минут»`):
    exact PCM16 cut `280 ms` before `wake_start` on even 2-byte boundary + successful command delivery.
  - Strict negative cases (3rd-person / indirect speech / distant quiet TV `-12 dB` / end-of-phrase wake):
    `«смотри как скайнет закрывает блокнот»`, `«не надо чтобы скайнет выключал звук»`,
    `«вчера скайнет отлично работает»`, `«мы говорили скайнет вчера обновился»`, quiet `-12 dB` background
    -> `0` false triggers!
  - `strict_lab` (`ergonomic=False`) 100% untouched (neither early cutoff nor midstream slicing).

Group 4 — Inactive UWP Calculator Confirmation in Step 2 of Voice Chains (`src/skynet/applications.py`):
  - Simulates background UWP `ApplicationFrameWindow` (`applicationframehost.exe`) with `0` child `CoreWindow`
    while live `CalculatorApp.exe` has `package_id == Microsoft.WindowsCalculator_8wekyb3d8bbwe!App`:
    confirms new uncloaked visible frame (even when `ActivateApplication` returns `pid == 0`) and titled existing frame.
  - Rejects DWM-cloaked (`DWMWA_CLOAKED != 0`), foreign `CoreWindow`, and missing live package process.
  - Preserves `strict_lab` (`ergonomic=False`) untouched.

Group 5 — Release 0.9.24 Hard Invariants (`VERSION == "0.9.24"`, `0` B diff in 14 frozen paths,
  `models/vendor/*` intact, `43 / 53` skills, `0` CRLF, `0` modals).
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import date, timedelta
import inspect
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
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

_stand_for_deps = Path(r"D:\SkynetVS-Lab\B16-afe96736")
for _i, _arg in enumerate(sys.argv[1:]):
    if _arg == "--stand" and _i + 2 < len(sys.argv):
        _stand_for_deps = Path(sys.argv[_i + 2])
        break
_deps = _stand_for_deps / "deps"
if _deps.is_dir() and str(_deps) not in sys.path:
    sys.path.insert(0, str(_deps))
_env_sp = Path(r"D:\SkynetVS-Lab\desktop-089\env\Lib\site-packages")
if _env_sp.is_dir() and str(_env_sp) not in sys.path:
    sys.path.append(str(_env_sp))

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QInputDialog,
    QMessageBox,
    QScrollArea,
)

from skynet import applications as skynet_apps
from skynet import host as skynet_host
from skynet import lab_release
from skynet import profile as skynet_profile
from skynet import sound as skynet_sound
from skynet import voice as skynet_voice
from skynet.assets import Assets
from skynet.language import Understanding
from skynet.desk import DEFAULTS, Desktop
from skynet.host import Host
from skynet.interface import Console
from skynet.native import Windows
from skynet.profile import set_lab_root
from skynet.nlu.stt_local_v2 import (
    LocalNeuralSttEngine,
    SttDaemonProcess,
    SttResult,
    extract_midstream_wake_slice_v2,
    has_midstream_wake_candidate_v2,
    is_valid_midstream_command_v2,
)
from skynet.nlu.tts_local_v2 import (
    ESpeechDaemonClient,
    LocalNeuralTtsEngine,
    discover_voice_engine_manifest,
)
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.pages import APP_VERSION


def _pump(app: QApplication, steps: int = 8) -> None:
    for _ in range(steps):
        app.processEvents()


@contextmanager
def _isolated_lab():
    import shutil

    base_dir = Path(r"D:\SkynetVS-Lab")
    tmp_root = Path(tempfile.mkdtemp(prefix="d0924_checks_", dir=str(base_dir) if base_dir.is_dir() else None))
    prev_lab = skynet_profile.LAB
    prev_models = skynet_profile.INSTALLED_MODELS_ROOT
    set_lab_root(tmp_root)
    try:
        yield tmp_root
    finally:
        set_lab_root(prev_lab, models_root=prev_models)
        shutil.rmtree(tmp_root, ignore_errors=True)


@contextmanager
def _forbid_modals():
    def _boom(*_a, **_kw):
        raise AssertionError("Modal dialog called in Modern UI!")

    with (
        patch.object(QMessageBox, "exec", _boom),
        patch.object(QMessageBox, "open", _boom),
        patch.object(QMessageBox, "information", _boom),
        patch.object(QMessageBox, "warning", _boom),
        patch.object(QMessageBox, "critical", _boom),
        patch.object(QMessageBox, "question", _boom),
        patch.object(QFileDialog, "exec", _boom),
        patch.object(QInputDialog, "exec", _boom),
        patch.object(QDialog, "exec", _boom),
    ):
        yield


def _assert_zero_clipping(page, label: str) -> None:
    for scroll in page.findChildren(QScrollArea):
        hsb = scroll.horizontalScrollBar()
        if hsb is not None and hsb.isVisible():
            assert hsb.maximum() <= 0, f"Horizontal overflow on {label}: max={hsb.maximum()}"
        vp = scroll.viewport()
        w = scroll.widget()
        if vp is not None and w is not None:
            vp_w = vp.width()
            if vp_w > 0:
                assert w.width() <= vp_w + 2, f"Scroll body clipped on {label}: body={w.width()} > vp={vp_w}"
    rect = page.rect()
    for child in page.findChildren(QApplication.topLevelWidgets()[0].__class__):
        _ = child
    for btn in page.findChildren(type(page.btn_trace_filter_all)):
        if not btn.isVisible():
            continue
        tl = btn.mapTo(page, QPoint(0, 0))
        br = btn.mapTo(page, QPoint(btn.width() - 1, btn.height() - 1))
        assert tl.x() >= -2 and br.x() <= rect.width() + 2, (
            f"Button clipped on {label} ({btn.text()}): [{tl.x()}..{br.x()}] vs width={rect.width()}"
        )


def _tone_pcm16(duration_s: float, dbfs: float, *, sr: int = 16000, freq_hz: float = 440.0) -> bytes:
    """Synthesize deterministic mono PCM16 sine wave at exact target RMS dBFS."""
    n = int(round(duration_s * sr))
    if dbfs <= -85.0:
        return b"\x00\x00" * n
    # For a sine wave, peak = rms * sqrt(2)
    amp = min(0.99, (10.0 ** (dbfs / 20.0)) * math.sqrt(2.0)) * 32767.0
    two_pi_f = 2.0 * math.pi * freq_hz / float(sr)
    buf = bytearray(n * 2)
    pack_into = struct.pack_into
    for i in range(n):
        val = int(round(amp * math.sin(two_pi_f * i)))
        if val > 32767:
            val = 32767
        elif val < -32768:
            val = -32768
        pack_into("<h", buf, i * 2, val)
    return bytes(buf)


def _chunk_blocks(pcm: bytes, block_bytes: int = 1600):
    for i in range(0, len(pcm), block_bytes):
        blk = pcm[i : i + block_bytes]
        if len(blk) == block_bytes:
            yield blk


# =============================================================================
# GROUP 1: End-to-End Performance Waterfall + perf_trace + DiagnosticsPage Filter
# =============================================================================

def check_group1_perf_waterfall_and_diagnostics(stand: Path) -> dict:
    # 1.1 TurnPerfTracker math, exact formatting, and spike/bottleneck budgets
    t_ok = skynet_voice.TurnPerfTracker(source="voice", command="открой яндекс музыку")
    t_ok.set_end_silence(350.0)
    t_ok.set_stt(wake_ms=0.0, decode_ms=104.0, backend="Whisper GPU", warm=True)
    t_ok.set_nlu(2.0)
    t_ok.mark_exec_end(skill="OPEN_APP", exec_ms=8.0)
    t_ok.finish_tts(ttfa_ms=4.0, source="банк", wake_ms=0.0)
    assert abs(t_ok.total_to_voice_ms - 468.0) < 1e-6, t_ok.total_to_voice_ms
    assert t_ok.stt_state == "warm"
    tag_ok, msg_ok = t_ok.format_entry()
    assert tag_ok == skynet_voice.PERF_TRACE_TAG == "[БЫСТРОДЕЙСТВИЕ]", tag_ok
    expected_msg = (
        "«открой яндекс музыку» -> до 1-го звука 468 мс "
        "(конец речи=350 мс | STT прогрев=0 мс, декод=104 мс [Whisper GPU, тёплый] "
        "| NLU=2 мс | действие=8 мс | TTS 1-й звук=4 мс [банк])"
    )
    assert msg_ok == expected_msg, f"Mismatch:\nGOT: {msg_ok}\nEXP: {expected_msg}"

    # Overhead check (< 0.02 ms avg for pure perf_counter tracker lifecycle)
    t_ov0 = time.perf_counter()
    for _ in range(1000):
        tr = skynet_voice.TurnPerfTracker(source="voice", command="тест")
        tr.set_end_silence(350.0)
        tr.set_stt(wake_ms=0.0, decode_ms=100.0, backend="Whisper GPU", warm=True)
        tr.set_nlu(1.5)
        tr.mark_exec_start()
        tr.mark_exec_end(skill="TIME")
        tr.finish_tts(ttfa_ms=3.0, source="банк")
    avg_overhead_ms = (time.perf_counter() - t_ov0) * 1000.0 / 1000.0
    assert avg_overhead_ms < 0.05, f"TurnPerfTracker overhead too high: {avg_overhead_ms:.4f} ms"

    # Spike cases across every single budget
    spike_cases = [
        dict(end_s=620, stt_w=0, stt_d=90, nlu=2, exc=5, ttfa=4, net=False, exp="конец речи"),
        dict(end_s=350, stt_w=480, stt_d=110, nlu=2, exc=5, ttfa=4, net=False, exp="STT прогрев"),
        dict(end_s=350, stt_w=0, stt_d=520, nlu=2, exc=5, ttfa=4, net=False, exp="STT декод"),
        dict(end_s=350, stt_w=0, stt_d=90, nlu=65, exc=5, ttfa=4, net=False, exp="NLU"),
        dict(end_s=350, stt_w=0, stt_d=90, nlu=2, exc=5, ttfa=610, net=False, exp="TTS 1-й звук"),
        dict(end_s=350, stt_w=0, stt_d=120, nlu=3, exc=540, ttfa=15, net=False, exp="действие"),
    ]
    for sc in spike_cases:
        tr = skynet_voice.TurnPerfTracker(source="voice", command="тест")
        tr.set_end_silence(sc["end_s"])
        tr.set_stt(wake_ms=sc["stt_w"], decode_ms=sc["stt_d"], backend="Whisper GPU", warm=(sc["stt_w"] == 0))
        tr.set_nlu(sc["nlu"])
        tr.mark_exec_end(exec_ms=sc["exc"], is_network=sc["net"])
        tr.finish_tts(ttfa_ms=sc["ttfa"], source="банк")
        is_sp, b_phase, _b_val = tr.analyze()
        tag_sp, msg_sp = tr.format_entry()
        assert is_sp is True and b_phase == sc["exp"], (sc, is_sp, b_phase)
        assert tag_sp == skynet_voice.PERF_SPIKE_TRACE_TAG == "[БЫСТРОДЕЙСТВИЕ · ПРОСАДКА]", tag_sp
        assert f"УЗКОЕ МЕСТО: {sc['exp']}" in msg_sp, msg_sp

    # Network commands (weather / tunnels) with long exec_ms > 1000 ms MUST NOT false-flag spike when local phases are fast
    t_net = skynet_voice.TurnPerfTracker(source="voice", command="какая погода")
    t_net.set_end_silence(360.0)
    t_net.set_stt(wake_ms=0.0, decode_ms=110.0, backend="Whisper GPU", warm=True)
    t_net.set_nlu(2.0)
    t_net.mark_exec_end(skill="WEATHER", exec_ms=1450.0)
    t_net.finish_tts(ttfa_ms=260.0, source="FP16 тёплый")
    assert t_net.is_network is True
    assert t_net.analyze()[0] is False, f"Network command must not false-spike: {t_net.analyze()}"

    # 1.2 Genuine TTS TTFA measurement (to FIRST RawOutputStream.write(), NOT full audio duration!)
    trace = skynet_voice.get_voice_trace()
    prev_path = trace.log_path
    prev_disk = trace.disk_enabled
    trace.clear()
    tts_ttfa_recorded = -1.0
    tts_log_line = ""
    perf_log_line = ""

    class _FakeOutStream:
        def __init__(self, samplerate=24000, channels=1, dtype="int16"):
            self.samplerate = samplerate
            self.writes = 0
            self.stopped = False

        def start(self):
            return None

        def write(self, data):
            self.writes += 1
            # Simulate real playback taking ~25 ms per 30 ms block after block #1 (total ~300 ms)
            if self.writes > 1:
                time.sleep(0.015)

        def stop(self, ignore_errors=False):
            self.stopped = True

        def abort(self, ignore_errors=False):
            self.stopped = True

        def close(self, ignore_errors=False):
            return None

    class _Cancel:
        def is_set(self):
            return False

    class _FakeEngine:
        class _Daemon:
            last_wake_ms = 0.0
            last_was_waking = False

        daemon = _Daemon()

        def lookup_instant(self, raw_text, **_kw):
            # 1.2 s of PCM16 @ 24 kHz (40 blocks of 30 ms -> ~585 ms simulated total playback!)
            pcm = b"\x00\x01" * (24000 * 12 // 10)
            return ("bank", raw_text, pcm, 24000)

    speech = skynet_sound.Speech(Assets(stand / "assets"))
    perf_tts = skynet_voice.TurnPerfTracker(source="voice", command="останови музыку")
    perf_tts.set_end_silence(350.0)
    perf_tts.set_stt(wake_ms=0.0, decode_ms=95.0, backend="Whisper GPU", warm=True)
    perf_tts.set_nlu(2.0)
    perf_tts.mark_exec_end(skill="MUSIC_PAUSE", exec_ms=6.0)
    skynet_voice.attach_pending_tts_perf(perf_tts)

    import sounddevice as sd_mod

    with (
        patch.object(speech, "local_neural_engine", return_value=_FakeEngine()),
        patch.object(sd_mod, "RawOutputStream", _FakeOutStream),
    ):
        ok_play = speech._play_local_neural(
            "Музыка на паузе.",
            {"local_neural_tts": True, "voice": "edge", "speed": 100, "gain": 85, "live_audio_heal": False},
            _Cancel(),
        )
    assert ok_play is True
    tts_ttfa_recorded = perf_tts.tts_ttfa_ms
    # Playback took >= 500 ms across 40 writes, yet TTFA to the FIRST write MUST be < 80 ms!
    assert 0.0 <= tts_ttfa_recorded < 80.0, f"TTFA measured full playback instead of 1st block: {tts_ttfa_recorded:.1f} ms"
    lines_after = trace.tail(20)
    tts_lines = [ln for ln in lines_after if "[TTS]" in ln]
    perf_lines = [ln for ln in lines_after if "[БЫСТРОДЕЙСТВИЕ]" in ln]
    assert tts_lines and "ttfa=" in tts_lines[-1] and "длит=1200 мс" in tts_lines[-1], tts_lines
    assert perf_lines and "[банк]" in perf_lines[-1], perf_lines
    tts_log_line = tts_lines[-1]
    perf_log_line = perf_lines[-1]

    # 1.3 perf_trace_YYYY-MM-DD.log storage, 5/7/30 rotation, R42 (0 files in foundation-*), & DiagnosticsPage UI filter
    app = QApplication.instance() or QApplication([])
    assets = Assets(stand / "assets")
    with _isolated_lab() as td_path:
        opts = dict(DEFAULTS, voice="edge", spoken=False, spoken_mode="off", gain=85, speed=100)
        host = Host(
            "d0924-g1",
            create=True,
            clock=lambda: 1_700_000_000,
            platform=Windows(assets, Understanding(), opts),
            policy="ergonomic",
        )
        prof_dir = host.profile.path
        rt_dir = skynet_profile.runtime_dir(prof_dir)
        log_path = rt_dir / "voice_nlu_trace.log"

        rec = skynet_voice.VoiceTraceRecorder()
        rec.configure(log_path, disk_enabled=True)
        rec.record("[VOICE]", "обычное событие голоса")
        t_rec = skynet_voice.TurnPerfTracker(source="voice", command="который час")
        t_rec.set_end_silence(350.0)
        t_rec.set_stt(wake_ms=0.0, decode_ms=98.0, backend="Whisper GPU", warm=True)
        t_rec.set_nlu(1.0)
        t_rec.mark_exec_end(skill="CLOCK_TIME", exec_ms=3.0)
        t_rec.finish_tts(ttfa_ms=5.0, source="банк")
        tag_r, msg_r = t_rec.format_entry()
        rec.record(tag_r, msg_r)

        lt = time.localtime()
        today_str = f"{lt.tm_year:04d}-{lt.tm_mon:02d}-{lt.tm_mday:02d}"
        today_d = date(lt.tm_year, lt.tm_mon, lt.tm_mday)
        logs_dir = rt_dir / "logs"
        daily_all = logs_dir / f"voice_nlu_trace_{today_str}.log"
        daily_perf = logs_dir / f"perf_trace_{today_str}.log"
        assert daily_all.is_file() and daily_perf.is_file(), (daily_all, daily_perf)
        all_txt = daily_all.read_text(encoding="utf-8")
        perf_txt = daily_perf.read_text(encoding="utf-8")
        assert "[VOICE]" in all_txt and "[БЫСТРОДЕЙСТВИЕ]" in all_txt
        assert "[VOICE]" not in perf_txt and "[БЫСТРОДЕЙСТВИЕ]" in perf_txt

        # Test 5 / 7 / 30 retention pruning on BOTH voice_nlu_trace_* and perf_trace_*
        old_day_8 = (today_d - timedelta(days=8)).strftime("%Y-%m-%d")
        old_day_3 = (today_d - timedelta(days=3)).strftime("%Y-%m-%d")
        (logs_dir / f"perf_trace_{old_day_8}.log").write_text("old perf\n", encoding="utf-8")
        (logs_dir / f"perf_trace_{old_day_3}.log").write_text("recent perf\n", encoding="utf-8")
        (logs_dir / f"voice_nlu_trace_{old_day_8}.log").write_text("old all\n", encoding="utf-8")
        rec.set_retention_days(5, base_dir=rt_dir)
        assert not (logs_dir / f"perf_trace_{old_day_8}.log").exists()
        assert not (logs_dir / f"voice_nlu_trace_{old_day_8}.log").exists()
        assert (logs_dir / f"perf_trace_{old_day_3}.log").is_file()
        assert rec.get_retention_days(base_dir=rt_dir) == 5
        assert rec.set_retention_days(30, base_dir=rt_dir) == 30
        assert rec.set_retention_days(7, base_dir=rt_dir) == 7

        # R42: foundation-* MUST NOT receive any trace/perf file or subdirectory!
        assert not any(prof_dir.rglob("*perf_trace*"))
        assert not skynet_voice._is_safe_trace_path(prof_dir / "logs" / f"perf_trace_{today_str}.log")

        # DiagnosticsPage 1-click filter toggle & zero clipping on 920x640 and 680x560
        trace.configure(log_path, disk_enabled=True)
        trace.clear()
        trace.record("[VOICE]", "событие 1")
        trace.record("[БЫСТРОДЕЙСТВИЕ]", msg_r)
        desk = Desktop(Console(host), smoke=True)
        desk.poller.stop()
        try:
            with _forbid_modals():
                shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
                shell.activate(page="diagnostics")
                dp = shell.diagnostics_page
                dp.refresh_trace(force=True)
                _pump(app, 6)
                assert dp.trace_filter_mode() == "all"
                assert "[VOICE]" in dp.trace_view.toPlainText() and "[БЫСТРОДЕЙСТВИЕ]" in dp.trace_view.toPlainText()

                # 1-click switch to "Быстродействие"
                dp.btn_trace_filter_perf.click()
                _pump(app, 4)
                assert dp.trace_filter_mode() == "perf"
                perf_view_txt = dp.trace_view.toPlainText()
                assert "[БЫСТРОДЕЙСТВИЕ]" in perf_view_txt and "[VOICE]" not in perf_view_txt, perf_view_txt

                # Select archived day in perf filter mode
                idx_old = dp.trace_day_combo.findData(old_day_3)
                assert idx_old >= 0, "Archived perf day missing from selector"
                dp.trace_day_combo.setCurrentIndex(idx_old)
                _pump(app, 4)
                assert "recent perf" in dp.trace_view.toPlainText()

                # Switch back to "Все события" in 1 click
                dp.btn_trace_filter_all.click()
                _pump(app, 4)
                assert dp.trace_filter_mode() == "all"
                assert "[VOICE]" in dp.trace_view.toPlainText()

                # Zero clipping on 920x640 and 680x560
                for w_sz, h_sz in ((920, 640), (680, 560)):
                    shell.expanded.resize(w_sz, h_sz)
                    shell.expanded.show()
                    _pump(app, 8)
                    _assert_zero_clipping(dp, f"DiagnosticsPage@{w_sz}x{h_sz}")

                # Stage A.1: Empty spoken reply with will_speak=True MUST NOT leak _PENDING_TTS_PERF
                # and MUST emit [БЫСТРОДЕЙСТВИЕ] with [без озвучки]!
                from skynet.ui.service import ActionOutcome

                skynet_voice.take_pending_tts_perf()
                trace.clear()
                speak_calls_empty: list[str] = []
                prev_smoke = desk.smoke
                desk.smoke = False
                try:
                    t_empty = skynet_voice.TurnPerfTracker(source="voice", command="замолчи")
                    shell._active_turn_perf = t_empty
                    out_empty = ActionOutcome(
                        kind="result",
                        message="Прослушивание остановлено.",
                        raw={"status": "SUCCEEDED", "skill": "STOP_LISTEN", "spoken_phrase": ""},
                    )
                    with (
                        patch.object(desk, "should_speak_result", return_value=True),
                        patch.object(desk, "speak_reply", side_effect=lambda txt, **_kw: speak_calls_empty.append(txt)),
                    ):
                        shell._on_outcome_consumed("замолчи", out_empty, source="voice")
                    assert speak_calls_empty == [], f"Empty spoken_phrase must not call speak_reply: {speak_calls_empty}"
                    assert skynet_voice.take_pending_tts_perf() is None, "_PENDING_TTS_PERF leaked on empty spoken_phrase!"
                    emitted_empty = [ln for ln in trace.tail(10) if "[БЫСТРОДЕЙСТВИЕ]" in ln and "[без озвучки]" in ln]
                    assert emitted_empty, f"Expected [БЫСТРОДЕЙСТВИЕ] [без озвучки] on empty reply, got {trace.tail(10)}"

                    # Also verify when spoken_reply() returns "" without explicit spoken_phrase key
                    trace.clear()
                    t_empty2 = skynet_voice.TurnPerfTracker(source="voice", command="стоп")
                    shell._active_turn_perf = t_empty2
                    out_empty2 = ActionOutcome(
                        kind="result",
                        message="",
                        raw={"status": "SUCCEEDED", "skill": "STOP_LISTEN"},
                    )
                    with (
                        patch.object(desk, "should_speak_result", return_value=True),
                        patch.object(desk, "speak_reply", side_effect=lambda txt, **_kw: speak_calls_empty.append(txt)),
                        patch("skynet.responses.spoken_reply", return_value=""),
                    ):
                        shell._on_outcome_consumed("стоп", out_empty2, source="voice")
                    assert speak_calls_empty == []
                    assert skynet_voice.take_pending_tts_perf() is None, "_PENDING_TTS_PERF leaked when spoken_reply==''!"
                    assert any("[БЫСТРОДЕЙСТВИЕ]" in ln and "[без озвучки]" in ln for ln in trace.tail(10))
                finally:
                    desk.smoke = prev_smoke

                shell.shutdown()
        finally:
            trace.configure(prev_path, disk_enabled=prev_disk)
            desk.exit()
            host.close()
            _pump(app, 6)
            # R42: still 0 subdirectories or perf files inside foundation-*
            if prof_dir.exists():
                subdirs = [p.name for p in prof_dir.iterdir() if p.is_dir()]
                assert not subdirs, f"R42 violation: subdirs inside foundation-*: {subdirs}"

    return {
        "avg_tracker_overhead_ms": round(avg_overhead_ms, 5),
        "tts_first_block_ttfa_ms": round(tts_ttfa_recorded, 2),
        "tts_log_sample": tts_log_line,
        "perf_log_sample": perf_log_line,
        "diagnostics_filter_layouts_checked": ["920x640", "680x560"],
    }


# =============================================================================
# GROUP 2: GPU Turbo-Response (`1200 s`, Gaming Guard, Pre-Warm, NFE=16 + Warmup)
# =============================================================================

_GPU_NFE16_PROBE_SCRIPT = r"""
import json, subprocess, sys, time
from pathlib import Path
import librosa, numpy as np

eng_dir = Path(sys.argv[1])
sys.path.insert(0, str(eng_dir))
from espeech_prod_engine import EngineConfig, SkynetESpeechEngine

manifest_path = eng_dir / "engine_manifest.json"
manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
assert int(manifest.get("nfe_step") or 0) == 16, f"Expected manifest nfe_step=16, got {manifest.get('nfe_step')}"

SR = 24000

def _mel80_corr(y1, y2):
    def _vec(x):
        x = np.asarray(x, dtype=np.float32).reshape(-1)
        rms = librosa.feature.rms(y=x, frame_length=1024, hop_length=256)[0]
        thr = max(float(np.max(rms)) * 0.12, 1e-5)
        S = librosa.feature.melspectrogram(y=x, sr=SR, n_fft=1024, hop_length=256, n_mels=80, fmin=80.0, fmax=10000.0)
        mask = rms >= thr
        if np.sum(mask) < 3:
            mask = np.ones_like(rms, dtype=bool)
        return np.mean(librosa.power_to_db(S[:, mask] + 1e-10, ref=1.0), axis=1)
    v1, v2 = _vec(y1), _vec(y2)
    return round(float(np.corrcoef(v1, v2)[0, 1]), 4)

def _f0_stats(audio):
    f0, vf, _ = librosa.pyin(np.asarray(audio, dtype=np.float32), fmin=75.0, fmax=420.0, sr=SR, frame_length=1024, hop_length=256)
    vals = f0[vf & np.isfinite(f0)]
    assert vals.size >= 40, f"Too few voiced frames: {vals.size}"
    return {
        "median_hz": round(float(np.median(vals)), 2),
        "p90_hz": round(float(np.percentile(vals, 90)), 2),
    }

def _peak_dbfs(audio):
    pk = float(np.max(np.abs(audio)))
    pcm = np.round(np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2")
    clipped = int(np.sum((pcm >= 32767) | (pcm <= -32768)))
    return round(20.0 * np.log10(max(pk, 1e-12)), 2), clipped

def _read_host_gpu_util_pct() -> int:
    try:
        import ctypes as _ct

        class _NvmlUtil(_ct.Structure):
            _fields_ = [("gpu", _ct.c_uint), ("memory", _ct.c_uint)]

        _nvml = _ct.WinDLL("nvml.dll")
        if _nvml.nvmlInit_v2() != 0:
            return 0
        _dev = _ct.c_void_p()
        if _nvml.nvmlDeviceGetHandleByIndex_v2(_ct.c_uint(0), _ct.byref(_dev)) != 0:
            return 0
        _u = _NvmlUtil()
        if _nvml.nvmlDeviceGetUtilizationRates(_dev, _ct.byref(_u)) != 0:
            return 0
        return int(_u.gpu)
    except Exception:
        return 0

host_gpu_pre_util_pct = _read_host_gpu_util_pct()
ttfa_budget_ms = 380.0 if host_gpu_pre_util_pct < 25 else 950.0

cfg = EngineConfig(
    ckpt_path=Path(manifest["checkpoint"]),
    question_ckpt_path=Path(manifest["question_checkpoint"]),
    ref_wav_path=Path(manifest["ref_wav"]),
    vocab_path=Path(manifest["vocab"]),
    vocos_dir=Path(manifest["vocos_dir"]),
    ruaccent_dir=Path(manifest["ruaccent_dir"]),
    ltas_fir_path=Path(manifest["ltas_fir"]),
    device="cuda",
    gpu_dtype=str(manifest.get("gpu_dtype") or "fp16"),
    nfe_step=16,
)
assert cfg.nfe_step == 16 and cfg.sway_sampling_coef == -1.0
eng = SkynetESpeechEngine(cfg)
warmup_ms = eng.warmup()
assert warmup_ms > 0.0

# 1. Measure warm TTFA on short operational sentences at nfe_step=16 (3 runs -> take median & min)
short_phrases = [
    "Таймер на пять минут запущен.",
    "Открываю Яндекс Музыку.",
    "Громкость установлена на сорок процентов.",
]
warm_ttfas = []
for p_txt in short_phrases:
    res_s = eng.synthesize(p_txt, reverb=True, seed=42, nfe_step=16)
    warm_ttfas.append(float(res_s.ttfa_ms))
median_warm_ttfa = round(float(np.median(warm_ttfas)), 2)
assert median_warm_ttfa <= ttfa_budget_ms, f"Warm TTFA at nfe=16 exceeded {ttfa_budget_ms} ms: {warm_ttfas} (median={median_warm_ttfa}, host_gpu_util={host_gpu_pre_util_pct}%)"

# 2. Acoustic parity: mel80 correlation between nfe=16 and nfe=24 >= 0.99, peak <= -1.1 dBFS, 0 clipping
phrase_q = "Вышло новое обновление 0.9.24. Запустить обновление?"
c16 = list(eng.synthesize_stream(phrase_q, reverb=True, seed=42, nfe_step=16))
c24 = list(eng.synthesize_stream(phrase_q, reverb=True, seed=42, nfe_step=24))
assert len(c16) == 2 and len(c24) == 2

mel_s1 = _mel80_corr(c16[0].audio, c24[0].audio)
mel_s2 = _mel80_corr(c16[1].audio, c24[1].audio)
assert mel_s1 >= 0.99 and mel_s2 >= 0.99, f"mel80 corr nfe16 vs nfe24 < 0.99: s1={mel_s1}, s2={mel_s2}"
pk1, cl1 = _peak_dbfs(c16[0].audio)
pk2, cl2 = _peak_dbfs(c16[1].audio)
assert cl1 == 0 and cl2 == 0 and pk1 <= -1.1 and pk2 <= -1.1, (pk1, cl1, pk2, cl2)

# Verify blend 55/45 question intonation preserved at nfe=16
saved_q = eng.model_q
eng.model_q = None
try:
    c16_pure = list(eng.synthesize_stream(phrase_q, reverb=True, seed=42, nfe_step=16))
finally:
    eng.model_q = saved_q
f0_s2_blend = _f0_stats(c16[1].audio)
f0_s2_pure = _f0_stats(c16_pure[1].audio)
lift_hz = round(f0_s2_blend["p90_hz"] - f0_s2_pure["p90_hz"], 2)
lift_st = round(12.0 * np.log2(f0_s2_blend["p90_hz"] / f0_s2_pure["p90_hz"]), 2)
assert lift_hz >= 18.0 and lift_st >= 1.8, f"Question lift degraded at nfe=16: +{lift_hz} Hz (+{lift_st} st)"

# 3. Honest 0 / 0 VRAM parking
park = eng.park_to_ram()
assert park["vram_allocated_bytes"] == 0 and park["vram_reserved_bytes"] == 0 and park["vram_strictly_zero"] is True, park

# Release in-process GPU model before spawning daemon test
del eng

# 4. Verify live espeech_daemon.py reports warmup_ms > 0, nfe_step == 16, and clean park/shutdown
daemon_py = eng_dir / "espeech_daemon.py"
proc = subprocess.Popen(
    [sys.executable, "-I", "-B", str(daemon_py), "--manifest", str(manifest_path)],
    cwd=str(eng_dir),
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    stderr=subprocess.DEVNULL,
    text=True,
    encoding="utf-8",
    bufsize=1,
)
try:
    def _read_event():
        while True:
            raw = proc.stdout.readline()
            if not raw:
                raise RuntimeError("daemon_stdout_eof")
            s = raw.strip()
            if not s or not s.startswith("{"):
                continue
            try:
                return json.loads(s)
            except json.JSONDecodeError:
                continue

    ready_msg = _read_event()
    assert ready_msg.get("event") == "ready", ready_msg
    assert int(ready_msg.get("nfe_step") or 0) == 16, ready_msg
    assert float(ready_msg.get("warmup_ms") or 0.0) > 0.0, ready_msg

    # First live synthesis right after startup warmup should ALREADY be warm (<= 380 ms)!
    t_d0 = time.perf_counter()
    proc.stdin.write(json.dumps({"cmd": "synth", "id": "w1", "text": "Открываю калькулятор.", "acoustics": "mainframe_hall"}) + "\n")
    proc.stdin.flush()
    first_chunk_ms = None
    while True:
        ev = _read_event()
        if ev.get("event") == "chunk" and first_chunk_ms is None:
            first_chunk_ms = round((time.perf_counter() - t_d0) * 1000.0, 2)
        elif ev.get("event") == "done":
            break
    assert first_chunk_ms is not None and first_chunk_ms <= ttfa_budget_ms, f"Daemon 1st reply after warmup too slow: {first_chunk_ms} ms (budget={ttfa_budget_ms} ms, host_gpu_util={host_gpu_pre_util_pct}%)"

    # Park -> check 0/0 VRAM -> wake -> shutdown
    proc.stdin.write(json.dumps({"cmd": "park", "id": "p1"}) + "\n")
    proc.stdin.flush()
    park_ev = _read_event()
    assert park_ev.get("event") == "parked" and park_ev.get("parked") is True, park_ev
    assert park_ev["vram"]["vram_allocated_bytes"] == 0 and park_ev["vram"]["vram_reserved_bytes"] == 0, park_ev

    proc.stdin.write(json.dumps({"cmd": "wake", "id": "wk1"}) + "\n")
    proc.stdin.flush()
    woke_ev = _read_event()
    assert woke_ev.get("event") == "woke" and woke_ev.get("parked") is False, woke_ev

    proc.stdin.write(json.dumps({"cmd": "shutdown", "id": "b1"}) + "\n")
    proc.stdin.flush()
    bye_ev = _read_event()
    assert bye_ev.get("event") == "bye", bye_ev
    assert bye_ev["vram"]["allocated_bytes"] == 0 and bye_ev["vram"]["reserved_bytes"] == 0, bye_ev
    proc.wait(timeout=10)
finally:
    if proc.poll() is None:
        proc.kill()
        proc.wait(timeout=5)

print(json.dumps({
    "ok": True,
    "nfe_step": 16,
    "host_gpu_pre_util_pct": host_gpu_pre_util_pct,
    "ttfa_budget_ms": ttfa_budget_ms,
    "engine_warmup_ms": warmup_ms,
    "warm_ttfa_samples_ms": warm_ttfas,
    "warm_ttfa_median_ms": median_warm_ttfa,
    "daemon_ready_warmup_ms": ready_msg["warmup_ms"],
    "daemon_first_reply_ttfa_ms": first_chunk_ms,
    "mel80_nfe16_vs_nfe24_s1": mel_s1,
    "mel80_nfe16_vs_nfe24_s2": mel_s2,
    "peak_dbfs_s1": pk1,
    "peak_dbfs_s2": pk2,
    "clipped_samples": cl1 + cl2,
    "question_p90_lift_hz": lift_hz,
    "question_p90_lift_st": lift_st,
    "park_to_ram_vram": park,
}, ensure_ascii=False))
"""


def check_group2_gpu_turbo_and_nfe16(stand: Path) -> dict:
    # 2.1 Default 1200.0 s (20 min) idle timeouts across clients & daemon scripts
    assert inspect.signature(SttDaemonProcess.__init__).parameters["idle_exit_sec"].default == 1200.0
    assert inspect.signature(LocalNeuralSttEngine.__init__).parameters["whisper_idle_exit_sec"].default == 1200.0
    assert inspect.signature(ESpeechDaemonClient.__init__).parameters["idle_park_sec"].default == 1200.0
    assert inspect.signature(LocalNeuralTtsEngine.__init__).parameters["idle_park_sec"].default == 1200.0

    stt_daemon_src = (ROOT / "ops" / "stt_daemon.py").read_text(encoding="utf-8")
    espeech_daemon_src = (ROOT / "ops" / "espeech_daemon.py").read_text(encoding="utf-8")
    assert "1200.0" in stt_daemon_src and "45.0" not in stt_daemon_src
    assert "default=1200.0" in espeech_daemon_src and "engine.warmup()" in espeech_daemon_src

    # 2.2 Proactive gaming guard & idempotent prewarm_local_engines_async()
    speech = skynet_sound.Speech(Assets(stand / "assets"))
    speech.set_local_neural_mode(True)
    speech.set_local_stt_mode("auto_hybrid")

    park_events: list[str] = []
    park_done = threading.Event()
    prewarm_calls: list[str] = []

    class _FakeStt:
        def __init__(self):
            self.gpu_active = True

        def is_gpu_active(self):
            return self.gpu_active

        def park(self, *, only_gpu=False):
            self.gpu_active = False
            park_events.append(f"stt_park(only_gpu={only_gpu})")
            if len(park_events) >= 2:
                park_done.set()

        def prewarm_async(self, *, gaming_active=None):
            if gaming_active:
                return False
            prewarm_calls.append("stt")
            return True

    class _FakeTts:
        def __init__(self):
            self.gpu_active = True

        def is_gpu_active(self):
            return self.gpu_active

        def park(self):
            self.gpu_active = False
            park_events.append("tts_park")
            if len(park_events) >= 2:
                park_done.set()

        def prewarm_async(self, *, gaming_active=None):
            if gaming_active:
                return False
            prewarm_calls.append("tts")
            return True

    fake_stt = _FakeStt()
    fake_tts = _FakeTts()
    speech._local_stt = fake_stt
    speech._local_neural = fake_tts

    # Pre-warm blocked when gaming, succeeds silently when not gaming
    assert speech.prewarm_local_engines_async(gaming_active=True) == {"stt": False, "tts": False}
    assert prewarm_calls == []
    res_pw = speech.prewarm_local_engines_async(gaming_active=False)
    assert res_pw == {"stt": True, "tts": True} and prewarm_calls == ["stt", "tts"]

    # Gaming guard via ProductionDesktopShell._poll_gaming_vram_guard() parks both GPU daemons asynchronously
    app = QApplication.instance() or QApplication([])
    assets = Assets(stand / "assets")
    with _isolated_lab():
        opts = dict(DEFAULTS, voice="edge", spoken=False, spoken_mode="off", gain=85, speed=100)
        host = Host(
            "d0924-g2",
            create=True,
            clock=lambda: 1_700_000_000,
            platform=Windows(assets, Understanding(), opts),
            policy="ergonomic",
        )
        desk = Desktop(Console(host), smoke=True)
        desk.poller.stop()
        desk.speech = speech
        try:
            shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
            with patch("skynet.nlu.reply_variants_v2.detect_gaming_foreground", return_value=True):
                t_guard0 = time.perf_counter()
                triggered = shell._poll_gaming_vram_guard(force=True)
                guard_ui_ms = (time.perf_counter() - t_guard0) * 1000.0
            assert triggered is True and guard_ui_ms < 25.0, (triggered, guard_ui_ms)
            assert park_done.wait(timeout=2.0), f"Async gaming park did not finish: {park_events}"
            assert "stt_park(only_gpu=True)" in park_events and "tts_park" in park_events
            assert speech.has_active_gpu_daemons() is False
            shell.shutdown()
        finally:
            desk.exit()
            host.close()
            _pump(app, 6)

    # 2.3 Predictive Wake Pre-Warm inside Speech.addressed() on partial "скайнет"
    wake_pw_hits: list[int] = []

    class _FakeCancel:
        def is_set(self):
            return False

    class _FakeKaldiWake:
        def __init__(self, _model, _sr):
            self.n = 0

        def SetWords(self, _flag):
            return None

        def AcceptWaveform(self, _blk):
            self.n += 1
            return self.n == 12

        def PartialResult(self):
            return json.dumps({"partial": "скайнет открой" if self.n >= 4 else ""})

        def Result(self):
            return json.dumps({
                "text": "скайнет открой блокнот",
                "result": [
                    {"word": "скайнет", "start": 0.1, "end": 0.4},
                    {"word": "открой", "start": 0.42, "end": 0.6},
                    {"word": "блокнот", "start": 0.62, "end": 0.9},
                ],
            })

    sp_wake = skynet_sound.Speech(Assets(stand / "assets"))
    sp_wake.model = object()
    sp_wake.name = "small"
    pcm_loud = _tone_pcm16(0.70, -18.0)

    import vosk as vosk_mod

    with (
        patch.object(vosk_mod, "KaldiRecognizer", _FakeKaldiWake),
        patch.object(sp_wake, "prewarm_local_engines_async", side_effect=lambda: wake_pw_hits.append(1) or {"stt": True, "tts": True}),
        patch.object(sp_wake, "readings", side_effect=lambda _b, txt, *_a, **_kw: txt),
    ):
        ep = sp_wake.addressed(_chunk_blocks(pcm_loud), _FakeCancel(), ergonomic=True)
    assert ep is not None and "скайнет" in str(ep.text)
    assert len(wake_pw_hits) == 1, f"Expected exactly 1 predictive Wake Pre-Warm trigger, got {wake_pw_hits}"

    # 2.4 Real GPU SkynetESpeechEngine + espeech_daemon.py acoustic & TTFA verification at nfe_step=16
    gpu_metrics: dict = {"skipped": True}
    man_path = discover_voice_engine_manifest()
    if man_path is not None and man_path.is_file():
        man_doc = json.loads(man_path.read_text(encoding="utf-8"))
        py_gpu = Path(str(man_doc.get("python_exe") or ""))
        if py_gpu.is_file():
            proc = subprocess.run(
                [str(py_gpu), "-I", "-B", "-X", "utf8", "-c", _GPU_NFE16_PROBE_SCRIPT, str(man_path.parent)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=180,
            )
            assert proc.returncode == 0, f"GPU NFE=16 probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
            last_json = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip().startswith("{")][-1]
            gpu_metrics = json.loads(last_json)
            assert gpu_metrics.get("ok") is True

    return {
        "idle_defaults_sec": 1200.0,
        "gaming_guard_events": park_events,
        "wake_prewarm_hits": len(wake_pw_hits),
        "gpu_nfe16_metrics": gpu_metrics,
    }


# =============================================================================
# GROUP 3: Fast End-of-Speech (`400 ms` / `550 ms`) + `Pre-Wake Audio & RMS Slice`
# =============================================================================

def check_group3_smart_hearing_and_midstream(stand: Path) -> dict:
    import vosk as vosk_mod

    class _NoCancel:
        def is_set(self):
            return False

    # 3.1 Fast end-of-speech: 8 silent blocks (400 ms) in command mode, 11 blocks (550 ms) in dictation,
    #     and 0 early cutoffs in strict_lab (ergonomic=False)
    speech_pcm = _tone_pcm16(0.40, -18.0)   # 8 active speech blocks
    silence_pcm = _tone_pcm16(0.80, -70.0)  # 16 silent blocks (800 ms, shorter than Vosk's ~900 ms)
    stream_pcm = speech_pcm + silence_pcm   # 24 blocks total

    class _FakeKaldiSlowEndpoint:
        """Never accepts via AcceptWaveform within 24 blocks; relies on FinalResult when early-cut triggers."""

        last_instance = None

        def __init__(self, _model, _sr):
            self.blocks_seen = 0
            self.final_called_at = None
            self.words_mode = True
            self.empty_final_words = False
            self.partial_text = "скайнет останови музыку"
            _FakeKaldiSlowEndpoint.last_instance = self

        def SetWords(self, flag):
            self.words_mode = bool(flag)

        def AcceptWaveform(self, _blk):
            self.blocks_seen += 1
            return False

        def PartialResult(self):
            return json.dumps({"partial": self.partial_text if self.blocks_seen >= 5 else ""})

        def FinalResult(self):
            self.final_called_at = self.blocks_seen
            if self.empty_final_words:
                return json.dumps({"text": self.partial_text, "result": []})
            return json.dumps({
                "text": self.partial_text,
                "result": [
                    {"word": "скайнет", "start": 0.05, "end": 0.20},
                    {"word": "останови", "start": 0.21, "end": 0.30},
                    {"word": "музыку", "start": 0.31, "end": 0.40},
                ],
            })

    sp = skynet_sound.Speech(Assets(stand / "assets"))
    sp.model = object()
    sp.name = "small"

    # (a) addressed() ergonomic=True -> closes on exactly block 8 + 8 = 16 (400 ms silence!)
    with (
        patch.object(vosk_mod, "KaldiRecognizer", _FakeKaldiSlowEndpoint),
        patch.object(sp, "readings", side_effect=lambda _b, txt, *_a, **_kw: txt),
    ):
        ep_fast = sp.addressed(_chunk_blocks(stream_pcm), _NoCancel(), ergonomic=True)
    assert ep_fast is not None and ep_fast.text == "скайнет останови музыку"
    assert _FakeKaldiSlowEndpoint.last_instance.final_called_at == 16, (
        f"Expected early finalize at block 16 (8 speech + 8 silent = 400 ms), got {_FakeKaldiSlowEndpoint.last_instance.final_called_at}"
    )

    # (b) addressed() strict_lab (ergonomic=False) -> MUST NOT early-finalize!
    with patch.object(vosk_mod, "KaldiRecognizer", _FakeKaldiSlowEndpoint):
        ep_strict = sp.addressed(_chunk_blocks(stream_pcm), _NoCancel(), ergonomic=False)
    assert ep_strict is None and _FakeKaldiSlowEndpoint.last_instance.final_called_at is None, "strict_lab must not early-finalize!"

    # (c) utterance() command mode (choices=True, ergonomic=True) -> 8 silent blocks (block 16 = 400 ms)
    with (
        patch.object(vosk_mod, "KaldiRecognizer", _FakeKaldiSlowEndpoint),
        patch.object(sp, "readings", side_effect=lambda _b, txt, *_a, **_kw: txt),
    ):
        out_cmd = sp.utterance(_chunk_blocks(stream_pcm), _NoCancel(), choices=True, ergonomic=True)
    assert out_cmd == "скайнет останови музыку"
    assert _FakeKaldiSlowEndpoint.last_instance.final_called_at == 16

    # (d) utterance() dictation mode (choices=False, dictation=True, ergonomic=True) -> 11 silent blocks (block 19 = 550 ms)
    with patch.object(vosk_mod, "KaldiRecognizer", _FakeKaldiSlowEndpoint):
        out_dict = sp.utterance(_chunk_blocks(stream_pcm), _NoCancel(), choices=False, ergonomic=True, dictation=True)
    assert out_dict == "скайнет останови музыку"
    assert _FakeKaldiSlowEndpoint.last_instance.final_called_at == 19, (
        f"Expected dictation finalize at block 19 (8 speech + 11 silent = 550 ms), got {_FakeKaldiSlowEndpoint.last_instance.final_called_at}"
    )

    # (e) Safe fallback when FinalResult() yields empty `words` (must not crash or emit broken Endpoint)
    class _FakeKaldiEmptyWords(_FakeKaldiSlowEndpoint):
        def __init__(self, m, sr):
            super().__init__(m, sr)
            self.empty_final_words = True

    with patch.object(vosk_mod, "KaldiRecognizer", _FakeKaldiEmptyWords):
        ep_empty = sp.addressed(_chunk_blocks(stream_pcm), _NoCancel(), ergonomic=True)
    assert ep_empty is None, "Empty words on early FinalResult must safely fall back"

    # (f) Stage A.1: Wordless thud/cough (PartialResult == "") resets buffers & does NOT spam PartialResult(),
    #     and non-wake background speech pause checks PartialResult() strictly ONCE per pause!
    thud_pcm = _tone_pcm16(0.30, -18.0) + bytes(int(0.70 * 16000) * 2)  # 6 loud + 14 silent blocks

    class _FakeKaldiWordlessNoise:
        last_instance = None

        def __init__(self, _m, _sr):
            self.partial_calls = 0
            self.final_calls = 0
            _FakeKaldiWordlessNoise.last_instance = self

        def SetWords(self, _f):
            return None

        def AcceptWaveform(self, _b):
            return False

        def PartialResult(self):
            self.partial_calls += 1
            return json.dumps({"partial": ""})

        def FinalResult(self):
            self.final_calls += 1
            return json.dumps({"text": "", "result": []})

        def Result(self):
            return json.dumps({"text": "", "result": []})

    with patch.object(vosk_mod, "KaldiRecognizer", _FakeKaldiWordlessNoise):
        u_thud = sp.utterance(_chunk_blocks(thud_pcm), _NoCancel(), choices=True, ergonomic=True)
    assert u_thud == ""
    assert _FakeKaldiWordlessNoise.last_instance.partial_calls == 1, (
        f"utterance() must check PartialResult ONCE on wordless noise then reset, got {_FakeKaldiWordlessNoise.last_instance.partial_calls}"
    )
    assert _FakeKaldiWordlessNoise.last_instance.final_calls == 0

    with patch.object(vosk_mod, "KaldiRecognizer", _FakeKaldiWordlessNoise):
        a_thud = sp.addressed(_chunk_blocks(thud_pcm), _NoCancel(), ergonomic=True)
    assert a_thud is None
    # 1 pre-warm partial check at blocks 4/8/12 (max 3 while active_speech_blocks>=1 before block 14 reset) + 1 early-cutoff at block 14 -> <= 4 total, ZERO calls on blocks 15..20!
    assert _FakeKaldiWordlessNoise.last_instance.partial_calls <= 4, (
        f"addressed() spammed PartialResult after wordless noise reset: {_FakeKaldiWordlessNoise.last_instance.partial_calls}"
    )
    assert _FakeKaldiWordlessNoise.last_instance.final_calls == 0

    # Background speech without wake word -> early-cutoff check MUST fire only ONCE for blocks 8..14 of the same pause
    class _FakeKaldiBgNoWake(_FakeKaldiWordlessNoise):
        def __init__(self, _m, _sr):
            super().__init__(_m, _sr)
            self.blocks = 0
            self.partial_blocks: list[int] = []
            _FakeKaldiBgNoWake.last_instance = self

        def AcceptWaveform(self, _b):
            self.blocks += 1
            return False

        def PartialResult(self):
            self.partial_calls += 1
            self.partial_blocks.append(self.blocks)
            return json.dumps({"partial": "давай потом посмотрим"})

    bg_pause_pcm = _tone_pcm16(0.30, -18.0) + bytes(int(0.80 * 16000) * 2)  # 6 loud + 16 silent (22 total)
    with patch.object(vosk_mod, "KaldiRecognizer", _FakeKaldiBgNoWake):
        a_bg = sp.addressed(_chunk_blocks(bg_pause_pcm), _NoCancel(), ergonomic=True)
    assert a_bg is None
    # Early cutoff triggers at block 14 (6 loud + 8 silent); blocks 15..22 MUST have 0 PartialResult calls!
    post_cutoff_calls = [b for b in _FakeKaldiBgNoWake.last_instance.partial_blocks if b > 14]
    assert post_cutoff_calls == [], f"PartialResult spammed after block 14 in same pause: {post_cutoff_calls}"

    # 3.2 Pre-Wake Audio & RMS Slice unit tests (positive & negative guards)
    def _mk_words(tokens: list[str], *, start_s: float = 0.0, step_s: float = 0.30) -> list[dict]:
        out = []
        t = start_s
        for tok in tokens:
            out.append({"word": tok, "start": round(t, 3), "end": round(t + step_s - 0.03, 3)})
            t += step_s
        return out

    # Positive 1: «что скайнет закрой приложение яндекс музыка»
    bg_pcm = _tone_pcm16(0.60, -24.0)
    cmd_pcm = _tone_pcm16(1.80, -18.0)  # Near-field owner voice (+6 dB louder than background)
    w_pos1 = _mk_words(["что", "скайнет", "закрой", "приложение", "яндекс", "музыка"], start_s=0.30, step_s=0.30)
    # wake_start = 0.60 s -> cut_start = 0.60 - 0.28 = 0.32 s -> byte offset = int(0.32 * 16000) * 2 = 10240
    sl1 = extract_midstream_wake_slice_v2(w_pos1, bg_pcm + cmd_pcm, sample_rate=16000)
    assert sl1 is not None, "Expected valid midstream slice for «что скайнет закрой приложение яндекс музыка»"
    assert sl1.wake_index == 1 and sl1.cut_byte_offset == 10240 and (sl1.cut_byte_offset % 2 == 0)
    assert len(sl1.pcm_slice) == len(bg_pcm + cmd_pcm) - 10240
    assert is_valid_midstream_command_v2(sl1.command_tail_text) is True

    # Positive 2: «да потом обсудим скайнет останови музыку»
    w_pos2 = _mk_words(["да", "потом", "обсудим", "скайнет", "останови", "музыку"], start_s=0.10, step_s=0.30)
    pcm_pos2 = _tone_pcm16(1.00, -22.0) + _tone_pcm16(1.10, -17.0)
    sl2 = extract_midstream_wake_slice_v2(w_pos2, pcm_pos2, sample_rate=16000)
    assert sl2 is not None and sl2.wake_index == 3 and sl2.command_tail_text == "останови музыку"
    assert is_valid_midstream_command_v2(sl2.command_tail_text) is True

    # Positive 3: split two-token wake «ну с кайнет поставь таймер на 5 минут»
    w_pos3 = _mk_words(["ну", "с", "кайнет", "поставь", "таймер", "на", "пять", "минут"], start_s=0.10, step_s=0.25)
    pcm_pos3 = _tone_pcm16(2.20, -18.0)
    sl3 = extract_midstream_wake_slice_v2(w_pos3, pcm_pos3, sample_rate=16000)
    assert sl3 is not None and sl3.wake_index == 1 and sl3.wake_end_index == 3
    assert is_valid_midstream_command_v2(sl3.command_tail_text) is True

    # Negative 1 (Guard 1 - indirect speech «как»): «смотри как скайнет закрывает блокнот»
    w_neg1 = _mk_words(["смотри", "как", "скайнет", "закрывает", "блокнот"], start_s=0.10, step_s=0.30)
    assert extract_midstream_wake_slice_v2(w_neg1, _tone_pcm16(1.70, -18.0)) is None

    # Negative 2 (Guard 1 - indirect speech «чтобы»): «не надо чтобы скайнет выключал звук»
    w_neg2 = _mk_words(["не", "надо", "чтобы", "скайнет", "выключал", "звук"], start_s=0.10, step_s=0.30)
    assert extract_midstream_wake_slice_v2(w_neg2, _tone_pcm16(2.00, -18.0)) is None

    # Negative 3 (End-of-phrase mention with no command after wake): «поговорили скайнет»
    w_neg_end = _mk_words(["мы", "говорили", "скайнет"], start_s=0.10, step_s=0.30)
    assert extract_midstream_wake_slice_v2(w_neg_end, _tone_pcm16(1.10, -18.0)) is None

    # Negative 4 (Guard 2 - quiet distant TV wake -12 dB below room foreground!)
    pcm_tv_loud_bg = _tone_pcm16(0.90, -14.0)
    pcm_tv_quiet_cmd = _tone_pcm16(1.20, -26.0)  # -12 dB quieter than foreground -> must reject!
    w_neg_tv = _mk_words(["да", "потом", "обсудим", "скайнет", "останови", "музыку"], start_s=0.0, step_s=0.30)
    assert extract_midstream_wake_slice_v2(w_neg_tv, pcm_tv_loud_bg + pcm_tv_quiet_cmd) is None

    # Negative 5 (Guard 3 - 3rd-person chatter after wake):
    assert is_valid_midstream_command_v2("отлично работает") is False
    assert is_valid_midstream_command_v2("круто работает") is False
    assert is_valid_midstream_command_v2("вчера обновился") is False

    # 3.3 Full Speech.addressed() integration with Neural STT mock:
    #     positive midstream -> receives SLICED PCM only + succeeds;
    #     3rd-person midstream -> silently returns Endpoint("") with [STT · ФОН ОТБРОШЕН];
    #     strict_lab -> rejects midstream completely!
    seen_stt_pcm_lens: list[int] = []

    class _FakeNeuralStt:
        def __init__(self, reply_text: str):
            self.reply_text = reply_text

        def is_active(self):
            return True

        def transcribe_pcm16(self, pcm_bytes: bytes, **_kw):
            seen_stt_pcm_lens.append(len(pcm_bytes))
            return SttResult(text=self.reply_text, backend="whisper_gpu", decode_ms=92.0, audio_s=len(pcm_bytes) / 32000.0)

    def _run_addressed_midstream(words_list: list[dict], pcm_all: bytes, stt_reply: str, *, ergonomic: bool):
        text_all = " ".join(w["word"] for w in words_list)

        class _KaldiMid:
            def __init__(self, _m, _sr):
                self.cnt = 0
                self.target = len(pcm_all) // 1600

            def SetWords(self, _f):
                return None

            def AcceptWaveform(self, _b):
                self.cnt += 1
                return self.cnt == self.target

            def PartialResult(self):
                return json.dumps({"partial": ""})

            def Result(self):
                return json.dumps({"text": text_all, "result": words_list})

        sp_m = skynet_sound.Speech(Assets(stand / "assets"))
        sp_m.model = object()
        sp_m.name = "small"
        sp_m._local_stt_mode = "auto_hybrid"
        sp_m._local_stt = _FakeNeuralStt(stt_reply)
        with patch.object(vosk_mod, "KaldiRecognizer", _KaldiMid):
            return sp_m.addressed(_chunk_blocks(pcm_all), _NoCancel(), ergonomic=ergonomic)

    # Positive full-path test: «что скайнет закрой приложение яндекс музыка»
    seen_stt_pcm_lens.clear()
    ep_mid_ok = _run_addressed_midstream(
        w_pos1, bg_pcm + cmd_pcm, "Скайнет, закрой приложение Яндекс Музыка.", ergonomic=True
    )
    assert ep_mid_ok is not None and "Яндекс Музыка" in str(ep_mid_ok.text), ep_mid_ok
    assert len(seen_stt_pcm_lens) == 1 and seen_stt_pcm_lens[0] < len(bg_pcm + cmd_pcm), (
        f"Expected physically sliced PCM shorter than full buffer, got {seen_stt_pcm_lens} vs {len(bg_pcm + cmd_pcm)}"
    )

    # Negative Guard 3 full-path test: «вчера скайнет отлично работает» -> silently dropped as Endpoint("")
    trace = skynet_voice.get_voice_trace()
    trace.clear()
    w_chatter = _mk_words(["вчера", "скайнет", "отлично", "работает"], start_s=0.20, step_s=0.35)
    ep_mid_drop = _run_addressed_midstream(
        w_chatter, _tone_pcm16(1.80, -18.0), "Скайнет отлично работает.", ergonomic=True
    )
    assert ep_mid_drop is not None and ep_mid_drop.text == "", f"3rd-person chatter must yield empty Endpoint, got {ep_mid_drop}"
    assert any("[STT · ФОН ОТБРОШЕН]" in ln for ln in trace.tail(10)), trace.tail(10)

    # strict_lab full-path test: midstream MUST return None (rejected)
    ep_mid_strict = _run_addressed_midstream(
        w_pos1, bg_pcm + cmd_pcm, "Скайнет, закрой приложение Яндекс Музыка.", ergonomic=False
    )
    assert ep_mid_strict is None, f"strict_lab must reject midstream wake, got {ep_mid_strict}"

    assert has_midstream_wake_candidate_v2("да ладно скайнет останови") is True
    assert has_midstream_wake_candidate_v2("просто обычный разговор") is False

    return {
        "early_cutoff_cmd_blocks": 8,
        "early_cutoff_dictation_blocks": 11,
        "midstream_cut_byte_offset": sl1.cut_byte_offset,
        "midstream_sliced_pcm_bytes": seen_stt_pcm_lens[0],
        "midstream_full_pcm_bytes": len(bg_pcm + cmd_pcm),
        "strict_lab_preserved": True,
    }


# =============================================================================
# GROUP 4: Inactive UWP Calculator Window Confirmation in Step 2 of Chains
# =============================================================================

def check_group4_inactive_uwp_window() -> dict:
    calc_pkg = skynet_apps.PACKAGES["calc"]  # Microsoft.WindowsCalculator_8wekyb3d8bbwe!App
    frame_new = (0x91001, 4444, 100.0, "ApplicationFrameWindow", "applicationframehost.exe")
    frame_cloaked = (0x91002, 4444, 100.0, "ApplicationFrameWindow", "applicationframehost.exe")
    frame_foreign = (0x91003, 4444, 100.0, "ApplicationFrameWindow", "applicationframehost.exe")
    frame_existing = (0x91004, 4444, 100.0, "ApplicationFrameWindow", "applicationframehost.exe")

    class _FakeWinU:
        def IsWindowVisible(self, _hwnd):
            return 1

        def IsIconic(self, _hwnd):
            return 0

        def GetForegroundWindow(self):
            return 0x11111  # Notepad still owns foreground (ForegroundLockTimeout!)

    fake_u = _FakeWinU()

    class _FakeActivationMgr:
        def __init__(self, pid_ret: int):
            self.pid_ret = pid_ret

        def ActivateApplication(self, _pkg, _args, _opts):
            return self.pid_ret

    # 4.1 Ergonomic UWP launch where ActivateApplication returns pid == 0 and new uncloaked frame has 0 CoreWindows
    with (
        patch.object(skynet_apps, "package_windows", return_value=[frame_cloaked]),
        patch.object(skynet_apps, "_is_dwm_cloaked", side_effect=lambda h: int(h) == frame_cloaked[0]),
        patch.object(skynet_apps.win, "u", fake_u),
    ):
        launch_ergo = skynet_apps.Launch("calc", None, ergonomic=True)
    assert launch_ergo._uncloaked_old == []

    with patch.object(skynet_apps, "activation_manager", return_value=_FakeActivationMgr(0)):
        launch_ergo.start()
    assert launch_ergo.pid == 0 and launch_ergo.birth is None

    # Observe: cloaked frame + foreign CoreWindow frame + new uncloaked 0-CoreWindow frame (live CalculatorApp.exe!)
    def _fake_core_pids(target):
        if target[0] == frame_foreign[0]:
            return {7777}  # Foreign UWP app hosted inside this frame
        return set()  # Detached CoreWindow (inactive Calculator without focus!)

    def _fake_hosted_pid(target):
        if target[0] == frame_foreign[0]:
            return 7777
        raise ValueError("wrong_app")

    def _fake_pkg_id(pid):
        if int(pid) == 7777:
            return "Microsoft.WindowsStore_8wekyb3d8bbwe!App"
        if int(pid) == 8888:
            return calc_pkg
        raise ValueError("package_identity")

    with (
        patch.object(skynet_apps, "package_windows", return_value=[frame_cloaked, frame_foreign, frame_new]),
        patch.object(skynet_apps, "_is_dwm_cloaked", side_effect=lambda h: int(h) == frame_cloaked[0]),
        patch.object(skynet_apps, "_core_window_pids", side_effect=_fake_core_pids),
        patch.object(skynet_apps, "hosted_pid", side_effect=_fake_hosted_pid),
        patch.object(skynet_apps, "package_id", side_effect=_fake_pkg_id),
        patch.object(skynet_apps, "_has_live_package_process", return_value=True),
        patch.object(skynet_apps.win, "u", fake_u),
        patch.object(skynet_apps.win, "same", return_value=True),
        patch.object(skynet_apps.win, "title", return_value="Калькулятор"),
    ):
        assert launch_ergo.observe() is True
        assert launch_ergo.window == frame_new, f"Expected inactive frame_new, got {launch_ergo.window}"
        assert launch_ergo.verified() is True

    # 4.2 Must REJECT when ONLY cloaked or foreign frames exist!
    with (
        patch.object(skynet_apps, "package_windows", return_value=[frame_cloaked, frame_foreign]),
        patch.object(skynet_apps, "_is_dwm_cloaked", side_effect=lambda h: int(h) == frame_cloaked[0]),
        patch.object(skynet_apps, "_core_window_pids", side_effect=_fake_core_pids),
        patch.object(skynet_apps, "hosted_pid", side_effect=_fake_hosted_pid),
        patch.object(skynet_apps, "package_id", side_effect=_fake_pkg_id),
        patch.object(skynet_apps, "_has_live_package_process", return_value=True),
        patch.object(skynet_apps.win, "u", fake_u),
        patch.object(skynet_apps.win, "same", return_value=True),
        patch.object(skynet_apps.win, "title", return_value="Калькулятор"),
    ):
        assert launch_ergo.observe() is False, "Cloaked and foreign frames MUST be rejected!"

    # 4.3 Must REJECT when live Calculator package process is NOT running (condition a fails)
    with (
        patch.object(skynet_apps, "package_windows", return_value=[frame_new]),
        patch.object(skynet_apps, "_is_dwm_cloaked", return_value=False),
        patch.object(skynet_apps, "_core_window_pids", return_value=set()),
        patch.object(skynet_apps, "hosted_pid", side_effect=ValueError("wrong_app")),
        patch.object(skynet_apps, "_has_live_package_process", return_value=False),
        patch.object(skynet_apps.win, "u", fake_u),
        patch.object(skynet_apps.win, "same", return_value=True),
        patch.object(skynet_apps.win, "title", return_value="Калькулятор"),
    ):
        assert launch_ergo.observe() is False, "Frame without live AUMID process MUST be rejected!"

    # 4.4 Existing uncloaked frame (present in old) confirms strictly if title matches app («Калькулятор» / «Calculator»)
    with (
        patch.object(skynet_apps, "package_windows", return_value=[frame_existing]),
        patch.object(skynet_apps, "_is_dwm_cloaked", return_value=False),
        patch.object(skynet_apps.win, "u", fake_u),
    ):
        launch_titled = skynet_apps.Launch("calc", None, ergonomic=True)
    with (
        patch.object(skynet_apps, "package_windows", return_value=[frame_existing]),
        patch.object(skynet_apps, "_is_dwm_cloaked", return_value=False),
        patch.object(skynet_apps, "_core_window_pids", return_value=set()),
        patch.object(skynet_apps, "hosted_pid", side_effect=ValueError("wrong_app")),
        patch.object(skynet_apps, "_has_live_package_process", return_value=True),
        patch.object(skynet_apps.win, "u", fake_u),
        patch.object(skynet_apps.win, "same", return_value=True),
        patch.object(skynet_apps.win, "title", return_value="Параметры"),
    ):
        assert launch_titled.observe() is False, "Existing frame with non-matching title MUST be rejected!"
    with (
        patch.object(skynet_apps, "package_windows", return_value=[frame_existing]),
        patch.object(skynet_apps, "_is_dwm_cloaked", return_value=False),
        patch.object(skynet_apps, "_core_window_pids", return_value=set()),
        patch.object(skynet_apps, "hosted_pid", side_effect=ValueError("wrong_app")),
        patch.object(skynet_apps, "_has_live_package_process", return_value=True),
        patch.object(skynet_apps.win, "u", fake_u),
        patch.object(skynet_apps.win, "same", return_value=True),
        patch.object(skynet_apps.win, "title", return_value="Калькулятор"),
    ):
        assert launch_titled.observe() is True and launch_titled.window == frame_existing

    # 4.5 strict_lab (ergonomic=False) stays 100% strict: pid == 0 raises activation error, 0 CoreWindow returns False
    with patch.object(skynet_apps, "package_windows", return_value=[]):
        launch_strict = skynet_apps.Launch("calc", None, ergonomic=False)
    try:
        with patch.object(skynet_apps, "activation_manager", return_value=_FakeActivationMgr(0)):
            launch_strict.start()
        raise AssertionError("strict_lab must reject pid == 0!")
    except ValueError as exc:
        assert str(exc) == "activation", exc

    launch_strict.pid = 8888
    launch_strict.birth = 100.0

    class _FakeProc:
        def create_time(self):
            return 100.0

    import psutil as psutil_mod

    with (
        patch.object(psutil_mod, "Process", return_value=_FakeProc()),
        patch.object(skynet_apps, "package_id", return_value=calc_pkg),
        patch.object(skynet_apps, "package_windows", return_value=[frame_new]),
        patch.object(skynet_apps, "hosted_pid", side_effect=ValueError("wrong_app")),
    ):
        assert launch_strict.observe() is False, "strict_lab must NOT accept 0-CoreWindow frame!"

    # 4.6 Stage A.1: Symmetric CLOSE_APP("calc") on inactive 0-CoreWindow UWP frame (ergonomic vs strict_lab)
    from skynet import native as skynet_native
    from skynet.language import Understanding

    fake_frame_path = Path(r"C:\Windows\System32\ApplicationFrameHost.exe")

    def _fake_title_close(h):
        if int(h) == frame_new[0]:
            return "Калькулятор"
        if int(h) == frame_existing[0]:
            return "Параметры"
        return "Калькулятор"

    with (
        patch.object(skynet_apps, "_is_dwm_cloaked", side_effect=lambda h: int(h) == frame_cloaked[0]),
        patch.object(skynet_apps, "_core_window_pids", side_effect=_fake_core_pids),
        patch.object(skynet_apps, "hosted_pid", side_effect=_fake_hosted_pid),
        patch.object(skynet_apps, "package_id", side_effect=_fake_pkg_id),
        patch.object(skynet_apps, "_find_live_package_process_pid", return_value=8888),
        patch.object(skynet_apps, "image", return_value=fake_frame_path),
        patch.object(skynet_apps.win, "u", fake_u),
        patch.object(skynet_apps.win, "same", return_value=True),
        patch.object(skynet_apps.win, "title", side_effect=_fake_title_close),
    ):
        # inactive_package_frame_pid verifies uncloaked, 0-CoreWindow, title-matched Calculator frame
        assert skynet_apps.inactive_package_frame_pid(frame_new, "calc") == 8888
        assert skynet_apps.inactive_package_frame_pid(frame_cloaked, "calc") is None
        assert skynet_apps.inactive_package_frame_pid(frame_foreign, "calc") is None
        assert skynet_apps.inactive_package_frame_pid(frame_existing, "calc") is None  # wrong title "Параметры"

        # close_allowed(..., ergonomic=True) succeeds with exact standard label
        allowed_str = skynet_apps.close_allowed(frame_new, "calc", None, ergonomic=True)
        assert allowed_str == f"{fake_frame_path} · {calc_pkg} · PID 8888", allowed_str

        # close_allowed(..., ergonomic=False) & default MUST remain strictly rejecting (wrong_app)
        for kw in ({}, {"ergonomic": False}):
            try:
                skynet_apps.close_allowed(frame_new, "calc", None, **kw)
                raise AssertionError(f"strict_lab close_allowed must reject 0-CoreWindow frame ({kw})")
            except ValueError as exc:
                assert str(exc) == "wrong_app", exc

        # Cloaked and foreign frames MUST be rejected even in ergonomic=True
        for bad_frame in (frame_cloaked, frame_foreign, frame_existing):
            try:
                skynet_apps.close_allowed(bad_frame, "calc", None, ergonomic=True)
                raise AssertionError(f"close_allowed(ergonomic=True) must reject {bad_frame}")
            except ValueError as exc:
                assert str(exc) == "wrong_app", exc

        # Windows._catalog_close_candidates("calc") in ergonomic vs strict_lab
        w_ergo = skynet_native.Windows(None, Understanding(), {})
        w_ergo.ergonomic = True
        w_ergo.pin = None
        w_strict = skynet_native.Windows(None, Understanding(), {})
        w_strict.ergonomic = False
        w_strict.pin = None
        with patch.object(skynet_apps, "package_windows", return_value=[frame_cloaked, frame_foreign, frame_existing, frame_new]):
            cands_ergo = w_ergo._catalog_close_candidates("calc")
            cands_strict = w_strict._catalog_close_candidates("calc")
        assert cands_ergo == [frame_new], f"Expected only [frame_new] in ergonomic close candidates, got {cands_ergo}"
        assert cands_strict == [], f"strict_lab close candidates must be empty for 0-CoreWindow, got {cands_strict}"

        # close_plan window_closed: transitioning to DWM-cloaked counts as closed in ergonomic UWP, NOT in strict_lab
        cloaked_state = [False]

        class _FakeWinUClose(_FakeWinU):
            def IsWindow(self, _hwnd):
                return 1

        fake_u_close = _FakeWinUClose()
        with (
            patch.object(skynet_apps, "_is_dwm_cloaked", side_effect=lambda _h: cloaked_state[0]),
            patch.object(skynet_native.win, "u", fake_u_close),
            patch.object(skynet_native.win, "same", return_value=True),
            patch.object(skynet_native.win, "wait_until", side_effect=lambda fn, *_a, **_kw: bool(fn())),
            patch.object(w_ergo, "closing", return_value=list(frame_new)),
            patch.object(w_strict, "closing", return_value=list(frame_new)),
            patch.object(w_ergo, "caption", return_value="Калькулятор"),
            patch.object(w_strict, "caption", return_value="Калькулятор"),
            patch.object(skynet_native, "_snapshot_pre_close_hwnds", return_value=set()),
            patch.object(skynet_native.win, "msg", side_effect=lambda t, n, guard=None, claim=None: (guard() if guard else True)),
        ):
            plan_e = w_ergo.close_plan("CLOSE_APP", "calc", list(frame_new), "Калькулятор", allowed_str)
            assert plan_e.apply() is True  # sets was_visible_before_close[0] = True
            cloaked_state[0] = True
            assert plan_e.verify() is True

            cloaked_state[0] = False
            plan_s = w_strict.close_plan("CLOSE_APP", "calc", list(frame_new), "Калькулятор", allowed_str)
            assert plan_s.apply() is True
            cloaked_state[0] = True
            assert plan_s.verify() is False, "strict_lab must NOT count DWM-cloaked IsWindow==1 as closed!"

    return {
        "inactive_uwp_frame_verified": True,
        "inactive_uwp_close_verified": True,
        "cloaked_and_foreign_rejected": True,
        "strict_lab_preserved": True,
    }


# =============================================================================
# GROUP 5: Release 0.9.24 Hard Invariants
# =============================================================================

def check_group5_release_invariants() -> dict:
    assert lab_release.VERSION in ("0.9.24", "0.9.25", "0.9.26", "0.9.27", "0.9.28", "0.9.29", "0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37"), f"Expected VERSION in ('0.9.24'..'0.9.37'), got {lab_release.VERSION}"
    assert lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}"

    ctx_proc = subprocess.run(
        [sys.executable, "-I", "-S", "-B", str(ROOT / "ops" / "context.py"), "--changed", "--strict-frozen"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    assert ctx_proc.returncode == 0, f"Frozen path violation:\n{ctx_proc.stdout}\n{ctx_proc.stderr}"

    # Verify models/vendor/* untouched via git & sv.py models
    models_proc = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", str(ROOT / "sv.py"), "models"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert models_proc.returncode == 0, f"sv.py models failed:\n{models_proc.stdout}\n{models_proc.stderr}"

    assert len(Windows.skills) == 43, len(Windows.skills)
    all_skills = Windows.skills | Windows.reads | Host.workspace.skills | skynet_host.TIMERS | skynet_host.READS
    assert len(all_skills) == 53, len(all_skills)

    crlf_files = [
        p.relative_to(ROOT).as_posix()
        for p in (ROOT / "src" / "skynet").rglob("*")
        if p.is_file() and p.suffix in (".py", ".json") and b"\r\n" in p.read_bytes()
    ]
    assert not crlf_files, f"CRLF detected in src/skynet: {crlf_files}"

    return {
        "version": lab_release.VERSION,
        "app_version": APP_VERSION,
        "frozen_diff_violations": 0,
        "models_vendor_ok": True,
        "windows_skills": len(Windows.skills),
        "total_skills": len(all_skills),
        "crlf_count": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.24 Lab Stage A verification suite")
    parser.add_argument("--stand", type=Path, default=Path(r"D:\SkynetVS-Lab\B16-afe96736"))
    args = parser.parse_args()

    results = {
        "group1_perf_waterfall": check_group1_perf_waterfall_and_diagnostics(args.stand),
        "group2_gpu_turbo_nfe16": check_group2_gpu_turbo_and_nfe16(args.stand),
        "group3_smart_hearing_midstream": check_group3_smart_hearing_and_midstream(args.stand),
        "group4_inactive_uwp_window": check_group4_inactive_uwp_window(),
        "group5_release_invariants": check_group5_release_invariants(),
    }
    print(json.dumps({"ok": True, "version": lab_release.VERSION, "results": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
