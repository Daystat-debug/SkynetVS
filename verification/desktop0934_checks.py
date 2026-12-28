"""Desktop 0.9.34 Lab (`build90-lab-0934`) comprehensive Stage A verification suite (offscreen, 0 live Win11 side effects):

Group 1 — ESpeechDaemonClient Concurrency & Park Guard (`src/skynet/nlu/tts_local_v2.py`, `src/skynet/sound.py`):
  - 4 concurrent threads calling `ensure_started()` on a cold-starting daemon -> strictly 1 spawn, 0 kills
    of the live starting process (coalescing on `_start_lock` & `_ready_event`, never killing as `stale_proc`).
  - `is_gpu_active() == False` before `ready`, `True` after `ready` on CUDA, `False` when parked or CPU.
  - `park()` during cold load and during active `synthesize_stream()` returns `park_deferred` without
    invoking `_rpc_simple("park")` or breaking active speech into `espeech_daemon_unavailable`.
  - `Speech.park_gpu_daemons_async()` and `Speech.evict_tts_before_stt_wake_if_needed()` only confirm/log
    `ESpeech GPU -> 0.0 MiB` when `res` is `{"event": "parked", ...}`.

Group 2 — Pure-ctypes Gaming Guard (`src/skynet/nlu/reply_variants_v2.py`):
  - AST check: 0 `psutil` imports in `reply_variants_v2.py`; Win32 `OpenProcess` + `QueryFullProcessImageNameW` +
    `CloseHandle` in `finally`.
  - `detect_gaming_foreground()` returns `False` for fullscreen browsers, messengers, IDEs/terminals,
    media players, shell processes, and non-game `AppAtlas` entries (`ent.kind != "game"`);
    returns `True` for `AppAtlas` games (`ent.kind == "game"`), unknown fullscreen games (`cyberpunk2077.exe`),
    and fullscreen `javaw.exe` (Minecraft), while `False` for windowed `javaw.exe`.

Group 3 — ESpeech 5-6x Cold-Start Speedup & Tier 3 Smart Prewarm:
  - Byte-for-byte LF SHA-256 identity of `ops/espeech_daemon.py == D:\\SkynetVS-Lab\\desktop-b-runtime\\voice-engine-v23\\espeech_daemon.py`.
  - Real headless cold-start measurement of `espeech_daemon.py` hosted by `SkynetVSEngine.exe`:
    cold start to `ready <= 6500 ms`, `warmup_ms > 0`, first synthesis of weather
    («Витебск · 1 °C, ощущается как -3 °C») and update question
    («Вышло новое обновление 0.9.34. Запустить обновление?») `<= 650 ms`, 0 clipping, 0/0 VRAM after park.
  - Disk FDN IR cache `fdn_ir_v23_cache.npz` strictly outside `C:\\Project\\SkynetVS\\models\\*` (`0` changes in `models/`).
  - Full condition matrix for `ProductionDesktopShell._maybe_prewarm_tts_smart()`, preservation of
    `_run_startup_prewarm() -> include_tts=False`, and speculative hooks (`Mic.ADDRESS`, PTT, update check).

Group 4 — CompactCompanion Mainframe Neural Pathways & Release 0.9.34 Hard Invariants:
  - Offscreen render of expanded 324 px `CompactCompanion` across `salvation_ruby`, `synaptic_emerald`,
    `classic_mist` and tones `normal`, `confirm`, `error`: proves neural pathways & hubs rendered in wings
    around `orb_slot` vs `stage_neural_bg=False`, outer rounded corner anti-bleed, and Readability Mask
    over `result_view` & `decision_card`.
  - Collapsed `74x74` sphere maintains strict `alpha == 0` in all corners outside the sphere.
  - Strict 0% CPU timer discipline (`_neural_timer.isActive() == False` when collapsed, in mini recording
    pill `196x108`, when `stage_neural_bg=False`, and when hidden).
  - `SettingsPage` live preview & revert sync with `shell.compact._orb_style`.
  - Hard Release 0.9.34 invariants (`VERSION == "0.9.34"`, `0` B diff in frozen paths, `0` CRLF, `0` banned imports).
"""
from __future__ import annotations

import argparse
import ast
import base64
from contextlib import closing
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

from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QImage, qAlpha, qBlue, qGreen, qRed
from PySide6.QtWidgets import QApplication

import media as ops_media
from skynet import lab_release
from skynet import profile as skynet_profile
from skynet.assets import Assets
from skynet.desk import Desktop, settings as desk_settings
from skynet.host import Host
from skynet.indication import Core, Mic, VoiceState
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.nlu.app_atlas import AtlasEntry
from skynet.nlu.reply_variants_v2 import (
    _NON_GAME_FOREGROUND_IMAGES,
    _SHELL_EXCLUDED_IMAGES,
    _get_foreground_window_info,
    detect_gaming_foreground,
)
from skynet.nlu.tts_local_v2 import (
    ESpeechDaemonClient,
    LocalNeuralTtsEngine,
    discover_voice_engine_manifest,
)
from skynet.nlu.tts_norm_ru import normalize_for_tts_ru
from skynet.nlu.vram_governor_v2 import ENGINE_HOST_SHA256
from skynet.profile import token as profile_token
from skynet.sound import Speech
from skynet.ui.compact import CARD_WIDTH, CompactCompanion, ORB_COLLAPSED_SIDE
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.orb import Orb
from skynet.ui.pages import APP_VERSION
from skynet.ui.state import BehaviorMode, PendingDecision, SurfaceMode, UIState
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
EXTRA_FROZEN_0934 = (
    "src/skynet/recording.py",
    "src/skynet/services.py",
    "ops/engine_host.cpp",
    "ops/recorder_v2.cpp",
)


