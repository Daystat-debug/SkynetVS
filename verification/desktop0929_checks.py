"""Desktop 0.9.29 Lab (`build85-lab-0929`) comprehensive Stage A verification suite (offscreen, 0 live Win11 side effects):

Group 1 — 3D Core Voice Wave Toggle (`orb_voice_wave` ON / OFF):
  - GPU (`opengl32.dll`) and CPU (`opengl32sw.dll`) rendering of `Orb` at `Core.SPEAKING`:
    * `orb_voice_wave=False` zeros `uWavePresence` (`uniforms()["WavePresence"] == 0.0`) and disables
      horizontal polyline `layers.wave`, producing measurable equatorial pixel removal on BOTH GPU and CPU;
    * `skynetAmp > 0`, Python `motion.wavePresence > 0.5` (for `constellation` `speak_boost`), ruby core
      glow/heating, and `ExpandedWindow._on_orb_ticked` neural path activity all remain 100% active.
  - `SettingsPage` checkbox live preview + clean rollback on `hideEvent`/leave/`reset_unsaved_changes()`/
    `sync_from_options()`, re-sync on `showEvent()`, R42-clean persistence in `voice_prefs.json`, and
    strict `type(raw) is bool` validation.

Group 2 — Zero-Vosk Clean Settings UI, Smart 0.8.9 Auto-Collapse & Anti-Cheat-Safe `CPU °C`:
  - `SettingsPage` keeps `"ПЕРЕХОД С ВЕРСИИ 0.8.9 И МОДЕЛИ РЕЧИ"` caption and both `model` / `pack_view`
    widgets; hides `Модель Vosk` and `Пакет речи` in `auto_hybrid` / `whisper_gpu` / `parakeet_cpu` while
    showing `zero_vosk_archive_note`, and shows both rows again in `vosk_only`.
  - Auto-collapses `Import089Wizard` to `"Архивных профилей версии 0.8.9 не обнаружено"` when
    `current_plan is None`, keeps it expanded when a real external 0.8.9 profile exists, and preserves
    `"✓ Данные из 0.8.9 перенесены"` when already imported.
  - Synthetic binary Shared Memory parsers (`CoreTemp` °C/°F/TjMax, `MSI Afterburner` MAHM `0x4D41484D`,
    `HWiNFO` HWiS `0x53695748`), live `_PcHardwareSampler` sanity, `CPU` card formatting & tooltips,
    and `100%/125%/150% DPI` zero-clipping audit for `"100%"` + `"5.20 ГГц · 98 °C"`.

Group 3 — VRAM Auto-Unload (`gpu_idle_park_sec`) & System RAM Diet (`-3 GB` on `espeech_daemon.py`):
  - Validation & persistence of `(30, 60, 300, 600, 1200, 0)` in `voice_prefs.json` + SettingsPage combo.
  - Live `set_idle_sec` RPC on real `stt_daemon.py` (`parakeet_cpu`, `--idle-exit-sec 0` -> `set_idle_sec`
    -> clean idle exit `rc == 0`) and real `espeech_daemon.py` (`--idle-park-sec 0` -> explicit `park` ->
    `wake` intact -> `set_idle_sec` -> `auto_parked` + clean process exit to 0 PID / 0 MB RAM).
  - `Speech.prewarm_local_engines_async(include_tts=...)` contract (default `True`, `False` on startup &
    VAD trigger, full skip on startup when `gpu_idle_park_sec in (30, 60)`) + byte-for-byte SHA-256 sync
    of `ops/stt_daemon.py` and `ops/espeech_daemon.py` with `D:\\SkynetVS-Lab\\desktop-b-runtime\\...`.

Group 4 — Dictation AudioDucker Hold, Natural Music Volume NLU & Spoken Unrecognized Command Feedback:
  - `AudioDucker` with `hold_predicate=True` suppresses restore across `80 ms` inter-phrase pauses and
    `260 ms` recheck, restores smoothly on `DICTATION_MODE_OFF` (`hold_predicate=False`), and immediately
    ignores predicate on direct `restore(instant=True)`.
  - NLU: `«приглуши музыку»` / `«убавь музыку»` / `«понизь громкость музыки»` / `«сделай музыку тише»` /
    `«музыку потише»` -> `VOLUME_DOWN` (`"тише"`); `«прибавь музыку»` / `«добавь громкости музыке»` /
    `«сделай музыку громче»` / `«музыку погромче»` -> `VOLUME_UP` (`"громче"`); strict rejection of
    negations (`«не приглушай музыку»`), percentages (`«на 30%»`), and free-text commands.
  - `handle_voice_result({"status": "IGNORED"}, raw_result="Скайнет, несуществующая команда")` shows Stage
    card + journal `"Не распознано"` + `teachable_phrase` and speaks anti-repeat `lookup_instant` variants
    without waking cold `espeech_daemon`, while staying silent on `«Скайнет, не запускай таймер»`, bare
    confirm/cancel tokens, passive unaddressed chatter, and `strict_lab`.

Group 5 — Release 0.9.29 Hard Invariants (VERSION, 14 frozen paths, file counts, 0 CRLF, 0 forbidden UI imports).
"""
from __future__ import annotations

import argparse
import ast
import base64
from contextlib import closing
import ctypes
import hashlib
import io
import json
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
_env_sp = Path(r"D:\SkynetVS-Lab\desktop-089\env\Lib\site-packages")
if _env_sp.is_dir() and str(_env_sp) not in sys.path:
    sys.path.append(str(_env_sp))

from PySide6.QtCore import QRect
from PySide6.QtGui import QFont, QFontDatabase, QFontMetrics, QImage, qBlue, qGreen, qRed
from PySide6.QtWidgets import QApplication

from skynet import lab_release
from skynet.assets import Assets
from skynet.desk import Desktop, settings as desk_settings
from skynet.ducking import AudioDucker
from skynet.host import Host
from skynet.indication import Core, Mic, VoiceState
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.nlu.morphology import canonicalize_ergonomic_command
from skynet.nlu.reply_variants_v2 import REPLY_CATALOG
from skynet.nlu.stt_local_v2 import discover_stt_engine_manifest
from skynet.nlu.tts_local_v2 import (
    DEFAULT_GPU_IDLE_PARK_SEC,
    DEFAULT_ORB_VOICE_WAVE,
    ESpeechDaemonClient,
    LocalNeuralTtsEngine,
    VALID_GPU_IDLE_PARK_SECS,
    discover_voice_engine_manifest,
    load_voice_prefs,
    save_voice_prefs,
    voice_prefs_path,
)
from skynet.profile import token as profile_token
from skynet.sound import Speech
from skynet.ui.desktop_shell import ProductionDesktopShell, _PcHardwareSampler
from skynet.ui.orb import Motion, Orb
from skynet.ui.pages import APP_VERSION
from skynet.ui.state import StageTelemetrySnapshot, SurfaceMode, UIState
from skynet.ui.window import ExpandedWindow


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
        if os.name == "nt" and app.platformName().lower() == "offscreen":
            fonts_dir = Path(r"C:\Windows\Fonts")
            for fname in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf", "consola.ttf", "consolab.ttf"):
                fp = fonts_dir / fname
                if fp.is_file():
                    QFontDatabase.addApplicationFont(str(fp))
            app.setFont(QFont("Segoe UI", 9))
    return app


def _pump(app: QApplication, n: int = 5) -> None:
    for _ in range(n):
        app.processEvents()


def _mean_center_rgb(img: QImage, radius: int = 5) -> tuple[float, float, float]:
    cx, cy = img.width() // 2, img.height() // 2
    rs = gs = bs = 0.0
    cnt = 0
    for y in range(max(0, cy - radius), min(img.height(), cy + radius + 1)):
        for x in range(max(0, cx - radius), min(img.width(), cx + radius + 1)):
            px = img.pixel(x, y)
            rs += qRed(px)
            gs += qGreen(px)
            bs += qBlue(px)
            cnt += 1
    return (rs / cnt, gs / cnt, bs / cnt)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _build_synthetic_089_profile(folder: Path, now_ts: int) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "settings.json").write_text(
        json.dumps({"voice": "irina", "gain": 85, "speed": 105, "model": "small"}),
        encoding="utf-8",
    )
    (folder / "reminders.json").write_text(
        json.dumps([{"text": "Тест 0.8.9", "time": now_ts + 3600}]),
        encoding="utf-8",
    )


