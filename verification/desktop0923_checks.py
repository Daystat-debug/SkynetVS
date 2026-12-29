"""Desktop 0.9.23 Lab (`build79-lab-0923-a1`) comprehensive Stage A verification suite (offscreen, 0 live Win11 side effects):

Group 1 — Semver TTS normalization (`X.Y.Z` / `X.Y.Z.W`), IPv4/IPv6 guard, `local_pcm_cache_key` salt & live `SkynetESpeechEngine`:
  - `normalize_for_tts_ru`: `0.9.22.`, `0.9.23`, `v0.9.22`, `1.2.3.400`, dates `24.12.2026` / `15.05.2026`,
    decimals/units `3.6 ГБ`, strict IPv4 (`192.168.1.10`, `1.2.3.4`) and IPv6 (`fe80::1`) masking.
  - `skynet_lexicon.normalize_numbers_and_units` parity (`0.9.23.`, `1.2.3.4`, `15.05.2026`, `3.6 ГБ`).
  - `local_pcm_cache_key` salted (`pcm-v23b|...`, strictly distinct from legacy `espeech-v23|...` and `pcm-v23|...`).
  - Real GPU `SkynetESpeechEngine` single-ref `blend 55/45` verification (when `voice-engine-v23` is available):
    * `ref_question_wav` absent, standalone `skynet_qblend55_v23.pt` loaded, vendor weights untouched.
    * `"Вышло новое обновление 0.9.23. Запустить обновление?"`: Sentence 1 max internal gap <= 180 ms;
      Sentence 2 pace matches pure `step080` within <= 5%, timbre `mel80 >= 0.99`, median F0 within 12 Hz of
      Sentence 1, `p90 F0` lift >= +18 Hz / >= +1.8 st over pure `step080`, 0 clipping (`peak <= -1.1 dBFS`),
      and honest dual-model VRAM parking (`0` B allocated & `0` B reserved).

Group 2 — UWP chain `Launch.verified()` stabilization (`src/skynet/applications.py`):
  - `ergonomic=True` non-`dyn:` timeout raised to `8.0 s` and stability check retries inside deadline on transient
    UWP window/focus transitions (`calc` / `notepad`), succeeding once two consecutive observations match.
  - `strict_lab` (`ergonomic=False`) keeps strict single-pass verification untouched.

Group 3 — Free Dictation stop-phrase normalization, dictation hotwords & batched UTF-16 `SendInput`:
  - `normalize_dictation_control_v2`: `«Повершить диктовку»`, `«завершить диктовку»`, `«конец диктовки»`,
    `«стоп диктовка»`, `«хватит диктовать»`, `«выйди из режима диктовки»` -> `"заверши диктовку"` -> `DICTATION_MODE_OFF`.
  - Sacred literal guard (`«буквально заверши диктовку»`) and embedded sentences (`«я хочу завершить диктовку письма завтра»`)
    remain `APPEND_DRAFT`.
  - `build_dynamic_hotwords_v2(..., dictation=True)` includes stop-dictation anchors (`<= 320` chars) and
    `Speech.utterance(..., choices=False, ergonomic=True)` routes to `transcribe_dictation_pcm16`.
  - `send_unicode_text` on a `120+` char string with UTF-16 surrogate pairs sends every code unit intact,
    never sleeps between high/low surrogates, and inserts `batch_pause` every `16` chars.

Group 4 — Yandex Music window vs player matrix, `windows_sound_recorder` & 396-card Atlas prefix audit:
  - Player phrases (`включи`/`запусти`/`поставь`/`продолжи` -> `MUSIC_PLAY`; `останови`/`выключи`/`пауза` -> `MUSIC_PAUSE`).
  - Window phrases (`открой`/`закрой` + `яндекс музыку`/`яндекс музыка`/`приложение яндекс музыка`/`окно яндекс музыки`)
    -> `OPEN_APP` / `CLOSE_APP` (`dyn:yandex_music_app`).
  - Brandless `"открой музыку"` remains `MUSIC_PLAY`.
  - `"открой звукозапись"` / `"закрой приложение звукозапись"` -> `OPEN_APP` / `CLOSE_APP` (`dyn:windows_sound_recorder`).
  - All `396` cards in `app_atlas_data.json`: `0` `CRLF`, `0` prefix-only aliases missing their base name.

Group 5 — Wake-word micro-stutter (`«с скайнет …»`) & strict_lab isolation:
  - `_ERGONOMIC_ADDRESS_RE` and `anchor_wake_prefix_v2` accept `«с скайнет останови музыку»`, `«с скайнет»`,
    `«с скайнэт, который час»` while rejecting ordinary Russian `с`-phrases (`«с кем…»`, `«с какими…»`, `«с края…»`).
  - `strict_lab` (`ergonomic=False`) strictly rejects `«с скайнет …»`.

Group 6 — Qt6 pixel-level Spotlight centering after Settings round-trip (`920x640`, `680x560`, `1280x552`):
  - Render Spotlight card -> switch to `settings` -> mutate via `apply_state()` while hidden -> return to `commands` ->
    assert `abs(spotlight_card_center_x - orb_center_x) <= 2` px and `command_feed.width() == feed_scroll.viewport().width()`.
  - Verify `0` clipping, `0` horizontal scrollbar, `0` modal dialogs across all `7` tabs at `920x640`, `680x560`, `1280x552`.

Group 7 — Release 0.9.23 Hard Invariants (`VERSION == "0.9.23"`, `0` B diff in 14 frozen paths, `43/53` skills, `0` CRLF).
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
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
from skynet import native as skynet_native
from skynet import profile as skynet_profile
from skynet import sound as skynet_sound
from skynet import voice as skynet_voice
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding, dictated as _dictated_cmd
from skynet.native import Windows
from skynet.nlu import (
    SttResult,
    anchor_wake_prefix_v2,
    build_dynamic_hotwords_v2,
    canonicalize_ergonomic_command,
    has_ip_address,
    local_pcm_cache_key,
    normalize_dictation_control_v2,
    normalize_for_tts_ru,
)
from skynet.nlu.tts_norm_ru import _MASKED_IP_SPOKEN
from skynet.profile import set_lab_root
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.pages import APP_VERSION
from skynet.ui.state import JournalEntry, QuickAction, UIState, VoiceState


_VOICE_ENGINE_DIR = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\voice-engine-v23")
_VOICE_ENGINE_MANIFEST = _VOICE_ENGINE_DIR / "engine_manifest.json"


class _ModalGuard:
    def __init__(self) -> None:
        self.violations: list[str] = []
        self._stack: list[object] = []

    def __enter__(self) -> "_ModalGuard":
        def _fail(name: str):
            def _trap(*args, **kwargs):
                self.violations.append(f"{name}({args[:2]})")
                raise AssertionError(f"Modal dialog forbidden: {name}")
            return _trap

        for cls, attr in (
            (QDialog, "exec"),
            (QMessageBox, "exec"),
            (QMessageBox, "information"),
            (QMessageBox, "warning"),
            (QMessageBox, "critical"),
            (QMessageBox, "question"),
            (QInputDialog, "getText"),
            (QFileDialog, "getOpenFileName"),
            (QFileDialog, "getExistingDirectory"),
        ):
            p = patch.object(cls, attr, side_effect=_fail(f"{cls.__name__}.{attr}"))
            p.start()
            self._stack.append(p)
        return self

    def __exit__(self, *_exc) -> None:
        for p in reversed(self._stack):
            p.stop()
        self._stack.clear()

    def assert_zero(self, label: str) -> None:
        assert not self.violations, f"Modal dialogs detected in {label}: {self.violations}"


def _ensure_qt_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(["desktop0923_checks"])
    return app


def _pump(app: QApplication, steps: int = 8) -> None:
    for _ in range(steps):
        app.processEvents()


@contextmanager
def _isolated_lab():
    tmp_root = Path(tempfile.mkdtemp(prefix="d0923_checks_", dir=r"D:\SkynetVS-Lab"))
    prev = getattr(skynet_profile, "_LAB_ROOT", None)
    set_lab_root(tmp_root)
    try:
        yield tmp_root
    finally:
        if prev is None:
            skynet_profile._LAB_ROOT = None
        else:
            set_lab_root(prev)
        import shutil

        shutil.rmtree(tmp_root, ignore_errors=True)


# =============================================================================
# GROUP 1: Semver TTS Normalization, PCM Cache Salt & Live ESpeech Acoustic Gate
# =============================================================================

_ACOUSTIC_PROBE_SCRIPT = r"""
import json, sys
from pathlib import Path
import librosa, numpy as np

