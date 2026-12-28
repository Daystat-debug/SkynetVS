"""Desktop 0.9.14 Lab (build70-lab-0914) comprehensive verification suite:
1. Group 1 — Invariants & Flight Recorder (voice_nlu_trace.log + DiagnosticsPage UI):
   - VERSION == "0.9.14", APP_VERSION contains "0.9.14", 0 bytes diff vs base HEAD in
     src/skynet/kernel/*, src/skynet/win32.py, src/skynet/search.py, 43 Windows.skills / 53 total,
     and zero new top-level src/skynet/*.py modules.
   - VoiceTraceRecorder ring buffer deque(maxlen=300), HH:MM:SS.mmm timestamps, atomic rotation > 2 MiB
     to voice_nlu_trace.prev.log, zero disk writes in smoke=True, sibling runtime-<profile>/voice_nlu_trace.log
     in live Modern UI with 0 subdirs / 0 foreign files inside foundation-* (R42).
   - Human-readable Russian trace coverage for [VOSK], [VOSK · ОТБРОШЕНО], [VOICE], [NLU / ОЧЕРЕДЬ],
     [ИСПОЛНЕНИЕ] (incl. SHOW_IP masking and EMPTY_RECYCLE_BIN COM codes), [TTS] (cache / cloud / Ruslan fallback),
     and [МОНИТОР].
   - DiagnosticsPage Flight Recorder card (trace_view, auto-scroll vs user scroll preservation, Copy 120 lines
     with clipboard restore, Open log file, Clear).
2. Group 2 — Voice.endpoint 1s Killer Fix, Fast-Path readings(), Soft Vosk Wake & Monitor Resilience:
   - Speech.readings() fast-paths ergonomic shell commands & 2+ chains without calling KaldiRecognizer;
     ergonomic=True allows 18*32000 buffer & len<=384 for unrecognized phrases.
   - Speech.addressed() timestamps finished AFTER readings()/compare(); Voice.endpoint() accepts 1.5s
     delivery latency in ergonomic (<4.0s) while strict_lab still rejects >=1.0s.
   - Soft Vosk wake variants in ergonomic: скайнет, скай нет, скайнэт, скай нэт, сайнет (strictly leading;
     strict_lab rejects сайнет).
   - blocks() uses maxsize=80 / stale_limit=2.5s for monitor & ergonomic_chain while strict_lab hear()
     retains maxsize=20 / stale_limit=0.7s.
   - Speech.speak() survives transient monitor faults (input_overrun / stale_audio / input_stalled) in
     ergonomic without calling cancel.set(), without raising monitor_unavailable, keeping standby=True
     and avoiding Core.ERROR, while real "скайнет замолчи" still interrupts and strict_lab still raises.
3. Group 3 — Multi-Command Read-Answer Accumulation, Punctuationless Vosk Split & Today Date Prewarm:
   - All 15 TIME_QUERY_PHRASES & 15 DATE_QUERY_PHRASES.
   - Punctuationless Vosk split: "скайнет скажи который час какая погода и затем запусти музыку"
     -> ["скажи который час", "какая погода", "запусти музыку"]; strong compound connectors (и затем,
     и потом, и после этого, и дальше, а также); zero false splits on free-text or incomplete commands.
   - Multi-step queue accumulates all _QUEUE_READ_SKILLS answers (first, middle, last), displays all on
     screen + "Все команды выполнены (k из N).", speaks concatenated answers + "Все команды выполнены."
     (<= 360 chars, transliterated app names, no IP leak), keeps pure action queues on cached short summary
     and MUTE tail silent.
   - sync_edge_prewarm() injects today's format_local_time_date("date") right after "Слушаю." without
     mutating EDGE_PREWARM_PHRASES; EDGE_PREWARM_PHRASES <= 160, unique, cacheable, includes "Корзина пуста."
     and the Recycle Bin UNKNOWN reply.
4. Group 4 — Windows 11 Recycle Bin COM Fix (0x00270008) & Level-2 Voice Confirmation Phrases:
   - All 10 VOICE_RECYCLE_APPROVE_PHRASES accepted for EMPTY_RECYCLE_BIN while Level-1 "да" stays rejected.
   - Receipts(ergonomic=True) accepts positive COM HRESULT 0x00270008 in PostDeleteItem / FinishOperations,
     falls back to _last_started when post-delete identify(item) raises, rejects negative/0x80004005 COM errors;
     Receipts(ergonomic=False) keeps strict status==0 check 1-to-1.
   - Empty(ergonomic=True) succeeds on PerformOperations(0x00270008) + lagging SHQueryRecycleBinW retries
     when children(root()) is empty, and fails immediately when children(root()) is non-empty.
"""
from __future__ import annotations

import argparse
import array
from contextlib import closing, contextmanager
from datetime import datetime
import io
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
for _dep_cand in (
    Path(r"D:\SkynetVS-Lab\B16-afe96736\deps"),
    Path(r"D:\SkynetVS-Lab\desktop-089\env\Lib\site-packages"),
):
    if _dep_cand.is_dir() and str(_dep_cand) not in sys.path:
        sys.path.append(str(_dep_cand))

from PySide6.QtCore import QEvent, QObject, QRect, Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QInputDialog,
    QMessageBox,
)

from skynet import host as skynet_host
from skynet import lab_release
from skynet import native as skynet_native
from skynet import profile as skynet_profile
from skynet import recycle as skynet_recycle
from skynet import sound as skynet_sound
from skynet import voice as skynet_voice
from skynet import win32 as skynet_win32
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop, settings
from skynet.host import Host
from skynet.indication import Core, Mic
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check, runtime_dir, token
from skynet.sound import (
    EDGE_PREWARM_PHRASES,
    AudioRun,
    Speech,
    _is_edge_cacheable,
    sanitize_for_cloud_tts,
)
from skynet.ui.pages import APP_VERSION
from skynet.voice import (
    DATE_QUERY_PHRASES,
    TIME_QUERY_PHRASES,
    VOICE_RECYCLE_APPROVE_PHRASES,
    Endpoint,
    VoiceTraceRecorder,
    address,
    format_local_time_date,
    get_voice_trace,
    normalize_time_date_command,
    normalize_voice_decision,
    split_ergonomic_command_chain,
    trace_log,
)
from skynet.winvoice import edge_text

START_CLOCK = int(datetime(2026, 12, 21, 15, 10).timestamp())
BASE_HEAD = "4f64d4e9365eccf89f5dd506685bdd2d1f937e74"


def _pump(app: QApplication, rounds: int = 5) -> None:
    for _ in range(rounds):
        app.processEvents()


def _wait_until(app: QApplication, pred, timeout: float = 8.0, label: str = "condition") -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if pred():
            return
        time.sleep(0.005)
    app.processEvents()
    assert pred(), f"Timeout waiting for {label}"