def _build_coretemp_buf(temps: list[float], *, fahrenheit: bool = False, delta_tj: bool = False, tj_max: int = 100) -> bytes:
    buf = bytearray(4096)
    struct.pack_into("<I", buf, 1024, int(tj_max))
    struct.pack_into("<I", buf, 1536, len(temps))
    struct.pack_into("<I", buf, 1540, 1)
    for i, t in enumerate(temps):
        struct.pack_into("<f", buf, 1544 + i * 4, float(t))
    buf[2684] = 1 if fahrenheit else 0
    buf[2685] = 1 if delta_tj else 0
    return bytes(buf)


def _build_mahm_buf(entries: list[tuple[str, str, float]]) -> bytes:
    hdr_size = 32
    entry_size = 1324
    buf = bytearray(hdr_size + len(entries) * entry_size)
    struct.pack_into("<5I", buf, 0, 0x4D41484D, 0x00020000, hdr_size, len(entries), entry_size)
    for i, (name, unit, val) in enumerate(entries):
        off = hdr_size + i * entry_size
        nb = name.encode("latin-1", errors="ignore")[:259]
        ub = unit.encode("latin-1", errors="ignore")[:259]
        buf[off : off + len(nb)] = nb
        buf[off + 260 : off + 260 + len(ub)] = ub
        struct.pack_into("<f", buf, off + 1300, float(val))
    return bytes(buf)


def _build_hwinfo_buf(sensors: list[str], readings: list[tuple[int, int, str, str, float]]) -> bytes:
    hdr_size = 44
    sens_sz = 264
    read_sz = 316
    sens_off = hdr_size
    read_off = sens_off + len(sensors) * sens_sz
    buf = bytearray(read_off + len(readings) * read_sz)
    struct.pack_into(
        "<3Iq6I",
        buf,
        0,
        0x53695748,
        1,
        0,
        int(time.time()),
        sens_off,
        sens_sz,
        len(sensors),
        read_off,
        read_sz,
        len(readings),
    )
    for idx, sname in enumerate(sensors):
        soff = sens_off + idx * sens_sz
        sb = sname.encode("latin-1", errors="ignore")[:127]
        buf[soff + 8 : soff + 8 + len(sb)] = sb
    for idx, (rtype, sidx, lbl, unit, val) in enumerate(readings):
        roff = read_off + idx * read_sz
        struct.pack_into("<3I", buf, roff, int(rtype), int(sidx), idx + 1)
        lb = lbl.encode("latin-1", errors="ignore")[:127]
        ub = unit.encode("latin-1", errors="ignore")[:15]
        buf[roff + 12 : roff + 12 + len(lb)] = lb
        buf[roff + 268 : roff + 268 + len(ub)] = ub
        struct.pack_into("<d", buf, roff + 284, float(val))
    return bytes(buf)


def test_group_1_orb_voice_wave(stand: Path) -> dict:
    app = _ensure_app()
    assert DEFAULT_ORB_VOICE_WAVE is True

    # 1A. Motion uniform & Python wavePresence contract
    m = Motion(VoiceState(Core.SPEAKING, Mic.INTERRUPT), style="salvation_ruby")
    m.level = 0.85
    m.step(0.6, VoiceState(Core.SPEAKING, Mic.INTERRUPT), instant=True)
    assert m.show_wave is True
    assert m.wavePresence > 0.9 and m.skynetAmp > 0.8
    assert m.uniforms(0.0)["WavePresence"] > 0.9
    assert m.uniforms(0.0)["SkynetAmp"] > 0.8

    assert m.set_show_wave(False) is True
    assert m.set_show_wave(False) is False
    assert m.show_wave is False
    u_off = m.uniforms(0.0)
    assert u_off["WavePresence"] == 0.0, f"uWavePresence must be 0.0 when show_wave=False: {u_off}"
    # Python wavePresence (used by layers.constellation speak_boost) & SkynetAmp remain 100% active!
    assert m.wavePresence > 0.9, f"Python wavePresence dropped: {m.wavePresence}"
    assert m.skynetAmp > 0.8 and u_off["SkynetAmp"] > 0.8

    # 1B. GPU + CPU rendering proof: horizontal wave removed when orb_voice_wave=False while ruby core stays alive
    backend_stats: dict[str, dict] = {}
    for backend in ("gpu", "cpu"):
        orb = Orb(
            side=270,
            state=VoiceState(Core.SPEAKING, Mic.INTERRUPT),
            backend=backend,
            animated=False,
            style="salvation_ruby",
        )
        try:
            orb.set_level(0.92)
            orb.motion.step(0.5, VoiceState(Core.SPEAKING, Mic.INTERRUPT), instant=True)
            assert orb.voice_wave is True

            img_on = QImage(270, 270, QImage.Format_ARGB32_Premultiplied)
            img_on.fill(0)
            orb.render(img_on)

            orb.set_voice_wave(False)
            assert orb.voice_wave is False
            assert orb.motion.uniforms(0.0)["WavePresence"] == 0.0
            img_off = QImage(270, 270, QImage.Format_ARGB32_Premultiplied)
            img_off.fill(0)
            orb.render(img_off)

            # Compare equatorial band (y in 110..160, x in 55..215): bright wave ribbon must be absent in img_off
            eq_diff_px = 0
            for y in range(110, 160, 2):
                for x in range(55, 215, 2):
                    p1, p2 = img_on.pixel(x, y), img_off.pixel(x, y)
                    delta = abs(qRed(p1) - qRed(p2)) + abs(qGreen(p1) - qGreen(p2)) + abs(qBlue(p1) - qBlue(p2))
                    if delta >= 24:
                        eq_diff_px += 1
            assert eq_diff_px >= 60, f"{backend}: expected strong equatorial wave removal diff, got {eq_diff_px}"

            # Ruby heart stays vivid red when speaking with orb_voice_wave=False
            r_spk, g_spk, b_spk = _mean_center_rgb(img_off, radius=5)
            assert r_spk > g_spk + 20.0, f"{backend}: ruby heart lost while speaking with wave OFF: {(r_spk, g_spk, b_spk)}"

            # Compare against quiet amplitude (0.05) -> sphere still heats up / responds to skynetAmp
            orb.set_level(0.05)
            orb.motion.step(0.5, VoiceState(Core.SPEAKING, Mic.INTERRUPT), instant=True)
            img_quiet = QImage(270, 270, QImage.Format_ARGB32_Premultiplied)
            img_quiet.fill(0)
            orb.render(img_quiet)
            assert img_off != img_quiet, f"{backend}: orb did not react to skynetAmp when wave=False"

            backend_stats[backend] = {
                "driver": orb.volume.driver,
                "equatorial_diff_px": eq_diff_px,
                "ruby_speaking_off_rgb": [round(r_spk, 1), round(g_spk, 1), round(b_spk, 1)],
            }
        finally:
            orb.volume.close()
            orb.close()

    # 1C. ExpandedWindow.apply_state() + _on_orb_ticked neural activity with orb_voice_wave=False
    win = ExpandedWindow()
    win.set_workarea(QRect(0, 0, 1920, 1040))
    orb_w = Orb(
        side=270,
        state=VoiceState(Core.SPEAKING, Mic.INTERRUPT),
        backend="cpu",
        animated=True,
        external_clock=True,
    )
    win.mount_orb(orb_w)
    try:
        win.show()
        st_off = UIState(
            voice_state=VoiceState(Core.SPEAKING, Mic.INTERRUPT),
            voice_allowed=True,
            orb_style="salvation_ruby",
            orb_voice_wave=False,
            stage_neural_bg=True,
        )
        win.apply_state(st_off)
        _pump(app)
        assert orb_w.voice_wave is False
        orb_w.set_level(0.88)
        t0 = win._neural_tick_count
        orb_w.advance(0.1)
        orb_w.advance(0.1)
        assert win._neural_tick_count == t0 + 2
        assert win._neural_activity > 0.4, f"Neural backdrop inactive while speaking with wave=False: {win._neural_activity}"
    finally:
        orb_w.volume.close()
        win.close()

    # 1D. SettingsPage live preview, rollback on hide/show/reset/sync, R42 persistence & strict bool check
    tmp_root = stand / "tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    prev_prof_env = os.environ.get("SKYNETVS_DESKTOP_PROFILE")
    with tempfile.TemporaryDirectory(prefix="sv0929_g1_", dir=str(tmp_root)) as td_str:
        td = Path(td_str)
        os.environ["SKYNETVS_DESKTOP_PROFILE"] = str(td / "isolated")
        try:
            now = [int(time.time())]
            assets = Assets(stand / "assets")
            prof_name = "desk-d0929-g1-" + profile_token()[:8]
            port = Windows(assets, Understanding(None), {})
            host = Host(prof_name, True, platform=port, clock=lambda: now[0])
            port.options.update(desk_settings(host.profile.path / "settings.json"))
            prof_path = host.profile.path
            with closing(host):
                desk = Desktop(Console(host), smoke=True)
                desk.poller.stop()
                shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1920, 1040))
                try:
                    shell.activate(surface=SurfaceMode.EXPANDED, page="settings")
                    _pump(app)
                    sp = shell.settings_page
                    chk = sp._controls["orb_voice_wave"]
                    assert chk.isChecked() is True
                    assert shell.orb.voice_wave is True
                    assert shell.state.orb_voice_wave is True

                    # Live preview BEFORE save
                    chk.setChecked(False)
                    _pump(app)
                    assert shell.orb.voice_wave is False, "Live preview did not disable orb.voice_wave"
                    assert shell.state.orb_voice_wave is True, "Unsaved preview mutated saved state"
                    assert sp.dirty_badge.isVisible()

                    # Poll voice tick while on settings must NOT clobber live preview
                    shell.poll_voice(force=True)
                    assert shell.orb.voice_wave is False, "poll_voice clobbered live orb_voice_wave preview"

                    # Leave settings without saving -> hideEvent reverts preview
                    shell.open_expanded("commands")
                    _pump(app)
                    assert shell.orb.voice_wave is True, "Leaving settings did not revert orb_voice_wave preview"

                    # Re-enter settings -> showEvent re-applies unsaved checkbox preview
                    shell.open_expanded("settings")
                    _pump(app)
                    assert chk.isChecked() is False
                    assert shell.orb.voice_wave is False, "showEvent did not re-sync unsaved orb_voice_wave preview"

                    # Reset unsaved changes -> reverts cleanly
                    sp.reset_unsaved_changes()
                    _pump(app)
                    assert chk.isChecked() is True
                    assert shell.orb.voice_wave is True
                    assert not sp.dirty_badge.isVisible()

                    # Save orb_voice_wave=False -> persists R42-clean across restart
                    chk.setChecked(False)
                    _pump(app)
                    sp.save_settings()
                    _pump(app)
                    assert shell.orb.voice_wave is False
                    assert shell.state.orb_voice_wave is False
                    vp_file = voice_prefs_path(prof_path)
                    assert vp_file.is_file() and prof_path not in vp_file.parents
                    assert load_voice_prefs(prof_path)["orb_voice_wave"] is False
                    r42_bad = [p.name for p in prof_path.iterdir() if p.is_dir() or p.name == "voice_prefs.json"]
                    assert not r42_bad, f"R42 violation: {r42_bad}"

                    # Strict type(raw) is bool validation on corrupted JSON
                    raw_doc = json.loads(vp_file.read_text(encoding="utf-8"))
                    for bad_val in ("false", 0, 1, None, []):
                        raw_doc["orb_voice_wave"] = bad_val
                        vp_file.write_text(json.dumps(raw_doc), encoding="utf-8")
                        assert load_voice_prefs(prof_path)["orb_voice_wave"] is True, f"Accepted non-bool {bad_val!r}"
                    save_voice_prefs(prof_path, orb_voice_wave=False)
                finally:
                    shell.shutdown()
                    desk.close()

                # Recreate fresh shell -> orb_voice_wave=False survives restart
                desk2 = Desktop(Console(host), smoke=True)
                desk2.poller.stop()
                shell2 = ProductionDesktopShell(desk2, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1920, 1040))
                try:
                    shell2.activate(surface=SurfaceMode.EXPANDED, page="commands")
                    _pump(app)
                    assert shell2.orb.voice_wave is False
                    assert shell2.state.orb_voice_wave is False
                    assert shell2.settings_page._controls["orb_voice_wave"].isChecked() is False
                finally:
                    shell2.shutdown()
                    desk2.close()
        finally:
            if prev_prof_env is None:
                os.environ.pop("SKYNETVS_DESKTOP_PROFILE", None)
            else:
                os.environ["SKYNETVS_DESKTOP_PROFILE"] = prev_prof_env

    return {"backends": backend_stats, "live_preview_rollback_r42_ok": True}