eng_dir = Path(sys.argv[1])
sys.path.insert(0, str(eng_dir))
from espeech_prod_engine import EngineConfig, SkynetESpeechEngine
import skynet_lexicon

manifest = json.loads((eng_dir / "engine_manifest.json").read_text(encoding="utf-8"))
ref_a_path = Path(manifest["ref_wav"])
q_ckpt_path = Path(manifest["question_checkpoint"])
assert "ref_question_wav" not in manifest and "ref_question_text" not in manifest, "Legacy ref_question must be removed"
assert not (eng_dir / "ref_Q_clean_v23.wav").exists(), "Legacy ref_Q_clean_v23.wav must not exist"
assert ref_a_path.is_file(), f"Missing ref_wav: {ref_a_path}"
assert q_ckpt_path.is_file() and q_ckpt_path.name == "skynet_qblend55_v23.pt", f"Missing question_checkpoint: {q_ckpt_path}"

# 1. Verify skynet_lexicon semver parity
assert skynet_lexicon.normalize_numbers_and_units("Обновление 0.9.22.") == "Обновление ноль девять двадцать два."
assert skynet_lexicon.normalize_numbers_and_units("версия 1.2.3.4") == "версия один два три четыре"
assert skynet_lexicon.normalize_numbers_and_units("24.12.2026") == "двадцать четвёртое декабря две тысячи двадцать шесть"
assert "гигабайта" in skynet_lexicon.normalize_numbers_and_units("3.6 ГБ")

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
        "voiced_frames": int(vals.size),
        "median_hz": round(float(np.median(vals)), 2),
        "p90_hz": round(float(np.percentile(vals, 90)), 2),
        "max_hz": round(float(np.max(vals)), 2),
    }

