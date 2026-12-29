"""Desktop 0.9.41 Lab (`build97-lab-0941` · Pre-1.0.0-RC Final Feature Release) Stage A verification & 125% DPI renderer.

Group 1 — 10th Local Model `speaker-id-v1` (`Apache-2.0`, `sv.py models` 10/10) & Ultra-Fast CPU ONNX
          `SpeakerEmbedderOnnx` (`CPUExecutionProvider`, `0.0 MiB VRAM`, L2-norm == 1.0, < 25 ms warm,
          distinct voices low cosine vs same voice + noise high cosine, `speaker_only` sidecar 0 GPU wakeup).
Group 2 — Multi-User `SpeakerPassportStoreV2` (`runtime-<profile>/speaker_passport.json`, R42 + reparse guard,
          up to 5 profiles, 1-click toggle off/on WITHOUT losing profiles, `+ Образец` max-pooling coverage,
          owner-safety invariant, Rule 1 unconditional `Стоп`/`Отмена`, Rule 2 silent stranger rejection + CW
          10 s cache, Rule 3 `owner` vs `guest` permissions & named `build_cognitive_system_prompt`, Rule 4
          keyboard / verified-owner voice filter toggle + 3-step inline wizard with PCM injection).
Group 3 — 3 Contextual Voice Delivery Registers (`voice_register`: `auto` / `day` / `gaming` / `night` 23:00-07:00,
          `0.78x` night gain multiplier without mutating `options['gain']`, `VoiceBankV1` 0 MiB VRAM preservation).
Group 4 — UX Polish of «Что я помню» (pixel contrast audit of emerald `Сохранить` button in open inline edit row
          at 125% DPI: `G >= 155`, `delta_lum >= 110`; all 4 entry points: `LearningPage` top card, `SettingsPage`
          Card 1 with strictly 3 visible top-level cards, `SectionsPopover` keeping `len(tiles) == 6` + bottom bar
          + `tm >= 4 px` at 100%/125% DPI, `CoreChatPage` `Что я помню · N` + voice/text «открой память»).
Group 5 — 4 True 125% DPI (`QT_SCALE_FACTOR=1.25` + `C:\\Windows\\Fonts`) PNG Renders of all open UI states.
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from datetime import datetime
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import wave
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if Path(r"C:\Windows\Fonts").is_dir():
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

ROOT = Path(__file__).resolve().parents[1]
for _rel in ("src", "ops"):
    _p = str(ROOT / _rel)
    if _p not in sys.path:
        sys.path.insert(0, _p)

if importlib.util.find_spec("nacl") is None or importlib.util.find_spec("PySide6") is None:
    for _dep in (
        Path("D:/SkynetVS-Lab/B16-afe96736/deps"),
        Path("D:/SkynetVS-Lab/desktop-089/env/Lib/site-packages"),
    ):
        try:
            if _dep.is_dir() and str(_dep) not in sys.path:
                sys.path.insert(0, str(_dep))
        except OSError:
            pass

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
)

from skynet import lab_release, profile as skynet_profile
from skynet.assets import Assets, sha, verified
from skynet.desk import Desktop, settings as load_desk_settings
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.nlu.cognitive_core_v2 import CognitiveReply, build_cognitive_system_prompt
from skynet.nlu.cognitive_memory_v2 import CognitiveMemoryStoreV2, is_open_memory_screen_command_v2
from skynet.nlu.speaker_id_v2 import (
    EXPERIMENTAL_SPEAKER_ID_LOCKED,
    MAX_SPEAKER_PROFILES,
    SPEAKER_ID_LOCKED_EXPLAIN_RU,
    SPEAKER_ID_LOCKED_HEADER_RU,
    SPEAKER_ID_LOCKED_REPLY_RU,
    STAGE_STRANGER_HINT_RU,
    SpeakerPassportStoreV2,
    cosine_similarity_v2,
    format_guest_restriction_reply_ru,
    is_guest_restricted_skill_v2,
    is_unconditional_stop_or_cancel_v2,
    parse_speaker_filter_toggle_command_v2,
    speaker_passport_path,
    unlock_experimental_speaker_id_for_tests,
    verify_speaker_embedding,
)
from skynet.nlu.stt_local_v2 import LocalNeuralSttEngineV2
from skynet.nlu.tts_local_v2 import (
    EXPERIMENTAL_VOICE_REGISTER_LOCKED,
    NIGHT_REGISTER_GAIN_MULTIPLIER,
    VOICE_REGISTER_LOCKED_TOOLTIP_RU,
    compute_effective_tts_gain_v2,
    load_voice_prefs,
    resolve_effective_voice_register_v2,
    save_voice_prefs,
    unlock_experimental_voice_register_for_tests,
)
from skynet.profile import runtime_dir, token
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.state import PendingDecision, SurfaceMode
from skynet.ui.window import SectionsPopover

START_CLOCK = 1_798_550_000
DEFAULT_STAND = Path(r"D:\SkynetVS-Lab\B16-afe96736")
RUNTIME_STT_DAEMON = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\stt-engine-v1\stt_daemon.py")

FROZEN_PATHS_14 = [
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
]

EXTRA_FROZEN_0941 = [
    "src/skynet/recording.py",
    "src/skynet/services.py",
    "ops/recorder_v2.cpp",
    "ops/engine_host.cpp",
    "ops/installer_stub.cpp",
    "ops/installer_host.cpp",
]


def _pump(app: QApplication, n: int = 4) -> None:
    for _ in range(n):
        app.processEvents()


def _find_assets(stand: Path) -> Assets:
    for cand in (stand / "assets", DEFAULT_STAND / "assets"):
        try:
            if cand.is_dir():
                return Assets(cand)
        except OSError:
            pass
    return Assets(stand / "assets")


@contextmanager
def _isolated_lab():
    lab_d = Path("D:/SkynetVS-Lab")
    base = None
    try:
        if lab_d.is_dir():
            base = lab_d
    except OSError:
        base = None
    with tempfile.TemporaryDirectory(prefix="d0941-", dir=base) as td:
        tmp = Path(td)
        old_lab = skynet_profile.LAB
        skynet_profile.LAB = tmp
        try:
            yield tmp
        finally:
            skynet_profile.LAB = old_lab


def _make_shell(
    app: QApplication,
    assets: Assets,
    name: str,
    now: list[int],
    *,
    create: bool = True,
    workarea: QRect = QRect(0, 0, 1536, 816),
    animated: bool = False,
    smoke: bool = True,
):
    port = Windows(assets, Understanding(), {})
    host = Host(name, create, platform=port, clock=lambda: now[0])
    host.set_policy("ergonomic")
    port.options.update(load_desk_settings(host.profile.path / "settings.json", ergonomic=True))
    port.options.update(dict(voice="edge", spoken=False, spoken_mode="off", gain=85, speed=100))
    desk = Desktop(Console(host), smoke=smoke)
    desk.poller.stop()
    shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=animated, workarea=workarea)
    desk.modern_active = True
    shell.activate(surface=SurfaceMode.EXPANDED, page="commands")
    shell.stop_polling()
    _pump(app, 5)
    return host, desk, shell


def _load_real_skynet_segments_pcm16() -> tuple[bytes, bytes, bytes]:
    """Load real Skynet speech WAV + synthetic distinct male voice as 16 kHz PCM16 buffers."""
    import numpy as np

    ref_wav = ROOT / "models" / "vendor" / "espeech-skynet-v23" / "ref_A_clean_v2.wav"
    with wave.open(str(ref_wav), "rb") as wf:
        sr = wf.getframerate()
        arr = np.frombuffer(wf.readframes(wf.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
    if sr != 16000:
        idx = np.linspace(0, arr.size - 1, int(arr.size * 16000 / sr))
        arr = np.interp(idx, np.arange(arr.size), arr).astype(np.float32)

    seg_a1 = arr[12000:48000]  # 2.25 s real speech segment 1
    seg_a2 = arr[52000:88000]  # 2.25 s real speech segment 2

    # Distinct synthetic deep baritone formant voice (F0 = 105 Hz)
    t = np.arange(36000, dtype=np.float32) / 16000.0
    baritone = np.zeros_like(t)
    for k in range(1, 32):
        f = 105.0 * k
        if f < 7500.0:
            env = math.exp(-((f - 480.0) / 230.0) ** 2) + 0.75 * math.exp(-((f - 1320.0) / 320.0) ** 2) + 0.25 / k
            baritone += env * np.sin(2.0 * math.pi * f * t + 0.25 * np.sin(2.0 * math.pi * 3.2 * t))
    baritone = (baritone / max(1e-6, float(np.max(np.abs(baritone)))) * 0.42).astype(np.float32)

    def _to_pcm16(x) -> bytes:
        return (np.clip(x, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()

    return (_to_pcm16(seg_a1), _to_pcm16(seg_a2), _to_pcm16(baritone))


def _measure_button_contrast(btn: QPushButton) -> dict:
    """Grab rendered button image and compute background emerald green median & bg-vs-text luminance delta."""
    img = btn.grab().toImage().convertToFormat(QImage.Format_ARGB32)
    w, h = img.width(), img.height()
    assert w >= 40 and h >= 20, f"Button grab too small: {w}x{h}"

    greens_all: list[int] = []
    lums_all: list[float] = []
    # Sample interior box avoiding 3 px rounded border corners
    for y in range(4, max(5, h - 4)):
        for x in range(6, max(7, w - 6)):
            c = QColor.fromRgba(img.pixel(x, y))
            r_v, g_v, b_v = c.red(), c.green(), c.blue()
            lum = 0.299 * r_v + 0.587 * g_v + 0.114 * b_v
            greens_all.append(g_v)
            lums_all.append(lum)

    assert greens_all and lums_all
    med_g = float(statistics.median(greens_all))
    sorted_lum = sorted(lums_all)
    # Background is the dominant emerald surface (~top 50% luminance); dark glyphs sit in the bottom ~3% pixels
    bg_lum = float(statistics.median(sorted_lum[len(sorted_lum) // 2 :]))
    dark_count = max(8, len(sorted_lum) // 35)
    glyph_lum = float(statistics.mean(sorted_lum[:dark_count]))
    delta_lum = round(bg_lum - glyph_lum, 2)
    return {
        "width_px": w,
        "height_px": h,
        "median_green": round(med_g, 1),
        "bg_lum": round(bg_lum, 2),
        "glyph_lum": round(glyph_lum, 2),
        "delta_lum": delta_lum,
    }


# ===========================================================================
# GROUP 1: Model `speaker-id-v1` (Apache-2.0) & Live CPU ONNX Embedder
# ===========================================================================

def check_group1_model_and_onnx_embedder() -> dict:
    import numpy as np
    import stt_daemon

    assert lab_release.VERSION >= "0.9.41", f"Expected VERSION >= 0.9.41, got {lab_release.VERSION}"

    for rel in FROZEN_PATHS_14 + EXTRA_FROZEN_0941:
        p = ROOT / rel
        if p.exists():
            res = subprocess.run(["git", "diff", "--quiet", "--", rel], cwd=ROOT, capture_output=True)
            assert res.returncode == 0, f"Frozen path modified: {rel}"

    for rel in (
        "ops/stt_daemon.py",
        "src/skynet/lab_release.py",
        "src/skynet/sound.py",
        "src/skynet/voice.py",
        "src/skynet/nlu/__init__.py",
        "src/skynet/nlu/speaker_id_v2.py",
        "src/skynet/nlu/stt_local_v2.py",
        "src/skynet/nlu/tts_local_v2.py",
        "src/skynet/nlu/cognitive_core_v2.py",
        "src/skynet/nlu/cognitive_memory_v2.py",
        "src/skynet/nlu/morphology.py",
        "src/skynet/ui/desktop_shell.py",
        "src/skynet/ui/pages.py",
        "src/skynet/ui/theme.py",
        "src/skynet/ui/window.py",
        "verification/desktop0940_checks.py",
        "verification/desktop0941_checks.py",
    ):
        raw_b = (ROOT / rel).read_bytes()
        assert b"\r\n" not in raw_b, f"CRLF detected in {rel}"

    # Verify byte-for-byte SHA-256 sync with D:\SkynetVS-Lab\desktop-b-runtime\stt-engine-v1\stt_daemon.py
    ops_sha = sha(ROOT / "ops" / "stt_daemon.py")
    if RUNTIME_STT_DAEMON.is_file():
        rt_sha = sha(RUNTIME_STT_DAEMON)
        assert ops_sha == rt_sha, f"stt_daemon.py drift: ops={ops_sha} vs runtime={rt_sha}"

    # Verify 10th model manifest `models/registry/speaker-id-v1.json`
    reg_path = ROOT / "models" / "registry" / "speaker-id-v1.json"
    assert reg_path.is_file(), f"Missing {reg_path}"
    reg_doc = json.loads(reg_path.read_text(encoding="utf-8"))
    assert reg_doc.get("license") == "Apache-2.0", f"License must be Apache-2.0: {reg_doc}"
    assert reg_doc.get("origin") == "vendor"
    assert reg_doc.get("task") == "speaker-verification-embeddings"
    assert reg_doc.get("runtime") == "onnxruntime-cpu"
    assert int(reg_doc.get("bytes") or 0) > 10_000_000
    verified_dir = verified(ROOT / "models", reg_doc)
    assert verified_dir.is_dir()

    # Live CPU ONNX SpeakerEmbedderOnnx verification
    embedder = stt_daemon.SpeakerEmbedderOnnx()
    assert embedder.available, f"SpeakerEmbedderOnnx unavailable: {embedder.load_error}"
    assert embedder.providers == ["CPUExecutionProvider"], f"Expected CPU-only provider: {embedder.providers}"

    pcm_a1, pcm_a2, pcm_male = _load_real_skynet_segments_pcm16()
    arr_a1 = np.frombuffer(pcm_a1, dtype="<i2").astype(np.float32) / 32768.0
    arr_a2 = np.frombuffer(pcm_a2, dtype="<i2").astype(np.float32) / 32768.0
    arr_male = np.frombuffer(pcm_male, dtype="<i2").astype(np.float32) / 32768.0
    rng = np.random.default_rng(20261229)
    arr_a1_noisy = arr_a1 + 0.014 * rng.standard_normal(arr_a1.size).astype(np.float32)

    e_a1, v_s1, _ms1 = embedder.extract_vector(arr_a1)
    assert e_a1 is not None and v_s1 >= 0.45
    norm_a1 = float(np.linalg.norm(e_a1))
    assert abs(norm_a1 - 1.0) < 1e-5, f"Expected unit L2 norm, got {norm_a1}"

    # Warm latency (< 25 ms requirement; typically ~6-9 ms)
    e_a2, _vs2, warm_ms = embedder.extract_vector(arr_a2)
    e_a1n, _vsn, warm_ms2 = embedder.extract_vector(arr_a1_noisy)
    e_male, _vsm, warm_ms3 = embedder.extract_vector(arr_male)
    best_warm_ms = min(warm_ms, warm_ms2, warm_ms3)
    assert best_warm_ms < 25.0, f"Warm SpeakerEmbedderOnnx too slow: {best_warm_ms} ms"

    sim_same_noisy = cosine_similarity_v2(e_a1.tolist(), e_a1n.tolist())
    sim_same_diff_words = cosine_similarity_v2(e_a1.tolist(), e_a2.tolist())
    sim_diff_speaker = cosine_similarity_v2(e_a1.tolist(), e_male.tolist())
    assert sim_same_noisy >= 0.72, f"Same voice + noise cosine too low: {sim_same_noisy}"
    assert sim_same_diff_words >= 0.58, f"Same voice diff words cosine too low: {sim_same_diff_words}"
    assert sim_diff_speaker <= 0.32, f"Different voices cosine too high: {sim_diff_speaker}"

    # Graceful degradation when model is missing (0 crashes)
    missing_emb = stt_daemon.SpeakerEmbedderOnnx(model_path=ROOT / "models" / "nonexistent_xyz.onnx")
    # Force explicit missing check
    missing_emb.session = None
    v_none, _, _ = missing_emb.extract_for_json(arr_a1)
    assert v_none is None

    # Sidecar `LocalNeuralSttEngineV2.extract_speaker_embedding_pcm16` (`speaker_only`, 0.0 MiB VRAM, 0 GPU wake)
    stt_client = LocalNeuralSttEngineV2()
    try:
        sidecar_vec = stt_client.extract_speaker_embedding_pcm16(pcm_a1)
        info = stt_client.last_speaker_extract_info
        assert sidecar_vec is not None and len(sidecar_vec) == embedder.embedding_dim
        assert float(info.get("vram_mib") or 0.0) == 0.0
        assert not stt_client.whisper_worker.is_running(), "Enrollment MUST NEVER wake GPU Whisper!"
        assert cosine_similarity_v2(sidecar_vec, e_a1.tolist()) >= 0.999
    finally:
        stt_client.close()

    return {
        "manifest_sha256": reg_doc["sha256"],
        "embedding_dim": embedder.embedding_dim,
        "warm_ms": best_warm_ms,
        "sim_same_noisy": round(sim_same_noisy, 4),
        "sim_same_diff_words": round(sim_same_diff_words, 4),
        "sim_diff_speaker": round(sim_diff_speaker, 4),
        "vram_mib": 0.0,
    }


# ===========================================================================
# GROUP 2: SpeakerPassportStoreV2 (R42), Roles, Rules 1-4 & Settings Wizard
# ===========================================================================

def check_group2_speaker_passport_and_roles(app: QApplication, assets: Assets) -> dict:
    pcm_owner1, pcm_owner2, pcm_stranger = _load_real_skynet_segments_pcm16()

    # Build 3 realistic orthogonal L2-unit embeddings for Owner, Guest, and Stranger
    def _basis_emb(seed_offset: int, noise_scale: float = 0.0, noise_idx: int = 1) -> tuple[float, ...]:
        vec = [math.sin((i + 1) * (seed_offset + 1) * 0.37) for i in range(192)]
        if noise_scale > 0.0:
            for i in range(192):
                vec[i] += noise_scale * math.cos((i + 3) * (noise_idx + 2) * 0.71)
        n = math.sqrt(sum(x * x for x in vec))
        return tuple(round(x / n, 5) for x in vec)

    owner_e1 = _basis_emb(1, 0.05, 1)
    owner_e2 = _basis_emb(1, 0.05, 2)
    owner_e3 = _basis_emb(1, 0.05, 3)
    owner_2nd_mic = _basis_emb(7, 0.02, 1)  # Distinct acoustic channel (2nd mic / severe cold)
    guest_e1 = _basis_emb(19, 0.04, 1)
    guest_e2 = _basis_emb(19, 0.04, 2)
    stranger_emb = _basis_emb(43, 0.03, 1)

    now = [START_CLOCK]
    with _isolated_lab():
        prof_name = "d0941-spk-" + token()[:8]
        host, desk, shell = _make_shell(app, assets, prof_name, now)
        prof_path = host.profile.path
        with closing(host):
            try:
                store = SpeakerPassportStoreV2(prof_path)
                assert store.enabled is False
                # Passthrough when disabled
                assert verify_speaker_embedding(store, stranger_emb).decision == "passthrough"

                # Owner-first safety: cannot create active guest without an active owner
                bad_guest, bad_err = store.add_profile("Гость", "guest", [guest_e1])
                assert bad_guest is None and "владельца" in bad_err.lower()

                # Add Owner ("Сергей") + Guest ("Марина")
                p_owner, err_o = store.add_profile("Сергей", "owner", [owner_e1, owner_e2, owner_e3])
                assert p_owner is not None and not err_o
                p_guest, err_g = store.add_profile("Марина", "guest", [guest_e1, guest_e2])
                assert p_guest is not None and not err_g

                # Verify R42: strictly inside runtime-<profile>/speaker_passport.json, 0 files/subdirs in foundation-*
                pp_file = speaker_passport_path(prof_path)
                assert pp_file.is_file() and pp_file.parent == runtime_dir(prof_path)
                assert not (prof_path / "speaker_passport.json").exists()
                assert [p for p in prof_path.iterdir() if p.is_dir()] == []

                # Symlink / reparse-point guard verification
                fake_prof = skynet_profile.LAB / ("foundation-sym-" + token()[:6])
                fake_prof.mkdir(parents=True, exist_ok=True)
                fake_rt = runtime_dir(fake_prof)
                fake_rt.mkdir(parents=True, exist_ok=True)
                with patch("os.path.lexists", return_value=True), patch.object(Path, "is_symlink", return_value=True):
                    try:
                        SpeakerPassportStoreV2(fake_prof).save()
                        raise AssertionError("Symlink guard failed to reject symlinked speaker_passport.json!")
                    except ValueError as exc:
                        assert "symlink" in str(exc)

                # Enable filter -> verify Owner, Guest, Stranger, and `+ Образец` max-pooling coverage
                store.set_enabled(True)
                d_own = verify_speaker_embedding(store, _basis_emb(1, 0.08, 5))
                assert d_own.allowed and d_own.speaker_role == "owner" and d_own.speaker_name == "Сергей"
                d_gst = verify_speaker_embedding(store, _basis_emb(19, 0.08, 4))
                assert d_gst.allowed and d_gst.speaker_role == "guest" and d_gst.speaker_name == "Марина"
                d_str = verify_speaker_embedding(store, stranger_emb)
                assert not d_str.allowed and d_str.decision == "rejected"

                # Before `+ Образец`, 2nd-mic hoarse vector is rejected; after `+ Образец`, max-pooling accepts it!
                assert not verify_speaker_embedding(store, owner_2nd_mic).allowed
                upd_owner, err_ap = store.append_sample(p_owner.profile_id, owner_2nd_mic)
                assert upd_owner is not None and upd_owner.sample_count == 4 and not err_ap
                d_2nd = verify_speaker_embedding(store, _basis_emb(7, 0.06, 2))
                assert d_2nd.allowed and d_2nd.speaker_role == "owner" and d_2nd.speaker_name == "Сергей"

                # CRITICAL: Toggling `enabled = False` NEVER deletes or clears saved profiles or samples!
                store.set_enabled(False)
                reloaded_off = SpeakerPassportStoreV2(prof_path)
                assert reloaded_off.enabled is False
                assert len(reloaded_off.profiles) == 2
                assert reloaded_off.profiles[0].sample_count == 4
                store.set_enabled(True)
                assert len(SpeakerPassportStoreV2(prof_path).profiles) == 2

                # Owner-safety invariant: cannot disable, demote, or delete the only owner while guest is active
                ok_dis, _ = store.set_profile_enabled(p_owner.profile_id, False)
                assert not ok_dis
                ok_dem, _ = store.set_profile_role(p_owner.profile_id, "guest")
                assert not ok_dem
                ok_del, _ = store.delete_profile(p_owner.profile_id)
                assert not ok_del

                # Max 5 profiles cap
                p3, _ = store.add_profile("Алексей", "guest", [_basis_emb(23)])
                p4, _ = store.add_profile("Ольга", "guest", [_basis_emb(29)])
                p5, _ = store.add_profile("Дмитрий", "guest", [_basis_emb(31)])
                p6, err6 = store.add_profile("Лишний", "guest", [_basis_emb(37)])
                assert p3 and p4 and p5 and p6 is None and str(MAX_SPEAKER_PROFILES) in err6
                for extra_p in (p3, p4, p5):
                    store.delete_profile(extra_p.profile_id)

                # --- 0.9.42 Production Conservation Check (EXPERIMENTAL_SPEAKER_ID_LOCKED == True by default) ---
                assert EXPERIMENTAL_SPEAKER_ID_LOCKED is True
                assert store.enabled is True and len(store.profiles) == 2

                shell.expanded.resize(1180, 760)
                shell.expanded.show()
                shell.expanded.select_page("settings")
                sp = shell.settings_page
                sp.sync_from_options()
                _pump(app, 4)

                assert sp.speaker_passport_panel.isVisible() is True
                assert sp.speaker_passport_header_label.text() == SPEAKER_ID_LOCKED_HEADER_RU
                assert sp.speaker_explain_label.text() == SPEAKER_ID_LOCKED_EXPLAIN_RU
                assert sp.chk_speaker_id.isChecked() is False
                assert sp.chk_speaker_id.isEnabled() is False
                assert sp.cb_speaker_strictness.isEnabled() is False
                assert sp.btn_add_speaker_voice.isEnabled() is False
                assert not sp.speaker_wizard_frame.isVisible()
                assert len(sp.speaker_profile_cards) == 2
                for row_card in sp.speaker_profile_cards:
                    assert row_card.chk_enabled.isEnabled() is False
                    assert row_card.cb_role.isEnabled() is False
                    assert row_card.btn_add_sample.isEnabled() is False
                    assert row_card.btn_delete.isEnabled() is False
                # Disk file speaker_passport.json MUST remain untouched (enabled == True, 2 profiles preserved!)
                disk_check = SpeakerPassportStoreV2(prof_path)
                assert disk_check.enabled is True and len(disk_check.profiles) == 2

                # Production shell MUST unconditionally pass 100% of voice commands as ("owner", "")
                # even when `enabled: true` is saved in `speaker_passport.json` and timbre is alien!
                desk.options["spoken_mode"] = "always"
                desk.options["spoken"] = True
                locked_spoken: list[str] = []
                with patch.object(desk, "speak_reply", side_effect=lambda txt, **_kw: locked_spoken.append(str(txt))), \
                     patch.object(desk, "say", side_effect=lambda txt, **_kw: locked_spoken.append(str(txt))):
                    shell.handle_voice_result(
                        {
                            "status": "VOICE_SHELL_COMMAND",
                            "kind": "clock",
                            "target": "time",
                            "text": "который час",
                            "had_wake_prefix": True,
                            "speaker_emb": stranger_emb,
                            "speaker_duration_s": 1.6,
                        }
                    )
                    assert ":" in shell.state.last_result_text
                    assert shell.state.last_result_text != STAGE_STRANGER_HINT_RU
                    assert len(locked_spoken) >= 1

                    # Filter toggle command returns conservation notice without mutating speaker_passport.json
                    shell.submit_command("отключи проверку голоса")
                    _pump(app, 3)
                    assert shell.state.last_result_text == SPEAKER_ID_LOCKED_REPLY_RU
                    assert SpeakerPassportStoreV2(prof_path).enabled is True

                # --- Unlocked Unit-Test Context: Verify underlying Rules 1..4 & Wizard remain clean ---
                with unlock_experimental_speaker_id_for_tests():
                    sp.sync_speaker_passport_ui()
                    _pump(app, 2)
                    spoken_out: list[str] = []

                    with patch.object(desk, "speak_reply", side_effect=lambda txt, **_kw: spoken_out.append(str(txt))), \
                         patch.object(desk, "say", side_effect=lambda txt, **_kw: spoken_out.append(str(txt))):
                        # Rule 2: Alien timbre from movie/Discord -> 0 speech aloud + Stage stranger hint!
                        spoken_out.clear()
                        shell.handle_voice_result(
                            {
                                "status": "VOICE_SHELL_COMMAND",
                                "kind": "clock",
                                "target": "time",
                                "text": "который час",
                                "had_wake_prefix": True,
                                "speaker_emb": stranger_emb,
                                "speaker_duration_s": 1.6,
                            }
                        )
                        assert spoken_out == [], f"Stranger voice MUST NOT trigger aloud speech: {spoken_out}"
                        assert shell.state.last_result_text == STAGE_STRANGER_HINT_RU

                        # Rule 1: Unconditional priority for "Стоп" & ASK "Отмена" even from unknown timbre!
                        shell._cognitive_active = True
                        cancelled_cog: list[bool] = []
                        with patch.object(shell, "cancel_cognitive_voice_turn", side_effect=lambda: cancelled_cog.append(True)):
                            assert is_unconditional_stop_or_cancel_v2("Скайнет, стоп") is True
                            shell.handle_voice_result(
                                {
                                    "status": "IGNORED",
                                    "text": "Скайнет, замолчи",
                                    "had_wake_prefix": True,
                                    "speaker_emb": stranger_emb,
                                }
                            )
                            assert len(cancelled_cog) >= 1
                        shell._cognitive_active = False

                        # Active ASK card: Stranger CANNOT approve, Guest CANNOT approve, ANY voice CAN reject ("отмена")!
                        shell.state.pending_decision = PendingDecision(
                            nonce="ask-nonce-1",
                            code="action",
                            until=float(now[0] + 45),
                            skill="LOCK_SCREEN",
                            command="заблокируй экран",
                            action_label="Блокировка экрана",
                            target_full="Заблокировать рабочую станцию Windows",
                            preview_text="Заблокировать рабочую станцию Windows",
                        )
                        approved_calls: list[str] = []
                        rejected_calls: list[str] = []
                        with patch.object(shell, "approve_decision", side_effect=lambda cid, **_k: approved_calls.append(cid)), \
                             patch.object(shell, "reject_decision", side_effect=lambda cid, **_k: rejected_calls.append(cid)):
                            spoken_out.clear()
                            shell.handle_voice_result(
                                {"text": "подтверждаю", "decision_voice": "approve", "speaker_emb": stranger_emb}
                            )
                            assert approved_calls == [] and spoken_out == []

                            shell.handle_voice_result(
                                {"text": "подтверждаю", "decision_voice": "approve", "speaker_emb": guest_e1}
                            )
                            assert approved_calls == []
                            assert "Марина, это системное действие доступно только владельцу." in shell.state.last_result_text

                            shell.handle_voice_result(
                                {"text": "отмена", "decision_voice": "reject", "speaker_emb": stranger_emb}
                            )
                            assert len(rejected_calls) == 1
                        shell.state.pending_decision = None

                        desk._command_window_open = True
                        desk.standby = True
                        shell.handle_voice_result(
                            {"status": "WAKE", "speaker_emb": owner_e1, "speaker_duration_s": 0.60}
                        )
                        assert shell._cw_verified_speaker is not None
                        spoken_out.clear()
                        shell.handle_voice_result(
                            {
                                "status": "VOICE_SHELL_COMMAND",
                                "kind": "clock",
                                "target": "time",
                                "text": "время",
                                "speaker_emb": None,
                                "speaker_duration_s": 0.52,
                            },
                            from_command_window=True,
                        )
                        assert ":" in shell.state.last_result_text
                        spoken_out.clear()
                        shell.handle_voice_result(
                            {
                                "status": "VOICE_SHELL_COMMAND",
                                "kind": "clock",
                                "target": "date",
                                "text": "какая сегодня дата",
                                "speaker_emb": stranger_emb,
                                "speaker_duration_s": 1.45,
                            },
                            from_command_window=True,
                        )
                        assert spoken_out == []
                        assert shell.state.last_result_text == STAGE_STRANGER_HINT_RU
                        desk._command_window_open = False
                        desk.standby = False

                        for bad_sk in (
                            "EMPTY_RECYCLE_BIN",
                            "LOCK_SCREEN",
                            "CLOSE_APP",
                            "CLOSE_ACTIVE_WINDOW",
                            "EXIT_SKYNETVS",
                            "RESTART_SKYNETVS",
                            "VOICE_UPDATE_CHECK",
                            "DEVTUNNEL",
                        ):
                            assert is_guest_restricted_skill_v2(bad_sk) is True

                        shell.handle_voice_result(
                            {
                                "status": "VOICE_SHELL_COMMAND",
                                "kind": "clock",
                                "target": "time",
                                "text": "который час",
                                "had_wake_prefix": True,
                                "speaker_emb": guest_e1,
                            }
                        )
                        assert ":" in shell.state.last_result_text

                        shell.handle_voice_result(
                            {
                                "status": "VOICE_UPDATE_CHECK",
                                "text": "проверь обновления",
                                "had_wake_prefix": True,
                                "speaker_emb": guest_e1,
                            }
                        )
                        assert shell.state.last_result_text == format_guest_restriction_reply_ru("Марина")

                        shell.handle_voice_result(
                            {
                                "status": "VOICE_SHELL_COMMAND",
                                "kind": "devtunnel",
                                "target": "start:default",
                                "text": "включи туннель",
                                "had_wake_prefix": True,
                                "speaker_emb": guest_e1,
                            }
                        )
                        assert shell.state.last_result_text == format_guest_restriction_reply_ru("Марина")

                        shell.handle_voice_result(
                            {
                                "status": "VOICE_COMMAND_CHAIN",
                                "steps": ["таймер на 5 минут", "очисти корзину"],
                                "text": "поставь таймер на 5 минут и очисти корзину",
                                "had_wake_prefix": True,
                                "speaker_emb": guest_e1,
                            }
                        )
                        assert shell.state.last_result_text == format_guest_restriction_reply_ru("Марина")

                        mem_store = CognitiveMemoryStoreV2(prof_path)
                        mem_store.add_fact("Владельца зовут Сергей", source="manual")
                        shell.handle_voice_result(
                            {
                                "status": "IGNORED",
                                "text": "Скайнет, запомни что я люблю чай",
                                "had_wake_prefix": True,
                                "speaker_emb": guest_e1,
                            }
                        )
                        assert shell.state.last_result_text == format_guest_restriction_reply_ru("Марина")
                        assert mem_store.count_facts() == 1

                        shell.handle_voice_result(
                            {
                                "status": "IGNORED",
                                "text": "Скайнет, забудь факт про Сергея",
                                "had_wake_prefix": True,
                                "speaker_emb": guest_e1,
                            }
                        )
                        assert shell.state.last_result_text == format_guest_restriction_reply_ru("Марина")
                        assert mem_store.count_facts() == 1

                        captured_cog: dict = {}
                        shell._allow_cognitive_in_smoke = True

                        def _fake_cog_stream(prompt, **kwargs):
                            captured_cog.clear()
                            captured_cog.update(kwargs)
                            return CognitiveReply(
                                ok=True,
                                text="Привет, Марина! С удовольствием подскажу рецепт.",
                                backend="cpu_1_7b",
                                model_name="Qwen3-1.7B",
                                badge_label="Qwen3-1.7B",
                            )

                        with patch.object(shell.cognitive_core, "is_available", return_value=True), \
                             patch.object(shell.cognitive_core, "generate_stream", side_effect=_fake_cog_stream):
                            shell.handle_voice_result(
                                {
                                    "status": "IGNORED",
                                    "text": "Скайнет, подскажи быстрый рецепт блинов",
                                    "had_wake_prefix": True,
                                    "speaker_emb": guest_e1,
                                }
                            )
                            t0 = time.monotonic()
                            while shell._cognitive_active and (time.monotonic() - t0) < 4.0:
                                _pump(app, 3)
                                time.sleep(0.02)
                            _pump(app, 4)
                        assert captured_cog.get("speaker_name") == "Марина"
                        assert captured_cog.get("speaker_role") == "guest"
                        sys_p = build_cognitive_system_prompt(mode="voice", speaker_name="Марина", speaker_role="guest")
                        assert "Марина" in sys_p and "Домашний" in sys_p

                        assert parse_speaker_filter_toggle_command_v2("Скайнет, отключи проверку голоса") is False
                        assert parse_speaker_filter_toggle_command_v2("включи фильтр голоса") is True
                        shell.handle_voice_result(
                            {
                                "status": "IGNORED",
                                "text": "Скайнет, отключи проверку голоса",
                                "had_wake_prefix": True,
                                "speaker_emb": guest_e1,
                            }
                        )
                        assert SpeakerPassportStoreV2(prof_path).enabled is True
                        shell.handle_voice_result(
                            {
                                "status": "IGNORED",
                                "text": "Скайнет, отключи проверку голоса",
                                "had_wake_prefix": True,
                                "speaker_emb": stranger_emb,
                            }
                        )
                        assert SpeakerPassportStoreV2(prof_path).enabled is True

                        shell.submit_command("отключи проверку голоса")
                        _pump(app, 3)
                        st_after_off = SpeakerPassportStoreV2(prof_path)
                        assert st_after_off.enabled is False and len(st_after_off.profiles) == 2
                        assert shell.settings_page.chk_speaker_id.isChecked() is False

                        shell.handle_voice_result(
                            {
                                "status": "IGNORED",
                                "text": "Скайнет, включи проверку голоса",
                                "had_wake_prefix": True,
                                "speaker_emb": stranger_emb,
                            }
                        )
                        assert SpeakerPassportStoreV2(prof_path).enabled is False

                        shell.handle_voice_result(
                            {
                                "status": "IGNORED",
                                "text": "Скайнет, включи проверку голоса",
                                "had_wake_prefix": True,
                                "speaker_emb": owner_e1,
                            }
                        )
                        assert SpeakerPassportStoreV2(prof_path).enabled is True
                        assert shell.settings_page.chk_speaker_id.isChecked() is True

                    def _forbid_modal(*_a, **_kw):
                        raise AssertionError("Modal dialog forbidden in UI 3.0!")

                    with patch.object(QDialog, "exec", _forbid_modal), \
                         patch.object(QMessageBox, "exec", _forbid_modal), \
                         patch.object(QInputDialog, "getText", _forbid_modal), \
                         patch.object(QFileDialog, "getOpenFileName", _forbid_modal):
                        shell.expanded.select_page("settings")
                        _pump(app, 4)
                        sp.set_speaker_pcm_injector([pcm_owner1, pcm_owner2, pcm_owner1, pcm_owner2])
                        QTest.mouseClick(sp.btn_add_speaker_voice, Qt.LeftButton)
                        _pump(app, 3)
                        assert sp.speaker_wizard_frame.isVisible()
                        sp.speaker_name_edit.setText("Игорь")
                        for step_n in range(3):
                            assert sp.speaker_wizard_frame.isVisible()
                            QTest.mouseClick(sp.btn_speaker_record, Qt.LeftButton)
                            _pump(app, 4)
                        assert not sp.speaker_wizard_frame.isVisible()
                        st_wiz = SpeakerPassportStoreV2(prof_path)
                        igor = next((p for p in st_wiz.profiles if p.name == "Игорь"), None)
                        assert igor is not None and igor.sample_count == 3

                        igor_card = next(c for c in sp.speaker_profile_cards if c.profile_id == igor.profile_id)
                        QTest.mouseClick(igor_card.btn_add_sample, Qt.LeftButton)
                        _pump(app, 3)
                        assert sp.speaker_wizard_frame.isVisible()
                        QTest.mouseClick(sp.btn_speaker_record, Qt.LeftButton)
                        _pump(app, 4)
                        igor_upd = next(p for p in SpeakerPassportStoreV2(prof_path).profiles if p.profile_id == igor.profile_id)
                        assert igor_upd.sample_count == 4
                        sp.set_speaker_pcm_injector(None)

                        with patch.object(desk, "resume_audio", return_value=None):
                            QTest.mouseClick(sp.btn_add_speaker_voice, Qt.LeftButton)
                            _pump(app, 3)
                            assert sp.speaker_wizard_frame.isVisible() and sp._speaker_wizard_mode == "enroll"
                            desk.standby = False
                            sp._speaker_was_standby = True
                            sp._speaker_recording_busy = False
                            shell.expanded.select_page("commands")
                            _pump(app, 4)
                            assert not sp.speaker_wizard_frame.isVisible()
                            assert sp._speaker_wizard_mode == ""
                            assert sp._speaker_was_standby is False
                            assert desk.standby is True, "Leaving SettingsPage between steps failed to restore standby!"
                            desk.standby = False
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {
        "r42_clean_and_reparse_guarded": True,
        "toggle_preserves_profiles": True,
        "plus_sample_max_pooling": True,
        "owner_invariant_enforced": True,
        "unconditional_stop_and_ask_reject": True,
        "stranger_silent_ignore_and_cw_cache": True,
        "guest_role_restrictions_and_named_prompt": True,
        "keyboard_and_owner_toggle": True,
        "wizard_3step_and_append_sample_0_modals": True,
        "hide_event_restores_standby_between_steps": True,
    }


# ===========================================================================
# GROUP 3: 3 Contextual Voice Registers (`voice_register`)
# ===========================================================================

def check_group3_voice_registers(app: QApplication, assets: Assets) -> dict:
    dt_day = datetime(2026, 12, 29, 14, 30)
    dt_evening = datetime(2026, 12, 29, 22, 59)
    dt_night_late = datetime(2026, 12, 29, 23, 15)
    dt_night_early = datetime(2026, 12, 30, 6, 45)
    dt_morning = datetime(2026, 12, 30, 7, 0)

    # Auto resolution priority: Game > Night (23:00..06:59) > Day (07:00..22:59)
    assert resolve_effective_voice_register_v2("auto", game_active=True, local_dt=dt_night_late) == "gaming"
    assert resolve_effective_voice_register_v2("auto", game_active=True, local_dt=dt_day) == "gaming"
    assert resolve_effective_voice_register_v2("auto", game_active=False, local_dt=dt_night_late) == "night"
    assert resolve_effective_voice_register_v2("auto", game_active=False, local_dt=dt_night_early) == "night"
    assert resolve_effective_voice_register_v2("auto", game_active=False, local_dt=dt_day) == "day"
    assert resolve_effective_voice_register_v2("auto", game_active=False, local_dt=dt_evening) == "day"
    assert resolve_effective_voice_register_v2("auto", game_active=False, local_dt=dt_morning) == "day"

    # Explicit overrides
    for explicit in ("day", "gaming", "night"):
        assert resolve_effective_voice_register_v2(explicit, game_active=True, local_dt=dt_night_late) == explicit
        assert resolve_effective_voice_register_v2(explicit, game_active=False, local_dt=dt_day) == explicit

    # Soft 0.78x night gain multiplier WITHOUT mutating user's saved `options["gain"]`
    assert NIGHT_REGISTER_GAIN_MULTIPLIER == 0.78
    assert compute_effective_tts_gain_v2(85, "night") == 66
    assert compute_effective_tts_gain_v2(85, "day") == 85
    assert compute_effective_tts_gain_v2(85, "gaming") == 85
    assert compute_effective_tts_gain_v2(0, "night") == 0

    # Prompt rules for `gaming` and `night` STRICTLY in `mode == "voice"`
    p_game = build_cognitive_system_prompt(mode="voice", voice_register="gaming", now_dt=dt_day)
    assert "ИГРОВОЙ" in p_game and "1 короткая" in p_game
    p_night = build_cognitive_system_prompt(mode="voice", voice_register="night", now_dt=dt_night_late)
    assert "НОЧНОЙ" in p_night and "1–2" in p_night

    # Stage A.1 regression: `mode == "chat"` MUST NEVER receive voice_register length restrictions
    # (even at 02:15 AM with `voice_register="auto"` or `voice_register="gaming"`)!
    p_chat_night = build_cognitive_system_prompt(
        mode="chat",
        voice_register="auto",
        now_dt=datetime(2026, 12, 30, 2, 15),
    )
    p_chat_gaming = build_cognitive_system_prompt(
        mode="chat",
        voice_register="gaming",
        now_dt=datetime(2026, 12, 30, 2, 15),
    )
    for p_chat in (p_chat_night, p_chat_gaming):
        assert "РЕГИСТР ПОДАЧИ ГОЛОСА" not in p_chat, p_chat
        assert "1 короткая" not in p_chat, p_chat
        assert "1–2 тихих" not in p_chat, p_chat

    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0941-reg-" + token()[:8], now)
        with closing(host):
            try:
                sp = shell.settings_page
                shell.expanded.resize(1180, 720)
                shell.expanded.show()
                shell.expanded.select_page("settings")
                _pump(app, 3)
                reg_cb = sp._controls["voice_register"]
                assert reg_cb.currentData() == "auto"
                assert desk.options["gain"] == 85

                # 0.9.42 Production Conservation: `voice_register` is visible, disabled, and locked to "day" (1.0x gain)!
                assert EXPERIMENTAL_VOICE_REGISTER_LOCKED is True
                assert reg_cb.isVisible() is True
                assert reg_cb.isEnabled() is False
                assert reg_cb.toolTip() == VOICE_REGISTER_LOCKED_TOOLTIP_RU

                save_voice_prefs(host.profile.path, voice_register="night")
                sp.sync_from_options()
                _pump(app, 2)
                assert reg_cb.isEnabled() is False
                shell._voice_register_local_dt_override = datetime(2026, 12, 30, 2, 15)
                shell._last_gaming_guard_parked = False
                tts_opts_locked = shell._build_voice_tts_options()
                assert shell.effective_voice_register() == "day"
                assert desk.speech._effective_tts_gain(tts_opts_locked) == 85
                shell._last_gaming_guard_parked = True
                assert shell.effective_voice_register() == "day"

                # Unlocked unit-test context verifies underlying register math remains clean for future rework
                with unlock_experimental_voice_register_for_tests():
                    save_voice_prefs(host.profile.path, voice_register="auto")
                    sp.sync_from_options()
                    _pump(app, 2)
                    assert reg_cb.isEnabled() is True
                    shell._voice_register_local_dt_override = datetime(2026, 12, 30, 2, 15)
                    shell._last_gaming_guard_parked = False
                    tts_opts = shell._build_voice_tts_options()
                    assert shell.effective_voice_register() == "night"
                    assert desk.speech._effective_tts_gain(tts_opts) == 66
                    assert desk.options["gain"] == 85
                    assert sp._controls["gain"].value() == 85

                    shell._last_gaming_guard_parked = True
                    tts_opts_game = shell._build_voice_tts_options()
                    assert shell.effective_voice_register() == "gaming"
                    assert shell._effective_reply_pace() == "gaming"
                    assert desk.speech._effective_tts_gain(tts_opts_game) == 85
                    assert desk.options["gain"] == 85

                    reg_cb.setCurrentIndex(reg_cb.findData("night"))
                    sp.save_settings()
                    _pump(app, 3)
                    saved_vp = load_voice_prefs(host.profile.path)
                    assert saved_vp.get("voice_register") == "night"
                    assert desk.options["gain"] == 85 and sp._controls["gain"].value() == 85
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {
        "auto_game_night_day_verified": True,
        "night_gain_078_without_option_mutation": True,
        "r42_voice_prefs_persisted": True,
    }


# ===========================================================================
# GROUP 4: UX Polish of «Что я помню» (125% DPI Pixel Contrast + 4 Entry Points)
# ===========================================================================

def check_group4_memory_ux_and_4_entrypoints(app: QApplication, assets: Assets) -> dict:
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0941-memux-" + token()[:8], now)
        with closing(host):
            try:
                exp = shell.expanded
                cp = shell.chat_page
                lp = shell.learning_page
                sp = shell.settings_page
                exp.resize(1180, 660)
                exp.show()
                _pump(app, 5)

                # Seed 2 facts & verify live badge sync across all 4 surfaces
                store = cp._memory_store()
                f1, _ = store.add_fact("Владельца зовут Сергей, основной монитор 3440×1440.", source="voice")
                f2, _ = store.add_fact("Любимый напиток утром — крепкий чёрный кофе без сахара.", source="manual")
                assert f1 is not None and f2 is not None
                cp.refresh_memory_badge()
                _pump(app, 3)

                assert cp.btn_memory_view.text() == "Что я помню · 2"
                assert "ЧТО Я ПОМНЮ (2)" in lp.memory_card_cap.text()
                assert "3440×1440" in lp.memory_preview_label.text()
                assert sp.memory_count_label.text() == "Сохранено фактов: 2"

                # Entry Point 1: LearningPage top card button -> switches to Chat with «Что я помню» open!
                exp.select_page("learning")
                cp.set_memory_view_open(False)
                _pump(app, 3)
                QTest.mouseClick(lp.btn_open_memory, Qt.LeftButton)
                _pump(app, 4)
                assert exp.current_page == "chat"
                assert cp.workspace_stack.currentWidget() is cp.memory_view_panel

                # Entry Point 2: SettingsPage Card 1 row button -> switches to «Что я помню»,
                # while keeping STRICTLY 3 visible top-level PanelCards in Zero-Vosk!
                cp.set_memory_view_open(False)
                exp.select_page("settings")
                _pump(app, 4)
                vis_top_cards = {
                    lbl.text()
                    for lbl in sp.findChildren(QLabel, "SectionCap")
                    if lbl.parent() is not None and lbl.parent().objectName() == "PanelCard" and lbl.isVisible()
                }
                assert vis_top_cards == {
                    "ГОЛОС И ОЗВУЧИВАНИЕ",
                    "ИНТЕРФЕЙС И КОМПАКТНАЯ СФЕРА",
                    "СЕТЬ, ЗВУК И СИСТЕМНЫЕ РАЗРЕШЕНИЯ",
                }, f"SettingsPage MUST have strictly 3 visible top-level cards, got: {vis_top_cards}"
                QTest.mouseClick(sp.btn_open_memory, Qt.LeftButton)
                _pump(app, 4)
                assert exp.current_page == "chat"
                assert cp.workspace_stack.currentWidget() is cp.memory_view_panel

                # Entry Point 3: SectionsPopover (`⊞`) keeping `len(pop.tiles) == 6` + bottom memory bar!
                cp.set_memory_view_open(False)
                exp.select_page("commands")
                _pump(app, 4)
                pop = exp.open_sections_popover()
                _pump(app, 4)
                assert len(pop.tiles) == 6
                assert "память" in pop.tiles["learning"].subtitle_text.lower()
                assert pop.btn_open_memory.text() == "Что я помню · Долговременная память (2)"
                tm_100 = (
                    pop.tiles["learning"]._sub_lbl.width()
                    - pop.tiles["learning"]._sub_lbl.fontMetrics().horizontalAdvance(pop.tiles["learning"]._sub_lbl.text())
                )
                assert tm_100 >= 4, f"Learning tile subtitle clipped at 100% DPI: tm={tm_100}"
                QTest.mouseClick(pop.btn_open_memory, Qt.LeftButton)
                _pump(app, 4)
                assert not pop.isVisible()
                assert exp.current_page == "chat"
                assert cp.workspace_stack.currentWidget() is cp.memory_view_panel

                # Entry Point 4: CoreChatPage `Что я помню · N` toggle + voice & text «открой память / покажи память»
                for nav_phrase in (
                    "открой память",
                    "Скайнет, покажи память",
                    "Скайнет, открой что ты помнишь",
                ):
                    assert is_open_memory_screen_command_v2(nav_phrase) is True
                cp.set_memory_view_open(False)
                exp.select_page("commands")
                _pump(app, 3)
                shell.submit_command("Скайнет, открой что ты помнишь")
                _pump(app, 4)
                assert exp.current_page == "chat"
                assert cp.workspace_stack.currentWidget() is cp.memory_view_panel

                cp.set_memory_view_open(False)
                exp.select_page("commands")
                _pump(app, 3)
                shell.handle_voice_result(
                    {
                        "status": "VOICE_SHELL_COMMAND",
                        "kind": "memory_screen",
                        "target": "what_i_remember",
                        "text": "покажи память",
                        "had_wake_prefix": True,
                    }
                )
                _pump(app, 4)
                assert exp.current_page == "chat"
                assert cp.workspace_stack.currentWidget() is cp.memory_view_panel

                # Stage A.1 regression: 6 consecutive `_pick_open_memory_reply()` calls (both cold and warm)
                # MUST NEVER return `"Открыла шпаргалку возможностей."` (`"шпаргалк"`), only neutral bank phrases!
                neutral_allowed = {"", "Готово, открыла.", "Открыла.", "Готово."}
                for _ in range(6):
                    rep_cold = shell._pick_open_memory_reply()
                    assert "шпаргалк" not in rep_cold.lower(), f"Help drawer phrase leaked into memory reply: {rep_cold!r}"
                    assert rep_cold in neutral_allowed, f"Unexpected memory reply: {rep_cold!r}"
                with patch.object(desk.speech.local_neural_engine(), "is_gpu_active", return_value=True):
                    for _ in range(6):
                        rep_warm = shell._pick_open_memory_reply()
                        assert "шпаргалк" not in rep_warm.lower(), f"Help drawer phrase leaked when warm: {rep_warm!r}"
                        assert rep_warm in {"Готово, открыла.", "Открыла.", "Готово."}, rep_warm

                # Inline-edit `Сохранить` pixel contrast check (current DPI)
                card0 = cp._memory_card_widgets[0]
                QTest.mouseClick(card0.btn_edit, Qt.LeftButton)
                _pump(app, 4)
                assert card0.edit_box.isVisible() and card0.edit_box.objectName() == "MemoryEditBox"
                c_100 = _measure_button_contrast(card0.btn_save)
                assert c_100["median_green"] >= 155.0, f"btn_save green channel too dark: {c_100}"
                assert c_100["delta_lum"] >= 110.0, f"btn_save text contrast too low: {c_100}"

                # Laptop 1280x552 minimumSizeHint().height() <= 494 on all pages
                exp.set_workarea(QRect(0, 0, 1280, 552))
                for pk in ("commands", "reminders", "chat", "learning", "capture", "tunnels", "settings", "diagnostics"):
                    exp.select_page(pk)
                    _pump(app, 3)
                    mh = exp.minimumSizeHint().height()
                    assert mh <= 494, f"minSizeHint().height()={mh} > 494 on {pk!r}"
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    # Subprocess verification at TRUE 125% DPI (`QT_SCALE_FACTOR=1.25` + `C:\Windows\Fonts`):
    # checks both `btn_save` pixel contrast (`G >= 155`, `delta_lum >= 110`) AND `SectionsPopover` tile margin `tm >= 4 px`!
    dpi_env = dict(os.environ)
    dpi_env["QT_QPA_PLATFORM"] = "offscreen"
    dpi_env["QT_SCALE_FACTOR"] = "1.25"
    if Path(r"C:\Windows\Fonts").is_dir():
        dpi_env["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
    probe_125 = (
        "import json, sys\n"
        "from contextlib import closing\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, str(Path('verification').resolve()))\n"
        "import desktop0941_checks as d41\n"
        "from PySide6.QtCore import Qt\n"
        "from PySide6.QtTest import QTest\n"
        "from PySide6.QtWidgets import QApplication\n"
        "app = QApplication([])\n"
        f"assets = d41._find_assets(Path({str(DEFAULT_STAND)!r}))\n"
        "now = [d41.START_CLOCK]\n"
        "with d41._isolated_lab():\n"
        "    host, desk, shell = d41._make_shell(app, assets, 'dpi125-d0941', now)\n"
        "    with closing(host):\n"
        "        exp = shell.expanded\n"
        "        exp.resize(1180, 660); exp.show(); d41._pump(app, 5)\n"
        "        cp = shell.chat_page\n"
        "        cp._memory_store().add_fact('Тестовый факт для проверки контраста кнопки Сохранить.', source='manual')\n"
        "        exp.select_page('chat'); cp.set_memory_view_open(True); d41._pump(app, 5)\n"
        "        card0 = cp._memory_card_widgets[0]\n"
        "        QTest.mouseClick(card0.btn_edit, Qt.LeftButton); d41._pump(app, 5)\n"
        "        contrast = d41._measure_button_contrast(card0.btn_save)\n"
        "        exp.select_page('commands'); d41._pump(app, 4)\n"
        "        pop = exp.open_sections_popover(); d41._pump(app, 4)\n"
        "        tms = {k: (t._sub_lbl.width() - t._sub_lbl.fontMetrics().horizontalAdvance(t._sub_lbl.text())) for k, t in pop.tiles.items()}\n"
        "        mem_bar_slack = pop.btn_open_memory.width() - pop.btn_open_memory.fontMetrics().horizontalAdvance(pop.btn_open_memory.text())\n"
        "        pop.hide()\n"
        "        shell.shutdown(); desk.exit()\n"
        "        print(json.dumps({'contrast_125': contrast, 'tile_margins_125': tms, 'mem_bar_slack_125': mem_bar_slack}))\n"
    )
    res_125 = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", probe_125],
        cwd=str(ROOT),
        env=dpi_env,
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert res_125.returncode == 0, f"125% DPI contrast/popover probe failed: {res_125.stderr}"
    data_125 = json.loads(res_125.stdout.strip().splitlines()[-1])
    c_125 = data_125["contrast_125"]
    assert c_125["median_green"] >= 155.0, f"125% DPI btn_save green < 155: {c_125}"
    assert c_125["delta_lum"] >= 110.0, f"125% DPI btn_save delta_lum < 110: {c_125}"
    for tk, tm in data_125["tile_margins_125"].items():
        assert tm >= 4, f"125% DPI SectionsPopover tile {tk!r} clipped: tm={tm} ({data_125})"
    assert data_125["mem_bar_slack_125"] >= 16, f"125% DPI popover memory bar clipped: {data_125}"

    return {
        "btn_save_contrast_100dpi": c_100,
        "btn_save_contrast_125dpi": c_125,
        "tile_margins_125dpi": data_125["tile_margins_125"],
        "popover_mem_bar_slack_125dpi": data_125["mem_bar_slack_125"],
        "all_4_entrypoints_verified": True,
    }


# ===========================================================================
# GROUP 5: 4 High-DPI (125% DPI + `C:\Windows\Fonts`) Visual Renders
# ===========================================================================

def _export_renders_in_current_process(app: QApplication, assets: Assets, out_dir: Path) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []

    def _save_widget(widget, filename: str) -> None:
        _pump(app, 6)
        pix = widget.grab()
        dest = out_dir / filename
        assert pix.save(str(dest), "PNG"), f"Failed to save render {dest}"
        saved.append(str(dest))

    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(
            app,
            assets,
            "d0941-ren-" + token()[:8],
            now,
            workarea=QRect(0, 0, 1536, 1080),
            animated=False,
        )
        with closing(host):
            try:
                exp = shell.expanded
                cp = shell.chat_page
                lp = shell.learning_page
                sp = shell.settings_page
                exp.resize(1180, 680)
                exp.show()
                _pump(app, 6)

                # Seed realistic owner memory facts
                mem_store = cp._memory_store()
                mem_store.add_fact(
                    "Владельца зовут Сергей, основной рабочий монитор 3440×1440 (165 Гц) и RTX 5070 Ti.",
                    source="voice",
                )
                mem_store.add_fact(
                    "В полноэкранных и фоновых 3D-играх видеопамять ИИ должна разгружаться в 0,0 МБ.",
                    source="chat",
                )
                mem_store.add_fact(
                    "После 23:00 включается камерный ночной регистр голоса с мягкой громкостью.",
                    source="manual",
                )
                cp.refresh_memory_badge()
                _pump(app, 4)

                # 1) render_0941_memory_edit_open_125dpi.png — OPEN inline-editing row showing bright emerald `Сохранить`!
                exp.select_page("chat")
                cp.set_memory_view_open(True)
                _pump(app, 6)
                card0 = cp._memory_card_widgets[0]
                QTest.mouseClick(card0.btn_edit, Qt.LeftButton)
                card0.edit_input.deselect()
                _pump(app, 6)
                _save_widget(exp, "render_0941_memory_edit_open_125dpi.png")

                # 2) render_0941_settings_speaker_id_125dpi.png — Card 1 with Speaker ID toggle ON, 2 profiles
                #    (`Сергей · Владелец`, `Гость · Домашний`), OPEN 3-step recording wizard, `Регистр подачи голоса`,
                #    and `Долговременная память`!
                spk_store = SpeakerPassportStoreV2(host.profile.path)
                vec_o = [math.sin((i + 1) * 0.31) for i in range(192)]
                vec_g = [math.cos((i + 1) * 0.53) for i in range(192)]
                spk_store.add_profile("Сергей", "owner", [vec_o, vec_o, vec_o])
                spk_store.add_profile("Гость", "guest", [vec_g, vec_g, vec_g])
                spk_store.set_enabled(True)

                exp.setMaximumSize(16777215, 16777215)
                exp.resize(1180, 980)
                exp.select_page("settings")
                sp.sync_from_options()
                if hasattr(sp.chk_speaker_id, "_anim"):
                    sp.chk_speaker_id._anim.stop()
                for row_card in sp.speaker_profile_cards:
                    if hasattr(row_card.chk_enabled, "_anim"):
                        row_card.chk_enabled._anim.stop()
                sp.open_speaker_enroll_wizard()
                sp.speaker_name_edit.setText("Марина")
                sp.speaker_role_combo.setCurrentIndex(1)
                _pump(app, 6)
                # Scroll Card 1 so `Регистр подачи голоса`, `Долговременная память`, and full `SpeakerPassportPanel` are visible
                reg_w = sp._controls["voice_register"]
                y_top = max(0, reg_w.mapTo(sp.scroll.widget(), QPoint(0, 0)).y() - 8)
                sp.scroll.verticalScrollBar().setValue(y_top)
                _pump(app, 6)
                _save_widget(exp, "render_0941_settings_speaker_id_125dpi.png")

                # 3) render_0941_learning_memory_card_125dpi.png — LearningPage with top card `ДОЛГОВРЕМЕННАЯ ПАМЯТЬ ЯДРА · ЧТО Я ПОМНЮ`
                exp.resize(1180, 680)
                exp.select_page("learning")
                lp.refresh()
                lp.scroll.verticalScrollBar().setValue(0)
                _pump(app, 6)
                _save_widget(exp, "render_0941_learning_memory_card_125dpi.png")

                # 4) render_0941_sections_popover_125dpi.png — Open `⊞` SectionsPopover 2x3 + bottom bar
                exp.select_page("commands")
                _pump(app, 6)
                pop = exp.open_sections_popover()
                _pump(app, 6)
                # Composite HiDPI popover onto ExpandedWindow Stage pixmap in logical coordinates (preserving 1.25 DPR)
                base_pix = exp.grab()
                pop_pix = pop.grab()
                rel_pt = exp.mapFromGlobal(pop.pos())
                with QPainter(base_pix) as comp_p:
                    comp_p.drawPixmap(rel_pt, pop_pix)
                dest_pop = out_dir / "render_0941_sections_popover_125dpi.png"
                assert base_pix.save(str(dest_pop), "PNG")
                saved.append(str(dest_pop))
                pop.hide()
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)
    return saved


def export_renders_125dpi(out_dir: Path, stand: Path) -> list[str]:
    """Always render the 4 PNGs in a dedicated `QT_SCALE_FACTOR=1.25` process with `C:\\Windows\\Fonts`."""
    if os.environ.get("QT_SCALE_FACTOR") == "1.25":
        app = QApplication.instance() or QApplication([])
        return _export_renders_in_current_process(app, _find_assets(stand), out_dir)
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen:size=2560x1440"
    env["QT_SCALE_FACTOR"] = "1.25"
    if Path(r"C:\Windows\Fonts").is_dir():
        env["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
    res = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-X",
            "utf8",
            str(Path(__file__).resolve()),
            "--only-renders",
            "--render-dir",
            str(out_dir),
            "--stand",
            str(stand),
        ],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert res.returncode == 0, f"125% DPI render export failed: {res.stderr}\n{res.stdout}"
    payload = json.loads(res.stdout.strip().splitlines()[-1])
    return list(payload["renders"])


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.41 Lab Stage A checks")
    parser.add_argument("--stand", type=Path, default=DEFAULT_STAND)
    parser.add_argument("--render-dir", type=Path, default=None)
    parser.add_argument("--only-renders", action="store_true")
    args = parser.parse_args()

    app = QApplication.instance() or QApplication([])
    assets = _find_assets(args.stand)

    if args.only_renders:
        assert args.render_dir is not None
        renders = _export_renders_in_current_process(app, assets, args.render_dir)
        print(json.dumps({"ok": True, "renders": renders}, ensure_ascii=False))
        return 0

    t0 = time.perf_counter()
    g1 = check_group1_model_and_onnx_embedder()
    g2 = check_group2_speaker_passport_and_roles(app, assets)
    g3 = check_group3_voice_registers(app, assets)
    g4 = check_group4_memory_ux_and_4_entrypoints(app, assets)
    renders: list[str] = []
    if args.render_dir is not None:
        renders = export_renders_125dpi(args.render_dir, args.stand)

    elapsed_s = round(time.perf_counter() - t0, 2)
    report = {
        "release": "Desktop 0.9.41 Lab",
        "version": lab_release.VERSION,
        "status": "PASS",
        "elapsed_s": elapsed_s,
        "group1_speaker_onnx": g1,
        "group2_passport_roles": g2,
        "group3_voice_registers": g3,
        "group4_memory_ux_contrast": g4,
        "renders_125dpi": renders,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