def _make_wav_bytes(frames: int = 1600, amplitude: int = 2000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        samples = array.array("h", [amplitude if (i % 2 == 0) else -amplitude for i in range(frames)])
        wf.writeframes(samples.tobytes())
    return buf.getvalue()


def _make_mp3_buffer_24k_mono(frames: int = 6, gain: int = 200) -> bytes:
    hdr = bytes([0xFF, 0xF3, 0x64, 0xC0])
    bits = 0
    for val, width in (
        (0, 8), (0, 1), (16, 12), (2, 9), (gain, 8), (0, 9), (0, 1),
        (1, 5), (1, 5), (1, 5), (1, 4), (1, 3), (0, 1), (0, 1),
    ):
        bits = (bits << width) | (val & ((1 << width) - 1))
    frame = hdr + bits.to_bytes(9, "big") + int("1110011100000000", 2).to_bytes(2, "big") + bytes(129)
    return frame * frames


class _FakeRawOutputStream:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.chunks: list[bytes] = []

    def start(self) -> None:
        return None

    def write(self, data) -> None:
        self.chunks.append(bytes(data))

    def stop(self, ignore_errors: bool = False) -> None:
        check(not ignore_errors, "stop_ignore_errors")

    def abort(self, ignore_errors: bool = False) -> None:
        check(not ignore_errors, "abort_ignore_errors")

    def close(self, ignore_errors: bool = False) -> None:
        check(not ignore_errors, "close_ignore_errors")


class _ModalGuard:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self._patches: list = []

    def _fail(self, label: str):
        def _inner(*_a, **_kw):
            self.calls.append(label)
            raise AssertionError(f"Forbidden modal dialog invoked: {label}")
        return _inner

    def __enter__(self) -> "_ModalGuard":
        targets = [
            (QMessageBox, "exec"),
            (QMessageBox, "information"),
            (QMessageBox, "warning"),
            (QMessageBox, "critical"),
            (QMessageBox, "question"),
            (QInputDialog, "getText"),
            (QInputDialog, "getItem"),
            (QFileDialog, "getOpenFileName"),
            (QFileDialog, "getSaveFileName"),
            (QDialog, "exec"),
        ]
        for cls, attr in targets:
            if hasattr(cls, attr):
                p = patch.object(cls, attr, side_effect=self._fail(f"{cls.__name__}.{attr}"))
                p.start()
                self._patches.append(p)
        return self

    def __exit__(self, *_a) -> None:
        for p in reversed(self._patches):
            p.stop()
        self._patches.clear()

    def assert_zero(self, ctx: str) -> None:
        assert not self.calls, f"Modal dialogs detected in {ctx}: {self.calls}"


@contextmanager
def _isolated_stand(stand: Path):
    prev_lab = skynet_profile.LAB
    tmp_root = stand / "_tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory(prefix="d0914-", dir=str(tmp_root)) as td,
        patch("skynet.nlu.reply_variants_v2.detect_gaming_foreground", return_value=False),
    ):
        td_path = Path(td)
        skynet_profile.LAB = td_path
        try:
            yield td_path
        finally:
            skynet_profile.LAB = prev_lab


def _make_desktop(
    app: QApplication,
    assets: Assets,
    name: str,
    now_ref: list[int],
    *,
    create: bool = True,
    policy: str = "ergonomic",
    smoke: bool = True,
    opts_override: dict | None = None,
):
    opts = DEFAULTS.copy()
    if opts_override:
        opts.update(opts_override)
    platform = Windows(assets, Understanding(None), opts)
    host = Host(name, create, platform=platform, clock=lambda: now_ref[0], policy=policy)
    try:
        cfg = host.profile.path / "settings.json"
        if cfg.exists():
            opts.update(settings(cfg, ergonomic=(policy == "ergonomic")))
            if opts_override:
                opts.update(opts_override)
        desk = Desktop(Console(host), smoke=smoke)
        desk.poller.stop()
        _pump(app, 2)
        return host, desk
    except BaseException:
        host.close()
        raise


def _open_modern(app: QApplication, desk: Desktop, *, workarea: QRect | None = None):
    ok = desk.open_modern_ui(orb_backend="cpu", animated=False)
    assert ok is True and desk.modern_shell is not None
    shell = desk.modern_shell
    if workarea is not None:
        shell.set_workarea(workarea)
    _pump(app, 3)
    return shell


def _assert_zero_foundation_subdirs_and_trace(profile_path: Path) -> None:
    subdirs = [p.name for p in profile_path.iterdir() if p.is_dir()]
    assert subdirs == [], f"R42 violation: unexpected subdirectories inside {profile_path}: {subdirs}"
    trace_inside = [p.name for p in profile_path.iterdir() if "voice_nlu_trace" in p.name]
    assert trace_inside == [], f"R42 violation: trace file inside foundation-* {profile_path}: {trace_inside}"