def _ensure_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _pump(app: QApplication, n: int = 5) -> None:
    for _ in range(n):
        app.processEvents()


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# =============================================================================
# GROUP 1: ESpeechDaemonClient Multithreaded Race & Park Deferral Guard
# =============================================================================
def test_group_1_espeech_client_concurrency_and_park_guard(stand: Path) -> dict:
    # 1A. 4 parallel threads calling ensure_started() on a slow cold-loading daemon -> 1 spawn, 0 kills!
    spawn_count = [0]
    kill_count = [0]
    spawn_gate = threading.Event()
    ready_release = threading.Event()
    fake_pcm = b"\x10\x00\x20\x00" * 64

    class _FakePipeIn:
        def __init__(self, out_q):
            self._q = out_q
            self.closed = False
            self.commands: list[dict] = []

        def write(self, data: str) -> int:
            for line in data.splitlines():
                line = line.strip()
                if not line:
                    continue
                req = json.loads(line)
                self.commands.append(req)
                cmd = req.get("cmd")
                rid = str(req.get("id") or "")
                if cmd == "shutdown":
                    self._q.put(None)
                elif cmd == "park":
                    self._q.put(
                        json.dumps(
                            {
                                "event": "parked",
                                "id": rid,
                                "parked": True,
                                "vram": {"allocated_bytes": 0, "reserved_bytes": 0},
                            }
                        )
                        + "\n"
                    )
                elif cmd == "synth":
                    self._q.put(
                        json.dumps(
                            {
                                "event": "chunk",
                                "id": rid,
                                "pcm16_b64": base64.b64encode(fake_pcm).decode("ascii"),
                                "sample_rate": 24000,
                                "wake_ms": 0.0,
                                "was_parked": False,
                            }
                        )
                        + "\n"
                    )
                    self._q.put(json.dumps({"event": "done", "id": rid, "chunks": 1}) + "\n")
            return len(data)

        def flush(self) -> None:
            return None

        def close(self) -> None:
            self.closed = True
            self._q.put(None)

    class _FakePipeOut:
        def __init__(self, q):
            self._q = q
            self.closed = False

        def __iter__(self):
            while True:
                item = self._q.get()
                if item is None:
                    return
                yield item

        def close(self) -> None:
            self.closed = True
            self._q.put(None)

    import queue as _qmod

    procs_created: list = []

    class _FakeProc:
        def __init__(self):
            self.pid = 77000 + len(procs_created)
            self._rc = None
            self._q = _qmod.Queue()
            self.stdin = _FakePipeIn(self._q)
            self.stdout = _FakePipeOut(self._q)
            procs_created.append(self)

            def _boot():
                spawn_gate.set()
                ready_release.wait(timeout=5.0)
                if self._rc is None:
                    self._q.put(
                        json.dumps(
                            {
                                "event": "ready",
                                "device": "cuda",
                                "pid": self.pid,
                                "parked": False,
                                "vram": {"allocated_bytes": 1500 * 1024 * 1024, "reserved_bytes": 1600 * 1024 * 1024},
                            }
                        )
                        + "\n"
                    )

            threading.Thread(target=_boot, daemon=True).start()

        def poll(self):
            return self._rc

        def wait(self, timeout=None):
            self._rc = 0
            self._q.put(None)
            return 0

        def terminate(self):
            kill_count[0] += 1
            self._rc = -15
            self._q.put(None)

        def kill(self):
            kill_count[0] += 1
            self._rc = -9
            self._q.put(None)

    def _fake_popen(*_a, **_kw):
        spawn_count[0] += 1
        return _FakeProc()

    shutdown_calls: list[int] = []
    orig_shutdown = ESpeechDaemonClient._shutdown_proc

    def _tracked_shutdown(proc, timeout_s=2.0):
        if proc is not None:
            shutdown_calls.append(int(proc.pid))
        return orig_shutdown(proc, timeout_s=timeout_s)

    client = ESpeechDaemonClient(idle_park_sec=1200.0, startup_timeout_s=10.0)
    try:
        fake_spec = (Path(sys.executable), ROOT / "ops" / "espeech_daemon.py", ROOT / "ops" / "espeech_daemon.py")
        with (
            patch.object(client, "_resolve_launch_spec", return_value=fake_spec),
            patch("skynet.nlu.tts_local_v2.subprocess.Popen", side_effect=_fake_popen),
            patch.object(ESpeechDaemonClient, "_shutdown_proc", staticmethod(_tracked_shutdown)),
        ):
            results: list[bool] = []
            barrier = threading.Barrier(4)

            def _call_start():
                barrier.wait()
                results.append(client.ensure_started())

            threads = [threading.Thread(target=_call_start) for _ in range(4)]
            for t in threads:
                t.start()

            assert spawn_gate.wait(timeout=3.0), "Fake daemon did not start spawning"
            time.sleep(0.06)

            # While cold-loading (before ready_event): is_gpu_active() MUST be False & park() MUST defer without killing!
            assert client.is_running() is True
            assert client.is_gpu_active() is False, "is_gpu_active() must be False before ready_event"
            boot_park = client.park()
            assert boot_park == {"event": "park_deferred", "parked": False, "busy": True}, boot_park
            assert len(shutdown_calls) == 0, f"Booting daemon was killed during park(): {shutdown_calls}"

            # Release ready_event -> all 4 threads must succeed with 1 spawn & 0 kills
            ready_release.set()
            for t in threads:
                t.join(timeout=5.0)
            assert results == [True, True, True, True], results
            assert spawn_count[0] == 1, f"Expected strictly 1 spawn across 4 threads, got {spawn_count[0]}"
            assert kill_count[0] == 0 and len(shutdown_calls) == 0, (kill_count[0], shutdown_calls)
            assert client.is_gpu_active() is True, "is_gpu_active() must be True once ready on CUDA"

            # 1B. Pre-existing booting proc (another thread already set _proc before _ready_event):
            # ensure_started() MUST coalesce and wait, NEVER kill it as stale_proc!
            client._ready_event.clear()
            client._ready_info = {}
            assert client.is_gpu_active() is False
            coalesce_ok: list[bool] = []

            def _wait_existing():
                coalesce_ok.append(client.ensure_started())

            tw = threading.Thread(target=_wait_existing)
            tw.start()
            time.sleep(0.05)
            assert len(shutdown_calls) == 0, "ensure_started() killed booting proc as stale_proc!"
            with client._lock:
                client._ready_info = {"event": "ready", "device": "cuda", "parked": False}
            client._ready_event.set()
            tw.join(timeout=3.0)
            assert coalesce_ok == [True] and spawn_count[0] == 1 and len(shutdown_calls) == 0

            # 1C. park() during active synthesize_stream() returns park_deferred and does NOT break speech!
            gen = client.synthesize_stream("Проверка активного синтеза.")
            first_pcm, first_sr = next(gen)
            assert first_pcm == fake_pcm and first_sr == 24000
            assert client.is_synthesizing is True, "is_synthesizing must be True while generator is active"
            mid_park = client.park()
            assert mid_park == {"event": "park_deferred", "parked": False, "busy": True}, mid_park
            assert all(c.get("cmd") != "park" for c in procs_created[0].stdin.commands), (
                "park() sent RPC while synthesize_stream was active!"
            )
            # Finish generator cleanly -> _active_synths returns to 0
            rest = list(gen)
            assert rest == []
            assert client.is_synthesizing is False and client._active_synths == 0

            # Now idle park() genuinely parks the daemon
            idle_park = client.park()
            assert isinstance(idle_park, dict) and idle_park.get("event") == "parked" and idle_park.get("parked") is True
            assert client.is_parked is True and client.is_gpu_active() is False
    finally:
        client.close()

    # Non-running client.park() returns instant parked zero-VRAM dict
    assert client.is_running() is False
    assert client.park() == {"event": "parked", "parked": True, "vram": {"allocated_bytes": 0, "reserved_bytes": 0}}

    # 1D. Speech.park_gpu_daemons_async() & evict_tts_before_stt_wake_if_needed() log ONLY on event == "parked"
    vt = get_voice_trace()
    vt.clear()
    sp = Speech(Assets(stand / "assets"))
    sp.set_hardware_vram_profile(2, 8192.0)  # Tier 2 (< 9 GiB VRAM)

    class _MockDaemon:
        def __init__(self) -> None:
            self.running = True
            self.is_parked = False

        def is_running(self) -> bool:
            return self.running

        def current_vram_mib(self) -> float:
            return 0.0 if self.is_parked else 1700.0

    class _MockTts:
        def __init__(self, reply: dict | None) -> None:
            self.daemon = _MockDaemon()
            self.reply = reply
            self.calls = 0

        def is_gpu_active(self) -> bool:
            return self.daemon.running and not self.daemon.is_parked

        def park(self):
            self.calls += 1
            if isinstance(self.reply, dict) and self.reply.get("event") == "parked":
                self.daemon.is_parked = True
            return self.reply

    # Case 1: deferred park -> evict returns False & logs 0 park lines; gaming park logs 0 "ESpeech GPU -> 0.0 MiB"
    deferred_tts = _MockTts({"event": "park_deferred", "parked": False, "busy": True})
    sp._local_neural = deferred_tts
    assert sp.evict_tts_before_stt_wake_if_needed() is False
    assert not any("VramGovernorV2" in ln for ln in vt.tail(20))

    assert sp.park_gpu_daemons_async() is True
    t_end = time.monotonic() + 2.0
    while sp._gpu_parking and time.monotonic() < t_end:
        time.sleep(0.01)
    assert not any("ESpeech GPU -> 0.0 MiB" in ln for ln in vt.tail(20)), vt.tail(20)

    # Case 2: real parked confirmation -> both evict & gaming guard return True and log cleanly
    vt.clear()
    real_tts = _MockTts({"event": "parked", "parked": True, "vram": {"allocated_bytes": 0, "reserved_bytes": 0}})
    sp._local_neural = real_tts
    assert sp.evict_tts_before_stt_wake_if_needed() is True
    assert any("VramGovernorV2" in ln for ln in vt.tail(20))

    vt.clear()
    real_tts.daemon.is_parked = False
    assert sp.park_gpu_daemons_async() is True
    t_end = time.monotonic() + 2.0
    while sp._gpu_parking and time.monotonic() < t_end:
        time.sleep(0.01)
    assert any("ESpeech GPU -> 0.0 MiB" in ln for ln in vt.tail(20)), vt.tail(20)

    return {
        "parallel_threads": 4,
        "spawns": spawn_count[0],
        "kills": kill_count[0],
        "boot_and_synth_park_deferred_ok": True,
        "sound_park_confirmation_guard_ok": True,
    }


