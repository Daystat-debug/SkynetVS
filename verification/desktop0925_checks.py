"""Desktop 0.9.25 Lab (`build81-lab-0925`) comprehensive Stage A verification suite (offscreen, 0 live Win11 side effects):

Group 1 — Zero-Vosk Architecture & Lazy Vosk Memory:
  - In `stt_engine in ("auto_hybrid", "whisper_gpu", "parakeet_cpu")`:
    `Speech.load("small")` does NOT instantiate `vosk.Model` (`speech.model is None`), reports
    `speech.status() == "малая"`, and `_addressed_zero_vosk` / `_utterance_zero_vosk` recognize
    commands and ultra-short 150 ms responses («Да», «Нет», «Стоп») with 0 calls to `vosk.KaldiRecognizer`
    (verified with a hard trap on `vosk.KaldiRecognizer` and `vosk.Model`).
  - Switching to `"vosk_only"`, `stop_only=True`, `strict_lab` (`ergonomic=False`), or daemon failure
    cleanly invokes lazy `_ensure_vosk_model()` reserve without crashing.

Group 2 — NeuralVadSegmenter, Silero VAD Gate in `stt_daemon.py`, Anti-Hallucinations & Midstream 3 Shields:
  - Pure-stdlib `NeuralVadSegmenter` runs in `< 0.05 ms` / 50 ms block (800 int16 samples), preserves
    350 ms pre-roll, triggers predictive prewarm at block 3 once per utterance, rejects 1-2 block
    high-crest / high-ZCR mouse & mechanical keyboard clicks with 0 STT calls, resets continuous
    > 14 s noise/TV safely in `addressed`, and splits long dictation monologues at `>= 13.0 s` on
    200 ms micro-breath (hard cap `18.0 s`).
  - `_WhisperGpuBackend` Silero VAD v6 CPU gate in `ops/stt_daemon.py` rejects silence/noise in
    `< 20 ms` returning `""` with `speech_prob < 0.30` and 0 calls to `WhisperModel.transcribe`
    (+ byte-for-byte sync with `D:\\SkynetVS-Lab\\desktop-b-runtime\\stt-engine-v1\\stt_daemon.py`).
  - Russian Whisper subtitle hallucinations (`«Продолжение следует...»`, `«Субтитры сделал...»`,
    `«Редактор субтитров...»`, `«Спасибо за просмотр»`, etc.) return `""`.
  - `resolve_neural_addressed_transcript_v2`: direct wake + Latin apps (`«Скайнет, закрой WebStorm и Docker»`),
    positive midstream (`«так ладно потом доделаю Скайнет останови музыку»`), rejection of 3rd-person /
    indirect speech / quiet `-12 dB` distant background, and continuous `addressed()` loop without
    closing `chunks` on non-wake chatter.

Group 3 — Streaming Stabilization & Smart LCP Backspace + Diff Patch:
  - Live punctuation evolution: Tick 1 «Привет.» -> Tick 2 «Привет, Сергей» (`erase=1`, `, Сергей`) ->
    Final «Привет, Сергей, как дела?» (`erase=0`, `, как дела?`) -> 100% character-exact buffer match.
  - Hard safety invariant: `0 <= erase_chars <= len(committed)` ALWAYS (0 characters of user's prior
    document ever touched) and mid-phrase focus/window change yields `erase_chars == 0`.
  - Stop-command prefix shield (`is_dictation_control_prefix_v2`) holds `«заверши…»`, `«поверши…»`,
    `«стоп диктовка»`, `«новая строка»` at `""` (0 typed chars), preserves `«буквально ...»`, and
    rolls back artificial false Tick 1 `«заведи»` (6 backspaces) before `DICTATION_MODE_OFF`.
  - Smart inter-sentence spacing (`«Привет, мир.»` + `«Как дела?»` -> `«Привет, мир. Как дела?»`)
    and reset after `PRESS_ENTER` / `PRESS_TAB`.

Group 4 — End-to-End Integration via Host (`ActionAuthority`) & SettingsPage UI:
  - Full `DICTATION_MODE_ON` -> live `stream_field` ticks in `ProductionDesktopShell` (`poll_voice`) ->
    final `review_field(APPEND_DRAFT)` with ZERO duplicate typing + `[ДИКТОВКА · ПОТОК]` trace ->
    PTT cancel / `stop_audio` rollback -> `DICTATION_MODE_OFF`.
  - `SettingsPage` checkbox «Живая печать диктовки на лету (с автоправкой пунктуации)»:
    `voice_prefs.json` round-trip, F06 draft isolation, `0` clipping on `920x640` and `680x560`,
    `0` modals, `R42` (`0` files/subdirs in `foundation-*`).

Group 5 — Release 0.9.25 Hard Invariants:
  - `VERSION == "0.9.25"`, `0` B diff in 14 frozen paths, `0` `numpy`/`onnxruntime` imports in
    `src/skynet/*`, `sv.py models` (`7` manifests), `43 / 53` skills, `0` CRLF.
"""
from __future__ import annotations

import argparse
import ast
from contextlib import contextmanager
import hashlib
import importlib.util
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
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QInputDialog,
    QMessageBox,
    QScrollArea,
)