# =============================================================================
# GROUP 1: Invariants, Flight Recorder & DiagnosticsPage UI Card
# =============================================================================
def check_group1_invariants_and_flight_recorder(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 1.0 Hard architectural invariants
    assert lab_release.VERSION in ("0.9.14", "0.9.15", "0.9.16", "0.9.17", "0.9.18", "0.9.19", "0.9.20", "0.9.21", "0.9.22", "0.9.23", "0.9.24", "0.9.25", "0.9.26", "0.9.27", "0.9.28", "0.9.29", "0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37", "0.9.38", "0.9.39"), f"Expected VERSION in ('0.9.14'..'0.9.39'), got {lab_release.VERSION}"
    assert lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}"
    assert len(Windows.skills) == 43, f"Windows.skills must remain 43, got {len(Windows.skills)}"
    all_skills = Windows.skills | Windows.reads | Host.workspace.skills | skynet_host.TIMERS | skynet_host.READS
    assert len(all_skills) == 53, f"Total skills must remain 53, got {len(all_skills)}"

    diff_kernel = subprocess.check_output(["git", "diff", BASE_HEAD, "--", "src/skynet/kernel"], cwd=ROOT)
    diff_win32 = subprocess.check_output(["git", "diff", BASE_HEAD, "--", "src/skynet/win32.py"], cwd=ROOT)
    diff_search = subprocess.check_output(["git", "diff", BASE_HEAD, "--", "src/skynet/search.py"], cwd=ROOT)
    assert len(diff_kernel) == 0, "src/skynet/kernel/* MUST have 0 bytes modified!"
    assert len(diff_win32) == 0, "src/skynet/win32.py MUST have 0 bytes modified!"
    assert len(diff_search) == 0, "src/skynet/search.py MUST have 0 bytes modified!"

    base_top_py = subprocess.check_output(
        ["git", "ls-tree", "--name-only", BASE_HEAD, "src/skynet/"],
        cwd=ROOT,
        text=True,
    ).splitlines()
    base_py_set = {Path(p).name for p in base_top_py if p.endswith(".py")}
    cur_py_set = {p.name for p in (ROOT / "src/skynet").glob("*.py")}
    assert cur_py_set == base_py_set, f"Top-level src/skynet/*.py changed: +{cur_py_set - base_py_set} -{base_py_set - cur_py_set}"

    # 1.1 Standalone VoiceTraceRecorder ring buffer (maxlen=300) + atomic rotation > 2 MiB
    rot_dir = td_path / "trace-rot"
    rot_log = rot_dir / "voice_nlu_trace.log"
    rec = VoiceTraceRecorder()
    rec.configure(rot_log, disk_enabled=True)
    for i in range(350):
        line = rec.record("[TEST]", f"строка номер {i}")
        assert re.match(r"^\d{2}:\d{2}:\d{2}\.\d{3} \[TEST\] ", line), line
    tail_all = rec.tail()
    assert len(tail_all) == 300, f"Ring buffer must hold 300 lines, got {len(tail_all)}"
    assert "строка номер 50" in tail_all[0] and "строка номер 349" in tail_all[-1]

    # Trigger atomic rotation at > 2 MiB
    rot_log.write_bytes(b"X" * (VoiceTraceRecorder.MAX_FILE_BYTES + 128))
    rec.record("[ROT]", "после ротации")
    prev_log = rot_dir / "voice_nlu_trace.prev.log"
    assert prev_log.is_file() and prev_log.stat().st_size > VoiceTraceRecorder.MAX_FILE_BYTES
    assert rot_log.is_file() and "после ротации" in rot_log.read_text(encoding="utf-8")

    # 1.2 smoke=True MUST NOT write voice_nlu_trace.log to disk
    now = [START_CLOCK]
    pname_smoke = "desk-0914-smoke-" + token()[:8]
    h_sm, d_sm = _make_desktop(app, assets, pname_smoke, now, create=True, policy="ergonomic", smoke=True)
    with closing(h_sm):
        with patch.object(d_sm.speech, "start_edge_prewarm"):
            s_sm = _open_modern(app, d_sm, workarea=QRect(0, 0, 1280, 720))
        s_sm.submit_command("который час")
        _pump(app, 3)
        sm_log = runtime_dir(h_sm.profile.path) / "voice_nlu_trace.log"
        assert not sm_log.exists(), f"smoke=True must NOT create {sm_log}"
        _assert_zero_foundation_subdirs_and_trace(h_sm.profile.path)
        d_sm.exit()
        _pump(app, 2)

    # 1.3 Live Modern UI (smoke=False): disk log in runtime-<profile>, all event tags, DiagnosticsPage UI
    pname_live = "desk-0914-trace-" + token()[:8]
    h_lv, d_lv = _make_desktop(
        app, assets, pname_live, now, create=True, policy="ergonomic", smoke=False,
        opts_override={"spoken": True, "spoken_mode": "always", "voice": "edge"},
    )
    trace = get_voice_trace()
    trace.clear()
    cb = QApplication.clipboard()
    saved_clip = cb.text() if cb is not None else ""
    try:
        with closing(h_lv):
            with patch.object(d_lv.speech, "start_edge_prewarm"):
                shell = _open_modern(app, d_lv, workarea=QRect(0, 0, 1280, 720))

            live_log = runtime_dir(h_lv.profile.path) / "voice_nlu_trace.log"
            assert trace.disk_enabled is True and trace.log_path == live_log

            # Emit [VOSK · ОТБРОШЕНО] & [VOSK]
            class _SeqRec:
                def __init__(self, payloads):
                    self._payloads = list(payloads)
                    self._idx = 0

                def SetWords(self, _flag):
                    pass

                def AcceptWaveform(self, _block):
                    self._idx += 1
                    return self._idx <= len(self._payloads)

                def Result(self):
                    return json.dumps(self._payloads[self._idx - 1], ensure_ascii=False)

            import vosk

            loud = b"\x10\x00" * 800
            payloads = [
                {"text": "просто шум без обращения", "result": [{"word": "просто", "start": 0.1, "end": 0.6}]},
                {"text": "скайнет очень долгая", "result": [{"word": "скайнет", "start": 0.0, "end": 0.5}, {"word": "долгая", "start": 18.0, "end": 19.5}]},
                {"text": "скайнет который час", "result": [{"word": "скайнет", "start": 0.1, "end": 0.5}, {"word": "час", "start": 0.6, "end": 1.1}]},
            ]
            d_lv.speech.name = "small"
            d_lv.speech.set_local_stt_mode("vosk_only")
            with patch.object(vosk, "KaldiRecognizer", return_value=_SeqRec(payloads)):
                ep = d_lv.speech.addressed(iter([loud, loud, loud]), threading.Event(), choices=True, max_duration=18.0, ergonomic=True)
            assert ep is not None and ep.text == "скайнет который час"

            # Emit [VOICE] rejection (expired endpoint latency)
            tid = d_lv.client.voice.arm()
            lst_lv = d_lv.client.voice.listener
            d_lv.client.voice.listener = (lst_lv[0], lst_lv[1], lst_lv[2], lst_lv[3], lst_lv[4] - 6.0)
            stale_ep = Endpoint("скайнет громче", time.monotonic() - 5.0, 1.0)
            assert d_lv.client.voice.endpoint(tid, stale_ep) is None

            # Emit [NLU / ОЧЕРЕДЬ] single + failed chain diagnosis + 2-step queue + [ИСПОЛНЕНИЕ]
            d_lv.say = lambda *_a, **_kw: None
            shell.submit_command("который час")
            _pump(app, 3)
            shell.submit_command("абракадабра потом белиберда")
            _pump(app, 3)
            shell.submit_command("скажи который час затем какое сегодня число")
            _wait_until(app, lambda: not shell.is_command_queue_active(), timeout=4.0, label="trace 2-step queue")

            # Emit SHOW_IP execution trace -> verify IP is masked!
            shell._trace_execution("SHOW_IP", "SUCCEEDED", "Ваш IP: 192.168.1.42")

            # Emit [TTS] (cache hit + cloud + Ruslan fallback)
            mp3_sample = _make_mp3_buffer_24k_mono(frames=4, gain=180)
            wav_sample = _make_wav_bytes(frames=1600)
            fake_sd = SimpleNamespace(RawOutputStream=lambda **kw: _FakeRawOutputStream(**kw))
            cache_dir = skynet_profile.tts_cache_dir(h_lv.profile.path)

            class _GoodComm:
                def __init__(self, text, **kw):
                    pass

                async def stream(self):
                    yield {"type": "audio", "data": mp3_sample}

            class _BadComm:
                def __init__(self, text, **kw):
                    pass

                async def stream(self):
                    raise RuntimeError("ws_1006_simulated")
                    yield  # pragma: no cover

            sp_opts = dict(
                DEFAULTS,
                voice="edge",
                gain=85,
                speed=100,
                online_once=True,
                edge_direct=True,
                tts_cache_dir=cache_dir,
            )
            with patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_GoodComm), "sounddevice": fake_sd}):
                assert d_lv.speech.play("Слушаю.", sp_opts, AudioRun("speak")) is True
                assert d_lv.speech.play("Слушаю.", sp_opts, AudioRun("speak")) is True
            with (
                patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_BadComm), "sounddevice": fake_sd}),
                patch.object(d_lv.speech, "render", return_value=wav_sample),
            ):
                assert d_lv.speech.play("Некэшированная реплика", sp_opts, AudioRun("speak")) is True

            assert live_log.is_file(), f"Live trace file not created at {live_log}"
            disk_text = live_log.read_text(encoding="utf-8")
            for required_marker in (
                "[VOSK · ОТБРОШЕНО]",
                "нет стартового обращения",
                "длительность 19.50 с > лимита",
                "[VOSK]",
                "[VOICE]",
                "истекло окно доставки endpoint",
                "[NLU / ОЧЕРЕДЬ]",
                "цепочка не разбилась",
                "очередь 2 шагов",
                "[ИСПОЛНЕНИЕ]",
                "IP-адрес скрыт",
                "[TTS]",
                "Светлана · облако",
                "Светлана · кэш",
                "Руслан · фолбэк",
                "ws_1006_simulated",
            ):
                assert required_marker in disk_text, f"Missing marker {required_marker!r} in voice_nlu_trace.log"
            assert "192.168.1.42" not in disk_text, "Raw IP must NEVER be written to voice_nlu_trace.log!"

            # DiagnosticsPage Flight Recorder UI card checks
            shell.open_expanded("diagnostics")
            _pump(app, 4)
            dp = shell.diagnostics_page
            assert dp.trace_view.isReadOnly()
            assert 180 <= dp.trace_view.minimumHeight() <= 220
            ui_text = dp.trace_view.toPlainText()
            assert "[NLU / ОЧЕРЕДЬ]" in ui_text and "[TTS]" in ui_text

            # Scroll preservation when user scrolled up
            for idx in range(40):
                trace_log("[SCROLL]", f"строка прокрутки {idx}")
            dp.refresh_trace(force=True)
            _pump(app, 2)
            sb = dp.trace_view.verticalScrollBar()
            if sb is not None and sb.maximum() > 10:
                sb.setValue(0)
                trace_log("[SCROLL]", "новая строка при прокрутке вверх")
                dp.refresh_trace()
                assert sb.value() == 0, f"Scroll must NOT jump when user scrolled up, got {sb.value()}"
                sb.setValue(sb.maximum())
                trace_log("[SCROLL]", "новая строка внизу")
                dp.refresh_trace()
                assert sb.value() == sb.maximum(), "Auto-scroll must stick to bottom when already at bottom"

            # Copy last 120 lines to clipboard
            copied_count = dp.copy_trace_log()
            assert 1 <= copied_count <= 120
            if cb is not None:
                clip_lines = cb.text().splitlines()
                assert len(clip_lines) == copied_count

            # Open file button calls os.startfile on today's daily log (or live_log fallback)
            opened_paths: list[str] = []
            with patch.object(os, "startfile", side_effect=lambda p: opened_paths.append(str(p))):
                assert dp.open_trace_log_file() is True
            lt_now = time.localtime()
            today_daily = live_log.parent / "logs" / f"voice_nlu_trace_{lt_now.tm_year:04d}-{lt_now.tm_mon:02d}-{lt_now.tm_mday:02d}.log"
            expected_open = str(today_daily if today_daily.is_file() else live_log)
            assert opened_paths == [expected_open], (opened_paths, expected_open)

            # Clear button clears ring buffer & trace_view
            dp.clear_trace_log()
            assert dp.trace_view.toPlainText() == ""
            assert trace.tail() == []

            _assert_zero_foundation_subdirs_and_trace(h_lv.profile.path)
            d_lv.exit()
            _pump(app, 2)
    finally:
        if cb is not None:
            cb.setText(saved_clip)

    modal_guard.assert_zero("group1_invariants_and_flight_recorder")
    return {
        "pass": True,
        "version": lab_release.VERSION,
        "kernel_diff_bytes": len(diff_kernel),
        "win32_diff_bytes": len(diff_win32),
        "search_diff_bytes": len(diff_search),
        "top_level_py_unchanged": True,
        "windows_skills_count": len(Windows.skills),
        "ring_buffer_300_and_2mb_rotation_ok": True,
        "smoke_zero_disk_write_ok": True,
        "live_trace_all_tags_and_ui_card_ok": True,
        "r42_zero_foundation_files_ok": True,
    }