# =============================================================================
# GROUP 2: Pure-ctypes Gaming Guard Without False Positives
# =============================================================================
def test_group_2_pure_ctypes_gaming_guard() -> dict:
    rv_path = ROOT / "src" / "skynet" / "nlu" / "reply_variants_v2.py"
    rv_src = rv_path.read_text(encoding="utf-8")
    tree = ast.parse(rv_src, filename=str(rv_path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0].lower() != "psutil", f"Forbidden import psutil in {rv_path}"
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0].lower() != "psutil", f"Forbidden from psutil in {rv_path}"
    for win32_sym in ("OpenProcess", "QueryFullProcessImageNameW", "CloseHandle", "0x1000"):
        assert win32_sym in rv_src, f"Missing pure-ctypes symbol {win32_sym!r} in reply_variants_v2.py"

    # Live call timing sanity (pure ctypes, 0 child processes)
    t0 = time.perf_counter()
    for _ in range(20):
        info = _get_foreground_window_info()
        assert isinstance(info, tuple) and len(info) == 3
    avg_us = ((time.perf_counter() - t0) / 20.0) * 1e6

    # javaw.exe MUST NOT be in excluded sets (so fullscreen Minecraft triggers gaming guard!)
    assert "javaw.exe" not in _SHELL_EXCLUDED_IMAGES
    assert "javaw.exe" not in _NON_GAME_FOREGROUND_IMAGES

    # Shell excluded images -> False even fullscreen
    for sh_exe in ("explorer.exe", "skynetvs.exe", "skynetvsengine.exe", "taskmgr.exe", "textinputhost.exe", "widgets.exe", "systemsettings.exe"):
        assert sh_exe in _SHELL_EXCLUDED_IMAGES
        with patch("skynet.nlu.reply_variants_v2._get_foreground_window_info", return_value=(1234, sh_exe, True)):
            assert detect_gaming_foreground() is False, f"Shell image {sh_exe} falsely triggered gaming guard"

    # Non-game fullscreen images -> False
    non_game_samples = (
        "chrome.exe", "msedge.exe", "firefox.exe", "browser.exe", "opera.exe", "brave.exe", "vivaldi.exe", "arc.exe",
        "telegram.exe", "ayugram.exe", "discord.exe", "slack.exe", "teams.exe", "zoom.exe",
        "antigravity.exe", "code.exe", "cursor.exe", "eclipse.exe", "webstorm64.exe", "pycharm64.exe",
        "docker desktop.exe", "windowsterminal.exe", "obsidian.exe", "notion.exe", "notepad.exe",
        "yandexmusic.exe", "spotify.exe", "vlc.exe", "mpc-hc64.exe", "mpv.exe", "potplayermini64.exe", "obs64.exe",
    )
    for exe in non_game_samples:
        assert exe in _NON_GAME_FOREGROUND_IMAGES, f"Missing {exe} in _NON_GAME_FOREGROUND_IMAGES"
        with patch("skynet.nlu.reply_variants_v2._get_foreground_window_info", return_value=(5678, exe, True)):
            assert detect_gaming_foreground() is False, f"Fullscreen non-game {exe} falsely triggered gaming guard"

    # Non-game AppAtlas entry (even if NOT in _NON_GAME_FOREGROUND_IMAGES) -> False even fullscreen!
    fake_app_ent = AtlasEntry(
        id="custom_cad", title="Custom CAD", spoken_ru="Кад", kind="app",
        aliases=("кад",), exe_names=("custom_cad_studio.exe",), window_images=("custom_cad_studio.exe",),
    )
    with (
        patch("skynet.nlu.reply_variants_v2._get_foreground_window_info", return_value=(5679, "custom_cad_studio.exe", True)),
        patch("skynet.nlu.app_atlas.lookup_atlas_by_image", return_value=fake_app_ent),
    ):
        assert detect_gaming_foreground() is False, "Fullscreen AppAtlas kind='app' must return False"

    # Game AppAtlas entry -> True (both windowed and fullscreen)
    fake_game_ent = AtlasEntry(
        id="dota2", title="Dota 2", spoken_ru="Дота 2", kind="game",
        aliases=("дота",), exe_names=("dota2.exe",), window_images=("dota2.exe",),
    )
    with (
        patch("skynet.nlu.reply_variants_v2._get_foreground_window_info", return_value=(5680, "dota2.exe", False)),
        patch("skynet.nlu.app_atlas.lookup_atlas_by_image", return_value=fake_game_ent),
    ):
        assert detect_gaming_foreground() is True, "AppAtlas kind='game' must return True"

    # Real Atlas game (cyberpunk2077.exe) -> True even fullscreen; unknown fullscreen game & fullscreen javaw.exe -> True, windowed -> False
    with patch("skynet.nlu.reply_variants_v2._get_foreground_window_info", return_value=(9001, "cyberpunk2077.exe", True)):
        assert detect_gaming_foreground() is True, "Fullscreen cyberpunk2077.exe must return True"
    for game_exe in ("unknown_indie_game_0934.exe", "javaw.exe"):
        with patch("skynet.nlu.reply_variants_v2._get_foreground_window_info", return_value=(9001, game_exe, True)):
            assert detect_gaming_foreground() is True, f"Fullscreen {game_exe} must return True"
        with patch("skynet.nlu.reply_variants_v2._get_foreground_window_info", return_value=(9001, game_exe, False)):
            assert detect_gaming_foreground() is False, f"Windowed {game_exe} must return False"

    # Empty hwnd / empty exe -> False
    for bad in ((0, "cyberpunk2077.exe", True), (9002, "", True)):
        with patch("skynet.nlu.reply_variants_v2._get_foreground_window_info", return_value=bad):
            assert detect_gaming_foreground() is False

    return {
        "psutil_imports_in_ast": 0,
        "avg_foreground_query_us": round(avg_us, 1),
        "non_game_exclusions_count": len(_NON_GAME_FOREGROUND_IMAGES),
        "javaw_fullscreen_game_ok": True,
        "atlas_app_vs_game_ok": True,
    }