from skynet import host as skynet_host
from skynet import lab_release
from skynet import native as skynet_native
from skynet import profile as skynet_profile
from skynet import sound as skynet_sound
from skynet import voice as skynet_voice
from skynet import win32 as skynet_win32
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import set_lab_root
from skynet.nlu.stt_local_v2 import (
    NeuralVadSegmenter,
    SttResult,
    _analyze_pcm16_block_v2,
    compute_lcp_patch_v2,
    filter_whisper_hallucination_v2,
    is_dictation_control_prefix_v2,
    resolve_neural_addressed_transcript_v2,
    stabilize_streaming_dictation_v2,
)
from skynet.nlu.tts_local_v2 import (
    DEFAULT_LIVE_STREAMING_DICTATION,
    DEFAULT_VOICE_PREFS,
    load_voice_prefs,
    save_voice_prefs,
    voice_prefs_path,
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
    tmp_root = Path(tempfile.mkdtemp(prefix="d0925_checks_", dir=str(base_dir) if base_dir.is_dir() else None))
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


def _tone_pcm16(duration_s: float, dbfs: float, *, sr: int = 16000, freq_hz: float = 440.0) -> bytes:
    n = int(round(duration_s * sr))
    if dbfs <= -85.0:
        return b"\x00\x00" * n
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


def _click_impulse_block(*, mode: str = "crest") -> bytes:
    """Synthesize one 50 ms (800-sample) PCM16 impulse block: mouse click (high crest) or mech key (high ZCR)."""
    samples = [0] * 800
    if mode == "crest":
        # 8-sample loud transient spike (peak=30000, rms~3000 -> crest ~ 10.0 > 6.8, db ~ -20 dBFS)
        for i in range(100, 108):
            samples[i] = 30000 if (i % 2 == 0) else -28000
    else:
        # High-frequency alternating broadband click (zcr > 0.70 > 0.40, db ~ -18 dBFS)
        for i in range(800):
            samples[i] = 4500 if (i % 2 == 0) else -4500
    return struct.pack("<800h", *samples)


def _chunk_blocks(pcm: bytes, block_bytes: int = 1600):
    for i in range(0, len(pcm), block_bytes):
        blk = pcm[i : i + block_bytes]
        if len(blk) == block_bytes:
            yield blk


class _TrackedStream:
    """Iterable PCM block stream that tracks whether close() was invoked and at which block index."""

    def __init__(self, blocks: list[bytes]) -> None:
        self._blocks = list(blocks)
        self.index = 0
        self.closed = False
        self.closed_at_index: int | None = None

    def __iter__(self):
        return self

    def __next__(self) -> bytes:
        if self.closed or self.index >= len(self._blocks):
            raise StopIteration
        blk = self._blocks[self.index]
        self.index += 1
        return blk

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.closed_at_index = self.index


class _NoCancel:
    def is_set(self) -> bool:
        return False


class _SimEditorBuffer:
    """In-memory simulated external editor verifying exact Unicode typing + Backspace + Enter/Tab behavior."""

    def __init__(self, initial_text: str = "") -> None:
        self.text = initial_text
        self.backspaces_total = 0
        self.typed_chunks: list[str] = []
        self.vks: list[int] = []

    def send_unicode(self, s: str, **_kw) -> int:
        self.text += s
        self.typed_chunks.append(s)
        return len(s) * 2

    def send_backspaces(self, count: int, **_kw) -> int:
        n = int(count)
        self.backspaces_total += n
        if n > 0:
            self.text = self.text[:-n] if n < len(self.text) else ""
        return n * 2

    def send_vk(self, vk: int) -> int:
        self.vks.append(int(vk))
        if vk == skynet_native._VK_RETURN:
            self.text += "\n"
        elif vk == skynet_native._VK_TAB:
            self.text += "\t"
        elif vk == skynet_native._VK_BACK:
            self.text = self.text[:-1]
        return 2


# =============================================================================
# GROUP 1: Zero-Vosk Architecture & Lazy Vosk Memory
# =============================================================================

def check_group1_zero_vosk_and_lazy_memory(stand: Path) -> dict:
    import vosk as vosk_mod

    assets = Assets(stand / "assets")

    class _FakeAvailableStt:
        def __init__(self, replies: list[SttResult | None]) -> None:
            self._replies = list(replies)
            self.calls: list[tuple[str, int, int]] = []

        def available(self) -> bool:
            return True

        def is_active(self) -> bool:
            return True

        def transcribe_pcm16(self, pcm_bytes: bytes, *, beam_size: int = 2, cancel=None, **_kw):
            self.calls.append(("cmd", len(pcm_bytes), int(beam_size)))
            return self._replies.pop(0) if self._replies else SttResult("", "whisper_gpu", 5.0, len(pcm_bytes) / 32000.0)

        def transcribe_dictation_pcm16(self, pcm_bytes: bytes, *, beam_size: int = 2, cancel=None, **_kw):
            self.calls.append(("dict", len(pcm_bytes), int(beam_size)))
            return self._replies.pop(0) if self._replies else SttResult("", "whisper_gpu", 5.0, len(pcm_bytes) / 32000.0)

    # Hard traps with __module__ = "vosk" so _zero_vosk_enabled() stays True and ANY call explodes!
    class _TrapKaldiRecognizer:
        __module__ = "vosk"

        def __init__(self, *_a, **_kw):
            raise AssertionError("ZERO-VOSK VIOLATION: vosk.KaldiRecognizer was called!")

    class _TrapVoskModel:
        __module__ = "vosk"

        def __init__(self, *_a, **_kw):
            raise AssertionError("ZERO-VOSK VIOLATION: vosk.Model was loaded into RAM!")

    # 1.1 Verify all 3 neural modes skip vosk.Model load on Speech.load("small") and report status "малая"
    checked_modes: list[str] = []
    for mode in ("auto_hybrid", "whisper_gpu", "parakeet_cpu"):
        sp = skynet_sound.Speech(assets)
        sp.set_local_stt_mode(mode)
        sp._local_stt = _FakeAvailableStt([])
        assert sp._zero_vosk_enabled() is True, f"_zero_vosk_enabled must be True for real vosk in {mode}"
        with (
            patch.object(vosk_mod, "Model", _TrapVoskModel),
            patch.object(vosk_mod, "KaldiRecognizer", _TrapKaldiRecognizer),
        ):
            sp.load("small")
            assert sp.model is None, f"vosk.Model must remain None in {mode}"
            assert sp.name == "small"
            assert sp.status() == "малая", f"Expected status 'малая' in Zero-Vosk {mode}, got {sp.status()!r}"
        checked_modes.append(mode)

    # 1.2 Zero-Vosk addressed() & ultra-short 150 ms responses («Да», «Нет», «Стоп») with 0 KaldiRecognizer calls
    sp_z = skynet_sound.Speech(assets)
    sp_z.set_local_stt_mode("auto_hybrid")
    fake_stt_z = _FakeAvailableStt([
        SttResult("Скайнет, поставь таймер на 5 минут.", "whisper_gpu", 88.0, 0.55),
        SttResult("Да.", "whisper_gpu", 62.0, 0.15),
        SttResult("Нет.", "whisper_gpu", 58.0, 0.15),
        SttResult("Стоп.", "whisper_gpu", 61.0, 0.15),
    ])
    sp_z._local_stt = fake_stt_z

    pcm_cmd = _tone_pcm16(0.35, -18.0) + _tone_pcm16(0.60, -70.0)      # 7 voiced (0.35 s) + 12 silent blocks (>= 11)
    pcm_short = _tone_pcm16(0.15, -18.0) + _tone_pcm16(0.55, -70.0)    # 3 voiced (150 ms!) + 11 silent blocks (>= 10)

    with (
        patch.object(vosk_mod, "Model", _TrapVoskModel),
        patch.object(vosk_mod, "KaldiRecognizer", _TrapKaldiRecognizer),
    ):
        sp_z.load("small")
        assert sp_z.model is None
        ep = sp_z.addressed(_chunk_blocks(pcm_cmd), _NoCancel(), ergonomic=True)
        assert ep is not None and ep.text == "Скайнет, поставь таймер на 5 минут.", ep
        r_yes = sp_z.utterance(_chunk_blocks(pcm_short), _NoCancel(), choices=False, ergonomic=True, dictation=False)
        r_no = sp_z.utterance(_chunk_blocks(pcm_short), _NoCancel(), choices=False, ergonomic=True, dictation=False)
        r_stop = sp_z.utterance(_chunk_blocks(pcm_short), _NoCancel(), choices=False, ergonomic=True, dictation=False)
        assert (r_yes, r_no, r_stop) == ("Да.", "Нет.", "Стоп."), (r_yes, r_no, r_stop)
        assert sp_z.model is None, "Zero-Vosk flow must keep vosk.Model == None!"

    # 1.3 Reserve lazy loading for vosk_only, stop_only=True, strict_lab (ergonomic=False), and daemon failure
    loaded_models: list[str] = []

    class _MockVoskModel:
        __module__ = "vosk"

        def __init__(self, path: str):
            loaded_models.append(str(path))

    class _MockVoskRec:
        __module__ = "vosk"

        def __init__(self, model, _sr):
            assert model is not None, "_ensure_vosk_model must populate self.model before KaldiRecognizer!"
            self.n = 0

        def SetWords(self, _flag):
            return None

        def AcceptWaveform(self, _blk):
            self.n += 1
            return self.n == 3

        def Result(self):
            return json.dumps({
                "text": "скайнет замолчи",
                "result": [
                    {"word": "скайнет", "start": 0.05, "end": 0.15},
                    {"word": "замолчи", "start": 0.16, "end": 0.30},
                ],
            })

        def FinalResult(self):
            return json.dumps({"text": "привет"})

    # (a) vosk_only mode loads model lazily
    loaded_models.clear()
    sp_v = skynet_sound.Speech(assets)
    sp_v.set_local_stt_mode("vosk_only")
    with patch.object(vosk_mod, "Model", _MockVoskModel), patch.object(vosk_mod, "KaldiRecognizer", _MockVoskRec):
        sp_v.load("small")
        assert sp_v.model is not None and len(loaded_models) == 1

    # (b) stop_only=True in Zero-Vosk mode lazily loads Vosk on demand
    loaded_models.clear()
    sp_stop = skynet_sound.Speech(assets)
    sp_stop.set_local_stt_mode("auto_hybrid")
    sp_stop._local_stt = _FakeAvailableStt([])
    with patch.object(vosk_mod, "Model", _MockVoskModel), patch.object(vosk_mod, "KaldiRecognizer", _MockVoskRec):
        sp_stop.load("small")
        assert sp_stop.model is None
        ep_stop = sp_stop.addressed(_chunk_blocks(pcm_short), _NoCancel(), stop_only=True, ergonomic=True)
        assert ep_stop is not None and ep_stop.text == "скайнет замолчи"
        assert sp_stop.model is not None and len(loaded_models) == 1

    # (c) strict_lab (ergonomic=False) lazily loads Vosk even when neural STT mode is auto_hybrid
    loaded_models.clear()
    sp_strict = skynet_sound.Speech(assets)
    sp_strict.set_local_stt_mode("auto_hybrid")
    sp_strict._local_stt = _FakeAvailableStt([])
    with patch.object(vosk_mod, "Model", _MockVoskModel), patch.object(vosk_mod, "KaldiRecognizer", _MockVoskRec):
        sp_strict.load("small")
        assert sp_strict.model is None
        u_strict = sp_strict.utterance(_chunk_blocks(pcm_short), _NoCancel(), choices=False, ergonomic=False)
        assert u_strict == "скайнет замолчи"
        assert sp_strict.model is not None and len(loaded_models) == 1

    # (d) Unexpected daemon failure (stt_res is None) falls back cleanly to lazy Vosk
    loaded_models.clear()
    sp_fb = skynet_sound.Speech(assets)
    sp_fb.set_local_stt_mode("auto_hybrid")
    sp_fb._local_stt = _FakeAvailableStt([None])
    with patch.object(vosk_mod, "Model", _MockVoskModel), patch.object(vosk_mod, "KaldiRecognizer", _MockVoskRec):
        sp_fb.load("small")
        assert sp_fb.model is None
        out_fb = sp_fb.utterance(_chunk_blocks(pcm_short), _NoCancel(), choices=False, ergonomic=True, dictation=False)
        assert "привет" in out_fb, out_fb
        assert sp_fb.model is not None and len(loaded_models) == 1

    return {
        "zero_vosk_modes_verified": checked_modes,
        "kaldi_calls_in_zero_vosk": 0,
        "short_150ms_replies": [r_yes, r_no, r_stop],
        "lazy_fallback_paths_ok": ["vosk_only", "stop_only", "strict_lab", "daemon_failure"],
    }


# =============================================================================
# GROUP 2: NeuralVadSegmenter, Silero VAD Gate, Hallucinations & Midstream 3 Shields
# =============================================================================

_SILERO_GATE_PROBE = r"""
import importlib.util, json, time
from pathlib import Path
import numpy as np

daemon_py = Path(__file__).resolve() if False else None
import sys
daemon_path = Path(sys.argv[1])
manifest_path = Path(sys.argv[2])

spec = importlib.util.spec_from_file_location("stt_daemon_probe", daemon_path)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
vad_path = Path(manifest["silero_vad_path"])
assert vad_path.is_file(), f"Missing silero_vad.onnx: {vad_path}"

gate = mod._SileroVadV6Cpu(vad_path)

# Instantiate _WhisperGpuBackend without touching CUDA via object.__new__ to verify CPU Silero gate fast path!
backend = object.__new__(mod._WhisperGpuBackend)
backend.vad_gate = gate
backend.default_beam_size = 2
backend.last_speech_prob = None

class _TrapWhisperModel:
    def transcribe(self, *_a, **_kw):
        raise AssertionError("WhisperModel.transcribe MUST NOT be called on silence/noise rejected by Silero VAD!")

backend.model = _TrapWhisperModel()

# Warm up ONNX session once
_ = gate.max_speech_prob(np.zeros((16000,), dtype=np.float32))

# 1. Pure silence -> < 5 ms, "" and speech_prob == 0.0
t0 = time.perf_counter()
res_sil = backend.transcribe(np.zeros((16000,), dtype=np.float32), vad_filter=True)
dt_sil = (time.perf_counter() - t0) * 1000.0
assert res_sil == "" and backend.last_speech_prob == 0.0 and dt_sil < 20.0, (res_sil, backend.last_speech_prob, dt_sil)

# 2. Low-level white fan hum / keyboard noise (non-speech) -> < 20 ms, "", speech_prob < 0.30, 0 Whisper calls
rng = np.random.default_rng(42)
hum = (rng.normal(0.0, 0.015, size=16000)).astype(np.float32)
t1 = time.perf_counter()
res_hum = backend.transcribe(hum, vad_filter=True)
dt_hum = (time.perf_counter() - t1) * 1000.0
assert res_hum == "", f"Expected '' on fan hum, got {res_hum!r}"
assert backend.last_speech_prob is not None and backend.last_speech_prob < 0.30, backend.last_speech_prob
assert dt_hum < 20.0, f"Silero VAD CPU gate too slow: {dt_hum:.2f} ms"

print(json.dumps({
    "ok": True,
    "silence_ms": round(dt_sil, 2),
    "hum_ms": round(dt_hum, 2),
    "hum_speech_prob": round(float(backend.last_speech_prob), 4),
}, ensure_ascii=False))
"""


def check_group2_vad_silero_hallucinations_and_midstream(stand: Path) -> dict:
    # 2.1 NeuralVadSegmenter speed (< 0.05 ms / 50 ms block) & impulse click rejection
    sample_blk = _tone_pcm16(0.05, -18.0)
    _analyze_pcm16_block_v2(sample_blk)
    t_sp0 = time.perf_counter()
    for _ in range(1000):
        _analyze_pcm16_block_v2(sample_blk)
    avg_block_ms = (time.perf_counter() - t_sp0) * 1000.0 / 1000.0
    assert avg_block_ms < 0.05, f"NeuralVadSegmenter block analysis exceeded 0.05 ms: {avg_block_ms:.5f} ms"

    sil_blk = _tone_pcm16(0.05, -70.0)
    speech_blk = _tone_pcm16(0.05, -18.0)
    click_crest = _click_impulse_block(mode="crest")
    click_zcr = _click_impulse_block(mode="zcr")
    db_c, cr_c, zcr_c = _analyze_pcm16_block_v2(click_crest)
    db_z, cr_z, zcr_z = _analyze_pcm16_block_v2(click_zcr)
    assert cr_c > 6.8, (db_c, cr_c, zcr_c)
    assert zcr_z > 0.40, (db_z, cr_z, zcr_z)

    # Rapid repeated lone mouse/keyboard clicks spaced >= 200 ms (4 silent blocks) apart -> 0 emitted segments!
    vad_click = NeuralVadSegmenter(mode="addressed")
    for _ in range(6):
        assert vad_click.feed(click_crest) is None
        for _ in range(4):
            assert vad_click.feed(sil_blk) is None
        assert vad_click.feed(click_zcr) is None
        assert vad_click.feed(click_zcr) is None
        for _ in range(4):
            assert vad_click.feed(sil_blk) is None
    assert vad_click.impulse_drops == 12, f"Expected 12 impulse click drops, got {vad_click.impulse_drops}"
    assert vad_click.voiced_blocks == 0 and len(vad_click.buffer) == 0

    # Stage A.1 realistic Russian plosive-closure test («С-т-оп» / «От-крой» / «С-к-айнет»):
    # 1 block HF sibilant (5.2 kHz, ZCR > 0.55) + 1-2 blocks silent closure (-60 dBFS) + 2 blocks 220 Hz vowel (-18 dBFS) + 8 silent blocks
    sib_5200 = _tone_pcm16(0.05, -18.0, freq_hz=5200.0)
    closure_blk = _tone_pcm16(0.05, -60.0)
    vowel_220 = _tone_pcm16(0.05, -18.0, freq_hz=220.0)
    _db_s, _cr_s, zcr_sib = _analyze_pcm16_block_v2(sib_5200)
    _db_v, cr_vow, zcr_vow = _analyze_pcm16_block_v2(vowel_220)
    assert zcr_sib > 0.55, f"Expected 5.2 kHz sibilant ZCR > 0.55, got {zcr_sib:.3f}"
    assert cr_vow <= 6.8 and zcr_vow <= 0.40, (cr_vow, zcr_vow)
    stop_plosive_cases: list[int] = []
    for closure_blocks in (1, 2):
        vad_stop = NeuralVadSegmenter(mode="command_window")
        for _ in range(4):
            assert vad_stop.feed(sil_blk) is None
        assert vad_stop.feed(sib_5200) is None
        for _ in range(closure_blocks):
            assert vad_stop.feed(closure_blk) is None
        assert vad_stop.feed(vowel_220) is None
        assert vad_stop.feed(vowel_220) is None
        seg_stop = None
        for _ in range(vad_stop.end_silence_blocks):
            seg_stop = vad_stop.feed(sil_blk)
        assert seg_stop is not None and seg_stop.voiced_blocks == 3 and seg_stop.reason == "silence", (
            f"Plosive closure ({closure_blocks} blocks) broke 'Стоп': {seg_stop}"
        )
        stop_plosive_cases.append(seg_stop.voiced_blocks)

    # Lone 1-2 block HF sibilant click + >= 4 silent blocks still rejected with impulse_drops >= 1
    vad_lone_hf = NeuralVadSegmenter(mode="command_window")
    assert vad_lone_hf.feed(sib_5200) is None
    for _ in range(4):
        assert vad_lone_hf.feed(sil_blk) is None
    assert vad_lone_hf.impulse_drops == 1 and vad_lone_hf.voiced_blocks == 0
    assert vad_lone_hf.feed(sib_5200) is None
    assert vad_lone_hf.feed(sib_5200) is None
    for _ in range(4):
        assert vad_lone_hf.feed(sil_blk) is None
    assert vad_lone_hf.impulse_drops == 2 and vad_lone_hf.voiced_blocks == 0

    # NeuralVadSegmenter.flush() emits stream_end only when voiced_blocks >= min_voiced_blocks
    vad_fl = NeuralVadSegmenter(mode="dictation")
    assert vad_fl.feed(vowel_220) is None
    assert vad_fl.feed(vowel_220) is None
    assert vad_fl.flush() is None
    for _ in range(3):
        assert vad_fl.feed(vowel_220) is None
    seg_fl = vad_fl.flush()
    assert seg_fl is not None and seg_fl.reason == "stream_end" and seg_fl.voiced_blocks == 3, seg_fl

    # Pre-roll (7 blocks = 350 ms) + prewarm at block 3 once per utterance + continuous > 14 s TV reset
    vad_addr = NeuralVadSegmenter(mode="addressed")
    for _ in range(10):
        assert vad_addr.feed(sil_blk) is None
    assert len(vad_addr.pre_roll) == 7
    prewarm_hits = 0
    for i in range(4):
        assert vad_addr.feed(speech_blk) is None
        if vad_addr.consume_prewarm_trigger():
            prewarm_hits += 1
    assert prewarm_hits == 1, f"Expected prewarm trigger exactly once at block 3, got {prewarm_hits}"
    seg_addr = None
    for _ in range(vad_addr.end_silence_blocks):
        seg_addr = vad_addr.feed(sil_blk)
    assert seg_addr is not None and seg_addr.reason == "silence" and seg_addr.end_silence_blocks == vad_addr.end_silence_blocks
    # Pre-roll (7 blocks) + 4 speech + end_silence_blocks silence
    assert len(seg_addr.pcm) == (7 + 4 + vad_addr.end_silence_blocks) * 1600, len(seg_addr.pcm)

    # Continuous TV noise > 14 s (285 blocks) resets safely without emitting
    vad_tv = NeuralVadSegmenter(mode="addressed")
    for _ in range(285):
        assert vad_tv.feed(speech_blk) is None
    assert vad_tv.active_blocks < 10, f"Continuous TV > 14 s should have reset safely, active={vad_tv.active_blocks}"

    # Dictation mode: soft split at >= 13.0 s on 4 silent blocks (200 ms) and hard cap at 18.0 s
    vad_dict = NeuralVadSegmenter(mode="dictation", max_seconds=18.0)
    for _ in range(260):  # 13.0 s continuous speech
        assert vad_dict.feed(speech_blk) is None
    seg_soft = None
    for _ in range(4):    # 200 ms micro-breath
        seg_soft = vad_dict.feed(sil_blk)
    assert seg_soft is not None and seg_soft.reason == "soft_split", seg_soft

    # 2.2 Silero VAD v6 CPU gate inside ops/stt_daemon.py (+ byte-for-byte runtime sync check)
    repo_daemon = ROOT / "ops" / "stt_daemon.py"
    runtime_daemon = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\stt-engine-v1\stt_daemon.py")
    runtime_manifest = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\stt-engine-v1\engine_manifest.json")
    silero_probe_res: dict = {"skipped": True}
    if runtime_daemon.is_file():
        h_repo = hashlib.sha256(repo_daemon.read_bytes()).hexdigest()
        h_rt = hashlib.sha256(runtime_daemon.read_bytes()).hexdigest()
        assert h_repo == h_rt, f"ops/stt_daemon.py not synced with Lab runtime: {h_repo} != {h_rt}"
    if runtime_manifest.is_file():
        man = json.loads(runtime_manifest.read_text(encoding="utf-8"))
        py_stt = Path(str(man.get("python_exe") or ""))
        if py_stt.is_file():
            proc = subprocess.run(
                [str(py_stt), "-I", "-B", "-X", "utf8", "-c", _SILERO_GATE_PROBE, str(repo_daemon), str(runtime_manifest)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            assert proc.returncode == 0, f"Silero gate probe failed:\n{proc.stdout}\n{proc.stderr}"
            silero_probe_res = json.loads([ln for ln in proc.stdout.splitlines() if ln.strip().startswith("{")][-1])
            assert silero_probe_res["ok"] is True

    # 2.3 Russian Whisper hallucination exact filter
    hallucinations = [
        "Продолжение следует...",
        "продолжение следует",
        "Субтитры сделал DimaTorzok",
        "Субтитры создавал DimaTorzok!",
        "Редактор субтитров А.Синецкая Корректор А.Егорова",
        "Субтитры подготовил DimaTorzok.",
        "Спасибо за просмотр!",
        "Подписывайтесь на канал.",
        "Ставьте лайки!",
    ]
    for h_txt in hallucinations:
        assert filter_whisper_hallucination_v2(h_txt) == "", f"Hallucination leaked: {h_txt!r}"
    for keep_txt in ("Привет, Сергей!", "Спасибо за помощь.", "Открой канал в браузере", "Поставь таймер на 5 минут"):
        assert filter_whisper_hallucination_v2(keep_txt) == keep_txt, f"Valid phrase dropped: {keep_txt!r}"

    # 2.4 resolve_neural_addressed_transcript_v2: direct + Latin apps + midstream 3 shields
    assert resolve_neural_addressed_transcript_v2("Скайнет.") == ("direct", "Скайнет")
    assert resolve_neural_addressed_transcript_v2("С Скайнет, открой блокнот") == ("direct", "Скайнет, открой блокнот")
    assert resolve_neural_addressed_transcript_v2("Скай нет, сколько время?") == ("direct", "Скайнет, сколько время?")
    assert resolve_neural_addressed_transcript_v2("Сайнет, поставь таймер на 5 минут") == ("direct", "Скайнет, поставь таймер на 5 минут")
    k_lat, txt_lat = resolve_neural_addressed_transcript_v2("Скайнет, закрой WebStorm и Docker")
    assert k_lat == "direct" and "WebStorm" in txt_lat and "Docker" in txt_lat, (k_lat, txt_lat)

    # Midstream positive (equal/louder near-field owner voice)
    pcm_mid_ok = _tone_pcm16(0.90, -22.0) + _tone_pcm16(0.90, -17.0)
    k_m1, txt_m1 = resolve_neural_addressed_transcript_v2(
        "так ладно потом доделаю Скайнет останови музыку", pcm_mid_ok
    )
    assert k_m1 == "midstream" and txt_m1 == "Скайнет, останови музыку", (k_m1, txt_m1)

    # Midstream Shield 1 (indirect speech)
    assert resolve_neural_addressed_transcript_v2("смотри как Скайнет закрывает блокнот", pcm_mid_ok) == ("rejected_midstream", "")
    assert resolve_neural_addressed_transcript_v2("не надо чтобы Скайнет выключал звук", pcm_mid_ok) == ("rejected_midstream", "")

    # Midstream Shield 2 (quiet distant TV -12 dB below room foreground)
    pcm_mid_tv = _tone_pcm16(0.90, -14.0) + _tone_pcm16(0.90, -26.0)
    assert resolve_neural_addressed_transcript_v2(
        "так ладно потом доделаю Скайнет останови музыку", pcm_mid_tv
    ) == ("rejected_midstream", "")

    # Midstream Shield 3 (3rd-person chatter, not a 2nd-person command)
    assert resolve_neural_addressed_transcript_v2("вчера Скайнет отлично работает", pcm_mid_ok) == ("rejected_midstream", "")

    # Ordinary room speech without wake -> ("no_wake", "")
    assert resolve_neural_addressed_transcript_v2("давай потом сходим за кофе", pcm_mid_ok) == ("no_wake", "")

    # 2.5 Continuous addressed() without closing stream across: click -> chatter -> rejected midstream -> VAD noise -> valid wake!
    import vosk as vosk_mod

    class _TrapKaldi2:
        __module__ = "vosk"

        def __init__(self, *_a, **_kw):
            raise AssertionError("KaldiRecognizer must not be called in Zero-Vosk continuous addressed()!")

    seg_blks = [speech_blk] * 7 + [sil_blk] * 11  # 18 blocks per utterance (0.35 s speech + 0.55 s silence)
    all_stream_blocks = (
        [click_crest, sil_blk, sil_blk, sil_blk, sil_blk]  # rejected after 200 ms silence (0 STT calls!)
        + seg_blks                         # utterance 1 -> "обычный разговор без обращения" (no_wake, keep open!)
        + seg_blks                         # utterance 2 -> "вчера Скайнет отлично работает" (rejected_midstream, keep open!)
        + seg_blks                         # utterance 3 -> "" (Silero VAD dropped, keep open!)
        + seg_blks                         # utterance 4 -> "Скайнет, закрой WebStorm и Docker" (direct -> close & return!)
        + [sil_blk] * 4
    )
    stream = _TrackedStream(all_stream_blocks)
    replies_seq = [
        SttResult("обычный разговор в комнате без обращения", "whisper_gpu", 75.0, 0.35),
        SttResult("вчера Скайнет отлично работает", "whisper_gpu", 72.0, 0.35),
        SttResult("", "whisper_gpu", 3.0, 0.35, speech_prob=0.04),
        SttResult("Скайнет, закрой WebStorm и Docker", "whisper_gpu", 89.0, 0.35, speech_prob=0.92),
    ]
    stt_calls_cont = 0

    class _SeqStt:
        def available(self) -> bool:
            return True

        def is_active(self) -> bool:
            return True

        def transcribe_pcm16(self, pcm: bytes, **_kw):
            nonlocal stt_calls_cont
            stt_calls_cont += 1
            assert stream.closed is False, "Microphone stream MUST stay open while checking non-wake segments!"
            return replies_seq.pop(0)

    sp_cont = skynet_sound.Speech(Assets(stand / "assets"))
    sp_cont.set_local_stt_mode("auto_hybrid")
    sp_cont._local_stt = _SeqStt()
    trace = skynet_voice.get_voice_trace()
    trace.clear()
    with patch.object(vosk_mod, "KaldiRecognizer", _TrapKaldi2):
        ep_cont = sp_cont.addressed(stream, _NoCancel(), ergonomic=True)
    assert ep_cont is not None and ep_cont.text == "Скайнет, закрой WebStorm и Docker", ep_cont
    assert stt_calls_cont == 4, f"Click should cause 0 STT calls -> 4 total calls, got {stt_calls_cont}"
    assert stream.closed is True and stream.closed_at_index == 5 + 4 * 18, stream.closed_at_index
    t_lines = trace.tail(20)
    assert any("[STT · БЕЗ ОБРАЩЕНИЯ]" in ln for ln in t_lines), t_lines
    assert any("[STT · ФОН ОТБРОШЕН]" in ln for ln in t_lines), t_lines
    assert any("[STT · ШУМ ОТБРОШЕН]" in ln for ln in t_lines), t_lines
    assert any("[STT]" in ln and "Zero-Vosk" in ln for ln in t_lines), t_lines

    return {
        "avg_vad_block_ms": round(avg_block_ms, 5),
        "impulse_drops": vad_click.impulse_drops,
        "sibilant_5200hz_zcr": round(zcr_sib, 4),
        "stop_plosive_voiced_blocks": stop_plosive_cases,
        "silero_cpu_gate": silero_probe_res,
        "hallucinations_filtered": len(hallucinations),
        "continuous_stream_stt_calls": stt_calls_cont,
    }


# =============================================================================
# GROUP 3: Streaming Stabilization & Smart LCP Backspace + Diff Patch
# =============================================================================

def check_group3_streaming_stabilizer_and_lcp() -> dict:
    # 3.1 Live punctuation evolution across ticks -> 100% exact final buffer match
    sim = _SimEditorBuffer(initial_text="Исходный текст: ")
    committed = ""

    # Tick 1: "Привет." (micro-pause 3 blocks -> confirmed immediately)
    s1 = stabilize_streaming_dictation_v2("Привет...", "", trailing_silence_blocks=3, is_final=False)
    assert s1 == "Привет", s1
    s1_dot = stabilize_streaming_dictation_v2("Привет.", "", trailing_silence_blocks=3, is_final=False)
    assert s1_dot == "Привет.", s1_dot
    e1, a1 = compute_lcp_patch_v2(committed, s1_dot)
    assert (e1, a1) == (0, "Привет.")
    sim.send_backspaces(e1)
    sim.send_unicode(a1)
    committed = s1_dot

    # Tick 2: Whisper updates comma and adds "Сергей" (confirmed via LocalAgreement-2 or pause)
    s2_hold = stabilize_streaming_dictation_v2("Привет, Сергей", "Привет.", trailing_silence_blocks=0, is_final=False)
    assert s2_hold == "Привет,", f"Unconfirmed last word must be trimmed while comma flows: {s2_hold!r}"
    s2 = stabilize_streaming_dictation_v2("Привет, Сергей", "Привет, Сергей", trailing_silence_blocks=0, is_final=False)
    assert s2 == "Привет, Сергей", s2
    e2, a2 = compute_lcp_patch_v2(committed, s2)
    assert (e2, a2) == (1, ", Сергей"), (e2, a2)  # Erases "." and appends ", Сергей"
    sim.send_backspaces(e2)
    sim.send_unicode(a2)
    committed = s2

    # Final: "Привет, Сергей, как дела?"
    s3 = stabilize_streaming_dictation_v2("Привет, Сергей, как дела?", s2, trailing_silence_blocks=11, is_final=True)
    assert s3 == "Привет, Сергей, как дела?", s3
    e3, a3 = compute_lcp_patch_v2(committed, s3)
    assert (e3, a3) == (0, ", как дела?"), (e3, a3)
    sim.send_backspaces(e3)
    sim.send_unicode(a3)
    assert sim.text == "Исходный текст: Привет, Сергей, как дела?", sim.text

    # 3.2 Mathematical safety invariant: 0 <= erase_chars <= len(committed) & UTF-16 surrogate pair safety
    pairs = [
        ("", "Привет"),
        ("Привет.", ""),
        ("Привет, мир!", "Привет, мир!"),
        ("abc", "xyz"),
        ("Тест 😀 хорошо", "Тест 😀 отлично"),
        ("А\uD83D\uDE00Б", "А\uD83D\uDE01В"),  # raw surrogate pair must not split in the middle!
        ("Заверши", ""),
        ("Один два три четыре", "Один, два, три, четыре?"),
    ]
    for c_str, d_str in pairs:
        er, tail = compute_lcp_patch_v2(c_str, d_str)
        assert 0 <= er <= len(c_str), (c_str, d_str, er, tail)
        reconstructed = (c_str[: len(c_str) - er] if er else c_str) + tail
        assert reconstructed == d_str, (c_str, d_str, reconstructed)
    # Check raw surrogate pair was not split: common prefix stops BEFORE \uD83D!
    er_sur, tail_sur = compute_lcp_patch_v2("А\uD83D\uDE00Б", "А\uD83D\uDE01В")
    assert er_sur == 3 and tail_sur == "\uD83D\uDE01В", (er_sur, repr(tail_sur))

    # 3.3 Stop-command prefix shield & sacred literal escape
    held_phrases = [
        "заверши",
        "заверши диктовку",
        "поверши",
        "повершить диктовку",
        "останови диктовку",
        "стоп диктовка",
        "выключи диктовку",
        "новая строка",
        "новый абзац",
        "табуляция",
        "удали символ",
        "скайнет",
        "с скайнет",
    ]
    for ph in held_phrases:
        assert is_dictation_control_prefix_v2(ph) is True, f"Control prefix leaked: {ph!r}"
        assert stabilize_streaming_dictation_v2(ph, ph, trailing_silence_blocks=5, is_final=False) == "", ph
    assert is_dictation_control_prefix_v2("буквально заверши диктовку") is False
    assert is_dictation_control_prefix_v2("Привет, Сергей, как дела?") is False

    # 3.4 Mid-phrase focus/window switch -> 0 backspaces! + False Tick 1 «заведи» rollback (exactly 6 backspaces)
    #     + Smart inter-sentence spacing & PRESS_ENTER / PRESS_TAB spacing reset
    w_port = Windows(None, Understanding(), {})
    w_port.ergonomic = True
    w_port.dictation = ("ergonomic_free",)
    sim_win = _SimEditorBuffer(initial_text="ДОКУМЕНТ:")
    hwnd1 = 0x55001
    key1 = (hwnd1, 1, 99991, 1000, "Notepad")
    target1 = [hwnd1, 99991, 1000, "Notepad", "notepad.exe"]
    cur_fg = [key1]
    cur_focus_key = [key1]

    with (
        patch.object(skynet_native, "resolve_external_input_target", return_value=(key1, target1, False)),
        patch.object(skynet_native, "_ensure_external_focus", return_value=True),
        patch.object(skynet_native, "send_unicode_text", side_effect=sim_win.send_unicode),
        patch.object(skynet_native, "send_backspaces_fast", side_effect=sim_win.send_backspaces),
        patch.object(skynet_native, "send_virtual_key", side_effect=sim_win.send_vk),
        patch.object(skynet_win32, "same", return_value=True),
        patch.object(skynet_win32, "_focus_key", side_effect=lambda _h: cur_focus_key[0]),
        patch.object(skynet_win32, "foreground", side_effect=lambda: cur_fg[0]),
        patch.object(skynet_win32, "title", return_value="Блокнот"),
        patch.object(skynet_win32.u, "IsWindowVisible", return_value=1),
    ):
        # (a) False Tick 1 «заведи» -> rollback erases EXACTLY 6 chars, preserving "ДОКУМЕНТ:"
        r_f1 = w_port.apply_live_dictation_preview("uid-stop", 1, "заведи")
        assert r_f1["status"] == "STREAMED" and sim_win.text == "ДОКУМЕНТ:заведи"
        erased_rb = w_port.rollback_live_dictation_preview("uid-stop")
        assert erased_rb == 6, f"Expected rollback of 6 chars for 'заведи', got {erased_rb}"
        assert sim_win.text == "ДОКУМЕНТ:", f"Prior user document damaged: {sim_win.text!r}"

        # (b) Mid-phrase focus switch -> ZERO backspaces!
        bs_before = sim_win.backspaces_total
        r_m1 = w_port.apply_live_dictation_preview("uid-focus", 1, "Привет")
        assert r_m1["status"] == "STREAMED" and sim_win.text == "ДОКУМЕНТ:Привет"
        # User clicks into another window mid-phrase
        cur_fg[0] = (0x66002, 2, 99992, 2000, "Chrome_WidgetWin_1")
        r_m2 = w_port.apply_live_dictation_preview("uid-focus", 2, "Привет, мир")
        assert r_m2["status"] == "FOCUS_CHANGED" and r_m2["erased"] == 0
        assert sim_win.backspaces_total == bs_before, "Focus switch MUST issue 0 backspaces!"
        # Restore focus for next test
        cur_fg[0] = key1
        w_port._reset_live_dictation_state(keep_session=False)

        # (c) Smart inter-sentence spacing + PRESS_ENTER reset + PRESS_TAB reset
        sim_sp = _SimEditorBuffer(initial_text="")
        with (
            patch.object(skynet_native, "send_unicode_text", side_effect=sim_sp.send_unicode),
            patch.object(skynet_native, "send_backspaces_fast", side_effect=sim_sp.send_backspaces),
            patch.object(skynet_native, "send_virtual_key", side_effect=sim_sp.send_vk),
        ):
            p1 = w_port.plan("APPEND_DRAFT", "Привет, мир.", "op1")
            p1.apply()
            assert sim_sp.text == "Привет, мир."
            p2 = w_port.plan("APPEND_DRAFT", "Как дела?", "op2")
            p2.apply()
            assert sim_sp.text == "Привет, мир. Как дела?", sim_sp.text
            p_ent = w_port.plan("PRESS_ENTER", "dictation", "op3")
            p_ent.apply()
            p3 = w_port.plan("APPEND_DRAFT", "Вторая строка.", "op4")
            p3.apply()
            assert sim_sp.text == "Привет, мир. Как дела?\nВторая строка.", sim_sp.text
            p_tab = w_port.plan("PRESS_TAB", "", "op5")
            p_tab.apply()
            p4 = w_port.plan("APPEND_DRAFT", "Колонка", "op6")
            p4.apply()
            assert sim_sp.text == "Привет, мир. Как дела?\nВторая строка.\tКолонка", sim_sp.text

    return {
        "punctuation_evolution_exact": sim.text,
        "false_prefix_rollback_erased": erased_rb,
        "focus_switch_erased": 0,
        "smart_spacing_result": sim_sp.text,
    }


# =============================================================================
# GROUP 4: End-to-End Integration via Host (`ActionAuthority`) & SettingsPage UI
# =============================================================================

def _assert_zero_clipping_settings(shell, sp, label: str) -> None:
    from PySide6.QtWidgets import QPushButton

    hsb = sp.scroll.horizontalScrollBar()
    assert hsb is None or not hsb.isVisible(), f"Horizontal scrollbar visible on {label}"
    bar = shell.expanded.section_nav_bar
    if bar.isVisible():
        for nb in [shell.expanded.btn_back_to_stage, *shell.expanded._nav_buttons.values()]:
            g = nb.geometry()
            assert g.left() >= 0 and g.right() <= bar.width(), f"Nav clipped on {label}: {nb.text()!r}"
            assert g.top() >= 0 and g.bottom() <= bar.height(), f"Nav v-clipped on {label}: {nb.text()!r}"
    for key in ("stt_engine", "live_streaming_dictation"):
        ctrl = sp._controls[key]
        pw = ctrl.parentWidget()
        assert pw is not None and pw.width() > 0
        cg = ctrl.geometry()
        assert cg.left() >= 0 and cg.right() <= pw.width() + 1, f"{key} clipped on {label}: {cg} vs {pw.width()}"
        assert cg.height() >= ctrl.minimumSizeHint().height() - 1, f"{key} v-clipped on {label}"
        assert cg.bottom() <= pw.height() + 1, f"{key} bottom clipped on {label}"
    # Verify new checkbox does not widen Card 1 beyond existing controls
    assert sp._controls["live_streaming_dictation"].minimumSizeHint().width() <= sp._controls["interrupt"].minimumSizeHint().width()
    for btn in sp.findChildren(QPushButton):
        if not btn.isVisible() or btn.width() <= 0:
            continue
        pw = btn.parentWidget()
        if pw is None or pw.width() <= 0:
            continue
        bg = btn.geometry()
        assert bg.left() >= -1 and bg.right() <= pw.width() + 2, f"Button clipped on {label}: {btn.text()!r}"


def check_group4_host_shell_and_settings_ui(stand: Path) -> dict:
    app = QApplication.instance() or QApplication([])
    assets = Assets(stand / "assets")
    trace = skynet_voice.get_voice_trace()
    trace.clear()

    with _isolated_lab() as td_path:
        opts = dict(DEFAULTS, voice="edge", spoken=False, spoken_mode="off", gain=85, speed=100)
        host = Host(
            "d0925-g4",
            create=True,
            clock=lambda: 1_700_000_000,
            platform=Windows(assets, Understanding(), opts),
            policy="ergonomic",
        )
        prof_dir = host.profile.path
        desk = Desktop(Console(host), smoke=True)
        desk.poller.stop()
        sim_ed = _SimEditorBuffer(initial_text="Заголовок: ")
        ext_hwnd = 0x88101
        ext_pid = os.getpid() + 555
        ext_key = (ext_hwnd, 11, ext_pid, 77777, "Notepad")
        ext_target = [ext_hwnd, ext_pid, 77777, "Notepad", "notepad.exe"]

        try:
            with _forbid_modals():
                shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
                shell.activate(page="settings")
                sp = shell.settings_page
                _pump(app, 6)

                # 4.1 SettingsPage checkbox + stt_engine Zero-Vosk tooltip + F06 draft isolation + round-trip
                chk_live = sp._controls.get("live_streaming_dictation")
                stt_cb = sp._controls.get("stt_engine")
                assert isinstance(chk_live, QCheckBox), "Missing live_streaming_dictation checkbox"
                assert isinstance(stt_cb, QComboBox), "Missing stt_engine combobox"
                assert "Zero-Vosk" in stt_cb.toolTip(), stt_cb.toolTip()
                assert chk_live.isChecked() is True
                assert desk.speech._live_streaming_dictation is True
                assert DEFAULT_VOICE_PREFS["live_streaming_dictation"] is True

                # F06 isolation: unchecking marks dirty WITHOUT mutating Speech or voice_prefs.json until Save!
                chk_live.setChecked(False)
                _pump(app, 3)
                assert sp.dirty_badge.isVisible(), "Toggling live_streaming_dictation must show dirty_badge"
                assert desk.speech._live_streaming_dictation is True, "F06 violation: Speech mutated before Save!"
                assert load_voice_prefs(prof_dir)["live_streaming_dictation"] is True

                # Reset restores checked=True cleanly
                sp.reset_unsaved_changes()
                _pump(app, 3)
                assert chk_live.isChecked() is True and not sp.dirty_badge.isVisible()

                # Save False -> reload -> verify False -> Save True -> verify True
                chk_live.setChecked(False)
                _pump(app, 2)
                sp.save_settings()
                _pump(app, 4)
                assert load_voice_prefs(prof_dir)["live_streaming_dictation"] is False
                assert desk.speech._live_streaming_dictation is False

                chk_live.setChecked(True)
                _pump(app, 2)
                sp.save_settings()
                _pump(app, 4)
                assert load_voice_prefs(prof_dir)["live_streaming_dictation"] is True
                assert desk.speech._live_streaming_dictation is True

                # Preserving live_streaming_dictation when save_voice_prefs called without that kwarg
                save_voice_prefs(prof_dir, engine="skynet_local", acoustics="dry_cinema", reply_pace="auto")
                assert load_voice_prefs(prof_dir)["live_streaming_dictation"] is True

                # Zero clipping at 920x640 and 680x560
                for w_sz, h_sz in ((920, 640), (680, 560)):
                    shell.expanded.resize(w_sz, h_sz)
                    shell.expanded.show()
                    _pump(app, 8)
                    _assert_zero_clipping_settings(shell, sp, f"SettingsPage@{w_sz}x{h_sz}")

                # 4.2 Full Host-authorized live dictation cycle in ProductionDesktopShell
                with (
                    patch.object(skynet_native, "resolve_external_input_target", return_value=(ext_key, ext_target, False)),
                    patch.object(skynet_native, "_ensure_external_focus", return_value=True),
                    patch.object(skynet_native, "send_unicode_text", side_effect=sim_ed.send_unicode),
                    patch.object(skynet_native, "send_backspaces_fast", side_effect=sim_ed.send_backspaces),
                    patch.object(skynet_native, "send_virtual_key", side_effect=sim_ed.send_vk),
                    patch.object(skynet_win32, "same", return_value=True),
                    patch.object(skynet_win32, "_focus_key", return_value=ext_key),
                    patch.object(skynet_win32, "foreground", return_value=ext_key),
                    patch.object(skynet_win32, "title", return_value="Блокнот"),
                    patch.object(skynet_win32.u, "IsWindowVisible", return_value=1),
                ):
                    # Turn ON free dictation
                    shell.submit_command("включи режим диктовки")
                    _pump(app, 4)
                    assert host.dictating() is True and desk.port.dictation == ("ergonomic_free",)

                    # Open voice listen ticket (as Desktop.audio("listen", ...) does)
                    w_live = desk.client.voice.open(wake=False)
                    desk.ticket = w_live.id
                    desk.stop_event = skynet_sound.AudioRun("listen", False)
                    events_before = host.profile.db.execute("SELECT COUNT(*) FROM events").fetchone()[0]

                    # Publish live streaming partial tick 1 -> poll_voice() applies via Host without spamming SQLite events
                    desk.speech._live_dictation_utt_seq = 1
                    desk.speech._publish_live_dictation_partial(1, 1, "Привет.", 64.0)
                    shell.poll_voice(force=False)
                    assert sim_ed.text == "Заголовок: Привет.", sim_ed.text
                    assert "Живая диктовка: «Привет.…»" == shell.state.last_result_text
                    assert host.profile.db.execute("SELECT COUNT(*) FROM events").fetchone()[0] == events_before

                    # Tick 2: Whisper replaces "." with ", Сергей" via Smart LCP Backspace + Diff Patch
                    desk.speech._publish_live_dictation_partial(1, 2, "Привет, Сергей", 68.0)
                    shell.poll_voice(force=False)
                    assert sim_ed.text == "Заголовок: Привет, Сергей", sim_ed.text
                    assert sim_ed.backspaces_total == 1, sim_ed.backspaces_total

                    # Finalize utterance through Host.submit (review_field APPEND_DRAFT): ZERO double typing!
                    r_fin = desk.client.voice.receive(w_live.id, "Привет, Сергей, как дела?", final=True)
                    assert r_fin and "review" in r_fin
                    shell.handle_voice_result(r_fin, raw_result="Привет, Сергей, как дела?")
                    _pump(app, 4)
                    assert sim_ed.text == "Заголовок: Привет, Сергей, как дела?", (
                        f"Duplicate or mismatched text after final APPEND_DRAFT: {sim_ed.text!r}"
                    )
                    assert host.profile.db.execute("SELECT COUNT(*) FROM events").fetchone()[0] == events_before + 1
                    assert any("[ДИКТОВКА · ПОТОК]" in ln for ln in trace.tail(20)), trace.tail(20)

                    # Simulate false live prefix before DICTATION_MODE_OFF -> rolled back completely!
                    w_off = desk.client.voice.open(wake=False)
                    desk.ticket = w_off.id
                    desk.stop_event = skynet_sound.AudioRun("listen", False)
                    desk.speech._live_dictation_utt_seq = 2
                    desk.speech._publish_live_dictation_partial(2, 1, "заведи", 55.0)
                    shell.poll_voice(force=False)
                    assert sim_ed.text == "Заголовок: Привет, Сергей, как дела? Заведи", sim_ed.text

                    r_off = desk.client.voice.receive(w_off.id, "Заверши диктовку.", final=True)
                    assert r_off and "review" in r_off
                    shell.handle_voice_result(r_off, raw_result="Заверши диктовку.")
                    _pump(app, 4)
                    assert host.dictating() is False
                    assert sim_ed.text == "Заголовок: Привет, Сергей, как дела?", (
                        f"False prefix before DICTATION_MODE_OFF was not cleanly rolled back: {sim_ed.text!r}"
                    )

                    # Also verify stop_audio rollback & PTT cancel rollback during active dictation
                    shell.submit_command("включи режим диктовки")
                    _pump(app, 3)
                    w_sa = desk.client.voice.open(wake=False)
                    desk.ticket = w_sa.id
                    desk.stop_event = skynet_sound.AudioRun("listen", False)
                    desk.speech._live_dictation_utt_seq = 3
                    desk.speech._publish_live_dictation_partial(3, 1, "черновик", 50.0)
                    shell.poll_voice(force=False)
                    assert sim_ed.text.endswith("черновик")
                    desk.stop_audio()
                    assert sim_ed.text == "Заголовок: Привет, Сергей, как дела?", (
                        f"stop_audio did not roll back live preview: {sim_ed.text!r}"
                    )

                    # PTT cancel rollback when active listen worker is running during dictation
                    w_ptt = desk.client.voice.open(wake=False)
                    desk.ticket = w_ptt.id
                    desk.worker = object()
                    desk.stop_event = skynet_sound.AudioRun("listen", False)
                    desk.speech._live_dictation_utt_seq = 4
                    desk.speech._publish_live_dictation_partial(4, 1, "проба", 48.0)
                    shell.poll_voice(force=False)
                    assert sim_ed.text.endswith("проба")
                    shell.trigger_push_to_talk()
                    desk.worker = None
                    assert sim_ed.text == "Заголовок: Привет, Сергей, как дела?", (
                        f"PTT cancel did not roll back live preview: {sim_ed.text!r}"
                    )

                    # Live _DictationLiveStreamer inside Speech._utterance_zero_vosk(dictation=True):
                    # beam_size=1 intermediate partial tick -> poll_live_dictation_partial -> beam_size=2 final
                    import vosk as vosk_mod

                    class _TrapKaldiStream:
                        __module__ = "vosk"

                        def __init__(self, *_a, **_kw):
                            raise AssertionError("KaldiRecognizer must not run in Zero-Vosk dictation!")

                    beam_log: list[int] = []
                    partial_published = threading.Event()

                    class _StreamingSttStub:
                        def available(self) -> bool:
                            return True

                        def is_active(self) -> bool:
                            return True

                        def transcribe_dictation_pcm16(self, pcm_bytes: bytes, *, beam_size: int = 2, cancel=None, **_kw):
                            beam_log.append(int(beam_size))
                            if beam_size == 1:
                                partial_published.set()
                                return SttResult("Привет, мир", "whisper_gpu", 55.0, len(pcm_bytes) / 32000.0)
                            return SttResult("Привет, мир!", "whisper_gpu", 82.0, len(pcm_bytes) / 32000.0)

                    sp_stream = skynet_sound.Speech(assets)
                    sp_stream.set_local_stt_mode("auto_hybrid")
                    sp_stream.set_live_streaming_dictation(True)
                    sp_stream._local_stt = _StreamingSttStub()

                    def _paced_dictation_stream():
                        s_blk = _tone_pcm16(0.05, -18.0)
                        q_blk = _tone_pcm16(0.05, -70.0)
                        # 12 speech blocks (triggers streamer at block 9 -> micro-pause at 3 sil blocks -> 11 sil end)
                        for idx_b in range(12):
                            yield s_blk
                            if idx_b == 9:
                                partial_published.wait(timeout=1.0)
                                time.sleep(0.03)
                        for _ in range(11):
                            yield q_blk

                    polled_partials: list[tuple] = []
                    orig_pub = sp_stream._publish_live_dictation_partial

                    def _spy_pub(u_seq, t_seq, txt, dec_ms):
                        orig_pub(u_seq, t_seq, txt, dec_ms)
                        polled_partials.append((u_seq, t_seq, txt, dec_ms))

                    sp_stream._publish_live_dictation_partial = _spy_pub
                    with patch.object(vosk_mod, "KaldiRecognizer", _TrapKaldiStream):
                        fin_stream_txt = sp_stream.utterance(
                            _paced_dictation_stream(),
                            _NoCancel(),
                            choices=False,
                            max_seconds=18,
                            ergonomic=True,
                            dictation=True,
                        )
                    assert fin_stream_txt == "Привет, мир!", fin_stream_txt
                    assert 1 in beam_log and beam_log[-1] == 2, f"Expected beam_size=1 partial + beam_size=2 final, got {beam_log}"
                    assert polled_partials and polled_partials[0][2] == "Привет,", polled_partials

                    # Stage A.1: Voice.open() uses 28 s span during ergonomic dictation (vs 22 s outside dictation)
                    w_dict_span = desk.client.voice.open(wake=False)
                    assert w_dict_span.expires - host.ready() == 28, w_dict_span.expires - host.ready()

                    # Stage A.1: Speech.hear() passes full 18 s listen_sec to blocks() during ergonomic dictation
                    captured_blocks_args: list[tuple] = []

                    def _spy_blocks(seconds, cancel, dev, *, extend=False, max_seconds=9):
                        captured_blocks_args.append((seconds, extend, max_seconds))
                        return (_ for _ in ())

                    sp_hear = skynet_sound.Speech(assets)
                    sp_hear.set_local_stt_mode("auto_hybrid")
                    sp_hear.set_dictation_active_provider(lambda: True)
                    sp_hear._local_stt = _StreamingSttStub()
                    with (
                        patch.object(skynet_sound, "input_binding", return_value=(0, "TestMic")),
                        patch.object(skynet_sound, "blocks", side_effect=_spy_blocks),
                        patch.object(vosk_mod, "KaldiRecognizer", _TrapKaldiStream),
                    ):
                        sp_hear.hear(
                            dict(opts, model="small", device=0, seconds=4, ergonomic_chain=True),
                            _NoCancel(),
                            choices=False,
                        )
                    assert captured_blocks_args == [(18, True, 18)], captured_blocks_args

                    # Stage A.1: _poll_live_dictation_stream resets status on ROLLED_BACK empty partial
                    w_rb = desk.client.voice.open(wake=False)
                    desk.ticket = w_rb.id
                    desk.stop_event = skynet_sound.AudioRun("listen", False)
                    desk.speech._live_dictation_utt_seq = 5
                    desk.speech._publish_live_dictation_partial(5, 1, "заведи", 42.0)
                    assert shell._poll_live_dictation_stream() is True
                    assert sim_ed.text.endswith("заведи")
                    desk.speech._publish_live_dictation_partial(5, 2, "", 40.0)
                    assert shell._poll_live_dictation_stream() is True
                    assert shell.state.last_result_text == "Живая диктовка: ожидание речи…", shell.state.last_result_text
                    assert sim_ed.text == "Заголовок: Привет, Сергей, как дела?", sim_ed.text

                    # Stage A.1: Dictation stream hitting EOF after live ticks WITHOUT 11 trailing silent blocks
                    # -> vad.flush() finalizes beam=2 text and rollback_stream_field does NOT erase dictated text;
                    # meanwhile command_window (dictation=False) on same EOF without silence MUST return "" (A2 safety)!
                    beam_eof_log: list[int] = []
                    eof_partial_done = threading.Event()

                    class _EofFlushSttStub:
                        def available(self) -> bool:
                            return True

                        def is_active(self) -> bool:
                            return True

                        def transcribe_dictation_pcm16(self, pcm_bytes: bytes, *, beam_size: int = 2, cancel=None, **_kw):
                            beam_eof_log.append(int(beam_size))
                            if beam_size == 1:
                                eof_partial_done.set()
                                return SttResult("Строка на границе окна", "whisper_gpu", 48.0, len(pcm_bytes) / 32000.0)
                            return SttResult("Строка на границе окна.", "whisper_gpu", 76.0, len(pcm_bytes) / 32000.0)

                        def transcribe_pcm16(self, pcm_bytes: bytes, *, beam_size: int = 2, cancel=None, **_kw):
                            beam_eof_log.append(int(beam_size))
                            return SttResult("удали корзину", "whisper_gpu", 60.0, len(pcm_bytes) / 32000.0)

                    sp_eof = skynet_sound.Speech(assets)
                    sp_eof.set_local_stt_mode("auto_hybrid")
                    sp_eof.set_live_streaming_dictation(True)
                    sp_eof._local_stt = _EofFlushSttStub()

                    def _eof_no_silence_stream():
                        s_blk = _tone_pcm16(0.05, -18.0)
                        for idx_b in range(12):
                            yield s_blk
                            if idx_b == 9:
                                eof_partial_done.wait(timeout=1.0)
                                time.sleep(0.03)
                        # Stream hits CaptureLimit EOF with 0 trailing silence blocks!

                    eof_partials: list[tuple] = []
                    orig_eof_pub = sp_eof._publish_live_dictation_partial

                    def _spy_eof_pub(u_seq, t_seq, txt, dec_ms):
                        orig_eof_pub(u_seq, t_seq, txt, dec_ms)
                        eof_partials.append((u_seq, t_seq, txt, dec_ms))

                    sp_eof._publish_live_dictation_partial = _spy_eof_pub
                    with patch.object(vosk_mod, "KaldiRecognizer", _TrapKaldiStream):
                        flushed_dict_txt = sp_eof.utterance(
                            _eof_no_silence_stream(),
                            _NoCancel(),
                            choices=False,
                            max_seconds=18,
                            ergonomic=True,
                            dictation=True,
                        )
                        cmd_eof_txt = sp_eof.utterance(
                            (_tone_pcm16(0.05, -18.0) for _ in range(12)),
                            _NoCancel(),
                            choices=False,
                            max_seconds=18,
                            ergonomic=True,
                            dictation=False,
                        )
                    assert flushed_dict_txt == "Строка на границе окна.", flushed_dict_txt
                    assert 1 in beam_eof_log and beam_eof_log[-1] == 2, beam_eof_log
                    assert eof_partials and eof_partials[0][2] == "Строка на границе", eof_partials
                    assert cmd_eof_txt == "", f"A2 violation: truncated command_window flushed on EOF: {cmd_eof_txt!r}"

                    # Deliver partial + flushed final through ProductionDesktopShell -> NO rollback erasure!
                    w_eof = desk.client.voice.open(wake=False)
                    desk.ticket = w_eof.id
                    desk.stop_event = skynet_sound.AudioRun("listen", False)
                    desk.speech._live_dictation_utt_seq = 6
                    desk.speech._publish_live_dictation_partial(6, 1, eof_partials[0][2], 48.0)
                    shell.poll_voice(force=False)
                    assert sim_ed.text == "Заголовок: Привет, Сергей, как дела?Строка на границе", sim_ed.text
                    r_eof = desk.client.voice.receive(w_eof.id, flushed_dict_txt, final=True)
                    assert r_eof and "review" in r_eof
                    shell.handle_voice_result(r_eof, raw_result=flushed_dict_txt)
                    _pump(app, 4)
                    assert sim_ed.text == "Заголовок: Привет, Сергей, как дела?Строка на границе окна.", sim_ed.text

                    shell.submit_command("заверши диктовку")
                    _pump(app, 3)
                    w_norm_span = desk.client.voice.open(wake=False)
                    assert w_norm_span.expires - host.ready() == 22, w_norm_span.expires - host.ready()

                shell.shutdown()
        finally:
            desk.exit()
            host.close()
            _pump(app, 6)
            # R42: 0 subdirectories and 0 voice_prefs files inside foundation-*
            if prof_dir.exists():
                subdirs = [p.name for p in prof_dir.iterdir() if p.is_dir()]
                assert not subdirs, f"R42 violation: subdirs inside foundation-*: {subdirs}"
                assert not (prof_dir / "voice_prefs.json").exists(), "R42 violation: voice_prefs.json inside foundation-*"
                assert voice_prefs_path(prof_dir).is_file()

    return {
        "settings_layouts_checked": ["920x640", "680x560"],
        "final_editor_buffer": sim_ed.text,
        "total_backspaces": sim_ed.backspaces_total,
        "dictation_span_s": 28,
        "dictation_listen_sec": 18,
        "eof_flush_dictation_ok": True,
        "eof_cmd_a2_empty_ok": True,
        "r42_clean": True,
    }


# =============================================================================
# GROUP 5: Release 0.9.25 Hard Invariants
# =============================================================================

def check_group5_release_invariants() -> dict:
    assert lab_release.VERSION in ("0.9.25", "0.9.26", "0.9.27", "0.9.28", "0.9.29", "0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37"), f"Expected VERSION in ('0.9.25'..'0.9.37'), got {lab_release.VERSION}"
    assert any(v in APP_VERSION for v in ("0.9.25", "0.9.26", "0.9.27", "0.9.28", "0.9.29", "0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37")), f"Expected 0.9.25..0.9.37 in APP_VERSION, got {APP_VERSION}"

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

    # Verify ZERO imports of numpy or onnxruntime inside src/skynet/*
    forbidden_imports: list[str] = []
    for py_file in (ROOT / "src" / "skynet").rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".", 1)[0]
                    if top in ("numpy", "onnxruntime"):
                        forbidden_imports.append(f"{py_file.relative_to(ROOT).as_posix()}:{node.lineno}:{alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".", 1)[0]
                if top in ("numpy", "onnxruntime"):
                    forbidden_imports.append(f"{py_file.relative_to(ROOT).as_posix()}:{node.lineno}:{node.module}")
    assert not forbidden_imports, f"Forbidden numpy/onnxruntime imports in src/skynet/*: {forbidden_imports}"

    # Verify sv.py models (7 manifests intact)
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
    assert "verified 7 local manifests" in models_proc.stdout, f"Expected 7 verified manifests:\n{models_proc.stdout}"
    manifest_count = 7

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
        "forbidden_ml_imports": 0,
        "model_manifests": manifest_count,
        "windows_skills": len(Windows.skills),
        "total_skills": len(all_skills),
        "crlf_count": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.25 Lab Stage A verification suite")
    parser.add_argument("--stand", type=Path, default=Path(r"D:\SkynetVS-Lab\B16-afe96736"))
    args = parser.parse_args()

    results = {
        "group1_zero_vosk_and_lazy_memory": check_group1_zero_vosk_and_lazy_memory(args.stand),
        "group2_vad_silero_hallucinations_midstream": check_group2_vad_silero_hallucinations_and_midstream(args.stand),
        "group3_streaming_stabilizer_and_lcp": check_group3_streaming_stabilizer_and_lcp(),
        "group4_host_shell_and_settings_ui": check_group4_host_shell_and_settings_ui(args.stand),
        "group5_release_invariants": check_group5_release_invariants(),
    }
    print(json.dumps({"ok": True, "version": lab_release.VERSION, "results": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