def test_group_2_zero_vosk_settings_and_cpu_temp(stand: Path) -> dict:
    app = _ensure_app()
    tmp_root = stand / "tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    prev_prof_env = os.environ.get("SKYNETVS_DESKTOP_PROFILE")

    # 2A. SettingsPage Zero-Vosk archive hiding & smart Import089Wizard auto-collapse
    with tempfile.TemporaryDirectory(prefix="sv0929_g2_", dir=str(tmp_root)) as td_str:
        td = Path(td_str)
        os.environ["SKYNETVS_DESKTOP_PROFILE"] = str(td / "isolated")
        try:
            now = [int(time.time())]
            assets = Assets(stand / "assets")
            prof_name = "desk-d0929-g2-" + profile_token()[:8]
            port = Windows(assets, Understanding(None), {})
            host = Host(prof_name, True, platform=port, clock=lambda: now[0])
            port.options.update(desk_settings(host.profile.path / "settings.json"))
            with closing(host):
                desk = Desktop(Console(host), smoke=True)
                desk.poller.stop()
                # Force empty 0.8.9 sources to verify clean install auto-collapse
                with patch("skynet.ui.pages.Import089Wizard._discover_sources", return_value=[]):
                    shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
                    try:
                        shell.activate(surface=SurfaceMode.EXPANDED, page="settings")
                        _pump(app)
                        sp = shell.settings_page

                        # Section caption & widget attributes preserved
                        from PySide6.QtWidgets import QLabel

                        caps = {lbl.text() for lbl in sp.findChildren(QLabel, "SectionCap")}
                        assert "ПЕРЕХОД С ВЕРСИИ 0.8.9 И МОДЕЛИ РЕЧИ" in caps
                        assert "model" in sp._controls and sp.pack_view is not None

                        # All 3 Zero-Vosk modes on clean install hide c4_card completely (0 mentions of 0.8.9/Vosk)
                        stt_cb = sp._controls["stt_engine"]
                        model_w = sp._controls["model"]
                        for mode_val in ("auto_hybrid", "whisper_gpu", "parakeet_cpu"):
                            idx = stt_cb.findData(mode_val)
                            assert idx >= 0
                            stt_cb.setCurrentIndex(idx)
                            _pump(app)
                            assert sp._c4_card.isVisible() is False, f"c4_card visible in clean Zero-Vosk {mode_val}"
                            assert model_w.isVisible() is False, f"model visible in {mode_val}"
                            assert sp.pack_view.isVisible() is False, f"pack_view visible in {mode_val}"
                            assert "Zero-Vosk" in sp.zero_vosk_archive_note.text()

                        # Switching to vosk_only shows c4_card, model & pack_view and hides note
                        idx_v = stt_cb.findData("vosk_only")
                        assert idx_v >= 0
                        stt_cb.setCurrentIndex(idx_v)
                        _pump(app)
                        assert sp._c4_card.isVisible() is True
                        assert model_w.isVisible() is True
                        assert sp.pack_view.isVisible() is True
                        assert sp.zero_vosk_archive_note.isVisible() is False

                        # Clean install (current_plan is None): Import089Wizard auto-collapsed!
                        assert sp.import_wizard.current_plan is None
                        assert sp.import_wizard.isVisible() is False
                        assert sp.import_collapsed_bar.isVisible() is True
                        assert sp.import_collapsed_label.text() == "Архивных профилей версии 0.8.9 не обнаружено"
                        assert sp.btn_expand_import.text() == "Открыть мастер импорта"
                    finally:
                        shell.shutdown()
                        desk.close()

                # Now provide a synthetic external 0.8.9 profile -> wizard stays EXPANDED!
                outer_089 = td / "outer-089"
                _build_synthetic_089_profile(outer_089, now[0])
                desk2 = Desktop(Console(host), smoke=True)
                desk2.poller.stop()
                desk2.configure_lab_context(installed=True, link=None, outer_profile=outer_089, install_dir=td)
                shell2 = ProductionDesktopShell(desk2, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
                try:
                    shell2.activate(surface=SurfaceMode.EXPANDED, page="settings")
                    _pump(app)
                    sp2 = shell2.settings_page
                    assert sp2.import_wizard.current_plan is not None
                    assert sp2._c4_card.isVisible() is False
                    sp2._expand_import_wizard()
                    _pump(app)
                    assert sp2._c4_card.isVisible() is True
                    assert sp2.import_wizard.isVisible() is True
                    assert sp2.import_collapsed_bar.isVisible() is False
                finally:
                    shell2.shutdown()
                    desk2.close()
        finally:
            if prev_prof_env is None:
                os.environ.pop("SKYNETVS_DESKTOP_PROFILE", None)
            else:
                os.environ["SKYNETVS_DESKTOP_PROFILE"] = prev_prof_env

    # 2B. Shared Memory parsers (CoreTemp, MSI Afterburner MAHM, HWiNFO HWiS) + live sampler
    ct_c = _build_coretemp_buf([48.2, 53.7, 50.1, 49.0])
    assert _PcHardwareSampler._parse_coretemp_shm(ct_c) == 54
    ct_f = _build_coretemp_buf([122.0, 131.0], fahrenheit=True)  # 50 C, 55 C
    assert _PcHardwareSampler._parse_coretemp_shm(ct_f) == 55
    ct_d = _build_coretemp_buf([42.0, 38.0], delta_tj=True, tj_max=100)  # 58 C, 62 C
    assert _PcHardwareSampler._parse_coretemp_shm(ct_d) == 62
    assert _PcHardwareSampler._parse_coretemp_shm(_build_coretemp_buf([5.0, 140.0])) is None

    mahm_1 = _build_mahm_buf([
        ("GPU temperature", "°C", 41.0),
        ("CPU temperature", "°C", 61.4),
        ("CPU usage", "%", 25.0),
    ])
    assert _PcHardwareSampler._parse_mahm_shm(mahm_1) == 61
    mahm_2 = _build_mahm_buf([
        ("GPU temperature", "C", 44.0),
        ("CPU package", "C", 57.6),
    ])
    assert _PcHardwareSampler._parse_mahm_shm(mahm_2) == 58
    mahm_bad = _build_mahm_buf([("CPU temperature", "°C", 3.4e38)])
    assert _PcHardwareSampler._parse_mahm_shm(mahm_bad) is None

    hw_1 = _build_hwinfo_buf(
        ["GPU [#0]: NVIDIA GeForce RTX 5070 Ti", "CPU [#0]: AMD Ryzen 7 9800X3D"],
        [
            (1, 0, "GPU Temperature", "°C", 43.0),
            (2, 1, "CPU Package Power", "W", 65.0),
            (1, 1, "CPU (Tctl/Tdie)", "°C", 63.8),
        ],
    )
    assert _PcHardwareSampler._parse_hwinfo_shm(hw_1) == 64
    hw_2 = _build_hwinfo_buf(
        ["CPU [#0]: Intel Core i9"],
        [(1, 0, "CPU Package", "°C", 52.2)],
    )
    assert _PcHardwareSampler._parse_hwinfo_shm(hw_2) == 52
    hw_gpu_only = _build_hwinfo_buf(
        ["GPU [#0]: RTX 5070 Ti"],
        [(1, 0, "GPU Temperature", "°C", 49.0)],
    )
    assert _PcHardwareSampler._parse_hwinfo_shm(hw_gpu_only) is None

    # Live _PcHardwareSampler executes fast & cleanly without crashes
    hw = _PcHardwareSampler()
    try:
        t0 = time.perf_counter()
        sample = hw.sample()
        sample_ms = (time.perf_counter() - t0) * 1000.0
        assert "pc_cpu_temp_c" in sample
        if sample["pc_cpu_temp_c"] is not None:
            assert 15 <= int(sample["pc_cpu_temp_c"]) <= 115
    finally:
        hw.shutdown()

    # 2C. CPU card UI formatting + 100%/125%/150% DPI zero-clipping check
    win = ExpandedWindow()
    win.set_workarea(QRect(0, 0, 1920, 1040))
    win.show()
    try:
        st_both = UIState(
            show_stage_hud=True,
            telemetry=StageTelemetrySnapshot(pc_cpu_percent=19.0, pc_cpu_ghz=4.70, pc_cpu_temp_c=52, pc_ram_total_gb=31.1),
        )
        win.apply_stage_telemetry(st_both)
        _pump(app)
        assert win.hud_cpu_ghz.text() == "4.70 ГГц · 52 °C", win.hud_cpu_ghz.text()
        assert "52 °C" in win.hud_card_cpu.toolTip()

        st_temp_only = UIState(
            show_stage_hud=True,
            telemetry=StageTelemetrySnapshot(pc_cpu_percent=19.0, pc_cpu_ghz=None, pc_cpu_temp_c=52, pc_ram_total_gb=31.1),
        )
        win.apply_stage_telemetry(st_temp_only)
        assert win.hud_cpu_ghz.text() == "52 °C", win.hud_cpu_ghz.text()

        st_ghz_only = UIState(
            show_stage_hud=True,
            telemetry=StageTelemetrySnapshot(pc_cpu_percent=19.0, pc_cpu_ghz=4.70, pc_cpu_temp_c=None, pc_ram_total_gb=31.1),
        )
        win.apply_stage_telemetry(st_ghz_only)
        assert win.hud_cpu_ghz.text() == "4.70 ГГц" and "—" not in win.hud_cpu_ghz.text()

        # Worst-case DPI check: "100%" + "5.20 ГГц · 98 °C" inside 188 px across 100/125/150% DPI
        win.hud_cpu_value.setText("100%")
        win.hud_cpu_ghz.setText("5.20 ГГц · 98 °C")
        _pump(app, 3)
        inner_w = win.hud_card_cpu.contentsRect().width() - 20
        fm_l = QFontMetrics(win.hud_cpu_value.font())
        fm_r = QFontMetrics(win.hud_cpu_ghz.font())
        qt_need = fm_l.horizontalAdvance("100%") + fm_r.horizontalAdvance("5.20 ГГц · 98 °C") + 4
        assert qt_need <= inner_w, f"Qt clipping: {qt_need} > {inner_w}"
        assert win.hud_cpu_value.geometry().right() < win.hud_cpu_ghz.geometry().left()

        class _GDI_SIZE(ctypes.Structure):
            _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]

        gdi = ctypes.WinDLL("gdi32") if os.name == "nt" else None
        hdc = gdi.CreateCompatibleDC(0) if gdi is not None else 0
        min_slack = 999.0
        try:
            if gdi is not None and hdc:
                def _gdi_px(face: str, px: int, bold: bool, text: str) -> int:
                    hf = gdi.CreateFontW(-int(px), 0, 0, 0, 700 if bold else 400, 0, 0, 0, 1, 0, 0, 0, 0, face)
                    old = gdi.SelectObject(hdc, hf)
                    sz = _GDI_SIZE()
                    gdi.GetTextExtentPoint32W(hdc, text, len(text), ctypes.byref(sz))
                    gdi.SelectObject(hdc, old)
                    gdi.DeleteObject(hf)
                    return int(sz.cx)

                for scale in (1.00, 1.25, 1.50):
                    lw = _gdi_px("Segoe UI", round(14.5 * scale), True, "100%")
                    rw = _gdi_px("Segoe UI", round(9.0 * scale), False, "5.20 ГГц · 98 °C")
                    need_logical = ((lw + rw) / scale) * 1.10 + 4.0
                    slack = inner_w - need_logical
                    min_slack = min(min_slack, slack)
                    assert need_logical <= inner_w, f"DPI {scale} clip: {need_logical:.1f} > {inner_w}"
        finally:
            if gdi is not None and hdc:
                gdi.DeleteDC(hdc)
    finally:
        win.close()

    return {
        "zero_vosk_hide_and_smart_089_collapse_ok": True,
        "shm_parsers_coretemp_mahm_hwinfo_ok": True,
        "live_sample_ms": round(sample_ms, 2),
        "live_cpu_temp_c": sample["pc_cpu_temp_c"],
        "cpu_card_150dpi_min_slack_px": round(min_slack, 1),
    }