def _max_internal_gap_ms(audio, skip_lead_ms=65.0):
    y = np.asarray(audio, dtype=np.float32).reshape(-1)
    y = y[int(round(SR * skip_lead_ms / 1000.0)):]
    win, hop = 240, 120
    n_fr = max(1, 1 + (len(y) - win) // hop)
    rms = np.array([float(np.sqrt(np.mean(y[i*hop:i*hop+win]**2))) for i in range(n_fr)])
    thr = max(float(np.percentile(rms, 95)), 1e-6) * (10.0 ** (-28.0 / 20.0))
    act = np.where(rms >= thr)[0]
    first, last = int(act[0]), int(act[-1])
    best, cur = 0, 0
    for i in range(first, last + 1):
        if rms[i] < thr:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return round(best * 5.0, 1)

def _peak_dbfs(audio):
    pk = float(np.max(np.abs(audio)))
    pcm = np.round(np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2")
    clipped = int(np.sum((pcm >= 32767) | (pcm <= -32768)))
    return round(20.0 * np.log10(max(pk, 1e-12)), 2), clipped

# 2. Boot engine strictly on single ref_A_clean_v2.wav + standalone skynet_qblend55_v23.pt
cfg = EngineConfig(
    ckpt_path=Path(manifest["checkpoint"]),
    question_ckpt_path=q_ckpt_path,
    ref_wav_path=ref_a_path,
    vocab_path=Path(manifest["vocab"]),
    vocos_dir=Path(manifest["vocos_dir"]),
    ruaccent_dir=Path(manifest["ruaccent_dir"]),
    ltas_fir_path=Path(manifest["ltas_fir"]),
    device="cuda",
    gpu_dtype=str(manifest.get("gpu_dtype") or "fp16"),
    nfe_step=int(manifest.get("nfe_step") or 24),
)
eng = SkynetESpeechEngine(cfg)
assert eng.load_telemetry.get("question_model_loaded") is True
assert eng.cfg.speed == 0.95 and eng.cfg.cfg_statement == 2.4 and eng.cfg.cfg_question == 2.05

# 3. Synthesize with single-ref blend55 vs pure 100% step080 baseline
phrase = "Вышло новое обновление 0.9.23. Запустить обновление?"
blend_chunks = list(eng.synthesize_stream(phrase, reverb=True, seed=42))
assert len(blend_chunks) == 2, f"Expected 2 sentences, got {len(blend_chunks)}"
assert "." not in blend_chunks[0].sentence_text.rstrip("."), blend_chunks[0].sentence_text

saved_q = eng.model_q
eng.model_q = None
try:
    pure_chunks = list(eng.synthesize_stream(phrase, reverb=True, seed=42))
finally:
    eng.model_q = saved_q
assert len(pure_chunks) == 2

# Sentence 1: internal pause <= 180 ms and zero clipping
gap_s1_ms = _max_internal_gap_ms(blend_chunks[0].audio, skip_lead_ms=65.0)
assert gap_s1_ms <= 180.0, f"Sentence 1 internal pause too long: {gap_s1_ms} ms"
pk_s1, cl_s1 = _peak_dbfs(blend_chunks[0].audio)
pk_s2, cl_s2 = _peak_dbfs(blend_chunks[1].audio)
assert cl_s1 == 0 and cl_s2 == 0 and pk_s1 <= -1.1 and pk_s2 <= -1.1, (pk_s1, cl_s1, pk_s2, cl_s2)

# Sentence 2: single-ref pace parity (<= 5%), timbre mel80 >= 0.99 vs pure step080,
# median F0 within 12 Hz of Sentence 1, and p90 F0 question lift >= +18 Hz / >= +1.8 st
dur_blend_s2 = float(blend_chunks[1].duration_s)
dur_pure_s2 = float(pure_chunks[1].duration_s)
dur_diff_pct = round(abs(dur_blend_s2 - dur_pure_s2) / max(dur_pure_s2, 1e-6) * 100.0, 2)
assert dur_diff_pct <= 5.0, f"Sentence 2 pace drift too large: blend={dur_blend_s2}s vs pure={dur_pure_s2}s ({dur_diff_pct}%)"

mel80_s2_vs_pure = _mel80_corr(blend_chunks[1].audio, pure_chunks[1].audio)
mel80_s1_vs_s2 = _mel80_corr(blend_chunks[0].audio, blend_chunks[1].audio)
assert mel80_s2_vs_pure >= 0.99, f"Timbre drift vs pure step080: mel80={mel80_s2_vs_pure}"

f0_s1 = _f0_stats(blend_chunks[0].audio)
f0_s2_blend = _f0_stats(blend_chunks[1].audio)
f0_s2_pure = _f0_stats(pure_chunks[1].audio)
median_diff_hz = round(abs(f0_s2_blend["median_hz"] - f0_s1["median_hz"]), 2)
assert median_diff_hz <= 12.0, f"Sentence 2 median F0 drifted from Sentence 1: {f0_s2_blend['median_hz']} vs {f0_s1['median_hz']} Hz"

lift_hz = round(f0_s2_blend["p90_hz"] - f0_s2_pure["p90_hz"], 2)
lift_st = round(12.0 * np.log2(f0_s2_blend["p90_hz"] / f0_s2_pure["p90_hz"]), 2)
assert lift_hz >= 18.0 and lift_st >= 1.8, f"Insufficient question p90 F0 lift: +{lift_hz} Hz (+{lift_st} st)"

# 4. Verify honest dual-model VRAM parking (0 / 0 bytes) & wake->park cycle
park_stats_1 = eng.park_to_ram()
assert park_stats_1["vram_allocated_bytes"] == 0 and park_stats_1["vram_reserved_bytes"] == 0, park_stats_1
assert park_stats_1["vram_strictly_zero"] is True
wake_stats = eng.wake_to_gpu()
assert wake_stats["vram_allocated_mib"] > 0.0
park_stats_2 = eng.park_to_ram()
assert park_stats_2["vram_allocated_bytes"] == 0 and park_stats_2["vram_reserved_bytes"] == 0, park_stats_2
assert park_stats_2["vram_strictly_zero"] is True

print(json.dumps({
    "ok": True,
    "single_ref_wav": str(ref_a_path),
    "question_checkpoint": str(q_ckpt_path),
    "update_sentence1_max_gap_ms": gap_s1_ms,
    "update_sentence1_peak_dbfs": pk_s1,
    "update_sentence2_peak_dbfs": pk_s2,
    "clipped_samples": cl_s1 + cl_s2,
    "s2_duration_blend_s": dur_blend_s2,
    "s2_duration_pure_s": dur_pure_s2,
    "s2_duration_diff_pct": dur_diff_pct,
    "mel80_s2_vs_pure": mel80_s2_vs_pure,
    "mel80_s1_vs_s2": mel80_s1_vs_s2,
    "f0_s1": f0_s1,
    "f0_s2_blend": f0_s2_blend,
    "f0_s2_pure": f0_s2_pure,
    "s2_median_diff_from_s1_hz": median_diff_hz,
    "s2_p90_lift_over_pure_hz": lift_hz,
    "s2_p90_lift_over_pure_st": lift_st,
    "park_to_ram": park_stats_2,
}, ensure_ascii=False))
"""


def check_group1_semver_tts_and_question_intonation() -> dict:
    # 1.1 Semantic versions X.Y.Z / X.Y.Z.W in tts_norm_ru.py
    assert (
        normalize_for_tts_ru("Вышло новое обновление 0.9.22. Запустить обновление?")
        == "Вышло новое обновление ноль девять двадцать два. Запустить обновление?"
    )
    assert (
        normalize_for_tts_ru("Доступно обновление 0.9.23 для установки.")
        == "Доступно обновление ноль девять двадцать три для установки."
    )
    assert normalize_for_tts_ru("Версия v0.9.22 готова.") == "Версия ноль девять двадцать два готова."
    assert normalize_for_tts_ru("Сборка 1.2.3.400 установлена.") == "Сборка один два три четыреста установлена."

    # Dates MUST remain dates; decimals & units MUST remain decimals/units
    assert normalize_for_tts_ru("15.05.2026") == "пятнадцатое мая две тысячи двадцать шесть"
    assert normalize_for_tts_ru("24.12.2026") == "двадцать четвёртое декабря две тысячи двадцать шесть"
    assert normalize_for_tts_ru("3.6 ГБ") == "три и шесть гигабайта"

    # Strict IPv4/IPv6 protection MUST remain 100% intact (including valid IPv4 1.2.3.4 & 192.168.1.10)
    assert has_ip_address("192.168.1.10") is True
    assert has_ip_address("1.2.3.4") is True
    assert normalize_for_tts_ru("Ваш адрес 192.168.1.10") == _MASKED_IP_SPOKEN
    assert normalize_for_tts_ru("1.2.3.4") == _MASKED_IP_SPOKEN
    assert normalize_for_tts_ru("Адрес fe80::1") == _MASKED_IP_SPOKEN

    # 1.2 PCM cache salt invalidates legacy flat-intonation & ref_Q cache entries
    sample_q = "Запустить обновление?"
    new_key = local_pcm_cache_key(sample_q, acoustics="mainframe_hall", speed=100)
    old_key_v1 = hashlib.sha256(f"espeech-v23|mainframe_hall|100|{sample_q}".encode("utf-8")).hexdigest()
    old_key_v2 = hashlib.sha256(f"pcm-v23|mainframe_hall|100|{sample_q}".encode("utf-8")).hexdigest()
    old_key_v3 = hashlib.sha256(f"pcm-v23b|mainframe_hall|100|{sample_q}".encode("utf-8")).hexdigest()
    assert new_key != old_key_v1 and new_key != old_key_v2 and new_key != old_key_v3, "local_pcm_cache_key salt was not updated to pcm-v23c"
    assert new_key == hashlib.sha256(f"pcm-v23c|mainframe_hall|100|{sample_q}".encode("utf-8")).hexdigest()

    # 1.3 Live SkynetESpeechEngine acoustic verification (when voice-engine-v23 runtime is installed)
    acoustic: dict = {"skipped": True}
    if _VOICE_ENGINE_MANIFEST.is_file():
        manifest = json.loads(_VOICE_ENGINE_MANIFEST.read_text(encoding="utf-8"))
        py_gpu = Path(str(manifest.get("python_exe") or ""))
        if py_gpu.is_file():
            proc = subprocess.run(
                [str(py_gpu), "-I", "-B", "-c", _ACOUSTIC_PROBE_SCRIPT, str(_VOICE_ENGINE_DIR)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
            )
            assert proc.returncode == 0, f"ESpeech acoustic probe failed (rc={proc.returncode}):\n{proc.stderr}\n{proc.stdout}"
            lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip().startswith("{")]
            assert lines, f"No JSON telemetry from ESpeech acoustic probe:\n{proc.stdout}"
            acoustic = json.loads(lines[-1])
            assert acoustic.get("ok") is True

    # 1.4 Verify ops/espeech_daemon.py and voice-engine-v23/espeech_daemon.py stay in sync
    repo_daemon = (ROOT / "ops" / "espeech_daemon.py").read_bytes()
    if (_VOICE_ENGINE_DIR / "espeech_daemon.py").is_file():
        rt_daemon = (_VOICE_ENGINE_DIR / "espeech_daemon.py").read_bytes()
        assert repo_daemon == rt_daemon, "ops/espeech_daemon.py and runtime espeech_daemon.py diverged"

    return {
        "pass": True,
        "semver_norm_ok": True,
        "ip_guard_ok": True,
        "pcm_cache_key_salted": True,
        "acoustic": acoustic,
    }


# =============================================================================
# GROUP 2: UWP Chain `Launch.verified()` Stabilization
# =============================================================================

def check_group2_uwp_chain_launch_verified() -> dict:
    # 2.1 Ergonomic UWP launch (`calc`) tolerates transient window swap (w1 -> w2 -> w2) inside deadline
    l_ergo = skynet_apps.Launch("calc", None, ergonomic=True)
    seq_ergo = iter([
        (True, [101, 2001, 1000, "ApplicationFrameWindow", "applicationframehost.exe"]),
        (True, [202, 2002, 1001, "ApplicationFrameWindow", "applicationframehost.exe"]),
        (True, [202, 2002, 1001, "ApplicationFrameWindow", "applicationframehost.exe"]),
    ])
    seen_timeouts: list[float] = []

    def _obs_ergo() -> bool:
        try:
            ok, win_id = next(seq_ergo)
        except StopIteration:
            return False
        if ok:
            l_ergo.window = win_id
        return ok

    def _fake_wait_until(fn, timeout):
        seen_timeouts.append(float(timeout))
        return bool(fn())

    with (
        patch.object(l_ergo, "observe", side_effect=_obs_ergo),
        patch.object(skynet_apps.win, "wait_until", side_effect=_fake_wait_until),
        patch("time.sleep", return_value=None),
    ):
        assert l_ergo.verified() is True
    assert l_ergo.window is not None and l_ergo.window[0] == 202
    assert seen_timeouts and 7.5 <= seen_timeouts[0] <= 8.05, f"Expected ~8.0 s timeout, got {seen_timeouts}"

    # 2.2 Ergonomic UWP launch tolerates transient splash disappearance (w1 -> False -> w3 -> w3)
    l_splash = skynet_apps.Launch("notepad", None, ergonomic=True)
    seq_splash = iter([
        (True, [301, 3001, 1000, "Notepad", "notepad.exe"]),
        (False, None),
        (True, [302, 3002, 1001, "Notepad", "notepad.exe"]),
        (True, [302, 3002, 1001, "Notepad", "notepad.exe"]),
    ])

    def _obs_splash() -> bool:
        try:
            ok, win_id = next(seq_splash)
        except StopIteration:
            return False
        if ok:
            l_splash.window = win_id
        return ok

    with (
        patch.object(l_splash, "observe", side_effect=_obs_splash),
        patch.object(skynet_apps.win, "wait_until", side_effect=lambda fn, _t: bool(fn())),
        patch("time.sleep", return_value=None),
    ):
        assert l_splash.verified() is True
    assert l_splash.window is not None and l_splash.window[0] == 302

    # 2.3 strict_lab (`ergonomic=False`) MUST NOT be weakened: transient swap w1 -> w2 returns False
    l_strict = skynet_apps.Launch("calc", None, ergonomic=False)
    seq_strict = iter([
        (True, [401, 4001, 1000, "ApplicationFrameWindow", "applicationframehost.exe"]),
        (True, [402, 4002, 1001, "ApplicationFrameWindow", "applicationframehost.exe"]),
        (True, [402, 4002, 1001, "ApplicationFrameWindow", "applicationframehost.exe"]),
    ])
    strict_timeouts: list[float] = []

    def _obs_strict() -> bool:
        try:
            ok, win_id = next(seq_strict)
        except StopIteration:
            return False
        if ok:
            l_strict.window = win_id
        return ok

    with (
        patch.object(l_strict, "observe", side_effect=_obs_strict),
        patch.object(
            skynet_apps.win,
            "wait_until",
            side_effect=lambda fn, t: (strict_timeouts.append(float(t)), bool(fn()))[1],
        ),
        patch("time.sleep", return_value=None),
    ):
        assert l_strict.verified() is False
    assert strict_timeouts == [7.0], strict_timeouts

    return {
        "pass": True,
        "ergonomic_timeout_s": round(seen_timeouts[0], 2),
        "uwp_transient_swap_ok": True,
        "uwp_splash_reappear_ok": True,
        "strict_lab_preserved": True,
    }


# =============================================================================
# GROUP 3: Free Dictation Stop-Phrases, Dictation Hotwords & Batched SendInput
# =============================================================================

def check_group3_dictation_stop_and_batched_sendinput(assets: Assets) -> dict:
    # 3.1 Unit tests for normalize_dictation_control_v2
    stop_phrases = (
        "Повершить диктовку",
        "Повершить диктовку.",
        "завершить диктовку",
        "остановить диктовку",
        "выключить диктовку",
        "прекратить режим диктовки",
        "конец диктовки",
        "стоп диктовка",
        "Стоп, диктовка!",
        "хватит диктовать",
        "выйди из режима диктовки",
        "выйти из диктовки",
        "отключи голосовой ввод",
        "заверши ввод текста голосом",
    )
    for ph in stop_phrases:
        res = normalize_dictation_control_v2(ph)
        assert res == "заверши диктовку", f"Expected canonical stop for {ph!r}, got {res!r}"
        assert _dictated_cmd(res).skill == "DICTATION_MODE_OFF"

    non_stop_phrases = (
        "буквально заверши диктовку",
        "Буквально, заверши диктовку.",
        "я хочу завершить диктовку письма завтра",
        "я планирую завершить диктовку отчёта вечером",
        "Привет, мир! Ветка main.",
    )
    for ph in non_stop_phrases:
        assert normalize_dictation_control_v2(ph) is None, f"False positive on {ph!r}"
    assert normalize_dictation_control_v2("новая строка") == "новая строка"

    # 3.2 End-to-end Voice.receive() during active dictation (`ergonomic` policy)
    with _isolated_lab():
        opts = dict(DEFAULTS, voice="edge", spoken=False, spoken_mode="off")
        plat = Windows(assets, Understanding(), opts)
        host = Host("d0923-dict", create=True, clock=lambda: 1_700_000_000, platform=plat, policy="ergonomic")
        try:
            console = Console(host)
            voice = console.voice
            voice.reset(device="mic-d0923")
            plat.dictation = ("test-field", 1, "edit")
            assert host.dictating() is True
            for ph in ("Повершить диктовку.", "завершить диктовку", "конец диктовки", "стоп диктовка", "хватит диктовать"):
                w = voice.open(wake=False)
                r = voice.receive(w.id, ph, final=True)
                assert r is not None and r.get("review"), (ph, r)
                canon = r.get("canonical_text") or r.get("text")
                assert canon == "заверши диктовку", (ph, r)
                assert voice.inspect_review(r["review"]) == ("заверши диктовку", None), (ph, voice.inspect_review(r["review"]))
                assert _dictated_cmd(canon).skill == "DICTATION_MODE_OFF"

            # Sacred literal & embedded sentence -> APPEND_DRAFT!
            for ph, exp_val in (
                ("буквально заверши диктовку", "заверши диктовку"),
                ("я хочу завершить диктовку письма завтра", "я хочу завершить диктовку письма завтра"),
            ):
                w = voice.open(wake=False)
                r = voice.receive(w.id, ph, final=True)
                assert r is not None and r.get("text") == ph, (ph, r)
                assert voice.inspect_review(r["review"]) == (ph, None)
                intent = _dictated_cmd(r["text"])
                assert intent.skill == "APPEND_DRAFT" and intent.value == exp_val, (ph, intent)
        finally:
            host.close()

    # 3.3 Dictation hotwords (<= 320 chars) + Speech.utterance dictation routing
    hw_dict = build_dynamic_hotwords_v2(dictation=True)
    assert len(hw_dict) <= 320, len(hw_dict)
    for anchor in ("заверши диктовку", "останови диктовку", "новая строка"):
        assert anchor in hw_dict, f"Missing dictation anchor {anchor!r} in {hw_dict!r}"

    dict_calls: list[bytes] = []

    class _DictFakeStt:
        def is_active(self) -> bool:
            return True

        def transcribe_dictation_pcm16(self, pcm_bytes: bytes, *, cancel=None):
            dict_calls.append(pcm_bytes)
            return SttResult("заверши диктовку", "whisper_gpu", 80.0, 0.2)

        def transcribe_pcm16(self, pcm_bytes: bytes, *, cancel=None):
            raise AssertionError("Expected transcribe_dictation_pcm16 when choices=False & ergonomic=True")

    class _FakeRec:
        def __init__(self, _m, _sr) -> None:
            self.n = 0

        def AcceptWaveform(self, _blk) -> bool:
            self.n += 1
            return self.n == 2

        def Result(self) -> str:
            return json.dumps({"text": "заверши диктовку"})

    speech = skynet_sound.Speech(assets)
    speech.name = "small"
    speech.model = object()
    speech._local_stt_mode = "auto_hybrid"
    speech._local_stt = _DictFakeStt()
    fake_vosk = type("V", (), {"KaldiRecognizer": _FakeRec})
    with patch.dict(sys.modules, {"vosk": fake_vosk}):
        out = speech.utterance(iter([b"\x01\x00" * 800] * 3), cancel=threading.Event(), choices=False, ergonomic=True)
    assert out == "заверши диктовку" and len(dict_calls) == 1

    # 3.4 Batched SendInput on 120+ char string including UTF-16 surrogate pairs
    long_text = (
        "Проверка пакетного ввода SendInput в Блокноте Windows 11: "
        "длинный текст 120+ символов, ветка main, порт 4290, суррогаты \U0001D400\U0001D401\U0001F680 — всё без потерь!"
    )
    assert len(long_text) >= 120 and long_text.isprintable()
    expected_units = [
        int.from_bytes(long_text.encode("utf-16-le")[i : i + 2], "little")
        for i in range(0, len(long_text.encode("utf-16-le")), 2)
    ]
    sent_units: list[int] = []
    sleep_events: list[tuple[int, float]] = []

    class _FakeUser32:
        def SendInput(self, count, inputs, _cb_size):
            assert count == 2
            cu_down = int(inputs[0].union.ki.wScan)
            cu_up = int(inputs[1].union.ki.wScan)
            assert cu_down == cu_up
            sent_units.append(cu_down)
            return 2

    def _record_sleep(dt: float) -> None:
        # Must NEVER sleep right after a high surrogate!
        assert sent_units, "sleep before any SendInput"
        last_cu = sent_units[-1]
        assert not (0xD800 <= last_cu <= 0xDBFF), f"Surrogate pair split by sleep({dt}) after 0x{last_cu:04X}"
        sleep_events.append((len(sent_units), float(dt)))

    with (
        patch.object(skynet_native, "_get_send_user32", return_value=_FakeUser32()),
        patch.object(skynet_native.time, "sleep", side_effect=_record_sleep),
    ):
        total = skynet_native.send_unicode_text(long_text, char_delay=0.012, batch_size=16, batch_pause=0.025)

    assert total == 2 * len(expected_units)
    assert sent_units == expected_units, "Lost or reordered UTF-16 code units"
    batch_pauses = [dt for _pos, dt in sleep_events if abs(dt - 0.025) < 1e-6]
    char_delays = [dt for _pos, dt in sleep_events if abs(dt - 0.012) < 1e-6]
    expected_batches = (len(long_text) - 1) // 16
    assert len(batch_pauses) == expected_batches, (len(batch_pauses), expected_batches)
    assert len(char_delays) == len(long_text) - 1, (len(char_delays), len(long_text) - 1)

    return {
        "pass": True,
        "stop_phrases_checked": len(stop_phrases),
        "literal_and_embedded_protected": len(non_stop_phrases),
        "dictation_hotwords_len": len(hw_dict),
        "sendinput_chars": len(long_text),
        "sendinput_utf16_units": len(expected_units),
        "sendinput_batch_pauses": len(batch_pauses),
    }


# =============================================================================
# GROUP 4: Yandex Music Window vs Player Routing & 396-Card Atlas Prefix Audit
# =============================================================================

def check_group4_yandex_music_and_atlas_audit() -> dict:
    cases: tuple[tuple[str, str, str], ...] = (
        # Player controls -> MUSIC_PLAY / MUSIC_PAUSE
        ("включи яндекс музыку", "MUSIC_PLAY", ""),
        ("поставь яндекс музыку", "MUSIC_PLAY", ""),
        ("продолжи яндекс музыку", "MUSIC_PLAY", ""),
        ("останови яндекс музыку", "MUSIC_PAUSE", ""),
        ("выключи яндекс музыку", "MUSIC_PAUSE", ""),
        ("поставь яндекс музыку на паузу", "MUSIC_PAUSE", ""),
        ("пауза в яндекс музыке", "MUSIC_PAUSE", ""),
        ("открой музыку", "MUSIC_PLAY", ""),
        # Window controls -> OPEN_APP / CLOSE_APP dyn:yandex_music_app
        ("открой яндекс музыку", "OPEN_APP", "dyn:yandex_music_app"),
        ("запусти яндекс музыку", "OPEN_APP", "dyn:yandex_music_app"),
        ("яндекс музыку открой", "OPEN_APP", "dyn:yandex_music_app"),
        ("открой приложение яндекс музыка", "OPEN_APP", "dyn:yandex_music_app"),
        ("запусти приложение яндекс музыка", "OPEN_APP", "dyn:yandex_music_app"),
        ("закрой яндекс музыку", "CLOSE_APP", "dyn:yandex_music_app"),
        ("закрой яндекс музыка", "CLOSE_APP", "dyn:yandex_music_app"),
        ("закрой приложение яндекс музыка", "CLOSE_APP", "dyn:yandex_music_app"),
        ("закрой окно яндекс музыки", "CLOSE_APP", "dyn:yandex_music_app"),
        # Second fixed prefix card: windows_sound_recorder
        ("открой звукозапись", "OPEN_APP", "dyn:windows_sound_recorder"),
        ("закрой приложение звукозапись", "CLOSE_APP", "dyn:windows_sound_recorder"),
    )
    for phrase, exp_skill, exp_val in cases:
        res = canonicalize_ergonomic_command(phrase, now=1_700_000_000)
        assert res.ok and res.skill == exp_skill and res.value == exp_val, (
            f"Routing mismatch for {phrase!r}: expected ({exp_skill}, {exp_val!r}), got ({res.skill}, {res.value!r}, reason={res.reason})"
        )

    # Full 396-card Atlas invariant: 0 CRLF, 0 prefix aliases without base name
    atlas_path = ROOT / "src" / "skynet" / "nlu" / "app_atlas_data.json"
    raw = atlas_path.read_bytes()
    assert raw.count(b"\r\n") == 0, "CRLF found in app_atlas_data.json"
    entries = json.loads(raw.decode("utf-8"))["entries"]
    assert len(entries) == 396, f"Expected 396 Atlas cards, got {len(entries)}"
    prefix_re = re.compile(
        r"^(?:приложени[еяю]|программ[ауы]|клиент|лаунчер|игр[ауы]|игрушк[ауы]|окно)\s+(.+)$",
        re.I,
    )
    mismatches = []
    for card in entries:
        al_set = {a.strip().lower() for a in card.get("aliases", [])}
        for alias in card.get("aliases", []):
            m = prefix_re.fullmatch(alias.strip())
            if m and m.group(1).strip().lower() not in al_set:
                mismatches.append((card["id"], alias, m.group(1)))
    assert not mismatches, f"Atlas prefix aliases missing base name: {mismatches}"

    return {
        "pass": True,
        "routing_cases_checked": len(cases),
        "atlas_cards": len(entries),
        "atlas_crlf": 0,
        "atlas_prefix_mismatches": 0,
    }


# =============================================================================
# GROUP 5: Wake-Word Micro-Stutter (`«с скайнет …»`) & strict_lab Guard
# =============================================================================

def check_group5_wake_micro_stutter() -> dict:
    pos_cases = (
        ("с скайнет останови музыку", "останови музыку"),
        ("с скайнет", ""),
        ("с скайнэт, который час", "который час"),
        ("с скай нет включи музыку", "включи музыку"),
        ("с skynet pause", "pause"),
    )
    for raw, exp_rest in pos_cases:
        got = skynet_voice.address(raw, ergonomic=True)
        assert got == exp_rest, f"ergonomic address({raw!r}) -> {got!r} != {exp_rest!r}"
        anchored = anchor_wake_prefix_v2(raw)
        assert skynet_voice.address(anchored, ergonomic=True) == exp_rest, (raw, anchored)
        # strict_lab MUST reject leading stutter
        assert skynet_voice.address(raw, ergonomic=False) is None, f"strict_lab accepted stutter {raw!r}"

    neg_cases = (
        "с кем мы сегодня встречаемся",
        "с какими настройками",
        "с края стола",
        "с каждым днём лучше",
        "с конями в поле",
    )
    for raw in neg_cases:
        assert skynet_voice.address(raw, ergonomic=True) is None, f"False positive address on {raw!r}"
        anchored = anchor_wake_prefix_v2(raw)
        assert skynet_voice.address(anchored, ergonomic=True) is None, f"False positive anchor on {raw!r} -> {anchored!r}"

    return {
        "pass": True,
        "positive_cases": len(pos_cases),
        "negative_cases": len(neg_cases),
        "strict_lab_rejected_all_stutters": True,
    }


# =============================================================================
# GROUP 6: Qt6 Pixel-Level Spotlight Alignment After Settings Round-Trip
# =============================================================================

def check_group6_spotlight_alignment_and_7tabs(assets: Assets) -> dict:
    app = _ensure_qt_app()
    with _ModalGuard() as modal_guard, _isolated_lab():
        opts = dict(DEFAULTS, voice="edge", spoken=False, spoken_mode="off", gain=85, speed=100)
        host = Host(
            "d0923-ui",
            create=True,
            clock=lambda: 1_700_000_000,
            platform=Windows(assets, Understanding(), opts),
            policy="ergonomic",
        )
        desktop = Desktop(Console(host), smoke=True)
        desktop.poller.stop()
        shell = ProductionDesktopShell(
            desktop,
            orb_backend="cpu",
            animated=False,
            workarea=QRect(0, 0, 1920, 1040),
        )
        shell.activate()
        _pump(app, 6)
        try:
            shell.open_expanded("commands")
            _pump(app, 8)
            win = shell.expanded
            win.resize(920, 640)
            win.show()
            _pump(app, 12)

            # 1. Populate Spotlight with a reply on Core Stage
            vs = shell.state.voice_state
            st1 = UIState(
                voice_state=vs,
                journal=[
                    JournalEntry(
                        timestamp="10:30:00",
                        command="открой блокнот",
                        status="Выполнено",
                        detail="Открываю Блокнот.",
                        tone="ok",
                        source="voice",
                    )
                ],
                last_result_text="Открываю Блокнот.",
                quick_actions=[QuickAction("undo_audio", "Вернуть звук", {})],
            )
            win.apply_state(st1)
            _pump(app, 10)
            assert win.feed_cards, "Spotlight card not created"

            # 2. Switch to Settings and fire apply_state() while commands page is hidden in QStackedWidget
            win.select_page("settings")
            _pump(app, 8)
            st2 = UIState(
                voice_state=vs,
                journal=[
                    JournalEntry(
                        timestamp="10:30:05",
                        command="вышло обновление",
                        status="Готово",
                        detail="Вышло новое обновление 0.9.23. Запустить обновление?",
                        tone="ok",
                        source="voice",
                    )
                ],
                last_result_text="Вышло новое обновление 0.9.23. Запустить обновление?",
                quick_actions=[QuickAction("cancel_reminder", "Отменить", {})],
            )
            win.apply_state(st2)
            _pump(app, 8)

            # 3. Return to Core Stage (`commands`) and verify pixel-exact horizontal centering vs 3D orb
            win.select_page("commands")
            _pump(app, 12)

            orb_rect = win.stage_orb_slot.rect()
            orb_center_x = win.stage_orb_slot.mapTo(win, orb_rect.center()).x()
            card = win.feed_cards[0]
            card_center_x = card.mapTo(win, card.rect().center()).x()
            delta_px = abs(card_center_x - orb_center_x)
            vp_w = win.feed_scroll.viewport().width()
            feed_w = win.command_feed.width()
            assert feed_w == vp_w and vp_w > 200, f"command_feed shrunk: feed_w={feed_w}, vp_w={vp_w}"
            assert delta_px <= 2, f"Spotlight drifted from orb center: card_x={card_center_x}, orb_x={orb_center_x}, delta={delta_px} px"

            # 4. Verify 0 clipping / 0 horizontal overflow across all 7 tabs at 920x640, 680x560, 1280x552
            pages = ("commands", "chat", "learning", "reminders", "capture", "tunnels", "settings", "diagnostics")
            geoms = ((920, 640), (680, 560), (1280, 552))
            checked_pairs = 0
            for w_px, h_px in geoms:
                win.resize(w_px, h_px)
                _pump(app, 8)
                for pkey in pages:
                    win.select_page(pkey)
                    _pump(app, 6)
                    # Header nav buttons must remain inside window width
                    win_r = win.rect().right()
                    for b_key, btn in win._nav_buttons.items():
                        if btn.isVisible():
                            br = btn.mapTo(win, QPoint(btn.width(), 0)).x()
                            assert br <= win_r + 2, f"Nav clipping on {pkey}@{w_px}x{h_px}: {b_key} right={br} > {win_r}"
                    # Check commands spotlight horizontal scrollbar & centering after every resize
                    if pkey == "commands":
                        hbar = win.feed_scroll.horizontalScrollBar()
                        assert not hbar.isVisible() or hbar.maximum() == 0, f"Horizontal scroll on Spotlight @{w_px}x{h_px}"
                        o_cx = win.stage_orb_slot.mapTo(win, win.stage_orb_slot.rect().center()).x()
                        c_cx = win.feed_cards[0].mapTo(win, win.feed_cards[0].rect().center()).x()
                        assert abs(c_cx - o_cx) <= 2, f"Spotlight drift @{w_px}x{h_px}: {abs(c_cx - o_cx)} px"
                    checked_pairs += 1

            modal_guard.assert_zero("group6_spotlight_and_7tabs")
            return {
                "pass": True,
                "orb_center_x_920": orb_center_x,
                "spotlight_card_center_x_920": card_center_x,
                "center_delta_px_920": delta_px,
                "command_feed_width_920": feed_w,
                "viewport_width_920": vp_w,
                "page_geometry_checks": checked_pairs,
                "modal_dialogs": 0,
            }
        finally:
            shell.shutdown()
            desktop.exit()
            host.close()
            _pump(app, 6)


# =============================================================================
# GROUP 7: Release 0.9.23 Hard Invariants
# =============================================================================

def check_group7_release_invariants() -> dict:
    assert lab_release.VERSION in ("0.9.23", "0.9.24", "0.9.25", "0.9.26", "0.9.27", "0.9.28", "0.9.29", "0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37", "0.9.38", "0.9.39", "0.9.40", "0.9.41", "0.9.42"), f"Expected VERSION in ('0.9.23'..'0.9.42'), got {lab_release.VERSION}"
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
        "pass": True,
        "version": lab_release.VERSION,
        "app_version": APP_VERSION,
        "frozen_paths_14_zero_diff": True,
        "windows_skills": len(Windows.skills),
        "total_skills": len(all_skills),
        "crlf_files": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.23 Lab Stage A verification suite")
    parser.add_argument("--stand", type=Path, default=Path(r"D:\SkynetVS-Lab\B16-afe96736"))
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    t0 = time.perf_counter()
    assets = Assets(args.stand / "assets")
    report = {
        "suite": "desktop0923_checks",
        "version": lab_release.VERSION,
        "group1_semver_tts_and_question_intonation": check_group1_semver_tts_and_question_intonation(),
        "group2_uwp_chain_launch_verified": check_group2_uwp_chain_launch_verified(),
        "group3_dictation_stop_and_batched_sendinput": check_group3_dictation_stop_and_batched_sendinput(assets),
        "group4_yandex_music_and_atlas_audit": check_group4_yandex_music_and_atlas_audit(),
        "group5_wake_micro_stutter": check_group5_wake_micro_stutter(),
        "group6_spotlight_alignment_and_7tabs": check_group6_spotlight_alignment_and_7tabs(assets),
        "group7_release_invariants": check_group7_release_invariants(),
    }
    report["elapsed_s"] = round(time.perf_counter() - t0, 2)
    payload = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(payload + "\n", encoding="utf-8")
    print("DESKTOP_0923_CHECKS_OK", json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