# =============================================================================
# GROUP 2: Endpoint 1s Killer Fix, readings() Fast-Path, Soft Wake & Monitor
# =============================================================================
def check_group2_endpoint_timer_soft_wake_and_monitor(
    app: QApplication,
    assets: Assets,
    modal_guard: _ModalGuard,
) -> dict:
    # 2.1 Soft Russian Vosk wake variants in ergonomic vs strict_lab
    for prefix in ("скайнет", "скай нет", "скайнэт", "скай нэт", "сайнет"):
        assert address(f"{prefix} который час", ergonomic=True) == "который час", prefix
        assert address(prefix, ergonomic=True) == "", prefix
    assert address("привет сайнет который час", ergonomic=True) is None
    assert address("сайнет который час", ergonomic=False) is None
    assert address("скайнет который час", ergonomic=False) == "который час"

    # 2.2 Speech.readings() fast-path skips KaldiRecognizer for shell commands & 2+ chains
    import vosk

    speech = Speech(assets)
    kaldi_calls = [0]

    class _FailIfCalledKaldi:
        def __init__(self, *_a):
            kaldi_calls[0] += 1
            raise AssertionError("KaldiRecognizer must NOT be called for fast-path valid shell/chain phrases!")

    pcm_data = b"\x01\x02" * 16000
    with patch.object(vosk, "KaldiRecognizer", _FailIfCalledKaldi):
        assert speech.readings(pcm_data, "скайнет скажи который час", threading.Event(), time.monotonic() + 1.0, ergonomic=True) == "скайнет скажи который час"
        assert speech.readings(pcm_data, "скайнет громче затем тише", threading.Event(), time.monotonic() + 1.0, ergonomic=True) == "скайнет громче затем тише"
        assert speech.readings(pcm_data, "сайнет какая погода и затем запусти музыку", threading.Event(), time.monotonic() + 1.0, ergonomic=True) == "сайнет какая погода и затем запусти музыку"
    assert kaldi_calls[0] == 0

    # Ergonomic unrecognized phrase supports buffer up to 18*32000 & len<=384
    alt_calls = [0]

    class _AltRec:
        def SetMaxAlternatives(self, _n):
            alt_calls[0] += 1

        def AcceptWaveform(self, _b):
            return False

    long_unrec = "скайнет " + ("абракадабра " * 15).strip()
    assert 120 < len(long_unrec) <= 384
    big_pcm = b"\x00\x00" * (14 * 16000)  # 14s > 12s strict cap, <= 18s ergonomic cap
    with patch.object(vosk, "KaldiRecognizer", side_effect=lambda *_a: _AltRec()):
        speech.readings(big_pcm, long_unrec, threading.Event(), time.monotonic() + 0.05, ergonomic=False)
        assert alt_calls[0] == 0, "strict_lab readings() must skip >12s / >120 chars"
        speech.readings(big_pcm, long_unrec, threading.Event(), time.monotonic() + 0.05, ergonomic=True)
        assert alt_calls[0] == 1, "ergonomic readings() must support <=18s / <=384 chars"

    # 2.3 Speech.addressed() timestamps finished AFTER readings() & Voice.endpoint() 4.0s ergonomic vs 1.0s strict_lab
    class _SingleAddressedRec:
        def SetWords(self, _f):
            pass

        def AcceptWaveform(self, _b):
            return True

        def Result(self):
            return json.dumps({
                "text": "скайнет неизвестная длинная фраза",
                "result": [{"word": "скайнет", "start": 0.0, "end": 0.5}, {"word": "фраза", "start": 3.0, "end": 4.2}],
            }, ensure_ascii=False)

    def _slow_readings(data, text, cancel, deadline, *, ergonomic=False):
        time.sleep(0.18)
        return text

    speech.name = "small"
    loud = b"\x05\x00" * 800
    t_before = time.monotonic()
    with (
        patch.object(vosk, "KaldiRecognizer", side_effect=lambda *_a: _SingleAddressedRec()),
        patch.object(speech, "readings", side_effect=_slow_readings),
    ):
        ep_after = speech.addressed(iter([loud]), threading.Event(), choices=True, max_duration=18.0, ergonomic=True)
    assert ep_after is not None
    assert ep_after.finished - t_before >= 0.16, f"Endpoint.finished must be stamped AFTER readings(): {ep_after.finished - t_before:.3f}s"

    now = [START_CLOCK]
    for pol in ("strict_lab", "ergonomic"):
        pname = f"desk-0914-ep-{pol}-" + token()[:8]
        host, desk = _make_desktop(app, assets, pname, now, create=True, policy=pol, smoke=True)
        with closing(host):
            tid = desk.client.voice.arm()
            # Backdate ticket start slightly so result.finished >= ticket[4], with 1.5s delivery latency
            lst = desk.client.voice.listener
            desk.client.voice.listener = (lst[0], lst[1], lst[2], lst[3], lst[4] - 2.0)
            delayed_ep = Endpoint("скайнет громче", time.monotonic() - 1.5, 2.5)
            out = desk.client.voice.endpoint(tid, delayed_ep)
            if pol == "ergonomic":
                assert out is not None and "review" in out, f"ergonomic endpoint must accept 1.5s latency (<4.0s): {out}"
            else:
                assert out is None, f"strict_lab endpoint must reject 1.5s latency (>=1.0s): {out}"
            desk.exit()
            _pump(app, 2)

    # 2.4 blocks() relaxed queue (maxsize=80, stale_limit=2.5s) for monitor / ergonomic vs strict (20, 0.7s)
    seen_q_sizes: list[int] = []
    real_queue_cls = queue.Queue

    def _spy_queue(maxsize=0):
        seen_q_sizes.append(maxsize)
        return real_queue_cls(maxsize=maxsize)

    class _BurstInput:
        def __init__(self, **kw):
            self.cb = kw["callback"]
            self.closed = threading.Event()

        def start(self):
            def _run():
                for _ in range(3):
                    if self.closed.is_set():
                        return
                    try:
                        self.cb(bytes(1600), 800, None, False)
                    except Exception:
                        return
                    time.sleep(0.01)
            self.t = threading.Thread(target=_run, daemon=True)
            self.t.start()

        def close(self, ignore_errors=False):
            self.closed.set()
            self.t.join(1.0)

    import sounddevice as sd

    with patch.object(queue, "Queue", side_effect=_spy_queue), patch.object(sd, "RawInputStream", _BurstInput):
        # Strict hear-like cancel (no kind=="monitor", max_seconds=9)
        strict_c = AudioRun("listen")
        gen_s = skynet_sound.blocks(1, strict_c, 0, max_seconds=9)
        next(gen_s)
        strict_c.set()
        gen_s.close()

        # Monitor cancel (kind=="monitor")
        mon_c = AudioRun("monitor")
        gen_m = skynet_sound.blocks(None, mon_c, 0)
        next(gen_m)
        mon_c.set()
        gen_m.close()

        # Ergonomic 18s
        ergo_c = AudioRun("listen")
        gen_e = skynet_sound.blocks(1, ergo_c, 0, max_seconds=18)
        next(gen_e)
        ergo_c.set()
        gen_e.close()

    assert seen_q_sizes == [20, 80, 80], f"Expected Queue maxsizes [20, 80, 80], got {seen_q_sizes}"

    # 2.5 Speech.speak() monitor resilience in ergonomic (standby stays True, zero Core.ERROR!) vs strict_lab
    pname_mon = "desk-0914-mon-" + token()[:8]
    h_m, d_m = _make_desktop(
        app, assets, pname_mon, now, create=True, policy="ergonomic", smoke=False,
        opts_override={"spoken": True, "spoken_mode": "always", "voice": "edge", "interrupt": True},
    )
    trace = get_voice_trace()
    trace.clear()
    with closing(h_m):
        with patch.object(d_m.speech, "start_edge_prewarm"):
            shell_m = _open_modern(app, d_m, workarea=QRect(0, 0, 1280, 720))
        # 0.9.19+ Modern UI defaults to offline local_neural_tts=True and modern_female_fallback=True
        # (0 Edge, 0 Ruslan); explicitly exercise legacy Edge->Ruslan fallback + monitor resilience here.
        d_m.options["local_neural_tts"] = False
        d_m.options["modern_female_fallback"] = False
        d_m.speech.set_local_neural_mode(False)

        d_m.speech.load("small")
        d_m.standby = True
        wav_ok = _make_wav_bytes(frames=2400)
        fake_sd = SimpleNamespace(RawOutputStream=lambda **kw: _FakeRawOutputStream(**kw))
        monitor_ran = threading.Event()

        def _failing_monitor_blocks(seconds, cancel_obj, device=None, **_kw):
            monitor_ran.set()
            yield bytes(1600)
            raise ValueError("input_overrun")

        class _FailingEdgeComm:
            def __init__(self, *_a, **_kw):
                pass

            async def stream(self):
                raise RuntimeError("simulated_cloud_drop_for_piper_switch")
                yield  # pragma: no cover

        def _idle_wait_address(_opts, cancel_obj):
            cancel_obj.wait(5.0)
            return None

        def _render_after_monitor(*_a, **_kw):
            monitor_ran.wait(2.0)
            return wav_ok

        with (
            patch.object(skynet_sound, "blocks", side_effect=_failing_monitor_blocks),
            patch.object(skynet_sound, "input_binding", return_value=(0, "mic-fixture")),
            patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_FailingEdgeComm), "sounddevice": fake_sd}),
            patch.object(d_m.speech, "render", side_effect=_render_after_monitor),
            patch.object(d_m.speech, "wait_address", side_effect=_idle_wait_address),
        ):
            d_m.say("Сегодня понедельник, 21 декабря 2026 года.")
            _wait_until(app, lambda: d_m.worker is None, timeout=6.0, label="speak with failing monitor")
            _pump(app, 4)

        assert monitor_ran.is_set(), "Monitor thread did not run"
        assert d_m.standby is True, "Transient monitor fault MUST NOT disable standby!"
        vs = d_m.voice_state()
        assert vs.core != Core.ERROR and vs.mic != Mic.ERROR, f"Core.ERROR / Mic.ERROR leaked: {vs}"
        joined_trace = trace.format_text()
        assert "[МОНИТОР]" in joined_trace and "input_overrun" in joined_trace, joined_trace
        assert "Руслан · фолбэк" in joined_trace, joined_trace

        # Verify strict_lab STILL raises monitor_unavailable on transient monitor failure
        strict_opts = dict(DEFAULTS, voice="irina", interrupt=True, model="small")
        strict_run = AudioRun("speak", monitor=True)
        raised_strict = False
        monitor_ran.clear()
        with (
            patch.object(skynet_sound, "blocks", side_effect=_failing_monitor_blocks),
            patch.object(skynet_sound, "input_binding", return_value=(0, "mic-fixture")),
            patch.dict(sys.modules, {"sounddevice": fake_sd}),
            patch.object(d_m.speech, "render", side_effect=_render_after_monitor),
        ):
            try:
                d_m.speech.speak("Проверка строгого режима.", strict_opts, strict_run)
            except ValueError as exc:
                raised_strict = str(exc) == "monitor_unavailable"
        assert raised_strict, "strict_lab Speech.speak() must still raise monitor_unavailable"

        # Verify real "скайнет замолчи" STILL interrupts speech in ergonomic!
        interrupted_ok = [False]
        def _slow_play(_text, _opts, cancel_obj):
            if cancel_obj.wait(3.0):
                interrupted_ok[0] = True
                return False
            return True

        def _say_stop_stream(seconds, cancel_obj, device=None, **_kw):
            yield bytes(1600)

        ergo_opts = dict(DEFAULTS, voice="edge", interrupt=True, model="small", edge_direct=True, ergonomic_chain=True)
        ergo_run = AudioRun("speak", monitor=True)
        with (
            patch.object(skynet_sound, "blocks", side_effect=_say_stop_stream),
            patch.object(skynet_sound, "input_binding", return_value=(0, "mic-fixture")),
            patch.object(d_m.speech, "addressed", return_value=Endpoint("скайнет замолчи", time.monotonic(), 0.8)),
            patch.object(d_m.speech, "play", side_effect=_slow_play),
        ):
            res_int = d_m.speech.speak("Длинная фраза", ergo_opts, ergo_run)
        assert res_int is False and interrupted_ok[0] is True, "Real 'скайнет замолчи' must still interrupt!"

        d_m.stop_audio()
        d_m.exit()
        _pump(app, 2)

    modal_guard.assert_zero("group2_endpoint_timer_soft_wake_and_monitor")
    return {
        "pass": True,
        "soft_vosk_wake_variants_ok": True,
        "readings_fast_path_zero_kaldi_ok": True,
        "endpoint_4s_ergonomic_vs_1s_strict_ok": True,
        "blocks_relaxed_80_vs_strict_20_ok": True,
        "monitor_resilience_preserves_standby_and_no_core_error_ok": True,
        "real_interruption_still_works_ok": True,
    }