def test_group_3_vram_idle_park_and_ram_diet(stand: Path) -> dict:
    app = _ensure_app()
    assert VALID_GPU_IDLE_PARK_SECS == (30, 60, 300, 600, 1200, 0)
    assert DEFAULT_GPU_IDLE_PARK_SEC == 1200

    # 3A. voice_prefs validation & persistence across all 6 valid values
    tmp_root = stand / "tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    prev_prof_env = os.environ.get("SKYNETVS_DESKTOP_PROFILE")
    with tempfile.TemporaryDirectory(prefix="sv0929_g3_", dir=str(tmp_root)) as td_str:
        td = Path(td_str)
        os.environ["SKYNETVS_DESKTOP_PROFILE"] = str(td / "isolated")
        try:
            now = [int(time.time())]
            assets = Assets(stand / "assets")
            prof_name = "desk-d0929-g3-" + profile_token()[:8]
            port = Windows(assets, Understanding(None), {})
            host = Host(prof_name, True, platform=port, clock=lambda: now[0])
            port.options.update(desk_settings(host.profile.path / "settings.json"))
            prof_path = host.profile.path
            with closing(host):
                for sec in VALID_GPU_IDLE_PARK_SECS:
                    save_voice_prefs(prof_path, gpu_idle_park_sec=sec)
                    loaded = load_voice_prefs(prof_path)
                    assert loaded["gpu_idle_park_sec"] == sec, (sec, loaded)

                # Reject invalid values (booleans, strings, unsupported ints)
                vp_file = voice_prefs_path(prof_path)
                doc = json.loads(vp_file.read_text(encoding="utf-8"))
                for bad in (True, False, "30", -10, 45, 999, None):
                    doc["gpu_idle_park_sec"] = bad
                    vp_file.write_text(json.dumps(doc), encoding="utf-8")
                    assert load_voice_prefs(prof_path)["gpu_idle_park_sec"] == DEFAULT_GPU_IDLE_PARK_SEC, bad

                # Verify SettingsPage combo + startup prewarm RAM diet (`include_tts=False` & skip on 30/60s)
                save_voice_prefs(prof_path, gpu_idle_park_sec=1200)
                desk = Desktop(Console(host), smoke=True)
                desk.poller.stop()
                shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
                try:
                    shell.activate(surface=SurfaceMode.EXPANDED, page="settings")
                    _pump(app)
                    sp = shell.settings_page
                    idle_cb = sp._controls["gpu_idle_park_sec"]
                    combo_vals = tuple(idle_cb.itemData(i) for i in range(idle_cb.count()))
                    assert combo_vals == VALID_GPU_IDLE_PARK_SECS, combo_vals

                    # Startup prewarm with 1200 s calls prewarm_local_engines_async(include_tts=False)
                    calls: list[dict] = []
                    desk.smoke = False
                    with (
                        patch.object(QApplication, "platformName", return_value="windows"),
                        patch.object(
                            desk.speech,
                            "prewarm_local_engines_async",
                            side_effect=lambda **kw: calls.append(kw) or {"stt": True, "tts": False},
                        ),
                    ):
                        shell._run_startup_prewarm()
                        assert calls == [{"include_tts": False}], calls

                        # With 30 s or 60 s -> skips startup prewarm completely (0.0 MiB VRAM at startup)
                        for economy_sec in (30, 60):
                            calls.clear()
                            desk.options["gpu_idle_park_sec"] = economy_sec
                            shell._run_startup_prewarm()
                            assert calls == [], f"Startup prewarm ran in economy mode {economy_sec}s: {calls}"
                    desk.smoke = True

                    # SettingsPage save propagates set_gpu_idle_park_sec live
                    idx_300 = idle_cb.findData(300)
                    assert idx_300 >= 0
                    idle_cb.setCurrentIndex(idx_300)
                    sp.save_settings()
                    _pump(app)
                    assert load_voice_prefs(prof_path)["gpu_idle_park_sec"] == 300
                    assert desk.speech._gpu_idle_park_sec == 300
                finally:
                    shell.shutdown()
                    desk.close()

            # Speech.prewarm_local_engines_async include_tts=True vs False contract
            sp_unit = Speech(assets)
            sp_unit._local_stt_mode = "auto_hybrid"
            sp_unit._local_neural_mode = True
            stt_pw = []
            tts_pw = []

            class _FakeStt:
                def prewarm_async(self, *, gaming_active=None):
                    stt_pw.append(gaming_active)
                    return True

            class _FakeTts:
                def prewarm_async(self, *, gaming_active=None):
                    tts_pw.append(gaming_active)
                    return True

            sp_unit._local_stt = _FakeStt()
            sp_unit._local_neural = _FakeTts()
            assert sp_unit.prewarm_local_engines_async(gaming_active=False) == {"stt": True, "tts": True}
            assert len(stt_pw) == 1 and len(tts_pw) == 1
            assert sp_unit.prewarm_local_engines_async(gaming_active=False, include_tts=False) == {
                "stt": True,
                "tts": False,
            }
            assert len(stt_pw) == 2 and len(tts_pw) == 1

            # Cold ESpeechDaemonClient.set_idle_park_sec updates without spawning process
            cold_client = ESpeechDaemonClient(idle_park_sec=1200.0)
            try:
                upd = cold_client.set_idle_park_sec(60)
                assert upd is not None and upd["idle_sec"] == 60.0 and upd["running"] is False
                assert cold_client.is_running() is False
            finally:
                cold_client.close()

            # 3E. Stage A.1: ESpeechDaemonClient non-blocking boot set_idle_sec, reader_loop worker_pid reset,
            # and seamless 1-shot restart on EOF before first chunk (auto_parked boundary).
            eof_client = ESpeechDaemonClient(idle_park_sec=1200.0)
            try:
                boot_stdin = io.StringIO()
                boot_proc = SimpleNamespace(poll=lambda: None, stdin=boot_stdin, stdout=io.StringIO(""))
                eof_client._proc = boot_proc
                eof_client._worker_pid = 42424
                eof_client._ready_event.clear()
                with patch.object(
                    eof_client,
                    "ensure_started",
                    side_effect=AssertionError("set_idle_park_sec must NEVER call ensure_started"),
                ):
                    boot_upd = eof_client.set_idle_park_sec(300)
                assert boot_upd == {
                    "event": "idle_updated",
                    "idle_sec": 300.0,
                    "queued_during_boot": True,
                }, boot_upd
                assert eof_client._idle_park_sec == 300.0
                assert '"set_idle_sec"' in boot_stdin.getvalue()

                # _reader_loop finally resets _worker_pid = 0 on EOF
                eof_client._reader_loop(boot_proc)
                assert eof_client._worker_pid == 0, f"_worker_pid not reset on EOF: {eof_client._worker_pid}"
                eof_client._proc = None

                # synthesize_stream: EOF before first chunk transparently stops, restarts, and delivers PCM
                expected_pcm = b"\x01\x00\x02\x00" * 40
                ensure_calls: list[int] = []
                stop_calls: list[float] = []
                send_attempt = [0]

                def _fake_ensure() -> bool:
                    ensure_calls.append(1)
                    return True

                def _fake_stop(*, timeout_s: float = 2.0) -> None:
                    stop_calls.append(timeout_s)

                def _fake_send(payload: dict) -> bool:
                    send_attempt[0] += 1
                    rid = str(payload.get("id") or "")
                    q = eof_client._waiters.get(rid)
                    assert q is not None
                    if send_attempt[0] == 1:
                        q.put({"event": "eof"})
                        return True
                    q.put(
                        {
                            "event": "chunk",
                            "id": rid,
                            "pcm16_b64": base64.b64encode(expected_pcm).decode("ascii"),
                            "sample_rate": 24000,
                            "wake_ms": 0.0,
                            "was_parked": False,
                        }
                    )
                    q.put({"event": "done", "id": rid})
                    return True

                with (
                    patch.object(eof_client, "ensure_started", side_effect=_fake_ensure),
                    patch.object(eof_client, "_stop_process", side_effect=_fake_stop),
                    patch.object(eof_client, "_send_line", side_effect=_fake_send),
                ):
                    got_chunks = list(eof_client.synthesize_stream("Тест бесшовного перезапуска"))
                assert got_chunks == [(expected_pcm, 24000)], got_chunks
                assert len(ensure_calls) == 2 and len(stop_calls) == 1, (ensure_calls, stop_calls)

                # Also verify _send_line returning False on attempt 0 transparently retries
                ensure_calls.clear()
                stop_calls.clear()
                send_attempt[0] = 0

                def _fake_send_false_first(payload: dict) -> bool:
                    send_attempt[0] += 1
                    if send_attempt[0] == 1:
                        return False
                    rid = str(payload.get("id") or "")
                    q = eof_client._waiters.get(rid)
                    assert q is not None
                    q.put(
                        {
                            "event": "chunk",
                            "id": rid,
                            "pcm16_b64": base64.b64encode(expected_pcm).decode("ascii"),
                            "sample_rate": 24000,
                        }
                    )
                    q.put({"event": "done", "id": rid})
                    return True

                with (
                    patch.object(eof_client, "ensure_started", side_effect=_fake_ensure),
                    patch.object(eof_client, "_stop_process", side_effect=_fake_stop),
                    patch.object(eof_client, "_send_line", side_effect=_fake_send_false_first),
                ):
                    got_chunks2 = list(eof_client.synthesize_stream("Тест повтора отправки"))
                assert got_chunks2 == [(expected_pcm, 24000)], got_chunks2
                assert len(ensure_calls) == 2 and len(stop_calls) == 1
            finally:
                eof_client.close()

            # 3F. Stage A.1: Speech.set_gpu_idle_park_sec(async_rpc=True) returns < 15 ms even with 400 ms daemon stall
            sp_async = Speech(assets)
            stt_rpc_done = threading.Event()
            tts_rpc_done = threading.Event()
            rpc_seen: list[tuple[str, int]] = []

            class _SlowClient:
                def __init__(self) -> None:
                    self._lock = threading.Lock()
                    self._idle_exit_sec = 1200.0
                    self._idle_park_sec = 1200.0

                def is_running(self) -> bool:
                    return True

            class _SlowStt:
                def __init__(self) -> None:
                    self._whisper = _SlowClient()

                def set_idle_park_sec(self, sec: int) -> dict:
                    time.sleep(0.40)
                    rpc_seen.append(("stt", int(sec)))
                    stt_rpc_done.set()
                    return {"event": "idle_updated", "idle_sec": float(sec)}

            class _SlowTts:
                def __init__(self) -> None:
                    self.daemon = _SlowClient()

                def set_idle_park_sec(self, sec: int) -> dict:
                    time.sleep(0.40)
                    rpc_seen.append(("tts", int(sec)))
                    tts_rpc_done.set()
                    return {"event": "idle_updated", "idle_sec": float(sec)}

            sp_async._local_stt = _SlowStt()
            sp_async._local_neural = _SlowTts()
            t_async0 = time.perf_counter()
            sp_async.set_gpu_idle_park_sec(60, async_rpc=True)
            async_rpc_call_ms = (time.perf_counter() - t_async0) * 1000.0
            assert async_rpc_call_ms < 15.0, f"set_gpu_idle_park_sec(async_rpc=True) blocked UI for {async_rpc_call_ms:.1f} ms"
            assert sp_async._gpu_idle_park_sec == 60
            assert sp_async._local_stt._whisper._idle_exit_sec == 60.0
            assert sp_async._local_neural.daemon._idle_park_sec == 60.0
            assert stt_rpc_done.wait(timeout=2.5) and tts_rpc_done.wait(timeout=2.5), rpc_seen
            assert ("stt", 60) in rpc_seen and ("tts", 60) in rpc_seen, rpc_seen
        finally:
            if prev_prof_env is None:
                os.environ.pop("SKYNETVS_DESKTOP_PROFILE", None)
            else:
                os.environ["SKYNETVS_DESKTOP_PROFILE"] = prev_prof_env

    # 3B. Byte-for-byte sync between repo ops/*_daemon.py and D:\SkynetVS-Lab\desktop-b-runtime\...
    rt_stt = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\stt-engine-v1\stt_daemon.py")
    rt_tts = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\voice-engine-v23\espeech_daemon.py")
    assert rt_stt.is_file() and rt_tts.is_file(), "Lab runtime daemon files missing"
    stt_sha_repo = _sha256_file(ROOT / "ops" / "stt_daemon.py")
    stt_sha_rt = _sha256_file(rt_stt)
    tts_sha_repo = _sha256_file(ROOT / "ops" / "espeech_daemon.py")
    tts_sha_rt = _sha256_file(rt_tts)
    assert stt_sha_repo == stt_sha_rt, f"stt_daemon.py mismatch: {stt_sha_repo} != {stt_sha_rt}"
    assert tts_sha_repo == tts_sha_rt, f"espeech_daemon.py mismatch: {tts_sha_repo} != {tts_sha_rt}"

    def _read_json_event(proc_obj) -> dict:
        while True:
            raw_ln = proc_obj.stdout.readline()
            if not raw_ln:
                raise RuntimeError(f"Unexpected EOF from daemon (rc={proc_obj.poll()})")
            s = raw_ln.strip()
            if not s or not s.startswith("{"):
                continue
            try:
                msg = json.loads(s)
            except json.JSONDecodeError:
                continue
            if isinstance(msg, dict):
                return msg

    # 3C. Live stt_daemon.py set_idle_sec RPC + clean idle exit (parakeet_cpu, 0 VRAM)
    stt_live_ok = False
    stt_man = discover_stt_engine_manifest()
    if stt_man is not None and stt_man.is_file():
        doc = json.loads(stt_man.read_text(encoding="utf-8"))
        py_exe = Path(str(doc.get("python_exe") or ""))
        daemon_py = Path(str(doc.get("daemon_script") or ""))
        if py_exe.is_file() and daemon_py.is_file():
            proc = subprocess.Popen(
                [
                    str(py_exe), "-I", "-B", str(daemon_py),
                    "--backend", "parakeet_cpu",
                    "--manifest", str(stt_man),
                    "--parent-pid", str(os.getpid()),
                    "--idle-exit-sec", "0",
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
            try:
                ready = _read_json_event(proc)
                assert ready.get("event") == "ready", ready
                # Lower idle timeout live from 0 -> 0.4 s
                time.sleep(0.45)
                proc.stdin.write(json.dumps({"cmd": "set_idle_sec", "id": "u1", "idle_sec": 0.4}) + "\n")
                proc.stdin.flush()
                ev1 = _read_json_event(proc)
                assert ev1.get("event") == "idle_updated" and ev1.get("id") == "u1" and ev1.get("idle_sec") == 0.4, ev1
                ev2 = _read_json_event(proc)
                assert ev2.get("event") == "parked" and ev2.get("reason") == "idle_timeout", ev2
                rc = proc.wait(timeout=5.0)
                assert rc == 0, f"stt_daemon non-zero idle exit: {rc}"
                stt_live_ok = True
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=3.0)
    assert stt_live_ok, "Live stt_daemon.py set_idle_sec test did not execute"

    # 3D. Live espeech_daemon.py: explicit park -> wake stays alive, then set_idle_sec -> auto_parked + exit 0!
    tts_live_ok = False
    tts_man = discover_voice_engine_manifest()
    if tts_man is not None and tts_man.is_file():
        doc = json.loads(tts_man.read_text(encoding="utf-8"))
        py_exe = Path(str(doc.get("python_exe") or ""))
        daemon_py = Path(str(doc.get("daemon_script") or ""))
        if py_exe.is_file() and daemon_py.is_file():
            proc = subprocess.Popen(
                [
                    str(py_exe), "-I", "-B", str(daemon_py),
                    "--manifest", str(tts_man),
                    "--parent-pid", str(os.getpid()),
                    "--idle-park-sec", "0",
                    "--start-parked",
                ],
                cwd=str(daemon_py.parent),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
            try:
                ready = _read_json_event(proc)
                assert ready.get("event") == "ready", ready
                # Explicit park -> process stays alive, wake succeeds
                proc.stdin.write(json.dumps({"cmd": "park", "id": "p1"}) + "\n")
                proc.stdin.flush()
                ev_p = _read_json_event(proc)
                assert ev_p.get("event") == "parked" and ev_p.get("id") == "p1", ev_p
                assert proc.poll() is None, "Explicit park must NOT terminate espeech_daemon"

                proc.stdin.write(json.dumps({"cmd": "wake", "id": "w1"}) + "\n")
                proc.stdin.flush()
                ev_w = _read_json_event(proc)
                assert ev_w.get("event") == "woke" and ev_w.get("id") == "w1", ev_w

                # Live set_idle_sec -> auto_parked keeps process alive parked in RAM (0 MiB VRAM, 0 os._exit), then clean shutdown -> rc=0
                time.sleep(0.55)
                proc.stdin.write(json.dumps({"cmd": "set_idle_sec", "id": "s1", "idle_sec": 0.4}) + "\n")
                proc.stdin.flush()
                ev_u = _read_json_event(proc)
                assert ev_u.get("event") == "idle_updated" and ev_u.get("id") == "s1" and ev_u.get("idle_sec") == 0.4, ev_u
                ev_ap = _read_json_event(proc)
                assert ev_ap.get("event") == "auto_parked" and ev_ap.get("parked") is True, ev_ap
                vram_ap = ev_ap.get("vram") or {}
                assert vram_ap.get("vram_allocated_bytes", vram_ap.get("allocated_bytes", 0)) == 0, vram_ap
                time.sleep(0.35)
                assert proc.poll() is None, "Desktop 0.9.37+: auto_parked must keep espeech_daemon alive in RAM (no os._exit(0))"
                proc.stdin.write(json.dumps({"cmd": "ping", "id": "p2"}) + "\n")
                proc.stdin.flush()
                ev_p2 = _read_json_event(proc)
                assert ev_p2.get("event") == "pong" and ev_p2.get("parked") is True, ev_p2
                proc.stdin.write(json.dumps({"cmd": "shutdown", "id": "sh1"}) + "\n")
                proc.stdin.flush()
                rc = proc.wait(timeout=5.0)
                assert rc == 0, f"espeech_daemon did not cleanly exit on shutdown: rc={rc}"
                tts_live_ok = True
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=3.0)
    assert tts_live_ok, "Live espeech_daemon.py set_idle_sec + auto_parked exit test did not execute"

    return {
        "valid_secs_ok": True,
        "startup_ram_diet_ok": True,
        "stt_daemon_sha256": stt_sha_repo[:16],
        "tts_daemon_sha256": tts_sha_repo[:16],
        "stt_live_set_idle_and_exit_ok": stt_live_ok,
        "tts_live_park_wake_and_auto_exit_ok": tts_live_ok,
        "espeech_eof_seamless_retry_ok": True,
        "async_gpu_idle_rpc_ms": round(async_rpc_call_ms, 2),
    }


def test_group_4_dictation_duck_hold_music_nlu_and_spoken_deny(stand: Path) -> dict:
    app = _ensure_app()

    # 4A. AudioDucker dictation hold predicate (no bump on 80ms gap, smooth restore on off, instant ignores predicate)
    class _FakeVol:
        def __init__(self, v: float):
            self.v = v
            self.history: list[float] = []

        def GetMute(self):
            return False

        def GetMasterVolume(self):
            return self.v

        def SetMasterVolume(self, val, _ctx):
            self.v = float(val)
            self.history.append(round(self.v, 4))

    class _FakeProc:
        def __init__(self, pid: int, name: str):
            self.pid = pid
            self._name = name

        def name(self):
            return self._name

        def exe(self):
            return rf"C:\Apps\{self._name}"

    class _FakeSess:
        def __init__(self, pid: int, name: str, vol: _FakeVol):
            self.Process = _FakeProc(pid, name)
            self.ProcessId = pid
            self.SimpleAudioVolume = vol
            self.Identifier = f"sess-{pid}"

    vol = _FakeVol(1.0)
    sess = _FakeSess(99911, "YandexMusic.exe", vol)
    hold_flag = [True]
    ducker = AudioDucker(
        sessions_provider=lambda: [sess],
        own_pid=12345,
        co_init=lambda: None,
        co_uninit=lambda: None,
        fade_steps=2,
        fade_duration_s=0.02,
        hold_recheck_s=0.14,
    )
    ducker.set_hold_predicate(lambda: hold_flag[0])

    assert ducker.duck() == 1
    assert abs(vol.v - 0.22) < 1e-3

    # Inter-phrase 80 ms gap: restore_async() must NOT raise volume while hold_predicate is True
    ducker.restore_async()
    time.sleep(0.08)
    assert abs(vol.v - 0.22) < 1e-3, f"Volume jumped during 80 ms dictation gap: {vol.history}"
    # Phrase 2 begins -> duck() cancels pending recheck
    ducker.duck()
    time.sleep(0.18)
    assert abs(vol.v - 0.22) < 1e-3, f"Volume jumped after phrase 2 duck(): {vol.history}"

    # Stage A.1: long hold (> 2x hold_recheck_s) re-arms timer; when hold drops to False WITHOUT
    # calling restore_async() again, volume is guaranteed to restore automatically to 1.0!
    ducker.restore_async()
    time.sleep(0.34)
    assert abs(vol.v - 0.22) < 1e-3, f"Volume jumped while hold_flag still True (>2x recheck): {vol.history}"

    hold_flag[0] = False
    deadline_auto = time.monotonic() + 1.0
    while time.monotonic() < deadline_auto and abs(vol.v - 1.0) >= 1e-3:
        time.sleep(0.02)
    ducker.wait_idle(timeout=2.0)
    assert abs(vol.v - 1.0) < 1e-3, f"Volume failed to auto-restore after long hold without 2nd restore_async(): {vol.v}"

    # Direct restore(instant=True) MUST ignore hold_predicate=True and restore immediately!
    hold_flag[0] = True
    ducker.duck()
    assert abs(vol.v - 0.22) < 1e-3
    assert ducker.restore(instant=True) == 1
    assert abs(vol.v - 1.0) < 1e-3, f"restore(instant=True) did not ignore hold_predicate: {vol.v}"

    # 4B. Natural Russian music volume commands + strict negation/percent/free-text filters
    down_phrases = (
        "приглуши музыку",
        "убавь музыку",
        "понизь громкость музыки",
        "сделай музыку тише",
        "музыку потише",
    )
    for ph in down_phrases:
        res = canonicalize_ergonomic_command(ph)
        assert res.ok and res.kind == "intent" and res.skill == "VOLUME_DOWN" and res.canonical_text == "тише", (ph, res)

    up_phrases = (
        "прибавь музыку",
        "добавь громкости музыке",
        "сделай музыку громче",
        "музыку погромче",
    )
    for ph in up_phrases:
        res = canonicalize_ergonomic_command(ph)
        assert res.ok and res.kind == "intent" and res.skill == "VOLUME_UP" and res.canonical_text == "громче", (ph, res)

    for neg in ("не приглушай музыку", "не убавляй музыку", "не прибавляй музыку"):
        res = canonicalize_ergonomic_command(neg)
        assert not res.ok and res.kind == "deny" and res.skill == "DENY", (neg, res)

    for pct in ("приглуши музыку на 30%", "убавь музыку на 20 процентов"):
        res = canonicalize_ergonomic_command(pct)
        assert res.skill != "VOLUME_DOWN", f"Percent phrase swallowed by VOLUME_DOWN: {(pct, res)}"

    for free_txt in ("напиши приглуши музыку", "найди приглуши музыку", "напомни завтра в 9 приглуши музыку"):
        res = canonicalize_ergonomic_command(free_txt)
        assert res.skill not in ("VOLUME_DOWN", "VOLUME_UP"), f"Free text hijacked: {(free_txt, res)}"

    # 4C. Spoken & visual feedback on unrecognized addressed commands without waking cold espeech_daemon
    assert "unrecognized_command" in REPLY_CATALOG
    tmp_root = stand / "tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    prev_prof_env = os.environ.get("SKYNETVS_DESKTOP_PROFILE")
    with tempfile.TemporaryDirectory(prefix="sv0929_g4_", dir=str(tmp_root)) as td_str:
        td = Path(td_str)
        os.environ["SKYNETVS_DESKTOP_PROFILE"] = str(td / "isolated")
        try:
            now = [int(time.time())]
            assets = Assets(stand / "assets")
            prof_name = "desk-d0929-g4-" + profile_token()[:8]
            port = Windows(assets, Understanding(None), {})
            host = Host(prof_name, True, platform=port, clock=lambda: now[0])
            host.policy = "ergonomic"
            port.options.update(desk_settings(host.profile.path / "settings.json"))
            with closing(host):
                desk = Desktop(Console(host), smoke=True)
                desk.poller.stop()
                desk.options["voice"] = "edge"
                desk.options["local_neural_tts"] = True
                desk.options["spoken_mode"] = "voice_only"
                desk.options["spoken"] = True
                desk.options["reply_pace"] = "conversational"
                desk.standby = True
                shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
                try:
                    shell.activate(surface=SurfaceMode.EXPANDED, page="commands")
                    _pump(app)
                    desk.options["voice"] = "edge"
                    desk.options["local_neural_tts"] = True
                    desk.options["spoken_mode"] = "voice_only"
                    desk.options["spoken"] = True
                    desk.options["reply_pace"] = "conversational"
                    desk.standby = True
                    spoken_log: list[str] = []
                    tts_eng = desk.speech.local_neural_engine()
                    assert tts_eng.is_gpu_active() is False, "ESpeech daemon must start cold"
                    assert tts_eng.daemon.is_running() is False

                    with (
                        patch.object(desk, "speak_reply", side_effect=lambda txt, **_kw: spoken_log.append(str(txt))),
                        patch.object(
                            tts_eng.daemon,
                            "ensure_started",
                            side_effect=AssertionError("Cold espeech_daemon MUST NOT be started for unrecognized command!"),
                        ),
                    ):
                        # 3 consecutive unrecognized addressed commands -> anti-repeat, all in lookup_instant!
                        for _ in range(3):
                            shell.handle_voice_result(
                                {"status": "IGNORED"},
                                raw_result="Скайнет, несуществующая команда",
                            )
                        assert len(spoken_log) == 3, spoken_log
                        assert spoken_log[0] != spoken_log[1] and spoken_log[1] != spoken_log[2], spoken_log
                        for phrase in spoken_log:
                            assert tts_eng.lookup_instant(phrase) is not None, f"Not in instant bank: {phrase!r}"
                        assert shell.state.last_user_text == "несуществующая команда"
                        assert shell.state.last_result_text == spoken_log[-1]
                        assert shell.state.journal[0].status == "Не распознано"
                        assert shell.state.teachable_phrase is not None
                        assert tts_eng.daemon.is_running() is False

                        # Explicit negations MUST remain silent
                        before = len(spoken_log)
                        shell.handle_voice_result({"status": "IGNORED"}, raw_result="Скайнет, не запускай таймер")
                        shell.handle_voice_result({"status": "IGNORED"}, raw_result="Скайнет, не надо")
                        # Bare confirm/cancel tokens MUST remain silent
                        shell.handle_voice_result({"status": "IGNORED"}, raw_result="Скайнет, да")
                        shell.handle_voice_result({"status": "IGNORED"}, raw_result="Скайнет, отмена")
                        # Unaddressed background chatter in standby MUST remain silent
                        shell.handle_voice_result({"status": "IGNORED"}, raw_result="просто фоновый разговор")
                        assert len(spoken_log) == before, f"Unexpected speech on excluded inputs: {spoken_log[before:]}"

                        # Explicit single-shot PTT (standby=False, from_command_window=False) DOES speak!
                        desk.standby = False
                        shell.handle_voice_result(
                            {"status": "IGNORED"},
                            raw_result="абракадабра неизвестная",
                            from_command_window=False,
                        )
                        assert len(spoken_log) == before + 1, spoken_log
                        assert shell.state.last_user_text == "абракадабра неизвестная"

                        # strict_lab MUST remain completely silent
                        host.policy = "strict_lab"
                        before_s = len(spoken_log)
                        shell.handle_voice_result({"status": "IGNORED"}, raw_result="Скайнет, несуществующая команда")
                        assert len(spoken_log) == before_s

                    # 4D. Stage A.1: textual DICTATION_MODE_OFF with spoken_mode="off" closes dictation session
                    # and immediately releases audio ducking without waiting for voice speech.
                    vol_txt = _FakeVol(1.0)
                    sess_txt = _FakeSess(99922, "YandexMusic.exe", vol_txt)
                    txt_ducker = AudioDucker(
                        sessions_provider=lambda: [sess_txt],
                        own_pid=12345,
                        co_init=lambda: None,
                        co_uninit=lambda: None,
                        fade_steps=2,
                        fade_duration_s=0.02,
                        hold_recheck_s=0.10,
                    )
                    desk.ducker = txt_ducker
                    desk.options["audio_ducking"] = True
                    desk.options["spoken_mode"] = "off"
                    desk.options["spoken"] = False
                    desk.standby = True
                    txt_ducker.set_hold_predicate(
                        lambda: (not host.closed)
                        and bool(host.dictating())
                        and bool(desk.standby)
                        and not bool(desk.exiting)
                        and not bool(desk.stopping())
                        and bool(desk.options.get("audio_ducking", False))
                    )
                    assert txt_ducker.duck() == 1
                    assert abs(vol_txt.v - 0.22) < 1e-3
                    close_dict_calls: list[int] = []
                    with patch.object(
                        desk.speech,
                        "close_dictation_session",
                        side_effect=lambda: close_dict_calls.append(1),
                    ):
                        shell._on_outcome_consumed(
                            "выключи диктовку",
                            SimpleNamespace(
                                kind="executed",
                                message="Диктовка выключена.",
                                raw={
                                    "skill": "DICTATION_MODE_OFF",
                                    "status": "SUCCEEDED",
                                    "message": "Диктовка выключена.",
                                },
                            ),
                            source="text",
                        )
                    txt_ducker.wait_idle(timeout=2.0)
                    assert len(close_dict_calls) == 1, close_dict_calls
                    assert abs(vol_txt.v - 1.0) < 1e-3, f"Textual DICTATION_MODE_OFF did not release ducking: {vol_txt.v}"
                finally:
                    shell.shutdown()
                    desk.close()
        finally:
            if prev_prof_env is None:
                os.environ.pop("SKYNETVS_DESKTOP_PROFILE", None)
            else:
                os.environ["SKYNETVS_DESKTOP_PROFILE"] = prev_prof_env

    return {
        "dictation_ducker_hold_ok": True,
        "textual_dictation_off_unduck_ok": True,
        "music_volume_nlu_ok": True,
        "spoken_unrecognized_variants": spoken_log,
    }


def test_group_5_release_invariants() -> dict:
    assert lab_release.VERSION in ("0.9.29", "0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37", "0.9.38", "0.9.39"), f"Expected VERSION in ('0.9.29'..'0.9.39'), got {lab_release.VERSION}"
    assert any(v in APP_VERSION for v in ("0.9.29", "0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37", "0.9.38", "0.9.39")), f"Expected 0.9.29..0.9.39 in APP_VERSION, got {APP_VERSION}"

    proc = subprocess.run(
        ["git", "diff", "--name-only", "--", *FROZEN_PATHS],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    dirty_frozen = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    assert not dirty_frozen, f"Frozen paths modified: {dirty_frozen}"

    top_py = sorted(p.name for p in (ROOT / "src" / "skynet").glob("*.py"))
    assert len(top_py) == 51, f"Expected 51 src/skynet/*.py, got {len(top_py)}"
    nlu_files = sorted(p.name for p in (ROOT / "src" / "skynet" / "nlu").iterdir() if p.is_file())
    assert len(nlu_files) in (16, 17, 19), f"Expected 16..19 src/skynet/nlu/*, got {len(nlu_files)}"

    banned_ui = {
        "psutil",
        "pynvml",
        "nvidia_smi",
        "winring0",
        "numpy",
        "onnxruntime",
        "torch",
        "faster_whisper",
        "ctranslate2",
    }
    violations: list[str] = []
    for py_file in (ROOT / "src" / "skynet" / "ui").rglob("*.py"):
        src_txt = py_file.read_text(encoding="utf-8")
        low = src_txt.lower()
        assert "nvidia-smi" not in low, f"nvidia-smi reference in {py_file}"
        assert "winring0" not in low, f"WinRing0 reference in {py_file}"
        tree = ast.parse(src_txt, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0].lower() in banned_ui:
                        violations.append(f"{py_file.name}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0].lower() in banned_ui:
                    violations.append(f"{py_file.name}: from {node.module}")
    assert not violations, f"Forbidden imports in src/skynet/ui: {violations}"

    touched = (
        "src/skynet/lab_release.py",
        "src/skynet/ducking.py",
        "src/skynet/sound.py",
        "src/skynet/nlu/morphology.py",
        "src/skynet/nlu/reply_variants_v2.py",
        "src/skynet/nlu/stt_local_v2.py",
        "src/skynet/nlu/tts_local_v2.py",
        "src/skynet/ui/desktop_shell.py",
        "src/skynet/ui/pages.py",
        "src/skynet/ui/state.py",
        "src/skynet/ui/window.py",
        "src/skynet/ui/orb/layers.py",
        "src/skynet/ui/orb/motion.py",
        "src/skynet/ui/orb/orb.py",
        "ops/stt_daemon.py",
        "ops/espeech_daemon.py",
        "verification/desktop0928_checks.py",
        "verification/desktop0929_checks.py",
    )
    crlf_hits = [rel for rel in touched if (ROOT / rel).is_file() and b"\r\n" in (ROOT / rel).read_bytes()]
    assert not crlf_hits, f"CRLF detected in: {crlf_hits}"

    return {
        "version": lab_release.VERSION,
        "top_py": len(top_py),
        "nlu_files": len(nlu_files),
        "frozen_diff": 0,
        "crlf_files": 0,
        "ui_pure_ctypes_ok": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.29 Lab Stage A verification suite")
    parser.add_argument("--stand", type=Path, default=Path(r"D:\SkynetVS-Lab\B16-afe96736"))
    parser.add_argument("--json", action="store_true", help="Print JSON summary")
    args = parser.parse_args()

    results = {
        "group_1_orb_voice_wave": test_group_1_orb_voice_wave(args.stand),
        "group_2_zero_vosk_settings_and_cpu_temp": test_group_2_zero_vosk_settings_and_cpu_temp(args.stand),
        "group_3_vram_idle_park_and_ram_diet": test_group_3_vram_idle_park_and_ram_diet(args.stand),
        "group_4_dictation_duck_hold_music_nlu_and_spoken_deny": test_group_4_dictation_duck_hold_music_nlu_and_spoken_deny(args.stand),
        "group_5_release_invariants": test_group_5_release_invariants(),
    }

    if args.json:
        print(json.dumps({"ok": True, "groups": results}, ensure_ascii=False, indent=2))
    else:
        for k, v in results.items():
            print(f"[PASS] {k}: {v}")
        print("desktop0929_checks: 5/5 PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
