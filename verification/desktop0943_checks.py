"""Desktop 0.9.43 Lab (`build99-lab-0943`) Stage A verification suite & 4x 125% DPI renders.

Group 1 — System RAM Diet (-6..7 GB):
          0 CRLF, 0 bytes diff in all 14 frozen paths + extra frozen files, byte-for-byte SHA-256 sync
          `ops/cognitive_daemon.py == cognitive-engine-v2/cognitive_daemon.py`, real Win32 RAM WorkingSet
          reduction via `_trim_process_working_set_win32()` + `ram_ws_before_mib`/`ram_ws_after_mib` telemetry
          (including live GPU daemon WorkingSet check when runtime is present), and `cpu_1_7b` idle auto-park
          + immediate park when switching to GPU backends (`moe_35b` / `cuda_8b`).
Group 2 — 3-Tier Intelligent Game Guard by VRAM & GPU %:
          2D launchers & overlays (`LeagueClientUx.exe`, `Porofessor`, `Overwolf`, `Blitz`, etc.) strictly
          excluded BEFORE `AppAtlas` -> `"none"` (`Whisper GPU` + `Qwen3.6-35B MoE`);
          3 tiers of `classify_gaming_load_level_v2`: `"none"`, `"light_3d"` (real 3D game, Tier >= 3,
          `free_vram_mib >= 9216.0` outside LLM, `gpu_util_pct < 60.0` -> STT on `Parakeet CPU 0.0 MiB`,
          fast `<= 45 s` idle park, `resolve_effective_backend` ALLOWS `moe_35b`/`cuda_8b`), and `"heavy_3d"`
          (strict `cpu_1_7b` `0.0 MiB VRAM` & immediate GPU park), plus live HUD `gpu_util_pct` wiring.
Group 3 — Scalable Voice Dialogue History (`20 / 60 / 120` for `4K / 16K / 32K`, `<= 20` on `cpu_1_7b`)
          with R42-clean atomic persistence (`runtime-*/cognitive_voice_history.json`), fixed negation filter
          `is_standalone_voice_negation_v2` (allows «не обманывай… / не подскажешь… / нет, я про Беларусь»,
          blocks short `<= 3` word refusals «не надо / нет / отмена»), bidirectional speech interruption
          («замолчи, Скайнет» / «стоп, Скайнет» / «хватит говорить, Скайнет» + direct order, strictly False
          without address), and bilingual `Yeah / Yep / Yes` approve synonyms WITHOUT weakening recycle bin.
Group 4 — Direct NBRB (`api.nbrb.by`) Priority for Belarus/BYN, Country Metonymy («курс России в Беларуси»,
          «курс Америки/Китая/Польши»), Russian Spelled-Out Currency Numerals («за сто рублей России» -> 100 RUB),
          and Contextual Web Grounding `resolve_contextual_web_query_v2` on dialogue follow-ups («а может ты
          проверишь?», «а за сто рублей?», «а в Беларуси?») wired in both voice and `CoreChatPage`.
Group 5 — Safe 8-Second «Окно живой беседы» with Triple Shield:
          `dialogue_followup_window` pref in `voice_prefs.json` (R42) + Card 1 toggle in `SettingsPage`
          (strictly 3 visible cards in Zero-Vosk), 8 s window lifecycle after voice Cognitive reply,
          Shield 1 (blocks unprefixed OS commands `PROPOSED` with 0 `review` calls & `discard_preview`,
          while explicit «Скайнет, ...» executes normally), Shield 2 (silent close on «спасибо/хватит» & noise,
          0 TTS; continuation extends window), Shield 3 (auto-blocks & closes in `light_3d`/`heavy_3d`).
Group 6 — Unified Home for «Что я помню» inside `LearningPage` (add, DLP, filter, 1-click inline edit with
          100% & 125% DPI emerald `Сохранить` pixel contrast `G >= 155, delta_lum >= 110`, delete + Undo),
          zero duplicate links in `CoreChatPage` / `SettingsPage` / `SectionsPopover` (`len(tiles) == 6`,
          `tm >= 4 px` at 125% DPI), voice/text «открой память» -> `LearningPage`, all pages `min_h <= 494 px`
          at `1280x552`, `ops/cleanup_lab.py --clean-appdata-history --dry-run` safety, and 4 live 125% DPI PNGs.
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile
import threading
import time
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
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from skynet import lab_release, profile as skynet_profile, voice as skynet_voice
from skynet.sound import AudioRun
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.nlu.cognitive_core_v2 import (
    GPU_SNAPSHOT_STALE_SEC,
    LIGHT_3D_IDLE_PARK_SEC,
    VOICE_HISTORY_FILENAME,
    CognitiveCoreClientV2,
    CognitiveReply,
    build_cognitive_system_prompt,
    classify_dialogue_followup_input_v2,
    is_standalone_voice_negation_v2,
    load_cognitive_voice_history_v2,
    query_gpu_live_metrics_v2,
    save_cognitive_voice_history_v2,
    voice_history_message_limit_v2,
)
from skynet.nlu.cognitive_memory_v2 import CognitiveMemoryStoreV2, is_open_memory_screen_command_v2
from skynet.nlu.reply_variants_v2 import (
    LIGHT_3D_MAX_GPU_UTIL_PCT,
    LIGHT_3D_MIN_FREE_VRAM_MIB,
    classify_gaming_load_level_v2,
    detect_gaming_foreground,
    detect_running_game_process_v2,
)
from skynet.nlu.stt_local_v2 import LocalNeuralSttEngineV2, SttResult
from skynet.nlu.tts_local_v2 import (
    DEFAULT_DIALOGUE_FOLLOWUP_WINDOW,
    DIALOGUE_FOLLOWUP_SECONDS,
    load_voice_prefs,
    save_voice_prefs,
)
from skynet.nlu.web_grounding_v2 import (
    CBR_DAILY_JSON_URL,
    NBRB_DAILY_JSON_URL,
    fetch_web_grounding_v2,
    is_currency_rate_query_v2,
    needs_fresh_web_grounding_v2,
    resolve_contextual_web_query_v2,
)
from skynet.profile import runtime_dir, token
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.state import SurfaceMode

START_CLOCK = 1_798_646_400
DEFAULT_STAND = Path(r"D:\SkynetVS-Lab\B16-afe96736")
RUNTIME_COG_MANIFEST = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\cognitive-engine-v2\engine_manifest.json")
RUNTIME_COG_DAEMON = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\cognitive-engine-v2\cognitive_daemon.py")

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

EXTRA_FROZEN_0943 = [
    "src/skynet/recording.py",
    "src/skynet/services.py",
    "ops/stt_daemon.py",
    "ops/espeech_daemon.py",
    "ops/recorder_v2.cpp",
    "ops/engine_host.cpp",
    "ops/installer_stub.cpp",
    "ops/installer_host.cpp",
    "docs/desktop/parity.md",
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


def _find_engine_assets_dir(stand: Path) -> Path:
    for cand in (
        stand / "assets",
        Path(r"D:\SkynetVS-Lab\Desktop0942-Lab-20261229\assets"),
        Path(r"D:\SkynetVS-Lab\Desktop0941-Lab-20261229\assets"),
        DEFAULT_STAND / "assets",
    ):
        try:
            if (cand / "SkynetVSEngine.exe").is_file():
                return cand
        except OSError:
            pass
    return DEFAULT_STAND / "assets"


@contextmanager
def _isolated_lab():
    lab_d = Path("D:/SkynetVS-Lab")
    base = None
    try:
        if lab_d.is_dir():
            base = lab_d
    except OSError:
        base = None
    with tempfile.TemporaryDirectory(prefix="d0943-chk-", dir=base) as tmp:
        root = Path(tmp)
        old_prof = skynet_profile.LAB
        old_local = os.environ.get("LOCALAPPDATA")
        skynet_profile.LAB = root
        os.environ["LOCALAPPDATA"] = str(root / "local")
        try:
            yield root
        finally:
            skynet_profile.LAB = old_prof
            if old_local is None:
                os.environ.pop("LOCALAPPDATA", None)
            else:
                os.environ["LOCALAPPDATA"] = old_local


def _make_shell(
    app: QApplication,
    assets: Assets,
    prof_name: str,
    now_ref: list[int],
    *,
    workarea: QRect | None = None,
    animated: bool = False,
):
    port = Windows(assets, Understanding(), dict(DEFAULTS))
    host = Host(prof_name, True, clock=lambda: now_ref[0], platform=port)
    host.set_policy("ergonomic")
    port.options.update(dict(voice="edge", spoken=False, spoken_mode="off", gain=85, speed=100))
    console = Console(host)
    desk = Desktop(console, smoke=True)
    desk.poller.stop()
    shell = ProductionDesktopShell(
        desk,
        orb_backend="cpu",
        workarea=workarea or QRect(0, 0, 1536, 900),
        animated=animated,
    )
    desk.modern_active = True
    shell.activate(surface=SurfaceMode.EXPANDED, page="commands")
    _pump(app, 4)
    return host, desk, shell


def _measure_button_contrast(btn) -> dict[str, float]:
    """Render button to QImage and measure median background green channel & text-to-background luminance delta."""
    img = btn.grab().toImage()
    w, h = img.width(), img.height()
    assert w >= 20 and h >= 12, f"Button too small: {w}x{h}"
    greens: list[float] = []
    lums: list[float] = []
    for y in range(2, h - 2):
        for x in range(4, w - 4):
            c = QColor(img.pixel(x, y))
            lum = 0.2126 * c.red() + 0.7152 * c.green() + 0.0722 * c.blue()
            greens.append(float(c.green()))
            lums.append(lum)
    med_g = statistics.median(greens)
    lums_sorted = sorted(lums)
    dark_text_lum = lums_sorted[max(0, int(len(lums_sorted) * 0.03))]
    bright_bg_lum = lums_sorted[min(len(lums_sorted) - 1, int(len(lums_sorted) * 0.75))]
    return {
        "median_green": round(med_g, 2),
        "dark_text_lum": round(dark_text_lum, 2),
        "bright_bg_lum": round(bright_bg_lum, 2),
        "delta_lum": round(bright_bg_lum - dark_text_lum, 2),
    }


# ===========================================================================
# GROUP 1: System RAM Diet (-6..7 GB), Frozen 0-Diff, 0 CRLF, Daemon Sync
# ===========================================================================

def check_group1_ram_diet_and_integrity(stand: Path) -> dict:
    assert tuple(int(p) for p in lab_release.VERSION.split(".")[:3]) >= (0, 9, 43), (
        f"Expected VERSION >= 0.9.43, got {lab_release.VERSION!r}"
    )

    # 1A. 0 bytes diff in all 14 frozen paths + extra frozen paths
    for rel in (*FROZEN_PATHS_14, *EXTRA_FROZEN_0943):
        diff = subprocess.check_output(["git", "diff", "--", rel], cwd=str(ROOT))
        assert diff == b"", f"Frozen path modified: {rel}"

    # 1B. 0 CRLF across all modified / untracked tracked source/test/doc files
    porcelain = subprocess.check_output(["git", "status", "--porcelain"], cwd=str(ROOT)).decode("utf-8", errors="replace")
    crlf_bad: list[str] = []
    for line in porcelain.splitlines():
        if not line.strip():
            continue
        rel = line[3:].strip().strip('"')
        p = ROOT / rel
        if p.is_file() and p.suffix.lower() in (".py", ".json", ".md", ".txt", ".qss"):
            if b"\r\n" in p.read_bytes():
                crlf_bad.append(rel)
    assert not crlf_bad, f"CRLF detected in edited files: {crlf_bad}"

    # 1C. Byte-for-byte SHA-256 sync between ops/cognitive_daemon.py and runtime cognitive-engine-v2/cognitive_daemon.py
    repo_daemon = ROOT / "ops" / "cognitive_daemon.py"
    repo_sha = hashlib.sha256(repo_daemon.read_bytes()).hexdigest()
    daemon_synced = False
    if RUNTIME_COG_DAEMON.is_file():
        rt_sha = hashlib.sha256(RUNTIME_COG_DAEMON.read_bytes()).hexdigest()
        assert repo_sha == rt_sha, f"cognitive_daemon.py SHA mismatch: repo={repo_sha} != runtime={rt_sha}"
        daemon_synced = True

    # 1D. Real Win32 WorkingSet reduction via `_trim_process_working_set_win32()` in isolated child subprocess
    ws_probe = (
        "import importlib.util, json\n"
        "spec = importlib.util.spec_from_file_location('cog_d', 'ops/cognitive_daemon.py')\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(mod)\n"
        "buf = bytearray(32 * 1024 * 1024)\n"
        "for i in range(0, len(buf), 4096): buf[i] = 1\n"
        "before = mod._query_process_working_set_mib()\n"
        "ok = mod._trim_process_working_set_win32()\n"
        "after = mod._query_process_working_set_mib()\n"
        "del buf\n"
        "mod._JSON_OUT.write(json.dumps({'ok': ok, 'before': before, 'after': after}) + '\\n')\n"
        "mod._JSON_OUT.flush()\n"
    )
    ws_res = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", ws_probe],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert ws_res.returncode == 0, f"WorkingSet probe failed: {ws_res.stderr}"
    ws_data = json.loads(ws_res.stdout.strip().splitlines()[-1])
    assert ws_data["ok"] is True
    assert ws_data["before"] is not None and ws_data["after"] is not None
    assert ws_data["after"] < ws_data["before"], f"WorkingSet did not drop after trim: {ws_data}"

    # Verify daemon source emits ram_ws_before_mib & ram_ws_after_mib in ready event and enables cpu_1_7b idle watch
    daemon_src = repo_daemon.read_text(encoding="utf-8")
    assert '"ram_ws_before_mib": engine.ram_ws_before_mib' in daemon_src
    assert '"ram_ws_after_mib": engine.ram_ws_after_mib' in daemon_src
    assert 'if backend_name not in ("cuda_8b", "moe_35b", "cpu_1_7b"):' in daemon_src

    # 1E. `cpu_1_7b` receives `idle_exit_sec` (not eternal 0.0), updates in `set_idle_park_sec`, and parks on GPU switch
    cog = CognitiveCoreClientV2(mode="auto_hybrid", idle_exit_sec=300.0)
    try:
        assert cog._cpu_1_7b._idle_exit_sec == 300.0, f"cpu_1_7b idle_exit_sec={cog._cpu_1_7b._idle_exit_sec}"
        cog.set_idle_park_sec(180.0)
        assert cog._cpu_1_7b._idle_exit_sec == 180.0
        assert cog._cuda_8b._idle_exit_sec == 180.0
        assert cog._moe_35b._idle_exit_sec == 180.0

        park_ev = threading.Event()
        with patch.object(cog._cpu_1_7b, "is_running", return_value=True), \
             patch.object(cog._cpu_1_7b, "park", side_effect=lambda: (park_ev.set(), {"event": "parked"})[1]):
            cog.set_mode("moe_35b")
            assert park_ev.wait(2.0), "set_mode('moe_35b') must park running cpu_1_7b!"

        cpu_parks_gen: list[int] = []
        fake_ok = CognitiveReply(ok=True, text="Ответ готов.", backend="cuda_8b", model_name="Qwen3-8B")
        with patch.object(cog._cuda_8b, "available", return_value=True), \
             patch.object(cog._cuda_8b, "is_running", return_value=False), \
             patch.object(cog._cpu_1_7b, "is_running", return_value=True), \
             patch.object(cog._cpu_1_7b, "park", side_effect=lambda: (cpu_parks_gen.append(1), {"event": "parked"})[1]), \
             patch.object(cog._cuda_8b, "generate_stream", return_value=fake_ok):
            rep = cog.generate_stream("Привет", brain_override="gpu_8b", gaming_active=False)
            assert rep.ok and len(cpu_parks_gen) == 1, f"generate_stream(cuda_8b) must park cpu_1_7b: {cpu_parks_gen}"
    finally:
        cog.close()

    # 1F. Real GPU daemon WorkingSet diet verification (when cognitive-engine-v2 runtime is available)
    live_ws_result: dict | None = None
    if RUNTIME_COG_MANIFEST.is_file():
        eng_assets = _find_engine_assets_dir(stand)
        live_cog = CognitiveCoreClientV2(
            mode="gpu_8b",
            manifest_path=RUNTIME_COG_MANIFEST,
            assets_root=eng_assets,
            idle_exit_sec=120.0,
            n_ctx=4096,
        )
        try:
            rep_live = live_cog.generate_stream(
                "Ответь одним коротким предложением: сколько дней в неделе?",
                mode="voice",
                thinking=False,
                brain_override="gpu_8b",
                gaming_active=False,
                max_tokens=48,
            )
            assert rep_live.ok, f"Live cuda_8b check failed: {rep_live.error}"
            rinfo = live_cog._cuda_8b.ready_info
            ws_b = rinfo.get("ram_ws_before_mib")
            ws_a = rinfo.get("ram_ws_after_mib")
            assert isinstance(ws_b, (int, float)) and isinstance(ws_a, (int, float)), f"Missing WS telemetry: {rinfo}"
            assert ws_a < ws_b and (ws_b - ws_a) >= 500.0, (
                f"Expected real WorkingSet drop >= 500 MiB on GPU GGUF load, got before={ws_b}, after={ws_a}"
            )
            assert rep_live.tok_per_sec >= 25.0, f"Unexpected tok/s degradation after WS trim: {rep_live.tok_per_sec}"
            # Stage A.1: verify `ram_ws_mib` stays trimmed even AFTER generation (not just at ready!)
            st_after = live_cog._cuda_8b.status(timeout_s=5.0)
            assert isinstance(st_after, dict), f"Daemon status() failed after generation: {st_after}"
            ws_after_gen = st_after.get("ram_ws_mib")
            assert isinstance(ws_after_gen, (int, float)), f"Missing ram_ws_mib in status: {st_after}"
            assert ws_after_gen < ws_b and (ws_b - ws_after_gen) >= 500.0, (
                f"WorkingSet regrew after generation! before={ws_b}, after_ready={ws_a}, after_gen={ws_after_gen}"
            )
            live_ws_result = {
                "backend": rep_live.backend,
                "ram_ws_before_mib": ws_b,
                "ram_ws_after_mib": ws_a,
                "ram_ws_after_gen_mib": ws_after_gen,
                "ram_ws_saved_mib": round(float(ws_b) - float(ws_a), 1),
                "ram_ws_saved_after_gen_mib": round(float(ws_b) - float(ws_after_gen), 1),
                "tok_per_sec": rep_live.tok_per_sec,
                "vram_mib": rep_live.vram_mib,
            }
            live_cog.park(only_gpu=False)
            assert live_cog.vram_mib() == 0.0
        finally:
            live_cog.close()

    return {
        "version": lab_release.VERSION,
        "frozen_diff_bytes": 0,
        "crlf_files": 0,
        "daemon_sha256": repo_sha,
        "daemon_synced_with_runtime": daemon_synced,
        "ws_trim_probe": ws_data,
        "live_gpu_ws_diet": live_ws_result,
        "cpu_1_7b_idle_and_gpu_switch_park_ok": True,
    }


# ===========================================================================
# GROUP 2: 3-Tier Intelligent Game Guard (`none` / `light_3d` / `heavy_3d`)
# ===========================================================================

def check_group2_three_tier_game_guard(app: QApplication, assets: Assets) -> dict:
    # 2A. 2D launchers & overlays excluded BEFORE AppAtlas (`LeagueClientUx.exe`, `Porofessor.exe`, etc.)
    launchers_2d = (
        "leagueclient.exe",
        "leagueclientux.exe",
        "leagueclientuxrender.exe",
        "riotclientcrashhandler.exe",
        "porofessor.exe",
        "porofessor standalone.exe",
        "overwolf.exe",
        "overwolfbrowser.exe",
        "blitz.exe",
        "u.gg.exe",
        "mobalytics.exe",
        "curseforge.exe",
        "vortex.exe",
        "modorganizer.exe",
        "galaxyclient.exe",
        "galaxyclienthelper.exe",
        "bethesdanetlauncher.exe",
        "rsilauncher.exe",
        "hyp.exe",
        "genshinimpact_launcher.exe",
    )
    for img_name in launchers_2d:
        with patch("skynet.nlu.reply_variants_v2._get_foreground_window_info", return_value=(12345, img_name, True)):
            assert detect_gaming_foreground() is False, f"2D launcher misclassified as foreground game: {img_name}"
        assert detect_running_game_process_v2(visible_images=(img_name,)) == "", f"2D launcher in bg detector: {img_name}"

    # Verify real 3D client (`league of legends.exe`) IS detected!
    with patch("skynet.nlu.reply_variants_v2._get_foreground_window_info", return_value=(12345, "league of legends.exe", True)):
        assert detect_gaming_foreground() is True
    assert detect_running_game_process_v2(visible_images=("leagueclientux.exe", "league of legends.exe")) == "league of legends.exe"

    # 2B. 3-tier classifier `classify_gaming_load_level_v2`
    assert classify_gaming_load_level_v2(free_vram_mib=4000.0, gpu_util_pct=95.0, hw_tier=3, game_active=False) == "none"
    assert classify_gaming_load_level_v2(free_vram_mib=9216.0, gpu_util_pct=59.9, hw_tier=3, game_active=True) == "light_3d"
    assert classify_gaming_load_level_v2(free_vram_mib=11500.0, gpu_util_pct=22.0, hw_tier=3, game_active=True) == "light_3d"
    assert classify_gaming_load_level_v2(free_vram_mib=9215.9, gpu_util_pct=22.0, hw_tier=3, game_active=True) == "heavy_3d"
    assert classify_gaming_load_level_v2(free_vram_mib=12000.0, gpu_util_pct=60.0, hw_tier=3, game_active=True) == "heavy_3d"
    assert classify_gaming_load_level_v2(free_vram_mib=12000.0, gpu_util_pct=None, hw_tier=3, game_active=True) == "heavy_3d"
    assert classify_gaming_load_level_v2(free_vram_mib=None, gpu_util_pct=20.0, hw_tier=3, game_active=True) == "heavy_3d"
    assert classify_gaming_load_level_v2(free_vram_mib=12000.0, gpu_util_pct=20.0, hw_tier=2, game_active=True) == "heavy_3d"

    # 2C. `CognitiveCoreClientV2` routing in all 3 tiers + fast <= 45 s idle park in `light_3d`
    cog = CognitiveCoreClientV2(mode="moe_35b", hw_tier=3, vram_total_mb=16303.0, idle_exit_sec=1200.0)
    try:
        with patch.object(cog._moe_35b, "available", return_value=True), \
             patch.object(cog._cuda_8b, "available", return_value=True), \
             patch.object(cog._cpu_1_7b, "available", return_value=True):
            # Only 2D launcher (`LeagueClientUx.exe`) -> full `moe_35b`
            with patch("skynet.nlu.cognitive_core_v2.detect_gaming_foreground", return_value=False), \
                 patch("skynet.nlu.cognitive_core_v2.detect_running_game_process_v2", return_value=""):
                assert cog.resolve_effective_backend(brain_override="moe_35b", free_vram_mib=12000.0, gpu_util_pct=10.0) == "moe_35b"

            # `light_3d` (`league of legends.exe`, 11000 MiB free VRAM, 28% GPU util) -> ALLOWS `moe_35b` & `cuda_8b`!
            cog.set_gpu_vram_snapshot(5303.0, 16303.0, gpu_util_pct=28.0)
            assert cog.gaming_load_level(gaming_active=True) == "light_3d"
            assert cog.resolve_effective_backend(brain_override="moe_35b", gaming_active=True) == "moe_35b"
            assert cog.resolve_effective_backend(brain_override="auto_8b", gaming_active=True) == "cuda_8b"

            # Verify fast <= 45 s idle park applied during `light_3d` and restored outside games
            cog.set_light_game_idle_park(True)
            assert cog._moe_35b._idle_exit_sec <= LIGHT_3D_IDLE_PARK_SEC
            assert cog._cuda_8b._idle_exit_sec <= LIGHT_3D_IDLE_PARK_SEC
            cog.set_light_game_idle_park(False)
            assert cog._moe_35b._idle_exit_sec == 1200.0

            # `heavy_3d` (free VRAM 4000 MiB or GPU util 85%) -> STRICT `cpu_1_7b` (0.0 MiB VRAM)!
            cog.set_gpu_vram_snapshot(12303.0, 16303.0, gpu_util_pct=85.0)
            assert cog.gaming_load_level(gaming_active=True) == "heavy_3d"
            assert cog.resolve_effective_backend(brain_override="moe_35b", gaming_active=True) == "cpu_1_7b"
            assert cog.resolve_effective_backend(brain_override="gpu_8b", gaming_active=True) == "cpu_1_7b"
            assert cog.resolve_effective_backend(brain_override="auto_8b", gaming_active=True) == "cpu_1_7b"

            # 2C-A1 (Stage A.1): Direct NVML `query_gpu_live_metrics_v2()` when window is minimized to tray!
            # Case 1: Empty HUD snapshot (started in tray) -> live NVML sees LoL (11500 MiB free, 22% GPU) -> `light_3d`
            cog_tray = CognitiveCoreClientV2(mode="moe_35b", hw_tier=3, vram_total_mb=16303.0)
            try:
                with patch.object(cog_tray._moe_35b, "available", return_value=True), \
                     patch.object(cog_tray._cpu_1_7b, "available", return_value=True), \
                     patch("skynet.nlu.cognitive_core_v2.query_gpu_live_metrics_v2", return_value=(11500.0, 16303.0, 22.0)) as m_nvml:
                    assert cog_tray.gaming_load_level(gaming_active=True) == "light_3d"
                    assert cog_tray.resolve_effective_backend(brain_override="moe_35b", gaming_active=True) == "moe_35b"
                    assert m_nvml.call_count >= 1

                # Case 2: Stale 2-hour-old pre-game HUD snapshot (3% GPU, 13303 MiB free) while Cyberpunk 2077 runs (96% GPU, 3200 MiB free)
                cog_tray.set_gpu_vram_snapshot(3000.0, 16303.0, gpu_util_pct=3.0)
                cog_tray._gpu_snapshot_ts = time.monotonic() - (GPU_SNAPSHOT_STALE_SEC + 7200.0)
                with patch.object(cog_tray._moe_35b, "available", return_value=True), \
                     patch.object(cog_tray._cpu_1_7b, "available", return_value=True), \
                     patch("skynet.nlu.cognitive_core_v2.query_gpu_live_metrics_v2", return_value=(3200.0, 16303.0, 96.0)) as m_cp:
                    assert cog_tray.gaming_load_level(gaming_active=True) == "heavy_3d"
                    assert cog_tray.resolve_effective_backend(brain_override="moe_35b", gaming_active=True) == "cpu_1_7b"
                    assert m_cp.call_count >= 1

                # Case 3: AMD/Intel without nvml.dll -> fresh <= 2.5 s HUD fallback works; stale snapshot fails safe to `heavy_3d`
                cog_tray.set_gpu_vram_snapshot(4000.0, 16303.0, gpu_util_pct=25.0)
                with patch("skynet.nlu.cognitive_core_v2.query_gpu_live_metrics_v2", return_value=(None, None, None)):
                    assert cog_tray.gaming_load_level(gaming_active=True) == "light_3d"
                    cog_tray._gpu_snapshot_ts = time.monotonic() - (GPU_SNAPSHOT_STALE_SEC + 10.0)
                    assert cog_tray.gaming_load_level(gaming_active=True) == "heavy_3d"
            finally:
                cog_tray.close()

            # Real NVML live probe sanity on NVIDIA Windows host
            t_nv = time.perf_counter()
            live_nv = query_gpu_live_metrics_v2()
            nvml_probe_ms = round((time.perf_counter() - t_nv) * 1000.0, 2)
            assert isinstance(live_nv, tuple) and len(live_nv) == 3
    finally:
        cog.close()

    # 2D. Background STT stays on `Parakeet CPU 0.0 MiB` in `light_3d` AND `heavy_3d`, but uses `Whisper GPU` with `LeagueClientUx.exe`
    stt = LocalNeuralSttEngineV2(mode="auto_hybrid")
    try:
        fake_w = SttResult(text="Скайнет, привет", backend="whisper_gpu", decode_ms=15.0, audio_s=0.6)
        fake_p = SttResult(text="Скайнет, привет", backend="parakeet_cpu", decode_ms=12.0, audio_s=0.6)
        with patch("skynet.nlu.reply_variants_v2._get_foreground_window_info", return_value=(11, "leagueclientux.exe", False)), \
             patch("skynet.nlu.reply_variants_v2._enumerate_visible_window_images_v2", return_value=("leagueclientux.exe",)), \
             patch.object(stt._whisper, "available", return_value=True), \
             patch.object(stt._whisper, "transcribe_pcm16", return_value=fake_w), \
             patch.object(stt._parakeet, "available", return_value=True), \
             patch.object(stt._parakeet, "transcribe_pcm16", return_value=fake_p):
            r_launcher = stt.transcribe_pcm16(b"\x10\x00" * 1600)
            assert r_launcher is not None and r_launcher.backend == "whisper_gpu"
        with patch("skynet.nlu.reply_variants_v2._get_foreground_window_info", return_value=(11, "league of legends.exe", True)), \
             patch.object(stt._whisper, "is_running", return_value=True), \
             patch.object(stt._whisper, "park", return_value=True), \
             patch.object(stt._parakeet, "available", return_value=True), \
             patch.object(stt._parakeet, "transcribe_pcm16", return_value=fake_p):
            r_game = stt.transcribe_pcm16(b"\x10\x00" * 1600)
            assert r_game is not None and r_game.backend == "parakeet_cpu"
    finally:
        stt.close()

    # 2E. HUD telemetry snapshot forwards `gpu_util_pct` to `CognitiveCoreClientV2` in `desktop_shell.py`
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0943-hud-" + token()[:8], now)
        with closing(host):
            try:
                fake_pc = {
                    "pc_cpu_name": "RYZEN 7 9800X3D",
                    "pc_cpu_percent": 14.0,
                    "pc_ram_used_gb": 12.0,
                    "pc_ram_total_gb": 64.0,
                    "pc_ram_percent": 18.8,
                    "gpu_name": "NVIDIA RTX 5070 Ti",
                    "gpu_util_percent": 27.5,
                    "gpu_temp_c": 46.0,
                    "gpu_vram_used_mb": 4200.0,
                    "gpu_vram_total_mb": 16303.0,
                    "nvml_available": True,
                    "gpu_telemetry_available": True,
                    "gpu_backend": "nvml",
                    "gpu_is_integrated": False,
                }
                with patch.object(shell._pc_hw_sampler, "sample", return_value=fake_pc):
                    shell._sample_stage_telemetry()
                assert shell.cognitive_core._gpu_util_pct == 27.5
                assert shell.cognitive_core.gaming_load_level(gaming_active=True) == "light_3d"
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {
        "launchers_2d_excluded_before_atlas": len(launchers_2d),
        "tiers_verified": ("none", "light_3d", "heavy_3d"),
        "light_3d_allows_gpu_llm_and_fast_park": True,
        "hud_gpu_util_forwarded": True,
    }


# ===========================================================================
# GROUP 3: Scalable Voice History, Negation Filter, Reversed Interruption, Yeah
# ===========================================================================

def check_group3_voice_history_negation_and_interruption(app: QApplication, assets: Assets) -> dict:
    # 3A. Scalable voice history limits (`20 / 60 / 120`, `<= 20` for `cpu_1_7b`) + R42 disk persistence
    assert voice_history_message_limit_v2(4096) == 20
    assert voice_history_message_limit_v2(16384) == 60
    assert voice_history_message_limit_v2(32768) == 120
    assert voice_history_message_limit_v2(32768, backend="cpu_1_7b") == 20

    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0943-hist-" + token()[:8], now)
        prof_path = host.profile.path
        with closing(host):
            try:
                sample_msgs = [
                    {"role": "user" if i % 2 == 0 else "assistant", "content": f"Сообщение номер {i}"}
                    for i in range(70)
                ]
                saved_p = save_cognitive_voice_history_v2(prof_path, sample_msgs, max_messages=60)
                assert saved_p.is_file() and saved_p.name == VOICE_HISTORY_FILENAME
                assert saved_p.parent == runtime_dir(prof_path), "R42 violation: history outside runtime-*!"
                assert not (prof_path / VOICE_HISTORY_FILENAME).exists()
                assert not [p for p in prof_path.iterdir() if p.is_dir()], "R42 violation: subdir in foundation-*!"

                reloaded = load_cognitive_voice_history_v2(prof_path, max_messages=60)
                assert len(reloaded) == 60 and reloaded[-1]["content"] == "Сообщение номер 69"

                # Verify `start_cognitive_voice_turn` forwards scaled history (not hardcoded [-6:])
                desk.options["llm_ctx_size"] = 16384
                shell._cognitive_voice_history = list(reloaded)
                shell._allow_cognitive_in_smoke = True
                captured_hist_lens: list[int] = []

                def _fake_gen(prompt, **kw):
                    captured_hist_lens.append(len(kw.get("history") or ()))
                    return CognitiveReply(ok=True, text="Приняла, продолжаем.", backend="moe_35b", model_name="Qwen3.6-35B-A3B")

                with patch.object(shell.cognitive_core, "is_available", return_value=True), \
                     patch.object(shell.cognitive_core, "resolve_effective_backend", return_value="moe_35b"), \
                     patch.object(shell.cognitive_core, "generate_stream", side_effect=_fake_gen):
                    assert shell.start_cognitive_voice_turn("Напомни, о чём мы говорили?", source="voice") is True
                    t_end = time.monotonic() + 5.0
                    while shell._cognitive_active and time.monotonic() < t_end:
                        _pump(app, 2)
                        time.sleep(0.01)
                assert captured_hist_lens == [60], f"Expected 60 history messages at 16K ctx, got {captured_hist_lens}"
                assert len(shell._cognitive_voice_history) == 60
                # Check persisted file got updated with latest exchange
                reloaded2 = load_cognitive_voice_history_v2(prof_path, max_messages=60)
                assert reloaded2[-1]["content"] == "Приняла, продолжаем."
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    # 3B. Standalone negation filter (allows real «Не ... / Нет, ...» phrases, blocks short <= 3 words refusals)
    must_pass_to_llm = (
        "не обманывай, Астра вышла позже",
        "не подскажешь курс?",
        "нет, я про Беларусь",
        "не знаешь сколько сейчас в Минске?",
        "нет, расскажи подробнее про Qwen",
    )
    for phrase in must_pass_to_llm:
        assert is_standalone_voice_negation_v2(phrase) is False, f"Falsely swallowed live dialogue: {phrase!r}"

    must_block_as_negation = (
        "не",
        "нет",
        "не надо",
        "не нужно",
        "не стоит",
        "не сейчас",
        "нельзя",
        "отмена",
        "отбой",
        "нет спасибо",
        "нет, спасибо",
        "не надо спасибо",
    )
    for phrase in must_block_as_negation:
        assert is_standalone_voice_negation_v2(phrase) is True, f"Missed standalone refusal: {phrase!r}"

    # 3C. Bidirectional speech interruption (direct & trailing «Скайнет», strict False without address)
    for ok_intr in (
        "Скайнет, замолчи",
        "Скайнет, стоп",
        "Скайнет, хватит",
        "Скайнет, хватит говорить",
        "замолчи, Скайнет",
        "стоп, Скайнет",
        "хватит, Скайнет",
        "хватит говорить, Скайнет",
        "перестань говорить, Скайнет",
        "прекрати говорить, Скайнет",
    ):
        assert skynet_voice.interruption(ok_intr) is True, f"Interruption failed on: {ok_intr!r}"

    for bad_intr in (
        "замолчи",
        "стоп",
        "хватит",
        "перестань говорить",
        "Скайнет, не замолчи",
        "Скайнет, открой блокнот",
        "открой блокнот, Скайнет",
    ):
        assert skynet_voice.interruption(bad_intr) is False, f"False positive interruption on: {bad_intr!r}"

    # 3D. Bilingual Parakeet CPU `Yeah / Yep / Yes -> Да` WITHOUT weakening EMPTY_RECYCLE_BIN
    for tok in ("yeah", "yep", "yes"):
        assert tok in skynet_voice.VOICE_APPROVE_PHRASES
        assert tok in skynet_voice.VOICE_UPDATE_APPROVE_PHRASES
        assert tok not in skynet_voice.VOICE_RECYCLE_APPROVE_PHRASES
        assert skynet_voice.normalize_voice_decision(tok, skill="CLOSE_APP") == "approve"
        assert skynet_voice.normalize_voice_update_decision(tok) == "approve"
        assert skynet_voice.normalize_voice_decision(tok, skill="EMPTY_RECYCLE_BIN") is None

    return {
        "voice_history_limits": {"4K": 20, "16K": 60, "32K": 120, "cpu_1_7b": 20},
        "r42_history_persisted": True,
        "negation_filter_verified": True,
        "bidirectional_interruption_verified": True,
        "bilingual_yeah_without_recycle_weakening": True,
    }


# ===========================================================================
# GROUP 4: NBRB Priority, Country Metonymy, RU Word Numerals, Contextual Web
# ===========================================================================

def check_group4_nbrb_metonymy_and_contextual_web(app: QApplication, assets: Assets) -> dict:
    sample_cbr = json.dumps(
        {
            "Date": "2026-12-30T11:30:00+03:00",
            "Valute": {
                "USD": {"CharCode": "USD", "Nominal": 1, "Name": "Доллар США", "Value": 82.0},
                "EUR": {"CharCode": "EUR", "Nominal": 1, "Name": "Евро", "Value": 88.0},
                "BYN": {"CharCode": "BYN", "Nominal": 1, "Name": "Белорусский рубль", "Value": 27.50},
                "CNY": {"CharCode": "CNY", "Nominal": 1, "Name": "Китайский юань", "Value": 12.10},
                "PLN": {"CharCode": "PLN", "Nominal": 1, "Name": "Польский злотый", "Value": 20.50},
            },
        },
        ensure_ascii=False,
    )
    sample_nbrb = json.dumps(
        [
            {"Cur_Abbreviation": "USD", "Cur_Scale": 1, "Cur_Name": "Доллар США", "Cur_OfficialRate": 3.0100, "Date": "2026-12-30T00:00:00"},
            {"Cur_Abbreviation": "EUR", "Cur_Scale": 1, "Cur_Name": "Евро", "Cur_OfficialRate": 3.2200, "Date": "2026-12-30T00:00:00"},
            {"Cur_Abbreviation": "RUB", "Cur_Scale": 100, "Cur_Name": "Российских рублей", "Cur_OfficialRate": 3.6800, "Date": "2026-12-30T00:00:00"},
            {"Cur_Abbreviation": "CNY", "Cur_Scale": 10, "Cur_Name": "Китайских юаней", "Cur_OfficialRate": 4.2000, "Date": "2026-12-30T00:00:00"},
            {"Cur_Abbreviation": "PLN", "Cur_Scale": 10, "Cur_Name": "Польских злотых", "Cur_OfficialRate": 7.5000, "Date": "2026-12-30T00:00:00"},
        ],
        ensure_ascii=False,
    )

    # 4A. Direct NBRB (`api.nbrb.by`) priority for Belarus queries even when CBR is also available
    call_order: list[str] = []

    def _both_banks_fetch(url: str) -> str:
        call_order.append(url)
        if url == NBRB_DAILY_JSON_URL:
            return sample_nbrb
        if url == CBR_DAILY_JSON_URL:
            return sample_cbr
        return ""

    q_by_words = "сколько за сто рублей России дадут в Беларуси?"
    assert is_currency_rate_query_v2(q_by_words) is True
    res_by = fetch_web_grounding_v2(q_by_words, smoke=True, fetcher_fn=_both_banks_fetch)
    assert res_by.ok and res_by.domains == ("api.nbrb.by",), f"Expected api.nbrb.by first, got {res_by}"
    assert call_order == [NBRB_DAILY_JSON_URL], f"api.nbrb.by MUST be called first: {call_order}"
    assert "ТОЧНЫЙ РАСЧЁТ ПО ЗАПРОСУ: 100 RUB (российских рублей) = 3.68 BYN" in res_by.context_text
    assert "Официальные курсы Нацбанка РБ в BYN:" in res_by.context_text

    # Fallback to CBR if NBRB fails
    res_by_fb = fetch_web_grounding_v2(
        q_by_words,
        smoke=True,
        fetcher_fn=lambda u: sample_cbr if u == CBR_DAILY_JSON_URL else (_ for _ in ()).throw(OSError("nbrb_down")),
    )
    assert res_by_fb.ok and res_by_fb.domains == ("cbr-xml-daily.ru",)

    # 4B. Country metonymy + compound Russian word numerals («сто пятьдесят рублей» -> 150)
    for met_q in (
        "курс России в Беларуси",
        "курс Америки сегодня",
        "курс США к рублю",
        "курс Китая сейчас",
        "курс Польши",
        "курс злотого",
    ):
        assert is_currency_rate_query_v2(met_q) is True, f"Metonymy missed: {met_q!r}"

    for non_fx in ("кто сейчас президент США", "какая погода в Беларуси", "новости Китая сегодня"):
        assert is_currency_rate_query_v2(non_fx) is False, f"Metonymy false positive on: {non_fx!r}"

    res_150 = fetch_web_grounding_v2(
        "сколько за сто пятьдесят рублей России дадут в Беларуси?",
        smoke=True,
        fetcher_fn=_both_banks_fetch,
    )
    assert res_150.ok and "ТОЧНЫЙ РАСЧЁТ ПО ЗАПРОСУ: 150 RUB (российских рублей) = 5.52 BYN" in res_150.context_text

    # 4C. Contextual web grounding `resolve_contextual_web_query_v2` on follow-ups
    hist_by = [
        {"role": "user", "content": "Какой курс российского рубля в Беларуси?"},
        {"role": "assistant", "content": "Сейчас проверю официальный курс Нацбанка РБ."},
    ]
    ok1, merged1 = resolve_contextual_web_query_v2("А может ты проверишь?", hist_by)
    assert ok1 is True and "беларус" in merged1.lower()
    ok2, merged2 = resolve_contextual_web_query_v2("Проверь сама", hist_by)
    assert ok2 is True and "рубл" in merged2.lower()
    ok3, merged3 = resolve_contextual_web_query_v2("А за сто рублей?", hist_by)
    assert ok3 is True and "беларус" in merged3.lower() and "сто рублей" in merged3.lower()
    ok4, merged4 = resolve_contextual_web_query_v2("А к доллару?", hist_by)
    assert ok4 is True and "доллар" in merged4.lower() and "беларус" in merged4.lower()

    hist_plain = [
        {"role": "user", "content": "Объясни теорему Пифагора"},
        {"role": "assistant", "content": "Сумма квадратов катетов равна квадрату гипотенузы."},
    ]
    ok_no, _ = resolve_contextual_web_query_v2("Расскажи подробнее", hist_plain)
    assert ok_no is False, "Plain math follow-up without check request must not hit web!"

    # System prompt with web_context explicitly forbids false "Я не имею доступа к интернету"
    sys_p = build_cognitive_system_prompt(mode="voice", web_context=res_by.context_text)
    assert "НИКОГДА не отвечай «Я не имею доступа к интернету»" in sys_p

    # 4D. End-to-end integration in BOTH voice (`start_cognitive_voice_turn`) and `CoreChatPage._submit_cognitive`
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0943-web-" + token()[:8], now)
        with closing(host):
            try:
                shell._allow_cognitive_in_smoke = True
                shell._cognitive_voice_history = list(hist_by)
                voice_web_ctxs: list[str] = []
                shell._web_fetcher_fn = _both_banks_fetch

                def _voice_gen(prompt, **kw):
                    voice_web_ctxs.append(str(kw.get("web_context") or ""))
                    return CognitiveReply(ok=True, text="За 100 российских рублей выйдет 3,68 белорусских рубля.", backend="moe_35b")

                with patch.object(shell.cognitive_core, "is_available", return_value=True), \
                     patch.object(shell.cognitive_core, "resolve_effective_backend", return_value="moe_35b"), \
                     patch.object(shell.cognitive_core, "generate_stream", side_effect=_voice_gen):
                    shell.start_cognitive_voice_turn("А за сто рублей?", source="voice")
                    t_end = time.monotonic() + 5.0
                    while shell._cognitive_active and time.monotonic() < t_end:
                        _pump(app, 2)
                        time.sleep(0.01)
                assert voice_web_ctxs and "api.nbrb.by" in voice_web_ctxs[0] and "3.68 BYN" in voice_web_ctxs[0]

                # Now verify `CoreChatPage._submit_cognitive` on follow-up «А может ты проверишь?»
                cp = shell.chat_page
                cp.ensure_open()
                cp.chk_web_search.setChecked(True)
                cp._web_fetcher_fn = _both_banks_fetch
                did = cp.dialogs.currentData()
                with cp.db:
                    cp.db.execute(
                        "INSERT INTO turns(dialog,version,implementation,snapshot,question,reply,state,answer,diagnostic) "
                        "VALUES (?,?,?,?,?,?,?,?,?)",
                        (did, "cognitive-v2", "moe_35b", "Qwen3.6-35B-A3B", "Сколько за сто рублей России в Беларуси?", None, "cognitive", "Сейчас проверю.", "{}"),
                    )
                chat_web_ctxs: list[str] = []

                def _chat_gen(prompt, **kw):
                    chat_web_ctxs.append(str(kw.get("web_context") or ""))
                    return CognitiveReply(ok=True, text="По курсу Нацбанка РБ: 100 RUB = 3,68 BYN.", backend="moe_35b")

                with patch.object(shell.cognitive_core, "is_available", return_value=True), \
                     patch.object(shell.cognitive_core, "generate_stream", side_effect=_chat_gen):
                    cp._submit_cognitive("А может ты проверишь?")
                    t_end = time.monotonic() + 5.0
                    while cp._active_cognitive is not None and time.monotonic() < t_end:
                        _pump(app, 2)
                        time.sleep(0.01)
                assert chat_web_ctxs and "api.nbrb.by" in chat_web_ctxs[0] and "3.68 BYN" in chat_web_ctxs[0]
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {
        "nbrb_primary_for_belarus": True,
        "country_metonymy_and_ru_numerals_ok": True,
        "contextual_web_voice_and_chat_ok": True,
    }


# ===========================================================================
# GROUP 5: Safe 8 s «Окно живой беседы» with Triple Shield & Settings Toggle
# ===========================================================================

def check_group5_live_dialogue_window_triple_shield(app: QApplication, assets: Assets) -> dict:
    assert DEFAULT_DIALOGUE_FOLLOWUP_WINDOW is True and DIALOGUE_FOLLOWUP_SECONDS == 8
    assert classify_dialogue_followup_input_v2("спасибо") == "close"
    assert classify_dialogue_followup_input_v2("всё спасибо") == "close"
    assert classify_dialogue_followup_input_v2("понял") == "close"
    assert classify_dialogue_followup_input_v2("хватит") == "close"
    assert classify_dialogue_followup_input_v2("ага") == "noise"
    assert classify_dialogue_followup_input_v2("угу") == "noise"
    assert classify_dialogue_followup_input_v2("мм") == "noise"
    assert classify_dialogue_followup_input_v2("блин") == "noise"
    assert classify_dialogue_followup_input_v2("да") == "noise"
    # Stage A.1 Shield 2 semantic coherence filter: reject household/third-party/video remarks
    for household_noise in (
        "чайник закипел на кухне",
        "дверь прикрой в коридоре",
        "подожди секунду, сейчас приду",
        "подписывайтесь на канал",
        "ставьте лайки и жмите колокольчик",
        "всем привет с вами снова",
        "мам, я скоро подойду",
        "алло, я перезвоню позже",
        "пацаны заходите в лобби",
    ):
        assert classify_dialogue_followup_input_v2(household_noise) == "noise", (
            f"Shield 2 MUST reject household/video remark: {household_noise!r}"
        )
    # Positive continuation markers: questions, dialogue connectives/objections, and lexical overlap with prior turn
    assert classify_dialogue_followup_input_v2("А сколько это будет в евро?") == "continue"
    assert classify_dialogue_followup_input_v2("расскажи подробнее") == "continue"
    assert classify_dialogue_followup_input_v2("нет, я про Беларусь") == "continue"
    assert classify_dialogue_followup_input_v2("проверь курс доллара") == "continue"
    assert classify_dialogue_followup_input_v2(
        "про белорусские рубли уточнение",
        last_user_prompt="Какой курс рубля в Беларуси?",
        last_assistant_reply="100 российских рублей равны 3,67 белорусских рубля.",
    ) == "continue"

    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0943-df-" + token()[:8], now)
        with closing(host):
            try:
                sp = shell.settings_page
                exp = shell.expanded
                exp.show()
                exp.select_page("settings")
                _pump(app, 4)

                # 5A. Toggle in SettingsPage Card 1 (`dialogue_followup_window`), strictly 3 cards in Zero-Vosk
                assert "dialogue_followup_window" in sp._controls
                chk_df = sp._controls["dialogue_followup_window"]
                assert "8 с" in chk_df.text() and chk_df.isChecked() is True
                vis_cards = {
                    lbl.text()
                    for lbl in sp.findChildren(QLabel, "SectionCap")
                    if lbl.parent() is not None and lbl.parent().objectName() == "PanelCard" and lbl.isVisible()
                }
                assert len(vis_cards) == 3, f"Expected 3 visible cards in SettingsPage, got {vis_cards}"

                # Save toggle OFF -> persists R42 in voice_prefs.json and applies immediately without restart
                chk_df.setChecked(False)
                sp.save_settings()
                assert desk.options["dialogue_followup_window"] is False
                assert load_voice_prefs(host.profile.path)["dialogue_followup_window"] is False
                chk_df.setChecked(True)
                sp.save_settings()
                assert desk.options["dialogue_followup_window"] is True
                assert load_voice_prefs(host.profile.path)["dialogue_followup_window"] is True

                # 5B. Window opens for 8 s after Cognitive voice reply & Stage shows `Живая беседа · 8 с`
                desk.standby = True
                exp.select_page("commands")
                assert shell.open_dialogue_followup_window(8) is True
                _pump(app, 3)
                assert shell.is_dialogue_followup_open() is True
                assert shell.state.dialogue_followup_active is True
                assert shell.state.dialogue_followup_remaining_sec == 8
                assert "Живая беседа · 8 с" in exp.voice_sub.text()

                # 5C. SHIELD 1: Unprefixed OS command (`status="PROPOSED"` + `"review": uid`) -> 0 review() calls, discard_preview() called, 0 TTS!
                review_calls: list[str] = []
                discard_calls: list[str] = []
                tts_calls: list[str] = []
                with patch.object(desk.client, "invoke", side_effect=lambda *a, **kw: review_calls.append(str(a))), \
                     patch.object(desk.client.voice, "discard_preview", side_effect=lambda u: discard_calls.append(str(u))), \
                     patch.object(desk, "speak_reply", side_effect=lambda *a, **kw: tts_calls.append(str(a))):
                    shell.handle_voice_result(
                        {
                            "status": "PROPOSED",
                            "review": "uid-danger-bin",
                            "text": "очисти корзину",
                            "had_wake_prefix": False,
                        },
                        raw_result="очисти корзину",
                        from_dialogue_followup=True,
                    )
                assert review_calls == [], f"SHIELD 1 BREACH: review() invoked without 'Скайнет': {review_calls}"
                assert discard_calls == ["uid-danger-bin"], f"discard_preview not called: {discard_calls}"
                assert tts_calls == [], f"SHIELD 1 must stay silent (0 TTS): {tts_calls}"
                assert shell.is_dialogue_followup_open() is False

                # Explicit «Скайнет, ...» (`had_prefix=True`) closes dialogue window and executes normally!
                assert shell.open_dialogue_followup_window(8) is True
                handled_prefix = []
                with patch.object(shell, "_run_time_date_command", side_effect=lambda *a, **kw: handled_prefix.append(a)):
                    shell.handle_voice_result(
                        {
                            "status": "VOICE_SHELL_COMMAND",
                            "kind": "clock",
                            "target": "time",
                            "text": "который час",
                            "had_wake_prefix": True,
                        },
                        raw_result="Скайнет, который час",
                        from_dialogue_followup=True,
                    )
                assert len(handled_prefix) == 1 and shell.is_dialogue_followup_open() is False

                # 5D. SHIELD 2: Closing phrase, short noise & household/video remarks -> silent close (0 TTS, 0 LLM)
                for noise_or_close in (
                    "спасибо",
                    "хватит",
                    "ага",
                    "мм",
                    "блин",
                    "да",
                    "чайник закипел на кухне",
                    "подожди секунду, сейчас приду",
                    "подписывайтесь на канал",
                ):
                    assert shell.open_dialogue_followup_window(8) is True
                    tts_noise: list[str] = []
                    llm_noise: list[str] = []
                    shell._allow_cognitive_in_smoke = True
                    with patch.object(desk, "speak_reply", side_effect=lambda *a, **kw: tts_noise.append(str(a))), \
                         patch.object(shell, "start_cognitive_voice_turn", side_effect=lambda p, **kw: (llm_noise.append(p), True)[1]):
                        shell.handle_voice_result(
                            {"status": "IGNORED", "text": noise_or_close, "had_wake_prefix": False},
                            raw_result=noise_or_close,
                            from_dialogue_followup=True,
                        )
                    assert shell.is_dialogue_followup_open() is False and tts_noise == [] and llm_noise == [], (
                        f"Shield 2 failed for {noise_or_close!r}: tts={tts_noise}, llm={llm_noise}"
                    )

                assert shell.open_dialogue_followup_window(8) is True
                shell._allow_cognitive_in_smoke = True
                started_cont: list[str] = []
                with patch.object(shell.cognitive_core, "is_available", return_value=True), \
                     patch.object(shell, "start_cognitive_voice_turn", side_effect=lambda p, **kw: (started_cont.append(p), True)[1]):
                    shell.handle_voice_result(
                        {"status": "IGNORED", "text": "а сколько это будет в евро?", "had_wake_prefix": False},
                        raw_result="а сколько это будет в евро?",
                        from_dialogue_followup=True,
                    )
                assert started_cont == ["а сколько это будет в евро?"]

                # 5D-A1 (Stage A.1): Bidirectional TTS <-> Dialogue Window thread-race regression tests!
                # Race A: `speak` completes BEFORE `_on_cognitive_voice_finished` arrives, so `orig_completed`
                # already launched a deaf `address`-worker -> `_on_cognitive_voice_finished` must preempt `address`
                # and transition cleanly into `listen`!
                shell.close_dialogue_followup_window()
                desk.standby = True
                shell._cognitive_run_id += 1
                rid_a = shell._cognitive_run_id
                shell._cognitive_active = True
                shell._cognitive_prompt = "Какой курс в Беларуси?"
                shell._cognitive_source = "voice"
                shell._cognitive_audio_inflight_run_id = rid_a
                shell._cognitive_audio_done_run_id = 0
                shell._dialogue_followup_pending_after_speak = False

                # Step A1: `speak` completes first (before `_on_cognitive_voice_finished`!)
                desk.completed("speak", None, True)
                assert shell._cognitive_audio_inflight_run_id == 0
                assert shell._cognitive_audio_done_run_id == rid_a
                assert shell.is_dialogue_followup_open() is False

                # Simulate that `orig_completed` started a deaf `address`-worker
                addr_stop = AudioRun("address")
                desk.worker = object()
                desk.stop_event = addr_stop
                desk.client.voice.listener = "active-address-listener"
                resumed_ms: list[int] = []
                with patch.object(desk, "refresh_audio"), \
                     patch.object(desk, "schedule_resume", side_effect=lambda ms: resumed_ms.append(int(ms))):
                    shell._on_cognitive_voice_finished(
                        rid_a,
                        CognitiveReply(ok=True, text="100 рублей России равны 3,67 белорусского рубля.", backend="moe_35b"),
                    )
                assert shell.is_dialogue_followup_open() is True, "Race A: dialogue window failed to open!"
                assert addr_stop.is_set() is True, "Race A: active `address`-worker was NOT preempted!"
                assert desk.client.voice.listener is None
                assert resumed_ms and resumed_ms[-1] <= 40

                # Once preempted `address`-worker clears, `desk.listen()` must launch `listen` (NOT `address`)!
                desk.speech.name = desk.options.get("model", "small")
                desk.worker = None
                desk.stop_event = None
                launched_audio: list[str] = []

                def _fake_audio_listen(kind, fn, wake=True, monitor=False):
                    launched_audio.append(kind)
                    desk.worker = object()
                    desk.stop_event = AudioRun(kind)

                with patch.object(desk, "audio", side_effect=_fake_audio_listen):
                    desk.listen()
                assert launched_audio == ["listen"] and shell._dialogue_followup_listening is True
                desk.worker = None
                desk.stop_event = None
                shell.close_dialogue_followup_window()

                # Race B: `_on_cognitive_voice_finished` arrives WHILE `_attach_cognitive_stream_audio` is still
                # waiting (20 ms retry timer, old worker draining) -> window MUST NOT open early!
                shell._cognitive_run_id += 1
                rid_b = shell._cognitive_run_id
                shell._cognitive_active = True
                shell._cognitive_prompt = "Расскажи про Python."
                shell._cognitive_source = "voice"
                shell._cognitive_audio_inflight_run_id = rid_b
                shell._cognitive_audio_done_run_id = 0
                shell._dialogue_followup_pending_after_speak = False
                old_stop = AudioRun("listen")
                desk.worker = object()
                desk.stop_event = old_stop
                shell._on_cognitive_voice_finished(
                    rid_b,
                    CognitiveReply(ok=True, text="Python — динамический язык программирования.", backend="cuda_8b"),
                )
                assert shell.is_dialogue_followup_open() is False, "Race B: window opened BEFORE TTS started!"
                assert shell._dialogue_followup_pending_after_speak is True

                # Now `speak` attaches and finishes -> window opens immediately!
                desk.worker = None
                desk.stop_event = None
                desk.completed("speak", None, True)
                assert shell.is_dialogue_followup_open() is True, "Race B: window did not open after TTS completed!"
                assert shell._cognitive_audio_inflight_run_id == 0
                shell.close_dialogue_followup_window()

                # 5E. SHIELD 3: Game immunity in both `light_3d` and `heavy_3d`!
                for tier_lvl in ("light_3d", "heavy_3d"):
                    shell._last_gaming_load_level = "none"
                    assert shell.open_dialogue_followup_window(8) is True
                    with patch.object(shell, "_current_gaming_load_level", return_value=tier_lvl):
                        assert shell.can_open_dialogue_followup_window() is False
                        assert shell.is_dialogue_followup_open() is False
                        with patch("skynet.nlu.reply_variants_v2.detect_gaming_foreground", return_value=True), \
                             patch("skynet.nlu.reply_variants_v2.detect_running_game_process_v2", return_value=""):
                            shell._poll_gaming_vram_guard(force=True)
                        assert shell._dialogue_followup_open is False
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {
        "settings_toggle_and_r42_pref_ok": True,
        "shield_1_os_command_blocked_0_review": True,
        "shield_2_noise_and_close_silent_0_tts": True,
        "shield_3_game_immunity_light_and_heavy": True,
    }


# ===========================================================================
# GROUP 6: Unified Memory in LearningPage, AppData Hygiene, 4x 125% DPI PNGs
# ===========================================================================

def check_group6_unified_memory_and_appdata_cleanup(app: QApplication, assets: Assets) -> dict:
    # 6A. Unified home «Что я помню» inside LearningPage + zero duplicates + pixel contrast 100% & 125% DPI
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0943-mem-" + token()[:8], now)
        with closing(host):
            try:
                exp = shell.expanded
                cp = shell.chat_page
                lp = shell.learning_page
                sp = shell.settings_page
                exp.resize(1180, 660)
                exp.show()
                _pump(app, 5)

                # Assert zero duplicate links anywhere
                assert not hasattr(cp, "btn_memory_view")
                assert not hasattr(cp, "workspace_stack")
                assert not hasattr(sp, "btn_open_memory")
                assert not hasattr(sp, "memory_count_label")
                assert not hasattr(lp, "btn_open_memory")

                pop = exp.open_sections_popover()
                _pump(app, 4)
                assert len(pop.tiles) == 6
                assert not hasattr(pop, "btn_open_memory")
                assert pop.tiles["learning"].subtitle_text == "Память и личные фразы"
                pop.hide()

                # Add, inline-edit, pixel contrast, delete + restore directly in LearningPage
                exp.select_page("learning")
                lp.focus_memory_card()
                _pump(app, 4)
                lp.memory_add_input.setText("Основной монитор 3440×1440 и видеокарта RTX 5070 Ti.")
                assert lp.add_manual_memory_fact() is True
                _pump(app, 4)
                assert "ЧТО Я ПОМНЮ (1)" in lp.memory_card_cap.text()

                card0 = lp._memory_card_widgets[0]
                QTest.mouseClick(card0.btn_edit, Qt.LeftButton)
                _pump(app, 4)
                assert card0.edit_box.isVisible() and card0.edit_box.objectName() == "MemoryEditBox"
                c_100 = _measure_button_contrast(card0.btn_save)
                assert c_100["median_green"] >= 155.0 and c_100["delta_lum"] >= 110.0, c_100
                card0.edit_input.setText("Основной монитор 3440×1440 (165 Гц) и видеокарта RTX 5070 Ti.")
                QTest.mouseClick(card0.btn_save, Qt.LeftButton)
                _pump(app, 4)
                assert any("165 Гц" in f.fact_text for f in lp._memory_store().list_facts())

                QTest.mouseClick(lp._memory_card_widgets[0].btn_delete, Qt.LeftButton)
                _pump(app, 4)
                assert lp.memory_undo_bar.isVisible() and "ЧТО Я ПОМНЮ (0)" in lp.memory_card_cap.text()
                QTest.mouseClick(lp.btn_restore_memory_fact, Qt.LeftButton)
                _pump(app, 4)
                assert not lp.memory_undo_bar.isVisible() and "ЧТО Я ПОМНЮ (1)" in lp.memory_card_cap.text()

                # Voice/text «открой память» -> opens LearningPage scrolled to top + neutral reply
                exp.select_page("commands")
                _pump(app, 3)
                assert is_open_memory_screen_command_v2("Скайнет, покажи что ты помнишь") is True
                shell.submit_command("Скайнет, открой память")
                _pump(app, 4)
                assert exp.current_page == "learning" and lp.scroll.verticalScrollBar().value() == 0
                for _ in range(6):
                    rep = shell._pick_open_memory_reply()
                    assert "шпаргалк" not in rep.lower()

                # Laptop 1280x552 height budget <= 494 px across ALL pages
                exp.set_workarea(QRect(0, 0, 1280, 552))
                for pk in ("commands", "reminders", "chat", "learning", "capture", "tunnels", "settings", "diagnostics"):
                    exp.select_page(pk)
                    _pump(app, 3)
                    mh = exp.minimumSizeHint().height()
                    assert mh <= 494, f"Page {pk!r} min_h={mh} > 494"
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    # 6B. True 125% DPI subprocess check for `btn_save` contrast & `SectionsPopover` tile margins (`tm >= 4 px`)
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
        "import desktop0943_checks as d43\n"
        "from PySide6.QtCore import Qt\n"
        "from PySide6.QtTest import QTest\n"
        "from PySide6.QtWidgets import QApplication\n"
        "app = QApplication([])\n"
        f"assets = d43._find_assets(Path({str(DEFAULT_STAND)!r}))\n"
        "now = [d43.START_CLOCK]\n"
        "with d43._isolated_lab():\n"
        "    host, desk, shell = d43._make_shell(app, assets, 'dpi125-d0943', now)\n"
        "    with closing(host):\n"
        "        exp = shell.expanded\n"
        "        exp.resize(1180, 660); exp.show(); d43._pump(app, 5)\n"
        "        lp = shell.learning_page\n"
        "        lp._memory_store().add_fact('Проверка 125% DPI контраста кнопки Сохранить.', source='manual')\n"
        "        exp.select_page('learning'); lp.focus_memory_card(); d43._pump(app, 5)\n"
        "        card0 = lp._memory_card_widgets[0]\n"
        "        QTest.mouseClick(card0.btn_edit, Qt.LeftButton); d43._pump(app, 5)\n"
        "        contrast = d43._measure_button_contrast(card0.btn_save)\n"
        "        exp.select_page('commands'); d43._pump(app, 4)\n"
        "        pop = exp.open_sections_popover(); d43._pump(app, 4)\n"
        "        tms = {k: (t._sub_lbl.width() - t._sub_lbl.fontMetrics().horizontalAdvance(t._sub_lbl.text())) for k, t in pop.tiles.items()}\n"
        "        pop.hide()\n"
        "        shell.shutdown(); desk.exit()\n"
        "        print(json.dumps({'contrast_125': contrast, 'tile_margins_125': tms}))\n"
    )
    res_125 = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", probe_125],
        cwd=str(ROOT),
        env=dpi_env,
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert res_125.returncode == 0, f"125% DPI probe failed: {res_125.stderr}"
    data_125 = json.loads(res_125.stdout.strip().splitlines()[-1])
    c_125 = data_125["contrast_125"]
    assert c_125["median_green"] >= 155.0 and c_125["delta_lum"] >= 110.0, c_125
    for tk, tm in data_125["tile_margins_125"].items():
        assert tm >= 4, f"125% DPI tile {tk!r} clipped: tm={tm}"

    # 6C. `ops/cleanup_lab.py --clean-appdata-history --dry-run` safety on isolated synthetic AppData tree
    import cleanup_lab

    with tempfile.TemporaryDirectory(prefix="d0943-appdata-") as tmp:
        root = Path(tmp)
        ad = root / "LocalAppData"
        lab_pkg = ad / "SkynetVS-Packages" / "lab"
        inst = lab_pkg / "0123456789abcdef01234567"
        dl = lab_pkg / "downloads"
        srv = ad / "SkynetVS-Server"
        deploy = srv / "deploy"
        profiles = ad / "SkynetVS-Profiles" / "foundation-owner"
        for d in (
            inst / "aaaaaaaaaaaaaaaaaaaa",
            inst / "bbbbbbbbbbbbbbbbbbbb",
            inst / "cccccccccccccccccccc",
            dl,
            srv / "catalog",
            srv / "catalog-0.9.42-aaa",
            srv / "catalog-0.9.41-bbb",
            srv / "catalog-0.9.40-ccc",
            srv / "catalog-0.9.39-ddd",
            deploy / "live-compose",
            deploy / "updates-0.9.42",
            deploy / "updates-0.9.41",
            deploy / "updates-0.9.40",
            profiles,
        ):
            d.mkdir(parents=True, exist_ok=True)
        (inst / "active.json").write_text(
            json.dumps({"active": "aaaaaaaaaaaaaaaaaaaa1111", "previous": "bbbbbbbbbbbbbbbbbbbb2222"}),
            encoding="utf-8",
        )
        (deploy / "live-compose" / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
        (profiles / "state.sqlite3").write_text("owner-data", encoding="utf-8")
        for zname in (
            "SkynetVS-0.9.42-aaaaaaaaaaaaaaaa.zip",
            "SkynetVS-0.9.41-bbbbbbbbbbbbbbbb.zip",
            "SkynetVS-0.9.40-cccccccccccccccc.zip",
        ):
            (dl / zname).write_bytes(b"PK\x05\x06" + b"\x00" * 18)

        # Pretend Docker mounts catalog-0.9.40-ccc -> must stay hard-protected!
        fake_mounts = [("skynetvs-updates-1", str(srv / "catalog-0.9.40-ccc"))]
        with patch.object(cleanup_lab, "_collect_docker_mount_paths", return_value=(fake_mounts, True, [])):
            ad_plan = cleanup_lab.plan_appdata_history_cleanup(ad, keep_latest_catalogs=2, skip_docker_check=False)

        del_slots = {p.name for p in ad_plan["deletions"]["appdata_old_slot"]}
        del_zips = {p.name for p in ad_plan["deletions"]["appdata_old_zip"]}
        del_cats = {p.name for p in ad_plan["deletions"]["appdata_old_catalog"]}
        del_deps = {p.name for p in ad_plan["deletions"]["appdata_old_deploy"]}
        assert del_slots == {"cccccccccccccccccccc"}, f"Wrong slot cleanup plan: {del_slots}"
        assert del_zips == {"SkynetVS-0.9.40-cccccccccccccccc.zip"}, f"Wrong zip cleanup plan: {del_zips}"
        assert del_cats == {"catalog-0.9.39-ddd"}, f"Wrong catalog cleanup plan (docker mount must survive!): {del_cats}"
        assert del_deps == {"updates-0.9.40"}, f"Wrong deploy cleanup plan (compose dir must survive!): {del_deps}"
        all_del_str = " ".join(str(p) for grp in ad_plan["deletions"].values() for p in grp)
        assert "SkynetVS-Profiles" not in all_del_str
        assert "SkynetVS-Installers" not in all_del_str

        # Run CLI in default --dry-run mode with --clean-appdata-history -> 0 files deleted!
        lab_fake = root / "FakeLab"
        lab_fake.mkdir()
        fake_orphan = lab_fake / "d0943-orphan-temp-test"
        fake_orphan.mkdir()
        rc = cleanup_lab.main(
            [
                "--lab-root", str(lab_fake),
                "--dry-run",
                "--clean-appdata-history",
                "--keep-latest-catalogs", "2",
                "--appdata-root", str(ad),
                "--skip-docker-check",
            ]
        )
        assert rc == 0
        assert (inst / "cccccccccccccccccccc").is_dir(), "--dry-run must NOT delete anything!"
        assert (profiles / "state.sqlite3").is_file()

        # Stage A.1: `--appdata-only --apply` cleans ONLY AppData history and leaves D:\SkynetVS-Lab 100% untouched!
        rc_only = cleanup_lab.main(
            [
                "--lab-root", str(lab_fake),
                "--appdata-only",
                "--apply",
                "--keep-latest-catalogs", "2",
                "--appdata-root", str(ad),
                "--skip-docker-check",
            ]
        )
        assert rc_only == 0
        assert fake_orphan.is_dir(), "--appdata-only MUST NOT touch D:\\SkynetVS-Lab stands/temps!"
        assert not (inst / "cccccccccccccccccccc").exists(), "--appdata-only --apply should remove old slot"
        assert (inst / "aaaaaaaaaaaaaaaaaaaa").is_dir() and (inst / "bbbbbbbbbbbbbbbbbbbb").is_dir()
        assert (profiles / "state.sqlite3").is_file()
        assert (deploy / "live-compose" / "docker-compose.yml").is_file()

    return {
        "unified_home_learning_verified": True,
        "btn_save_contrast_100dpi": c_100,
        "btn_save_contrast_125dpi": c_125,
        "tile_margins_125dpi": data_125["tile_margins_125"],
        "appdata_cleanup_dry_run_safe": True,
    }


def _export_renders_in_current_process(app: QApplication, assets: Assets, out_dir: Path) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []

    def _save(widget, fname: str) -> None:
        _pump(app, 6)
        dest = out_dir / fname
        assert widget.grab().save(str(dest), "PNG"), f"Failed to save {dest}"
        saved.append(str(dest))

    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(
            app,
            assets,
            "d0943-ren-" + token()[:8],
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

                # Seed realistic memory facts directly in unified LearningPage home
                st = lp._memory_store()
                st.add_fact("Владельца зовут Сергей, основной рабочий монитор 3440×1440 и RTX 5070 Ti.", source="voice")
                st.add_fact("Для вопросов по Беларуси использовать официальный курс Нацбанка РБ (api.nbrb.by).", source="chat")
                st.add_fact("В лёгких 3D-играх при запасе VRAM >= 9 ГБ и GPU < 60% разрешён Qwen3.6-35B MoE.", source="manual")

                # 1) LearningPage with open inline-editing of a memory fact (emerald Save button)
                exp.select_page("learning")
                lp.focus_memory_card()
                _pump(app, 6)
                card0 = lp._memory_card_widgets[0]
                QTest.mouseClick(card0.btn_edit, Qt.LeftButton)
                card0.edit_input.deselect()
                _save(exp, "render_0943_learning_memory_edit_125dpi.png")

                # 2) SettingsPage Card 1 with new «Окно живой беседы (8 с после ответа без „Скайнет“)» toggle
                exp.setMaximumSize(16777215, 16777215)
                exp.resize(1180, 820)
                exp.select_page("settings")
                sp.sync_from_options()
                _pump(app, 6)
                df_w = sp._controls["dialogue_followup_window"]
                y_top = max(0, df_w.mapTo(sp.scroll.widget(), QPoint(0, 0)).y() - 180)
                sp.scroll.verticalScrollBar().setValue(y_top)
                _save(exp, "render_0943_settings_dialogue_window_125dpi.png")

                # 3) CoreChatPage clean header (zero duplicate memory button)
                exp.resize(1180, 680)
                exp.select_page("chat")
                cp.ensure_open()
                cp.set_chat_brain_mode("moe_35b")
                _save(exp, "render_0943_chat_clean_header_125dpi.png")

                # 4) Main Stage with live dialogue indicator «Живая беседа · 8 с»
                exp.select_page("commands")
                desk.standby = True
                shell.state.voice_allowed = True
                shell.state.last_user_text = "Сколько за сто рублей России дадут в Беларуси?"
                shell.state.last_result_text = (
                    "По официальному курсу Нацбанка РБ за 100 российских рублей выйдет 3,68 белорусских рубля."
                )
                shell.open_dialogue_followup_window(8)
                _save(exp, "render_0943_stage_live_dialogue_125dpi.png")
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)
    return saved


def export_renders_125dpi(out_dir: Path, stand: Path) -> list[str]:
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
        timeout=90,
    )
    assert res.returncode == 0, f"125% DPI render subprocess failed:\n{res.stdout}\n{res.stderr}"
    return json.loads(res.stdout.strip().splitlines()[-1])


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.43 Lab Stage A verification checks")
    parser.add_argument("--stand", type=Path, default=DEFAULT_STAND)
    parser.add_argument("--render-dir", type=Path, default=None)
    parser.add_argument("--only-renders", action="store_true")
    args = parser.parse_args()

    if args.only_renders:
        out_dir = args.render_dir or (args.stand / "renders-0943")
        app = QApplication.instance() or QApplication([])
        saved = _export_renders_in_current_process(app, _find_assets(args.stand), out_dir)
        print(json.dumps(saved, ensure_ascii=False))
        return 0

    app = QApplication.instance() or QApplication([])
    assets = _find_assets(args.stand)
    results = {
        "group1_ram_diet": check_group1_ram_diet_and_integrity(args.stand),
        "group2_game_guard": check_group2_three_tier_game_guard(app, assets),
        "group3_voice_history_and_filters": check_group3_voice_history_negation_and_interruption(app, assets),
        "group4_nbrb_and_contextual_web": check_group4_nbrb_metonymy_and_contextual_web(app, assets),
        "group5_live_dialogue_window": check_group5_live_dialogue_window_triple_shield(app, assets),
        "group6_unified_memory_and_cleanup": check_group6_unified_memory_and_appdata_cleanup(app, assets),
    }
    if args.render_dir is not None:
        results["renders_125dpi"] = export_renders_125dpi(args.render_dir, args.stand)
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