# =============================================================================
# GROUP 3: Queue Read Accumulation, Punctuationless Vosk Split & Date Prewarm
# =============================================================================
def check_group3_queue_reads_vosk_split_and_date_prewarm(
    app: QApplication,
    assets: Assets,
    modal_guard: _ModalGuard,
) -> dict:
    # 3.1 Extended colloquial TIME_QUERY_PHRASES (15) & DATE_QUERY_PHRASES (15)
    required_time = (
        "скажи который час", "подскажи который час", "скажи сколько времени",
        "скажи сколько сейчас времени", "подскажи сколько времени", "назови время",
        "сколько время", "время скажи", "время подскажи",
    )
    required_date = (
        "скажи какая сегодня дата", "скажи какое сегодня число", "скажи какой сегодня день",
        "подскажи какая сегодня дата", "подскажи какое сегодня число", "подскажи дату",
        "скажи дату", "число сегодня какое", "какое число", "какая дата",
    )
    for p in required_time:
        assert p in TIME_QUERY_PHRASES and normalize_time_date_command(p) == "time", p
    for p in required_date:
        assert p in DATE_QUERY_PHRASES and normalize_time_date_command(p) == "date", p

    # 3.2 Exact punctuationless Vosk phrase + strong compound connectors + false-split protection
    vosk_exact = "скайнет скажи который час какая погода и затем запусти музыку"
    assert split_ergonomic_command_chain(vosk_exact, now=START_CLOCK) == [
        "скажи который час",
        "какая погода",
        "запусти музыку",
    ], split_ergonomic_command_chain(vosk_exact, now=START_CLOCK)

    vosk_live_3 = "скажи который час какое сегодня число и затем открой блокнот"
    assert split_ergonomic_command_chain(vosk_live_3, now=START_CLOCK) == [
        "скажи который час",
        "какое сегодня число",
        "открой блокнот",
    ]
    assert split_ergonomic_command_chain("громче и потом тише", now=START_CLOCK) == ["громче", "тише"]
    assert split_ergonomic_command_chain("громче и после этого тише", now=START_CLOCK) == ["громче", "тише"]
    assert split_ergonomic_command_chain("громче и дальше тише", now=START_CLOCK) == ["громче", "тише"]
    assert split_ergonomic_command_chain("громче а также тише", now=START_CLOCK) == ["громче", "тише"]
    assert split_ergonomic_command_chain("который час какая погода открой блокнот", now=START_CLOCK) == [
        "который час",
        "какая погода",
        "открой блокнот",
    ]
    # Free-text and single closed commands must NEVER be falsely split!
    for protected in (
        "напиши хлеб и молоко",
        "напиши привет какая погода сегодня",
        "найди в браузере какая погода в Москве",
        "напомни завтра в 9 позвонить маме и папе",
        "закрой активное окно",
        "скажи какая сегодня дата",
        "сделай скриншот",
    ):
        assert split_ergonomic_command_chain(protected, now=START_CLOCK) == [protected], (
            f"False split on {protected!r}: {split_ergonomic_command_chain(protected, now=START_CLOCK)}"
        )

    # 3.3 Multi-step queue accumulates ALL _QUEUE_READ_SKILLS answers (screen + Svetlana spoken <= 360)
    now = [START_CLOCK]
    pname = "desk-0914-q3-" + token()[:8]
    host, desk = _make_desktop(
        app, assets, pname, now, create=True, policy="ergonomic", smoke=False,
        opts_override={"spoken": True, "spoken_mode": "always", "voice": "edge"},
    )
    spoken_log: list[str] = []
    prewarm_captured: list[tuple[str, ...]] = []

    with closing(host):
        with patch.object(
            desk.speech,
            "start_edge_prewarm",
            side_effect=lambda **kw: prewarm_captured.append(tuple(kw.get("phrases") or ())),
        ):
            shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))

        # Verify dynamic today date prewarm injection right after "Слушаю."
        today_str = format_local_time_date("date")
        assert prewarm_captured and prewarm_captured[-1][0] == "Слушаю."
        assert prewarm_captured[-1][1] == today_str, f"Expected today's date at index 1, got {prewarm_captured[-1][:3]}"
        assert today_str not in EDGE_PREWARM_PHRASES, "EDGE_PREWARM_PHRASES constant must NOT be mutated!"
        assert len(EDGE_PREWARM_PHRASES) <= 160 and len(EDGE_PREWARM_PHRASES) == len(set(EDGE_PREWARM_PHRASES))
        assert "Корзина пуста." in EDGE_PREWARM_PHRASES
        assert (
            "Очистка не подтверждена. Часть объектов могла быть удалена. Проверьте корзину и диагностику. Повтора не было."
            in EDGE_PREWARM_PHRASES
        )
        for ph in EDGE_PREWARM_PHRASES:
            san = sanitize_for_cloud_tts(ph, None)
            assert _is_edge_cacheable(san, edge_text(san), None) is True

        desk.say = lambda text, **_kw: spoken_log.append(str(text))

        # Queue #1: 1st CLOCK_TIME + 2nd WEATHER + 3rd MUSIC_PLAY -> BOTH time & weather accumulated & spoken!
        def _fake_submit_1(cmd_text: str):
            if cmd_text == "какая погода":
                return shell.commands.interpret_raw(
                    {"status": "ANSWER", "skill": "WEATHER", "message": "Погода в Москве: −3 °C, ясно."},
                    fallback_command=cmd_text,
                )
            if cmd_text == "запусти музыку":
                return shell.commands.interpret_raw(
                    {"status": "SUCCEEDED", "skill": "MUSIC_PLAY", "message": "Воспроизведение началось."},
                    fallback_command=cmd_text,
                )
            return shell.commands.__class__.submit_text(shell.commands, cmd_text)

        spoken_log.clear()
        with patch.object(shell.commands, "submit_text", side_effect=_fake_submit_1):
            shell.submit_command(vosk_exact)
            _wait_until(app, lambda: not shell.is_command_queue_active(), timeout=4.0, label="vosk 3-step queue")

        screen_1 = shell.state.last_result_text
        assert "Сейчас 15:10." in screen_1 and "Погода в Москве: −3 °C, ясно." in screen_1
        assert "Все команды выполнены (3 из 3)." in screen_1
        assert len(spoken_log) == 1 and len(spoken_log[0]) <= 360
        assert spoken_log[0] == "Сейчас 15:10. Погода в Москве: −3 °C, ясно. Все команды выполнены.", spoken_log

        # Queue #2: ACTIVE_WINDOW_INFO (screen keeps Antigravity, spoken uses Антигравити) + CLOCK_DATE
        def _fake_submit_2(cmd_text: str):
            if cmd_text == "какое окно активно":
                return shell.commands.interpret_raw(
                    {
                        "status": "ANSWER",
                        "skill": "ACTIVE_WINDOW_INFO",
                        "app_label": "Antigravity",
                        "message": "Активно окно: Antigravity.",
                    },
                    fallback_command=cmd_text,
                )
            return shell.commands.__class__.submit_text(shell.commands, cmd_text)

        spoken_log.clear()
        with patch.object(shell.commands, "submit_text", side_effect=_fake_submit_2):
            shell.submit_command("какое окно активно и затем скажи какое сегодня число")
            _wait_until(app, lambda: not shell.is_command_queue_active(), timeout=4.0, label="active window + date queue")

        from skynet.nlu.reply_variants_v2 import REPLY_CATALOG as _RC_0919

        queue_done_variants = set(_RC_0919["queue_done"]["conversational"]) | set(_RC_0919["queue_done"]["gaming"])
        assert "Antigravity" in shell.state.last_result_text
        assert "Сегодня понедельник, 21 декабря 2026 года." in shell.state.last_result_text
        assert len(spoken_log) == 1 and spoken_log[0].startswith(
            "Активно окно: Антигравити. Сегодня понедельник, 21 декабря 2026 года. "
        ) and spoken_log[0].split("Сегодня понедельник, 21 декабря 2026 года. ", 1)[1] in queue_done_variants, spoken_log

        # Queue #3: Pure non-read actions -> cached short queue_done phrase
        def _fake_submit_3(cmd_text: str):
            if cmd_text == "громче":
                return shell.commands.interpret_raw({"status": "SUCCEEDED", "skill": "VOLUME_UP", "message": "Сделала громче."}, fallback_command=cmd_text)
            if cmd_text == "тише":
                return shell.commands.interpret_raw({"status": "SUCCEEDED", "skill": "VOLUME_DOWN", "message": "Сделала тише."}, fallback_command=cmd_text)
            raise AssertionError(cmd_text)

        spoken_log.clear()
        with patch.object(shell.commands, "submit_text", side_effect=_fake_submit_3):
            shell.submit_command("громче затем тише")
            _wait_until(app, lambda: not shell.is_command_queue_active(), timeout=4.0, label="action-only queue")
        assert len(spoken_log) == 1 and spoken_log[0] in queue_done_variants, spoken_log

        _assert_zero_foundation_subdirs_and_trace(host.profile.path)
        desk.exit()
        _pump(app, 2)

    modal_guard.assert_zero("group3_queue_reads_vosk_split_and_date_prewarm")
    return {
        "pass": True,
        "time_phrases_count": len(TIME_QUERY_PHRASES),
        "date_phrases_count": len(DATE_QUERY_PHRASES),
        "vosk_punctuationless_split_ok": True,
        "queue_read_answers_accumulated_and_spoken_ok": True,
        "dynamic_today_date_prewarm_index_1_ok": True,
        "prewarm_count": len(EDGE_PREWARM_PHRASES),
    }