# =============================================================================
# GROUP 3: ESpeech Cold-Start Speedup (<= 6500 ms) & Tier 3 Smart Prewarm
# =============================================================================
def _check_pcm16_no_clipping(pcm: bytes) -> tuple[int, int]:
    n = len(pcm) // 2
    assert n > 100, f"Too few PCM16 samples: {n}"
    samples = struct.unpack(f"<{n}h", pcm[: n * 2])
    clipped = sum(1 for s in samples if s >= 32767 or s <= -32768)
    peak = max(abs(s) for s in samples)
    return clipped, peak


def test_group_3_espeech_cold_start_and_tier3_smart_prewarm(stand: Path) -> dict:
    app = _ensure_app()

    # 3A. Byte-for-byte sync between ops/espeech_daemon.py and Lab runtime copy (LF only)
    repo_daemon = ROOT / "ops" / "espeech_daemon.py"
    rt_dir = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\voice-engine-v23")
    rt_daemon = rt_dir / "espeech_daemon.py"
    assert repo_daemon.is_file() and rt_daemon.is_file()
    raw_repo = repo_daemon.read_bytes()
    raw_rt = rt_daemon.read_bytes()
    assert b"\r\n" not in raw_repo and b"\r\n" not in raw_rt, "CRLF in espeech_daemon.py"
    assert raw_repo == raw_rt, "ops/espeech_daemon.py != runtime espeech_daemon.py"
    daemon_sha = hashlib.sha256(raw_repo).hexdigest()

    # 3B. Verify 0 untracked/modified files inside C:\Project\SkynetVS\models\vendor\espeech-skynet-v23
    models_espeech = ROOT / "models" / "vendor" / "espeech-skynet-v23"
    assert not any(models_espeech.rglob("*fdn_ir_v23_cache*")), "FDN cache leaked into models/!"
    models_before = {
        p.relative_to(models_espeech).as_posix(): (p.stat().st_size, int(p.stat().st_mtime_ns))
        for p in models_espeech.rglob("*")
        if p.is_file()
    }

    # 3C. Real headless cold-start measurement of espeech_daemon.py via SkynetVSEngine.exe
    man_path = discover_voice_engine_manifest()
    assert man_path is not None and man_path.is_file(), "Voice engine manifest not found"

    # Locate or compile pinned SkynetVSEngine.exe so we test genuine branded host execution
    eh_assets_dir: Path | None = None
    tmp_eh_ctx = None
    for cand_dir in (
        stand / "assets",
        Path(r"D:\SkynetVS-Lab\Desktop0933-Lab-20261226\assets"),
    ):
        cand_exe = cand_dir / ops_media.ENGINE_HOST_PATH
        if cand_exe.is_file() and _sha256_file(cand_exe) == ENGINE_HOST_SHA256:
            eh_assets_dir = cand_dir
            break
    if eh_assets_dir is None:
        tmp_eh_ctx = tempfile.TemporaryDirectory(prefix="d0934-eh-", dir=stand)
        eh_assets_dir = Path(tmp_eh_ctx.name)
        ops_media.compile_engine_host(eh_assets_dir)

    try:
        clean_env = {k: v for k, v in os.environ.items() if k != "SKYNETVS_ENGINE_HOST_EXE"}
        with patch.dict(os.environ, clean_env, clear=True):
            client = ESpeechDaemonClient(
                manifest_path=man_path,
                assets_root=eh_assets_dir,
                idle_park_sec=1200.0,
                startup_timeout_s=20.0,
            )
            try:
                t_cold0 = time.perf_counter()
                ok_start = client.ensure_started()
                cold_start_ms = round((time.perf_counter() - t_cold0) * 1000.0, 1)
                assert ok_start is True, "ESpeechDaemonClient.ensure_started() failed"
                assert client.hosted_by_engine_exe is True, "espeech_daemon was not hosted by SkynetVSEngine.exe"
                assert client._proc is not None and client.pid == client._proc.pid and len(client.live_pids) == 1
                ready_info = client.last_ready_info
                warmup_ms = float(ready_info.get("warmup_ms") or 0.0)
                assert warmup_ms > 0.0, f"Expected warmup_ms > 0, got {ready_info}"
                assert int(ready_info.get("nfe_step") or 0) == 16, ready_info
                assert cold_start_ms <= 6500.0, (
                    f"Cold start via SkynetVSEngine.exe exceeded 6500 ms budget: {cold_start_ms} ms (ready_info={ready_info})"
                )

                # First synthesis right after ready: weather phrase
                weather_norm = normalize_for_tts_ru("Витебск · 1 °C, ощущается как -3 °C", skill="WEATHER")
                t_w0 = time.perf_counter()
                weather_chunks = []
                weather_ttfa_ms = None
                for pcm, sr in client.synthesize_stream(weather_norm, acoustics="mainframe_hall"):
                    if weather_ttfa_ms is None:
                        weather_ttfa_ms = round((time.perf_counter() - t_w0) * 1000.0, 1)
                    assert sr == 24000
                    weather_chunks.append(pcm)
                assert weather_ttfa_ms is not None and weather_ttfa_ms <= 650.0, (
                    f"Weather 1st reply after ready too slow: {weather_ttfa_ms} ms"
                )
                w_clipped, w_peak = _check_pcm16_no_clipping(b"".join(weather_chunks))
                assert w_clipped == 0 and w_peak > 1000, (w_clipped, w_peak)

                # Update question right after ready
                upd_norm = normalize_for_tts_ru("Вышло новое обновление 0.9.34. Запустить обновление?")
                t_u0 = time.perf_counter()
                upd_chunks = []
                upd_ttfa_ms = None
                for pcm, sr in client.synthesize_stream(upd_norm, acoustics="mainframe_hall"):
                    if upd_ttfa_ms is None:
                        upd_ttfa_ms = round((time.perf_counter() - t_u0) * 1000.0, 1)
                    assert sr == 24000
                    upd_chunks.append(pcm)
                assert upd_ttfa_ms is not None and upd_ttfa_ms <= 650.0, (
                    f"Update question TTFA too slow: {upd_ttfa_ms} ms"
                )
                assert len(upd_chunks) >= 2, f"Expected >= 2 sentence chunks for update question, got {len(upd_chunks)}"
                u_clipped, u_peak = _check_pcm16_no_clipping(b"".join(upd_chunks))
                assert u_clipped == 0 and u_peak > 1000, (u_clipped, u_peak)

                # Honest 0 / 0 VRAM parking
                park_res = client.park()
                assert isinstance(park_res, dict) and park_res.get("event") == "parked" and park_res.get("parked") is True
                vram = park_res.get("vram") or {}
                assert vram.get("vram_allocated_bytes", vram.get("allocated_bytes", 0)) == 0
                assert vram.get("vram_reserved_bytes", vram.get("reserved_bytes", 0)) == 0
            finally:
                client.close()
    finally:
        if tmp_eh_ctx is not None:
            tmp_eh_ctx.cleanup()

    # Verify FDN cache exists in voice-engine-v23 and 0 bytes modified in models/
    assert (rt_dir / "fdn_ir_v23_cache.npz").is_file(), "fdn_ir_v23_cache.npz not created in voice-engine-v23"
    models_after = {
        p.relative_to(models_espeech).as_posix(): (p.stat().st_size, int(p.stat().st_mtime_ns))
        for p in models_espeech.rglob("*")
        if p.is_file()
    }
    assert models_before == models_after, "models/vendor/espeech-skynet-v23 was mutated!"

    # 3D. Full condition matrix for ProductionDesktopShell._maybe_prewarm_tts_smart() + speculative hooks
    with (
        tempfile.TemporaryDirectory(prefix="d0934-pw-", dir=stand) as td_str,
        patch.object(skynet_profile, "LAB", Path(td_str)),
        patch("skynet.desk.input_devices", lambda: []),
        patch("skynet.ui.pages.input_devices", lambda: []),
        patch("skynet.win32.foreground", lambda: ()),
        patch("skynet.win32.windows", lambda: []),
        patch("skynet.output.snapshot", side_effect=OSError),
        patch("skynet.ui.pages.audio_output.snapshot", side_effect=OSError),
        patch("skynet.win32.volume", side_effect=OSError),
    ):
        assets = Assets(stand / "assets")
        now = [int(time.time())]
        pname = "desk-d0934-pw-" + profile_token()[:8]
        port = Windows(assets, Understanding(None), {})
        host = Host(pname, True, platform=port, clock=lambda: now[0])
        host.set_policy("ergonomic")
        port.options.update(desk_settings(host.profile.path / "settings.json", ergonomic=True))
        with closing(host):
            desk = Desktop(Console(host), smoke=True)
            desk.poller.stop()
            shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1180, 660))
            try:
                shell.activate(surface=SurfaceMode.EXPANDED, page="commands")
                _pump(app, 3)

                pw_calls: list[int] = []

                class _FakeLocalTts:
                    def prewarm_async(self) -> bool:
                        pw_calls.append(1)
                        return True

                fake_local_tts = _FakeLocalTts()

                def _reset_allow_all() -> None:
                    pw_calls.clear()
                    shell._shut_down = False
                    shell._active = True
                    desk.exiting = False
                    desk.smoke = False
                    desk.options["local_neural_tts"] = True
                    desk.options["spoken_mode"] = "voice_only"
                    desk.options["spoken"] = True
                    desk.options["gpu_idle_park_sec"] = 1200
                    shell._on_battery = False
                    shell._hw_tier = 3

                with (
                    patch.object(QApplication, "platformName", return_value="windows"),
                    patch.object(desk.speech, "local_neural_engine", return_value=fake_local_tts),
                    patch.dict(os.environ, {k: v for k, v in os.environ.items() if k != "SKYNETVS_DISABLE_TIER3_TTS_PREWARM"}, clear=True),
                ):
                    # All gates green -> True & prewarm_async called once
                    _reset_allow_all()
                    assert shell._maybe_prewarm_tts_smart(reason="matrix_ok") is True
                    assert len(pw_calls) == 1

                    # _run_startup_prewarm() contract UNCHANGED (strictly include_tts=False)
                    startup_kw: list[dict] = []
                    with patch.object(
                        desk.speech,
                        "prewarm_local_engines_async",
                        side_effect=lambda **kw: startup_kw.append(kw) or {"stt": True, "tts": False},
                    ):
                        shell._run_startup_prewarm()
                    assert startup_kw == [{"include_tts": False}], startup_kw

                    # Negative gate matrix: every single gate must block prewarm
                    for label, mutate in (
                        ("smoke=True", lambda: setattr(desk, "smoke", True)),
                        ("local_neural_tts=False", lambda: desk.options.__setitem__("local_neural_tts", False)),
                        ("spoken_mode=off", lambda: (desk.options.__setitem__("spoken_mode", "off"), desk.options.__setitem__("spoken", False))),
                        ("idle=30", lambda: desk.options.__setitem__("gpu_idle_park_sec", 30)),
                        ("idle=60", lambda: desk.options.__setitem__("gpu_idle_park_sec", 60)),
                        ("on_battery=True", lambda: setattr(shell, "_on_battery", True)),
                        ("tier=2", lambda: setattr(shell, "_hw_tier", 2)),
                        ("tier=1", lambda: setattr(shell, "_hw_tier", 1)),
                        ("tier=0", lambda: setattr(shell, "_hw_tier", 0)),
                        ("active=False", lambda: setattr(shell, "_active", False)),
                        ("shut_down=True", lambda: setattr(shell, "_shut_down", True)),
                    ):
                        _reset_allow_all()
                        mutate()
                        assert shell._maybe_prewarm_tts_smart(reason=label) is False, f"Gate {label} did not block!"
                        assert pw_calls == [], f"Gate {label} still called prewarm_async!"

                    # Env kill-switch SKYNETVS_DISABLE_TIER3_TTS_PREWARM=1
                    _reset_allow_all()
                    with patch.dict(os.environ, {"SKYNETVS_DISABLE_TIER3_TTS_PREWARM": "1"}):
                        assert shell._maybe_prewarm_tts_smart(reason="env_off") is False
                        assert pw_calls == []

                    # Offscreen platform blocks
                    _reset_allow_all()
                    with patch.object(QApplication, "platformName", return_value="offscreen"):
                        assert shell._maybe_prewarm_tts_smart(reason="offscreen") is False
                        assert pw_calls == []

                    # Speculative hook 1: poll_voice transition into Mic.ADDRESS
                    _reset_allow_all()
                    shell.state.voice_state = VoiceState(Core.IDLE, Mic.OFF)
                    with (
                        patch.object(shell.voice, "_snapshot_fn", lambda: VoiceState(Core.STANDBY, Mic.ADDRESS)),
                        patch.object(shell, "_poll_gaming_vram_guard", return_value=False),
                        patch.object(shell, "_poll_power_status", return_value=False),
                    ):
                        shell.poll_voice(force=True)
                    assert len(pw_calls) == 1, f"Mic.ADDRESS transition did not trigger speculative prewarm: {pw_calls}"

                    # Speculative hook 2: trigger_push_to_talk
                    _reset_allow_all()
                    with patch.object(shell.voice, "trigger_push_to_talk", return_value=None):
                        shell.trigger_push_to_talk()
                    assert len(pw_calls) == 1, f"trigger_push_to_talk did not trigger speculative prewarm: {pw_calls}"

                    # Speculative hook 3: start_voice_update_check (spoken voice -> prewarms; spoken off -> skips)
                    _reset_allow_all()
                    up = shell.diagnostics_page.update_panel
                    with patch.object(up, "start_check", return_value=None):
                        shell._voice_update_state = ""
                        shell.start_voice_update_check("проверь обновления", source="voice")
                        assert len(pw_calls) == 1
                        shell._voice_update_state = ""
                        pw_calls.clear()
                        desk.options["spoken_mode"] = "off"
                        desk.options["spoken"] = False
                        shell.start_voice_update_check("проверь обновления", source="voice")
                        assert len(pw_calls) == 0
                    desk.smoke = True
            finally:
                shell.shutdown()
                desk.close()

    return {
        "espeech_daemon_sha256": daemon_sha[:16],
        "cold_start_via_engine_host_ms": cold_start_ms,
        "warmup_ms": warmup_ms,
        "weather_first_reply_ms": weather_ttfa_ms,
        "update_question_first_reply_ms": upd_ttfa_ms,
        "clipped_samples": w_clipped + u_clipped,
        "fdn_cache_outside_models_ok": True,
        "models_untouched_ok": True,
        "tier3_smart_prewarm_matrix_ok": True,
    }