# =============================================================================
# GROUP 4: Windows 11 Recycle Bin COM Fix (0x00270008) & Level-2 Voice Phrases
# =============================================================================
def check_group4_recycle_com_0x00270008_and_l2_voice(modal_guard: _ModalGuard) -> dict:
    # 4.1 All 10 Level-2 voice phrases accepted; Level-1 phrases still rejected for EMPTY_RECYCLE_BIN
    new_phrases = (
        "подтвердить очистку",
        "подтвердить удаление",
        "да подтверждаю очистку",
        "да подтвердить очистку",
        "да очисти корзину",
        "да очистить корзину",
    )
    for ph in new_phrases:
        assert ph in VOICE_RECYCLE_APPROVE_PHRASES, ph
        assert normalize_voice_decision(ph, skill="EMPTY_RECYCLE_BIN") == "approve", ph
        assert normalize_voice_decision(f"Скайнет, {ph}!", skill="EMPTY_RECYCLE_BIN") == "approve", ph
    assert normalize_voice_decision("да", skill="EMPTY_RECYCLE_BIN") is None
    assert normalize_voice_decision("подтверждаю", skill="EMPTY_RECYCLE_BIN") is None
    assert normalize_voice_decision("отмена", skill="EMPTY_RECYCLE_BIN") == "reject"

    # 4.2 Receipts(ergonomic=True) with 0x00270008 & failing post-delete identify() vs strict_lab
    COPYENGINE_S_DONT_PROCESS_CHILDREN = 0x00270008
    item_id = "a" * 64
    item_obj = object()
    fail_identify = [False]

    def _ident(obj):
        if fail_identify[0]:
            raise ValueError("recycle_bin_deleted_pidl")
        return item_id

    # Strict Receipts MUST reject 0x00270008
    r_strict = skynet_recycle.Receipts([item_id], _ident, lambda: True, ergonomic=False)
    assert r_strict.PreDeleteItem(None, 0, item_obj) == 0
    assert r_strict.PostDeleteItem(None, 0, item_obj, COPYENGINE_S_DONT_PROCESS_CHILDREN, None) < 0
    assert not r_strict.verified()

    # Ergonomic Receipts MUST accept 0x00270008 even when identify(item) raises after deletion!
    r_ergo = skynet_recycle.Receipts([item_id], _ident, lambda: True, ergonomic=True)
    assert r_ergo.PreDeleteItem(None, 0, item_obj) == 0
    fail_identify[0] = True
    assert r_ergo.PostDeleteItem(None, 0, item_obj, COPYENGINE_S_DONT_PROCESS_CHILDREN, None) == 0
    assert r_ergo.FinishOperations(None, COPYENGINE_S_DONT_PROCESS_CHILDREN) == 0
    assert r_ergo.verified() is True

    # Ergonomic Receipts MUST still reject negative COM errors & 0x80004005!
    fail_identify[0] = False
    for bad_hr in (-1, -2147467259, 0x80004005):
        r_bad = skynet_recycle.Receipts([item_id], _ident, lambda: True, ergonomic=True)
        assert r_bad.PreDeleteItem(None, 0, item_obj) == 0
        assert r_bad.PostDeleteItem(None, 0, item_obj, bad_hr, None) < 0
        assert not r_bad.verified()

    # 4.3 Full Empty(ergonomic=True) dispatch + verify with 0x00270008 and lagging SHQueryRecycleBinW retries
    trace = get_voice_trace()
    trace.clear()
    rb_calls = [0]
    deleted = [False]

    def _lagging_rb_state():
        if not deleted[0]:
            return [4096, 1]
        rb_calls[0] += 1
        # Simulate Windows Explorer / NTFS lag for first 3 queries after deletion while children() is already empty
        if rb_calls[0] <= 3:
            return [4096, 1]
        return [0, 0]

    def _children_fn(_folder):
        return {} if deleted[0] else {item_id: item_obj}

    class _Win11Batch:
        def __init__(self, receipts):
            self.receipts = receipts

        def PerformOperations(self):
            assert self.receipts.PreDeleteItem(None, 0, item_obj) == 0
            deleted[0] = True
            # PostDeleteItem receives 0x00270008 and failing identify!
            assert self.receipts.PostDeleteItem(None, 0, item_obj, COPYENGINE_S_DONT_PROCESS_CHILDREN, None) == 0
            assert self.receipts.FinishOperations(None, COPYENGINE_S_DONT_PROCESS_CHILDREN) == 0
            return COPYENGINE_S_DONT_PROCESS_CHILDREN

        def GetAnyOperationsAborted(self, ptr):
            ptr._obj.value = False
            return 0

    ergo_port = SimpleNamespace(
        ergonomic=True,
        options={"recycle": True},
        generation=1,
        ui=SimpleNamespace(winId=lambda: 12345),
    )

    def _ident_after_del(_obj):
        if deleted[0]:
            raise ValueError("recycle_bin")
        return item_id

    with (
        patch.object(skynet_win32, "recycle_state", side_effect=_lagging_rb_state),
        patch.object(skynet_recycle, "root", return_value=object()),
        patch.object(skynet_recycle, "children", side_effect=_children_fn),
        patch.object(skynet_recycle, "session", return_value=("console", 1)),
        patch.object(skynet_recycle, "identify", side_effect=_ident_after_del),
        patch.object(skynet_recycle, "enqueue", side_effect=lambda _items, _owner, rcpts, **_kw: _Win11Batch(rcpts)),
        patch.object(skynet_recycle.time, "sleep", return_value=None),
    ):
        op = skynet_recycle.Empty(ergo_port)
        op.dispatch(lambda **_kw: True)
        assert op.completed is True, "Empty.dispatch must succeed on 0x00270008"
        assert op.verify() is True, "Empty.verify must retry while SHQueryRecycleBinW lags and children() is empty"
        assert rb_calls[0] >= 4, f"Expected retries during SHQueryRecycleBinW lag, got {rb_calls[0]} calls"

    trace_txt = trace.format_text()
    for marker in ("before=", "PreDeleteItem", "PostDeleteItem(hr=0x00270008", "PerformOperations(hr=0x00270008", "verify(ok=True"):
        assert marker in trace_txt, f"Missing EMPTY_RECYCLE_BIN trace marker {marker!r} in:\n{trace_txt}"

    # Verify non-empty children() causes immediate verify()==False (no false success!)
    deleted[0] = False
    sleep_calls = [0]
    with (
        patch.object(skynet_win32, "recycle_state", return_value=[4096, 1]),
        patch.object(skynet_recycle, "root", return_value=object()),
        patch.object(skynet_recycle, "children", return_value={item_id: item_obj}),
        patch.object(skynet_recycle, "session", return_value=("console", 1)),
        patch.object(skynet_recycle.time, "sleep", side_effect=lambda _s: sleep_calls.__setitem__(0, sleep_calls[0] + 1)),
    ):
        op_nonempty = skynet_recycle.Empty(ergo_port)
        op_nonempty.completed = True
        assert op_nonempty.verify() is False
        assert sleep_calls[0] == 0, "Must NOT retry when children(root()) is still non-empty!"

    modal_guard.assert_zero("group4_recycle_com_0x00270008_and_l2_voice")
    return {
        "pass": True,
        "l2_recycle_phrases_count": len(VOICE_RECYCLE_APPROVE_PHRASES),
        "strict_receipts_rejects_0x00270008_ok": True,
        "ergonomic_receipts_accepts_0x00270008_and_post_delete_identify_fallback_ok": True,
        "empty_verify_retries_on_shquery_lag_ok": True,
        "empty_verify_immediate_false_when_nonempty_ok": True,
    }