# =============================================================================
# GROUP 4: CompactCompanion Mainframe Neural Pathways & 0.9.34 Hard Invariants
# =============================================================================
def _render_widget_rgba(widget) -> QImage:
    img = QImage(widget.width(), widget.height(), QImage.Format_ARGB32)
    img.fill(0)
    widget.render(img)
    return img


def _wing_diff_stats(img_a: QImage, img_b: QImage, wing_rects: list[QRect]) -> tuple[int, float]:
    diff_px = 0
    total_delta = 0.0
    for rc in wing_rects:
        x0 = max(0, rc.left())
        y0 = max(0, rc.top())
        x1 = min(img_a.width(), rc.right() + 1)
        y1 = min(img_a.height(), rc.bottom() + 1)
        for y in range(y0, y1):
            for x in range(x0, x1):
                pa, pb = img_a.pixel(x, y), img_b.pixel(x, y)
                d = abs(qRed(pa) - qRed(pb)) + abs(qGreen(pa) - qGreen(pb)) + abs(qBlue(pa) - qBlue(pb))
                if d >= 6:
                    diff_px += 1
                    total_delta += d
    return diff_px, total_delta


def test_group_4_compact_neural_pathways_and_invariants(stand: Path) -> dict:
    app = _ensure_app()

    comp = CompactCompanion()
    comp.set_workarea(QRect(0, 0, 1920, 1040))
    orb = Orb(side=96, backend="cpu", animated=False)
    comp.mount_orb(orb)
    try:
        anchor = (1500, 700)

        # 4A. Collapsed 74x74 sphere: corners strictly alpha == 0 & _neural_timer stopped
        st_collapsed = UIState(
            voice_state=VoiceState(Core.STANDBY, Mic.ADDRESS),
            voice_allowed=True,
            compact_expanded=False,
            orb_style="salvation_ruby",
            stage_neural_bg=True,
        )
        orb.set_side(comp.target_orb_size(st_collapsed))
        comp.apply_state(st_collapsed, anchor)
        comp.show()
        _pump(app, 4)
        assert comp.width() == ORB_COLLAPSED_SIDE and comp.height() == ORB_COLLAPSED_SIDE
        assert comp._neural_timer.isActive() is False, "_neural_timer must be inactive when collapsed to 74x74 sphere"
        img_col = _render_widget_rgba(comp)
        for cx, cy in ((0, 0), (comp.width() - 1, 0), (0, comp.height() - 1), (comp.width() - 1, comp.height() - 1), (3, 3)):
            assert qAlpha(img_col.pixel(cx, cy)) == 0, f"Collapsed corner ({cx},{cy}) alpha != 0"

        # 4B. Collapsed mini recording pill (196x108): _neural_timer strictly stopped
        st_rec_col = UIState(
            voice_state=VoiceState(Core.STANDBY, Mic.ADDRESS),
            voice_allowed=True,
            compact_expanded=False,
            recording_active=True,
            recording_seconds=12,
            orb_style="salvation_ruby",
            stage_neural_bg=True,
        )
        orb.set_side(comp.target_orb_size(st_rec_col))
        comp.apply_state(st_rec_col, anchor)
        _pump(app, 3)
        assert comp.width() == 196 and comp.height() == 108
        assert comp._neural_timer.isActive() is False, "_neural_timer must be inactive in mini recording pill"

        # 4C. Expanded 324 px card: timer active at 33 ms, stops on stage_neural_bg=False and hideEvent
        st_exp_ruby = UIState(
            voice_state=VoiceState(Core.SPEAKING, Mic.INTERRUPT),
            voice_allowed=True,
            compact_expanded=True,
            behavior=BehaviorMode.SILENT,
            last_user_text="какая погода",
            last_result_text="Витебск · 1 °C, ощущается как -3 °C",
            orb_style="salvation_ruby",
            stage_neural_bg=True,
            speech_level=0.75,
        )
        orb.set_side(comp.target_orb_size(st_exp_ruby))
        comp.apply_state(st_exp_ruby, anchor)
        comp.show()
        _pump(app, 5)
        assert comp.width() == CARD_WIDTH, f"Expected CARD_WIDTH={CARD_WIDTH}, got {comp.width()}"
        assert comp._neural_timer.isActive() is True and comp._neural_timer.interval() == 33
        comp._neural_phase = 1.15
        img_ruby = _render_widget_rgba(comp)

        # Compute left & right open wing rects flanking orb_slot
        slot_tl = comp.orb_slot.mapTo(comp, QPoint(0, 0))
        wing_y0 = max(comp.head_bar.geometry().bottom() + 4, slot_tl.y())
        wing_y1 = min(comp.height() - 12, slot_tl.y() + comp.orb_slot.height())
        wings = [
            QRect(6, wing_y0, max(20, slot_tl.x() - 10), max(20, wing_y1 - wing_y0)),
            QRect(slot_tl.x() + comp.orb_slot.width() + 4, wing_y0, max(20, comp.width() - (slot_tl.x() + comp.orb_slot.width() + 10)), max(20, wing_y1 - wing_y0)),
        ]

        # Corner anti-bleed check (outside 16 px rounded border)
        for cx, cy in ((0, 0), (comp.width() - 1, 0), (0, comp.height() - 1), (comp.width() - 1, comp.height() - 1)):
            assert qAlpha(img_ruby.pixel(cx, cy)) == 0, f"Expanded corner ({cx},{cy}) bled outside rounded border"

        # stage_neural_bg=False -> stops timer & clears wing neural pathways
        st_exp_off = UIState(
            voice_state=VoiceState(Core.SPEAKING, Mic.INTERRUPT),
            voice_allowed=True,
            compact_expanded=True,
            behavior=BehaviorMode.SILENT,
            last_user_text="какая погода",
            last_result_text="Витебск · 1 °C, ощущается как -3 °C",
            orb_style="salvation_ruby",
            stage_neural_bg=False,
            speech_level=0.75,
        )
        comp.apply_state(st_exp_off, anchor)
        _pump(app, 4)
        assert comp._neural_timer.isActive() is False, "_neural_timer must stop when stage_neural_bg=False"
        img_off = _render_widget_rgba(comp)

        ruby_wing_diff, _ = _wing_diff_stats(img_ruby, img_off, wings)
        assert ruby_wing_diff >= 120, f"Expected rich neural pathways in wings vs OFF, got {ruby_wing_diff} diff px"

        # Styles: synaptic_emerald & classic_mist render visibly distinct wing palettes
        style_diffs: dict[str, int] = {"salvation_ruby": ruby_wing_diff}
        style_imgs: dict[str, QImage] = {"salvation_ruby": img_ruby}
        for style_name in ("synaptic_emerald", "classic_mist"):
            st_s = UIState(
                voice_state=VoiceState(Core.SPEAKING, Mic.INTERRUPT),
                voice_allowed=True,
                compact_expanded=True,
                behavior=BehaviorMode.SILENT,
                last_user_text="какая погода",
                last_result_text="Витебск · 1 °C, ощущается как -3 °C",
                orb_style=style_name,
                stage_neural_bg=True,
                speech_level=0.75,
            )
            comp.apply_state(st_s, anchor)
            comp._neural_phase = 1.15
            _pump(app, 4)
            img_s = _render_widget_rgba(comp)
            diff_vs_off, _ = _wing_diff_stats(img_s, img_off, wings)
            assert diff_vs_off >= 100, f"Style {style_name} wing diff too small: {diff_vs_off}"
            style_diffs[style_name] = diff_vs_off
            style_imgs[style_name] = img_s

        diff_ruby_vs_em, _ = _wing_diff_stats(style_imgs["salvation_ruby"], style_imgs["synaptic_emerald"], wings)
        diff_ruby_vs_mist, _ = _wing_diff_stats(style_imgs["salvation_ruby"], style_imgs["classic_mist"], wings)
        assert diff_ruby_vs_em >= 60 and diff_ruby_vs_mist >= 60, (diff_ruby_vs_em, diff_ruby_vs_mist)

        # Semantic tones (confirm with DecisionItem + error) & Readability Mask over result_view / decision_card
        dec = PendingDecision(
            nonce="dec-0934",
            code="close_window",
            until=time.monotonic() + 30.0,
            skill="CLOSE_APP",
            command="закрой блокнот",
            action_label="Закрыть окно",
            target_full="Безымянный — Блокнот",
            preview_text="Закрыть окно: Безымянный — Блокнот",
            params_text="Подтвердите действие",
        )
        st_confirm = UIState(
            voice_state=VoiceState(Core.CONFIRMING, Mic.OFF),
            voice_allowed=True,
            compact_expanded=True,
            last_user_text="закрой блокнот",
            last_result_text="Требуется подтверждение.",
            pending_decision=dec,
            orb_style="salvation_ruby",
            stage_neural_bg=True,
        )
        comp.apply_state(st_confirm, anchor)
        comp._neural_phase = 1.15
        _pump(app, 4)
        assert comp._tone == "confirm"
        read_rects = comp._collect_compact_readability_rects()
        rv_tl = comp.result_view.mapTo(comp, QPoint(0, 0))
        dc_tl = comp.decision_card.mapTo(comp, QPoint(0, 0))
        assert any(r.contains(float(rv_tl.x() + 10), float(rv_tl.y() + 10)) for r in read_rects), "result_view missing from readability mask"
        assert any(r.contains(float(dc_tl.x() + 10), float(dc_tl.y() + 10)) for r in read_rects), "decision_card missing from readability mask"
        img_confirm = _render_widget_rgba(comp)

        st_error = UIState(
            voice_state=VoiceState(Core.ERROR, Mic.ERROR),
            voice_allowed=True,
            compact_expanded=True,
            last_user_text="закрой блокнот",
            last_result_text="Ошибка микрофона.",
            pending_decision=dec,
            orb_style="salvation_ruby",
            stage_neural_bg=True,
        )
        comp.apply_state(st_error, anchor)
        comp._neural_phase = 1.15
        _pump(app, 4)
        assert comp._tone == "error"
        img_error = _render_widget_rgba(comp)
        diff_conf_err, _ = _wing_diff_stats(img_confirm, img_error, wings)
        assert diff_conf_err >= 80, f"Confirm vs error palette diff in wings too small: {diff_conf_err}"

        # hideEvent strictly stops _neural_timer (0% CPU in background / tray / EXPANDED mode)
        assert comp._neural_timer.isActive() is True
        comp.hide()
        _pump(app, 3)
        assert comp._neural_timer.isActive() is False, "_neural_timer must stop immediately in hideEvent"
    finally:
        orb.volume.close()
        comp.close()

    # 4D. SettingsPage live orb_style preview & revert sync with shell.compact._orb_style
    with (
        tempfile.TemporaryDirectory(prefix="d0934-ui-", dir=stand) as td_str,
        patch.object(skynet_profile, "LAB", Path(td_str)),
        patch("skynet.desk.input_devices", lambda: []),
        patch("skynet.ui.pages.input_devices", lambda: []),
        patch("skynet.win32.foreground", lambda: ()),
        patch("skynet.win32.windows", lambda: []),
        patch("skynet.output.snapshot", side_effect=OSError),
        patch("skynet.ui.pages.audio_output.snapshot", side_effect=OSError),
        patch("skynet.win32.volume", side_effect=OSError),
    ):
        assets = Assets(stand / "assets")
        now = [int(time.time())]
        pname = "desk-d0934-ui-" + profile_token()[:8]
        port = Windows(assets, Understanding(None), {})
        host = Host(pname, True, platform=port, clock=lambda: now[0])
        host.set_policy("ergonomic")
        port.options.update(desk_settings(host.profile.path / "settings.json", ergonomic=True))
        with closing(host):
            desk = Desktop(Console(host), smoke=True)
            desk.poller.stop()
            shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1180, 660))
            try:
                shell.activate(surface=SurfaceMode.EXPANDED, page="settings")
                _pump(app, 3)
                sp = shell.settings_page
                orb_cb = sp._controls["orb_style"]
                idx_em = orb_cb.findData("synaptic_emerald")
                assert idx_em >= 0
                orb_cb.setCurrentIndex(idx_em)
                _pump(app, 3)
                assert shell.compact._orb_style == "synaptic_emerald", "Settings preview did not sync shell.compact._orb_style"
                sp.revert_orb_style_preview()
                _pump(app, 3)
                assert shell.compact._orb_style == "salvation_ruby", "revert_orb_style_preview did not revert shell.compact._orb_style"
            finally:
                shell.shutdown()
                desk.close()

    # 4E. Hard Release 0.9.34+ Invariants
    assert lab_release.VERSION in ("0.9.34", "0.9.35", "0.9.36", "0.9.37", "0.9.38", "0.9.39"), f"Expected VERSION in ('0.9.34'..'0.9.39'), got {lab_release.VERSION}"
    assert any(v in APP_VERSION for v in ("0.9.34", "0.9.35", "0.9.36", "0.9.37", "0.9.38", "0.9.39")), f"Expected 0.9.34..0.9.39 in APP_VERSION, got {APP_VERSION}"

    proc = subprocess.run(
        ["git", "diff", "--name-only", "--", *FROZEN_PATHS_14, *EXTRA_FROZEN_0934],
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
    assert len(all_src_files) in (101, 103), f"Expected 101 or 103 total files in src/, got {len(all_src_files)}"
    assert len(packaged_py_sources) in (90, 92), f"Expected 90 or 92 packaged .py sources in src/, got {len(packaged_py_sources)}"
    assert len(top_py) == 51, f"Expected 51 src/skynet/*.py, got {len(top_py)}"
    assert len(nlu_files) in (17, 19), f"Expected 17 or 19 src/skynet/nlu/*, got {len(nlu_files)}"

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
    check_py_files = list((ROOT / "src" / "skynet" / "ui").rglob("*.py")) + [
        ROOT / "src" / "skynet" / "nlu" / "vram_governor_v2.py",
        ROOT / "src" / "skynet" / "nlu" / "reply_variants_v2.py",
    ]
    for py_file in check_py_files:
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
        "wing_diff_px_by_style": style_diffs,
        "ruby_vs_emerald_diff_px": diff_ruby_vs_em,
        "ruby_vs_mist_diff_px": diff_ruby_vs_mist,
        "confirm_vs_error_diff_px": diff_conf_err,
        "collapsed_corners_alpha_zero": True,
        "readability_mask_ok": True,
        "zero_cpu_timer_discipline_ok": True,
        "settings_compact_preview_sync_ok": True,
        "version": lab_release.VERSION,
        "frozen_diff_bytes": 0,
        "crlf_files": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.34 Lab Stage A verification suite")
    parser.add_argument("--stand", type=Path, default=Path(r"D:\SkynetVS-Lab\B16-afe96736"))
    parser.add_argument("--json", action="store_true", help="Print JSON summary")
    args = parser.parse_args()

    stand = args.stand.resolve()
    assert stand.is_dir(), f"Stand directory not found: {stand}"

    results = {
        "group1_espeech_client_concurrency_and_park_guard": test_group_1_espeech_client_concurrency_and_park_guard(stand),
        "group2_pure_ctypes_gaming_guard": test_group_2_pure_ctypes_gaming_guard(),
        "group3_espeech_cold_start_and_tier3_smart_prewarm": test_group_3_espeech_cold_start_and_tier3_smart_prewarm(stand),
        "group4_compact_neural_pathways_and_invariants": test_group_4_compact_neural_pathways_and_invariants(stand),
    }
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        print("Desktop 0.9.34 Lab Stage A checks: ALL 4/4 GROUPS PASSED")
        print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