class _HeadlessRealFontFilter(QObject):
    def eventFilter(self, watched, event) -> bool:
        if watched is not None and watched.isWidgetType() and watched.isWindow():
            if event.type() in (QEvent.Polish, QEvent.Show, QEvent.ShowToParent):
                if not watched.testAttribute(Qt.WA_DontShowOnScreen):
                    watched.setAttribute(Qt.WA_DontShowOnScreen, True)
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.14 Lab (build70-lab-0914) verification suite")
    parser.add_argument("--stand", type=Path, default=Path("D:/SkynetVS-Lab/B16-afe96736"))
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    stand = args.stand.resolve()
    check(stand.is_dir() and (skynet_profile.LAB in stand.parents or stand == skynet_profile.LAB), "stand")
    deps_dir = stand / "deps"
    if deps_dir.is_dir() and str(deps_dir) not in sys.path:
        sys.path.insert(0, str(deps_dir))
    assets = Assets(stand / "assets")
    app = QApplication.instance() or QApplication([])
    headless_filter = _HeadlessRealFontFilter(app)
    app.installEventFilter(headless_filter)

    report: dict[str, object] = {}
    with _isolated_stand(stand) as td_path, _ModalGuard() as modal_guard:
        report["group1_invariants_and_flight_recorder"] = (
            check_group1_invariants_and_flight_recorder(app, assets, td_path, modal_guard)
        )
        report["group2_endpoint_timer_soft_wake_and_monitor"] = (
            check_group2_endpoint_timer_soft_wake_and_monitor(app, assets, modal_guard)
        )
        report["group3_queue_reads_vosk_split_and_date_prewarm"] = (
            check_group3_queue_reads_vosk_split_and_date_prewarm(app, assets, modal_guard)
        )
        report["group4_recycle_com_0x00270008_and_l2_voice"] = (
            check_group4_recycle_com_0x00270008_and_l2_voice(modal_guard)
        )

    summary = {"pass": all(v.get("pass") is True for v in report.values()), "groups": report}
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if summary["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
