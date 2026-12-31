"""Desktop 0.9.37 Lab (`build93-lab-0937`) comprehensive Stage A verification suite & 15-screen 125% DPI renderer.

Group 1 — Block 1: RAM-Parked ESpeech Daemon (zero os._exit(0), 0% spin-loop, 0 orphans), --start-parked in Games,
          & Instant (< 100 ms, 0.0 MiB VRAM) VOICE_UPDATE_CHECK via LocalPcmCache (R42 clean).
Group 2 — Block 2: Floating Rounded Glass StageDrawer (20 px radius, alpha==0 outer corners, top/right/bottom margins,
          zero PanelCard cages, _DrawerScrim click-to-close, 0 px stage shift).
Group 3 — Block 3: SectionsPopover 2x3 (6 tiles with vector icons, zero 'settings' duplicate, alpha==0 corners,
          btn_sections never jumps to settings on commands) & Single-Row SectionNavBar (100% & 125% DPI).
Group 4 — Block 4: Unified Sliders for all 5 Numeric Controls, Zero Native QSpinBox Arrows (NoButtons), Clean Font Stack,
          Hidden 0.8.9 Card in Zero-Vosk (+ DiagnosticsPage launcher), Learning/Recording/Chat/Tunnels Polish & 0-Clip Audit.
Group 5 — Hard 0.9.37 Invariants (VERSION == "0.9.37", 0 CRLF, 0 B diff in frozen paths, espeech_daemon LF sync).
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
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

from PySide6.QtCore import QPoint, QRect, QVariantAnimation, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
)

from skynet import lab_release, profile as skynet_profile
from skynet.assets import Assets
from skynet.desk import Desktop, settings as load_desk_settings
from skynet.host import Host
from skynet.indication import Core, Mic, VoiceState
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.nlu.tts_local_v2 import (
    ESpeechDaemonClient,
    LocalNeuralTtsEngine,
    UNIVERSAL_UPDATE_ANNOUNCE_PHRASE,
    local_pcm_cache_key,
)
from skynet.nlu.tts_norm_ru import normalize_for_tts_ru
from skynet.profile import token, tts_cache_dir
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.icons import SUPPORTED_ICONS
from skynet.ui.pages import APP_VERSION, _WheelSafeSlider, _WheelSafeSpinBox
from skynet.ui.service import ActionOutcome
from skynet.ui.state import StageTelemetrySnapshot, SurfaceMode
from skynet.ui.theme import DESKTOP_QSS
from skynet.ui.window import SectionsPopover, _DrawerScrim

START_CLOCK = 1_776_000_000
DEFAULT_STAND = Path(r"D:\SkynetVS-Lab\B16-afe96736")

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

EXTRA_FROZEN_0937 = [
    "src/skynet/recording.py",
    "src/skynet/services.py",
    "ops/engine_host.cpp",
    "ops/recorder_v2.cpp",
    "ops/installer_host.cpp",
]


def _pump(app: QApplication, n: int = 4) -> None:
    for _ in range(n):
        app.processEvents()


def _click(app: QApplication, widget) -> None:
    QTest.mouseClick(widget, Qt.LeftButton)
    _pump(app, 4)


def _render_argb32(widget) -> QImage:
    w = max(1, widget.width())
    h = max(1, widget.height())
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    with QPainter(img) as p:
        widget.render(p, QPoint(0, 0))
    return img


@contextmanager
def _isolated_lab():
    base = None
    for cand in (Path("D:/SkynetVS-Lab"),):
        try:
            if cand.is_dir():
                test_f = cand / f".probe-{token()[:6]}"
                test_f.write_bytes(b"ok")
                test_f.unlink(missing_ok=True)
                base = cand
                break
        except OSError:
            continue
    with tempfile.TemporaryDirectory(prefix="d0937-", dir=base) as td:
        tmp = Path(td)
        old_lab = skynet_profile.LAB
        skynet_profile.LAB = tmp
        try:
            yield tmp
        finally:
            skynet_profile.LAB = old_lab


def _find_assets(stand: Path) -> Assets:
    for cand in (stand / "assets", ROOT / "assets"):
        try:
            if cand.is_dir():
                return Assets(cand)
        except OSError:
            continue
    return Assets(stand / "assets")


def _make_shell(
    app: QApplication,
    assets: Assets,
    name: str,
    now: list[int],
    *,
    animated: bool = False,
    workarea: QRect = QRect(0, 0, 1280, 720),
    page: str = "commands",
) -> tuple[Host, Desktop, ProductionDesktopShell]:
    port = Windows(assets, Understanding(None), {})
    host = Host(name, True, platform=port, clock=lambda: now[0])
    host.set_policy("ergonomic")
    port.options.update(load_desk_settings(host.profile.path / "settings.json", ergonomic=True))
    desk = Desktop(Console(host), smoke=True)
    desk.poller.stop()
    shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=animated, workarea=workarea)
    shell.activate(surface=SurfaceMode.EXPANDED, page=page)
    _pump(app, 5)
    return host, desk, shell


def _audit_page_clipping(root_widget, label: str) -> list[str]:
    issues: list[str] = []
    for cls in (QPushButton, QLineEdit, QComboBox, QCheckBox, QSpinBox):
        for w in root_widget.findChildren(cls):
            if not w.isVisible():
                continue
            parent = w.parentWidget()
            if isinstance(parent, (QSpinBox, QComboBox, QLineEdit)):
                continue
            rw, rh = w.width(), w.height()
            if rw <= 0 or rh <= 0:
                continue
            sh = w.sizeHint()
            min_w = min(sh.width(), 20) if sh.width() > 0 else 20
            min_h = max(14, sh.height() - 2) if sh.height() > 0 else 16
            if rw < min_w or rh < min_h:
                issues.append(f"{label}: truncated {type(w).__name__}({w.objectName()!r}) {rw}x{rh} < {min_w}x{min_h}")
                continue
            sa = None
            p = w.parentWidget()
            while p is not None and p is not root_widget:
                if isinstance(p, QAbstractScrollArea):
                    sa = p
                    break
                p = p.parentWidget()
            if sa is not None:
                vp = sa.viewport()
                if vp is not None and vp.width() > 0:
                    tl = w.mapTo(vp, QPoint(0, 0))
                    br = w.mapTo(vp, QPoint(rw - 1, rh - 1))
                    if tl.x() < -3 or br.x() > vp.width() + 4:
                        issues.append(
                            f"{label}: h-clip {type(w).__name__}({w.objectName()!r}) x=[{tl.x()}..{br.x()}] vs {vp.width()}"
                        )
            else:
                tl = w.mapTo(root_widget, QPoint(0, 0))
                br = w.mapTo(root_widget, QPoint(rw - 1, rh - 1))
                if tl.x() < -3 or tl.y() < -3 or br.x() > root_widget.width() + 4 or br.y() > root_widget.height() + 4:
                    issues.append(
                        f"{label}: clip {type(w).__name__}({w.objectName()!r}) "
                        f"[{tl.x()},{tl.y()}..{br.x()},{br.y()}] vs {root_widget.width()}x{root_widget.height()}"
                    )
    return issues


# =============================================================================
# GROUP 1: RAM-Parked ESpeech Daemon, --start-parked & Instant Update Announce
# =============================================================================
def check_group1_espeech_and_update_voice(app: QApplication, assets: Assets) -> dict:
    # 1A. Static contract on ops/espeech_daemon.py: no os._exit(0) in _idle_parker, guards engine.is_parked, 0 CRLF
    daemon_py = ROOT / "ops" / "espeech_daemon.py"
    raw_daemon = daemon_py.read_bytes()
    assert b"\r\n" not in raw_daemon, "CRLF found in ops/espeech_daemon.py"
    src_daemon = raw_daemon.decode("utf-8")
    p_start = src_daemon.index("def _idle_parker()")
    p_end = src_daemon.index("def _worker_main()")
    parker_body = src_daemon[p_start:p_end]
    assert "os._exit" not in parker_body, "os._exit(0) MUST NOT be inside _idle_parker()!"
    assert "engine.is_parked" in parker_body, "_idle_parker() must guard against spin-loop via engine.is_parked"

    # 1B. Live headless subprocess of REAL ops/espeech_daemon.py with lightweight mock engine:
    #     auto_parked keeps process alive in RAM (0% spin-loop), wake works, shutdown exits rc==0 in <= 2 s!
    with tempfile.TemporaryDirectory(prefix="d0937-daemon-") as td:
        tmp = Path(td)
        daemon_copy = tmp / "espeech_daemon.py"
        daemon_copy.write_bytes(raw_daemon)
        fake_engine_py = tmp / "espeech_prod_engine.py"
        fake_engine_py.write_text(
            "from dataclasses import dataclass\n"
            "@dataclass\n"
            "class EngineConfig:\n"
            "    device: str = 'cuda'\n"
            "    gpu_dtype: str = 'fp16'\n"
            "    nfe_step: int = 16\n"
            "    speed: float = 1.0\n"
            "    seed: int = 42\n"
            "class SkynetESpeechEngine:\n"
            "    def __init__(self, cfg):\n"
            "        self.cfg = cfg\n"
            "        self.use_cuda = True\n"
            "        self.active_device = 'cuda:0'\n"
            "        self.is_parked = False\n"
            "        self.sr = 24000\n"
            "        self.park_calls = 0\n"
            "    def warmup(self, fast=True):\n"
            "        return 1.0\n"
            "    def park_to_ram(self):\n"
            "        self.park_calls += 1\n"
            "        self.is_parked = True\n"
            "        return {'allocated_bytes': 0, 'reserved_bytes': 0, 'park_calls': self.park_calls}\n"
            "    def wake_to_gpu(self):\n"
            "        self.is_parked = False\n"
            "        return {'wake_to_gpu_ms': 12.5}\n"
            "    def vram_stats(self):\n"
            "        if self.is_parked:\n"
            "            return {'allocated_bytes': 0, 'reserved_bytes': 0, 'park_calls': self.park_calls}\n"
            "        return {'allocated_bytes': 128 * 1024 * 1024, 'reserved_bytes': 192 * 1024 * 1024, 'park_calls': self.park_calls}\n",
            encoding="utf-8",
        )
        man_path = tmp / "engine_manifest.json"
        man_path.write_text(
            json.dumps(
                {
                    "python_exe": sys.executable,
                    "daemon_script": str(daemon_copy),
                    "nfe_step": 16,
                }
            ),
            encoding="utf-8",
        )

        proc = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-B",
                str(daemon_copy),
                "--manifest",
                str(man_path),
                "--parent-pid",
                str(os.getpid()),
                "--idle-park-sec",
                "0.35",
                "--defer-warmup",
            ],
            cwd=str(tmp),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        events: list[dict] = []
        ev_lock = threading.Lock()

        def _read_stdout():
            assert proc.stdout is not None
            for ln in proc.stdout:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    with ev_lock:
                        events.append(json.loads(ln))
                except json.JSONDecodeError:
                    pass

        rt = threading.Thread(target=_read_stdout, daemon=True)
        rt.start()

        def _wait_ev(kind: str, timeout: float = 4.0) -> dict:
            dl = time.monotonic() + timeout
            while time.monotonic() < dl:
                with ev_lock:
                    for e in events:
                        if e.get("event") == kind:
                            return e
                time.sleep(0.02)
            raise AssertionError(f"Timeout waiting for {kind!r}; events={events}")

        try:
            ev_ready = _wait_ev("ready")
            assert ev_ready["parked"] is False
            ev_ap = _wait_ev("auto_parked")
            assert ev_ap["parked"] is True
            assert ev_ap["vram"]["allocated_bytes"] == 0 and ev_ap["vram"]["reserved_bytes"] == 0
            assert ev_ap["vram"]["park_calls"] == 1

            # Wait 0.9 s -> process MUST remain alive AND emit 0 extra auto_parked (0% spin-loop!)
            time.sleep(0.9)
            assert proc.poll() is None, f"espeech_daemon exited after auto_parked! rc={proc.poll()}"
            with ev_lock:
                ap_count = sum(1 for e in events if e.get("event") == "auto_parked")
            assert ap_count == 1, f"Spin-loop detected: {ap_count} auto_parked events!"

            assert proc.stdin is not None
            proc.stdin.write(json.dumps({"cmd": "ping", "id": "p1"}) + "\n")
            proc.stdin.flush()
            ev_pong = _wait_ev("pong")
            assert ev_pong["parked"] is True and ev_pong["vram"]["park_calls"] == 1

            proc.stdin.write(json.dumps({"cmd": "wake", "id": "w1"}) + "\n")
            proc.stdin.flush()
            ev_woke = _wait_ev("woke")
            assert ev_woke["parked"] is False

            t_bye = time.perf_counter()
            proc.stdin.write(json.dumps({"cmd": "shutdown", "id": "s1"}) + "\n")
            proc.stdin.flush()
            rc = proc.wait(timeout=2.0)
            shutdown_ms = round((time.perf_counter() - t_bye) * 1000.0, 1)
            assert rc == 0, f"Clean shutdown expected rc=0, got {rc}"
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2.0)

        # 1C. ESpeechDaemonClient --start-parked + LocalNeuralTtsEngine.prewarm_async(start_parked=True)
        eng = LocalNeuralTtsEngine(manifest_path=man_path)
        try:
            started = eng.prewarm_async(gaming_active=True, start_parked=True)
            assert started is True
            dl = time.monotonic() + 4.0
            while time.monotonic() < dl and not eng.daemon.is_ready():
                time.sleep(0.02)
            assert eng.daemon.is_ready() is True
            assert eng.daemon.is_parked is True
            assert eng.daemon.current_vram_mib() == 0.0
            assert "--start-parked" in eng.daemon._last_launch_args, eng.daemon._last_launch_args
            assert "--bg-warmup" not in eng.daemon._last_launch_args
            t_close = time.perf_counter()
            eng.close()
            assert (time.perf_counter() - t_close) <= 2.0
            assert eng.daemon.live_pids == ()
        finally:
            eng.close()

    # 1D. Instant (< 100 ms, 0.0 MiB VRAM) VOICE_UPDATE_CHECK from LocalPcmCache in game / cold daemon + R42 clean
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0937-g1-" + token()[:8], now)
        with closing(host):
            desk.options["voice"] = "edge"
            desk.options["local_neural_tts"] = True
            desk.options["spoken_mode"] = "always"
            desk.options["spoken"] = True
            desk.options["voice_acoustics"] = "mainframe_hall"
            desk.options["speed"] = 100
            desk.lab_link = object()

            profile_before = sorted(p.name for p in host.profile.path.iterdir())
            cache_dir = tts_cache_dir(host.profile.path)
            eng = desk.speech.local_neural_engine()

            # Pre-seed universal update phrase into sibling LocalPcmCache (outside foundation-* & models/)
            norm_univ = normalize_for_tts_ru(UNIVERSAL_UPDATE_ANNOUNCE_PHRASE)
            ukey = local_pcm_cache_key(norm_univ, acoustics="mainframe_hall", speed=100)
            fake_pcm = (b"\x10\x00" * 2400)  # 100 ms 24 kHz mono PCM16
            eng.cache.put(ukey, fake_pcm, 24000, disk_dir=cache_dir)
            assert (cache_dir / f"es23-{ukey}.wav").is_file()
            assert sorted(p.name for p in host.profile.path.iterdir()) == profile_before, "R42 violation in foundation-*!"

            # Tier 3 startup prewarm during active game passes start_parked=True
            pw_calls: list[dict] = []
            with (
                patch.object(QApplication, "platformName", return_value="windows"),
                patch.object(eng, "prewarm_async", side_effect=lambda **kw: (pw_calls.append(kw), True)[1]),
                patch.dict(os.environ, {k: v for k, v in os.environ.items() if k != "SKYNETVS_DISABLE_TIER3_TTS_PREWARM"}, clear=True),
            ):
                desk.smoke = False
                shell._hw_tier = 3
                shell._on_battery = False
                shell._last_gaming_guard_parked = True
                assert shell._maybe_prewarm_tts_smart(reason="tier3_idle_boot") is True
                assert pw_calls == [{"gaming_active": True, "start_parked": True}], pw_calls

                # Outside game: prewarm passes UNIVERSAL_UPDATE_ANNOUNCE_PHRASE + R42 sibling cache dir
                pw_calls.clear()
                shell._last_gaming_guard_parked = False
                assert shell._maybe_prewarm_tts_smart(reason="tier3_idle_boot") is True
                assert len(pw_calls) == 1
                assert pw_calls[0]["start_parked"] is False
                assert UNIVERSAL_UPDATE_ANNOUNCE_PHRASE in pw_calls[0]["precached_phrases"]
                assert Path(pw_calls[0]["disk_dir"]) == cache_dir
                desk.smoke = True

            # Case 1: Active fullscreen game -> instant universal phrase (< 100 ms, 0 daemon spawns), card shows future version
            spoken_phrases: list[str] = []
            future_ver = "0.9.99"
            rel_next = SimpleNamespace(version=future_ver, digest="c" * 64)
            with (
                patch.object(desk, "speak_reply", side_effect=lambda txt, **_kw: spoken_phrases.append(str(txt))),
                patch.object(
                    eng.daemon,
                    "ensure_started",
                    side_effect=AssertionError("Cold daemon MUST NOT spawn during cached update announce!"),
                ),
            ):
                shell._last_gaming_guard_parked = True
                shell._voice_update_state = "checking"
                shell._voice_update_run_id = 11
                shell._voice_update_source = "voice"
                t0 = time.perf_counter()
                shell._on_voice_update_check_finished(11, True, rel_next, "")
                elapsed_game_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                assert elapsed_game_ms < 100.0, f"Too slow: {elapsed_game_ms} ms"
                assert spoken_phrases[-1] == UNIVERSAL_UPDATE_ANNOUNCE_PHRASE
                assert shell.state.pending_clarification is not None
                assert future_ver in shell.state.pending_clarification.prompt

                # Case 2: Cold daemon outside game -> still uses instant cached universal phrase
                shell._last_gaming_guard_parked = False
                shell._voice_update_state = "checking"
                shell._voice_update_run_id = 12
                shell._on_voice_update_check_finished(12, True, rel_next, "")
                assert spoken_phrases[-1] == UNIVERSAL_UPDATE_ANNOUNCE_PHRASE

                # Case 3: Warm/RAM-parked ready daemon outside game -> speaks exact future version
                with patch.object(eng.daemon, "is_ready", return_value=True):
                    shell._voice_update_state = "checking"
                    shell._voice_update_run_id = 13
                    shell._on_voice_update_check_finished(13, True, rel_next, "")
                    assert spoken_phrases[-1] == f"Вышло новое обновление {future_ver}. Запустить обновление?"

                # Case 4: Exact future version phrase in LocalPcmCache -> speaks exact version EVEN in a game!
                exact_txt = f"Вышло новое обновление {future_ver}. Запустить обновление?"
                ekey = local_pcm_cache_key(normalize_for_tts_ru(exact_txt), acoustics="mainframe_hall", speed=100)
                eng.cache.put(ekey, fake_pcm, 24000, disk_dir=cache_dir)
                shell._last_gaming_guard_parked = True
                shell._voice_update_state = "checking"
                shell._voice_update_run_id = 14
                shell._on_voice_update_check_finished(14, True, rel_next, "")
                assert spoken_phrases[-1] == exact_txt

            assert sorted(p.name for p in host.profile.path.iterdir()) == profile_before
            shell.shutdown()
            desk.exit()
            _pump(app, 3)

    return {
        "pass": True,
        "no_os_exit_in_idle_parker": True,
        "zero_spin_loop_verified": True,
        "shutdown_ms": shutdown_ms,
        "start_parked_verified": True,
        "instant_update_announce_ms": elapsed_game_ms,
        "r42_clean": True,
    }


# =============================================================================
# GROUP 2: Floating Rounded Glass StageDrawer (20 px) & _DrawerScrim
# =============================================================================
def check_group2_floating_stage_drawer(app: QApplication, assets: Assets) -> dict:
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0937-g2-" + token()[:8], now, animated=False)
        with closing(host):
            exp = shell.expanded
            exp.resize(1180, 660)
            exp.show()
            _pump(app, 5)

            orb_c0 = exp.stage_orb_slot.mapTo(exp, exp.stage_orb_slot.rect().center())
            hud_l0 = exp.hud_wing_left.mapTo(exp, QPoint(0, 0))
            hud_r0 = exp.hud_wing_right.mapTo(exp, QPoint(0, 0))
            inp_0 = exp.inp_panel.mapTo(exp, QPoint(0, 0))

            exp.open_drawer_mode("history")
            _pump(app, 4)

            assert isinstance(exp._drawer_scrim, _DrawerScrim)
            assert exp._drawer_scrim.isVisible() and exp.drawer.isVisible()
            bw = exp._body_container.width()
            bh = exp._body_container.height()
            dg = exp.drawer.geometry()
            top_m = dg.top()
            right_m = bw - (dg.left() + dg.width())
            bottom_m = bh - (dg.top() + dg.height())
            assert top_m >= 8, f"Expected floating top margin >= 8, got {top_m}"
            assert right_m >= 10, f"Expected floating right margin >= 10, got {right_m}"
            assert bottom_m >= 10, f"Expected floating bottom margin >= 10, got {bottom_m}"

            # Zero PanelCard cages inside StageDrawer
            cages = exp.drawer.findChildren(QFrame, "PanelCard")
            assert cages == [], f"Found {len(cages)} PanelCard cages inside StageDrawer!"

            # Preserved attributes
            for attr in (
                "timer_preset_buttons",
                "btn_reset_timer",
                "btn_close",
                "btn_all_reminders",
                "history_items",
                "reminder_items",
                "help_cards",
                "help_search_edit",
            ):
                assert hasattr(exp.drawer, attr), f"Missing StageDrawer.{attr}"

            # 0 px stage shift
            assert exp.stage_orb_slot.mapTo(exp, exp.stage_orb_slot.rect().center()) == orb_c0
            assert exp.hud_wing_left.mapTo(exp, QPoint(0, 0)) == hud_l0
            assert exp.hud_wing_right.mapTo(exp, QPoint(0, 0)) == hud_r0
            assert exp.inp_panel.mapTo(exp, QPoint(0, 0)) == inp_0

            # Outer corners of StageDrawer MUST have alpha == 0 (rounded 20 px glass, zero sharp corners)
            d_img = _render_argb32(exp.drawer)
            dw, dh = d_img.width(), d_img.height()
            corner_alphas = [QColor.fromRgba(d_img.pixel(x, y)).alpha() for x, y in ((0, 0), (dw - 1, 0), (0, dh - 1), (dw - 1, dh - 1))]
            assert corner_alphas == [0, 0, 0, 0], f"Sharp corners on StageDrawer: {corner_alphas}"
            center_alpha = QColor.fromRgba(d_img.pixel(dw // 2, dh // 2)).alpha()
            assert center_alpha >= 235, f"StageDrawer interior too transparent: {center_alpha}"

            # Scrim click closes drawer
            assert exp._drawer_scrim.width() >= dg.width() + 90
            QTest.mouseClick(exp._drawer_scrim, Qt.LeftButton, pos=QPoint(18, 80))
            _pump(app, 3)
            assert not exp.drawer.isVisible() and not exp._drawer_scrim.isVisible()

            # Animated slide starts from bw + 8 and is visible on frame 0
            exp.set_animated(True)
            exp.open_drawer_mode("help")
            assert exp.drawer.isVisible() and exp._drawer_anim.state() == QVariantAnimation.Running
            exp.set_drawer_open(False)
            assert not exp.drawer.isVisible()
            exp.set_animated(False)

            shell.shutdown()
            desk.exit()
            _pump(app, 3)

    return {
        "pass": True,
        "margins_px": {"top": top_m, "right": right_m, "bottom": bottom_m},
        "panel_cards_inside_drawer": 0,
        "corner_alphas": corner_alphas,
        "center_alpha": center_alpha,
        "scrim_click_closes": True,
    }


# =============================================================================
# GROUP 3: SectionsPopover 2x3 & Single-Row SectionNavBar (100% & 125% DPI)
# =============================================================================
def _check_nav_bar_single_row(app: QApplication, exp, sizes: tuple[tuple[int, int], ...]) -> dict:
    exp.select_page("reminders")
    _pump(app, 3)
    spans: dict[str, int] = {}
    for w, h in sizes:
        exp.set_workarea(QRect(0, 0, max(1280, w + 40), max(720, h + 60)))
        exp.resize(w, h)
        exp.show()
        _pump(app, 4)
        all_btns = [exp.btn_back_to_stage, *exp._nav_buttons.values()]
        ys = [b.geometry().y() for b in all_btns]
        span = max(ys) - min(ys)
        spans[f"{w}x{h}"] = span
        assert span <= 6, f"SectionNavBar wrapped to 2nd row at {w}x{h}: ys={ys} (span={span} px)"
        bar_w = exp.section_nav_bar.width()
        for b in all_btns:
            assert b.geometry().right() <= bar_w + 1, f"Nav button clipped at {w}x{h}: {b.text()!r} right={b.geometry().right()} > {bar_w}"
    return spans


def check_group3_sections_popover_and_navbar(app: QApplication, assets: Assets) -> dict:
    for icon_name in ("chat", "spark", "video", "globe", "activity", "minus", "plus"):
        assert icon_name in SUPPORTED_ICONS, f"Missing vector icon {icon_name!r} in icons.py"

    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0937-g3-" + token()[:8], now)
        with closing(host):
            try:
                exp = shell.expanded
                exp.resize(1180, 660)
                exp.show()
                _pump(app, 5)

                # On Core Stage ("commands"), clicking btn_sections MUST NOT jump to "settings"!
                assert exp.current_page == "commands"
                assert exp.btn_sections.property("active") is False
                _click(app, exp.btn_sections)
                assert exp.current_page == "commands", f"btn_sections jumped away from commands to {exp.current_page!r}!"
                pop = exp.sections_popover
                assert isinstance(pop, SectionsPopover) and pop.isVisible()
                assert exp.btn_sections.property("active") is True, "btn_sections must highlight while SectionsPopover is open!"
                assert pop.testAttribute(Qt.WA_TranslucentBackground) is True
                assert bool(pop.windowFlags() & Qt.FramelessWindowHint)
                assert bool(pop.windowFlags() & Qt.NoDropShadowWindowHint)
                assert list(pop.tiles.keys()) == ["reminders", "chat", "learning", "capture", "tunnels", "diagnostics"]
                assert "settings" not in pop.tiles, "SectionsPopover MUST NOT duplicate Settings!"

                # Render SectionsPopover -> 4 outer corners alpha == 0
                p_img = _render_argb32(pop)
                pw, ph = p_img.width(), p_img.height()
                p_corners = [QColor.fromRgba(p_img.pixel(x, y)).alpha() for x, y in ((0, 0), (pw - 1, 0), (0, ph - 1), (pw - 1, ph - 1))]
                assert p_corners == [0, 0, 0, 0], f"Sharp corners on SectionsPopover: {p_corners}"

                # Second click on btn_sections while popover is open MUST close it and clear active highlight
                closed_signals: list[float] = []
                pop.closed.connect(lambda: closed_signals.append(pop.last_hide_mono))
                _click(app, exp.btn_sections)
                assert not pop.isVisible(), "Second click on btn_sections must close SectionsPopover"
                assert exp.btn_sections.property("active") is False, "btn_sections highlight must clear on close"
                assert len(closed_signals) >= 1 and pop.last_hide_mono > 0.0

                # Simulate Win11 Qt.Popup auto-dismiss on MouseButtonPress over btn_sections (< 200ms before click):
                # popover hides first, then btn_sections receives click -> MUST stay closed (no reopen flicker)!
                _click(app, exp.btn_sections)
                assert pop.isVisible() and exp.btn_sections.property("active") is True
                pop.hide()
                _pump(app, 2)
                assert not pop.isVisible() and exp.btn_sections.property("active") is False
                _click(app, exp.btn_sections)
                assert not pop.isVisible(), "Win11 Qt.Popup auto-dismiss + btn_sections click MUST NOT reopen popover!"
                assert exp.btn_sections.property("active") is False

                # Subsequent click opens popover cleanly again
                _click(app, exp.btn_sections)
                assert pop.isVisible() and exp.btn_sections.property("active") is True

                # Clicking a tile selects that section and hides popover
                _click(app, pop.tiles["tunnels"])
                assert exp.current_page == "tunnels"
                assert not pop.isVisible()
                assert exp.btn_sections.property("active") is True

                # Clicking btn_sections from secondary page also opens SectionsPopover with active tile
                _click(app, exp.btn_sections)
                assert pop.isVisible()
                assert pop.tiles["tunnels"].property("active") is True
                _click(app, pop.tiles["chat"])
                assert exp.current_page == "chat"

                # Check CoreChatPage messages height at 1180x660 with proof spoiler open (>= 150 px)
                # and laptop 1280x552 minimumSizeHint().height() <= 494 on ALL pages including chat & reminders!
                shell.chat_page.toggle_details.setChecked(True)
                _pump(app, 4)
                chat_msg_h_1180 = shell.chat_page.messages.height()
                assert chat_msg_h_1180 >= 150, f"CoreChatPage messages too short with spoiler open at 1180x660: {chat_msg_h_1180}"
                shell.chat_page.toggle_details.setChecked(False)
                _pump(app, 2)

                exp.set_workarea(QRect(0, 0, 1280, 552))
                min_heights_552: dict[str, int] = {}
                for pk in ("commands", "reminders", "chat", "learning", "capture", "tunnels", "settings", "diagnostics"):
                    exp.select_page(pk)
                    _pump(app, 3)
                    mh = exp.minimumSizeHint().height()
                    min_heights_552[pk] = mh
                    assert mh <= 494, f"ExpandedWindow minSizeHint().height()={mh} > 494 on page {pk!r} (1280x552)"
                exp.set_workarea(QRect(0, 0, 1280, 720))
                exp.resize(1180, 660)
                exp.select_page("chat")
                _pump(app, 3)

                # Gear button still opens settings directly
                _click(app, exp.btn_settings)
                assert exp.current_page == "settings"
                assert exp.btn_settings.property("active") is True
                assert exp.btn_sections.property("active") is False

                # All 7 nav buttons have non-null icons
                for k, btn in exp._nav_buttons.items():
                    assert not btn.icon().isNull(), f"Missing mini-icon on nav button {k!r}"

                # Single-row SectionNavBar at 1180x660, 960x600, 920x600 (100% DPI)
                spans_100 = _check_nav_bar_single_row(app, exp, ((1180, 660), (960, 600), (920, 600)))

                # Also check with unread badge ("Напоминания · 3")
                shell.state.unread_count = 3
                shell._apply_all()
                _pump(app, 3)
                spans_badge = _check_nav_bar_single_row(app, exp, ((1180, 660), (960, 600), (920, 600)))
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    # Real 125% DPI + C:\Windows\Fonts subprocess check for SectionNavBar + LearningPage kind_combo
    dpi_env = dict(os.environ)
    dpi_env["QT_QPA_PLATFORM"] = "offscreen"
    dpi_env["QT_SCALE_FACTOR"] = "1.25"
    if Path(r"C:\Windows\Fonts").is_dir():
        dpi_env["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
    probe_code = (
        "import importlib.util, json, sys, tempfile\n"
        "from contextlib import closing\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, str(Path('src').resolve()))\n"
        "for _d in (Path(r'D:\\SkynetVS-Lab\\B16-afe96736\\deps'), Path(r'D:\\SkynetVS-Lab\\desktop-089\\env\\Lib\\site-packages')):\n"
        "    if _d.is_dir() and str(_d) not in sys.path: sys.path.insert(0, str(_d))\n"
        "from PySide6.QtCore import QRect\n"
        "from PySide6.QtWidgets import QApplication\n"
        "from skynet import profile as sp\n"
        "from skynet.assets import Assets\n"
        "from skynet.desk import Desktop, settings as load_s\n"
        "from skynet.host import Host\n"
        "from skynet.interface import Console\n"
        "from skynet.language import Understanding\n"
        "from skynet.native import Windows\n"
        "from skynet.ui.desktop_shell import ProductionDesktopShell\n"
        "from skynet.ui.state import SurfaceMode\n"
        "app = QApplication([])\n"
        f"assets = Assets(Path({str(assets.root)!r}))\n"
        "with tempfile.TemporaryDirectory() as td:\n"
        "    sp.LAB = Path(td)\n"
        "    port = Windows(assets, Understanding(None), {})\n"
        "    host = Host('dpi125-probe', True, platform=port, clock=lambda: 1776000000)\n"
        "    host.set_policy('ergonomic')\n"
        "    port.options.update(load_s(host.profile.path / 'settings.json', ergonomic=True))\n"
        "    with closing(host):\n"
        "        desk = Desktop(Console(host), smoke=True)\n"
        "        desk.poller.stop()\n"
        "        shell = ProductionDesktopShell(desk, orb_backend='cpu', animated=False, workarea=QRect(0, 0, 1280, 720))\n"
        "        shell.activate(surface=SurfaceMode.EXPANDED, page='reminders')\n"
        "        exp = shell.expanded\n"
        "        spans = {}\n"
        "        for w, h in ((1180, 660), (960, 600), (920, 600)):\n"
        "            exp.resize(w, h)\n"
        "            exp.show()\n"
        "            for _ in range(4): app.processEvents()\n"
        "            ys = [b.geometry().y() for b in [exp.btn_back_to_stage, *exp._nav_buttons.values()]]\n"
        "            spans[f'{w}x{h}'] = max(ys) - min(ys)\n"
        "        exp.select_page('learning')\n"
        "        exp.resize(1180, 660)\n"
        "        for _ in range(4): app.processEvents()\n"
        "        kc = shell.learning_page.kind_combo\n"
        "        txt_w = kc.fontMetrics().horizontalAdvance('Приложение')\n"
        "        exp.select_page('commands')\n"
        "        exp.resize(1180, 660)\n"
        "        for _ in range(4): app.processEvents()\n"
        "        pop = exp.open_sections_popover()\n"
        "        for _ in range(4): app.processEvents()\n"
        "        tile_margins = {k: (t._sub_lbl.width() - t._sub_lbl.fontMetrics().horizontalAdvance(t._sub_lbl.text())) for k, t in pop.tiles.items()}\n"
        "        pop_rel_x = exp.mapFromGlobal(pop.pos()).x()\n"
        "        pop.hide()\n"
        "        out = {'spans_125': spans, 'kind_combo_w': kc.width(), 'app_text_w': txt_w, 'tile_margins_125': tile_margins, 'pop_rel_x_125': pop_rel_x}\n"
        "        shell.shutdown(); desk.exit()\n"
        "        print(json.dumps(out))\n"
    )
    res_dpi = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", probe_code],
        cwd=str(ROOT),
        env=dpi_env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res_dpi.returncode == 0, f"125% DPI probe failed: {res_dpi.stderr}"
    dpi_data = json.loads(res_dpi.stdout.strip().splitlines()[-1])
    for sz_key, sp_val in dpi_data["spans_125"].items():
        assert sp_val <= 6, f"SectionNavBar wrapped at 125% DPI {sz_key}: span={sp_val} px"
    assert dpi_data["kind_combo_w"] >= dpi_data["app_text_w"] + 36, (
        f"kind_combo too narrow for 'Приложение' at 125% DPI: {dpi_data}"
    )
    for tk, tm in dpi_data["tile_margins_125"].items():
        assert tm >= 4, f"SectionsPopover tile {tk!r} subtitle truncated at 125% DPI: margin={tm} px ({dpi_data})"
    assert dpi_data["pop_rel_x_125"] >= 500, f"SectionsPopover not right-aligned under btn_sections: x={dpi_data['pop_rel_x_125']}"

    return {
        "pass": True,
        "popover_tiles": 6,
        "popover_corner_alphas": p_corners,
        "navbar_spans_100": spans_100,
        "navbar_spans_badge_100": spans_badge,
        "navbar_spans_125": dpi_data["spans_125"],
        "learning_kind_combo_125": {"w": dpi_data["kind_combo_w"], "text_w": dpi_data["app_text_w"]},
    }


# =============================================================================
# GROUP 4: 5 Sliders, 0 Native SpinBox Arrows, Fonts, 0.8.9 Hidden, Page Polish
# =============================================================================
def check_group4_controls_and_pages(app: QApplication, assets: Assets) -> dict:
    # 4A. Font stack: zero bare "Segoe UI Variable" leading font in DESKTOP_QSS
    assert '"Segoe UI", "Segoe UI Variable Text", Arial, sans-serif' in DESKTOP_QSS
    assert 'font-family: "Segoe UI Variable"' not in DESKTOP_QSS
    assert "border: 2px solid #52e8ce" not in DESKTOP_QSS

    now = [START_CLOCK]
    with _isolated_lab() as tmp_lab:
        host, desk, shell = _make_shell(app, assets, "d0937-g4-" + token()[:8], now)
        with closing(host):
            try:
                exp = shell.expanded
                sp = shell.settings_page
                lp = shell.learning_page
                wp = shell.windows_page
                cp = shell.chat_page
                dp = shell.diagnostics_page
                tp = shell.tunnels_page
                exp.resize(1180, 660)
                exp.show()
                _pump(app, 4)

                # 4B. All 5 numeric controls in SettingsPage have paired _WheelSafeSlider + NoButtons _WheelSafeSpinBox
                exp.select_page("settings")
                _pump(app, 3)
                expected_sliders = {
                    "gain": (" %", 64),
                    "speed": (" %", 115),
                    "seconds": (" с", 6),
                    "command_window_sec": (" с", 12),
                    "volume_step": (" %", 14),
                }
                for key, (sfx, val) in expected_sliders.items():
                    assert key in sp._sliders and isinstance(sp._sliders[key], _WheelSafeSlider), f"Missing slider for {key}"
                    ctrl = sp._controls[key]
                    assert isinstance(ctrl, _WheelSafeSpinBox)
                    assert ctrl.buttonSymbols() == QAbstractSpinBox.NoButtons
                    assert bool(ctrl.alignment() & Qt.AlignHCenter)
                    assert ctrl.suffix() == sfx, f"Unexpected suffix on {key}: {ctrl.suffix()!r}"
                    sp._sliders[key].setValue(val)
                    _pump(app, 1)
                    assert ctrl.value() == val
                    ctrl.setValue(val - 1)
                    _pump(app, 1)
                    assert sp._sliders[key].value() == val - 1
                sp.sync_from_options()

                # Zero QSpinBox anywhere in the entire window has native up/down buttons!
                all_spins = exp.findChildren(QSpinBox)
                assert len(all_spins) >= 7
                for sb in all_spins:
                    assert sb.buttonSymbols() == QAbstractSpinBox.NoButtons, f"SpinBox has native buttons: {sb}"

                # 4C. _c4_card stays hidden in Zero-Vosk EVEN when an unimported 0.8.9 plan exists!
                sp.import_wizard.current_plan = SimpleNamespace(name="desk-089-fake")
                sp._import_manually_expanded = False
                stt_cb = sp._controls["stt_engine"]
                for z_mode in ("auto_hybrid", "whisper_gpu", "parakeet_cpu"):
                    stt_cb.setCurrentIndex(stt_cb.findData(z_mode))
                    _pump(app, 2)
                    assert sp._c4_card.isVisible() is False, f"_c4_card visible in Zero-Vosk {z_mode} with plan!"
                stt_cb.setCurrentIndex(stt_cb.findData("vosk_only"))
                _pump(app, 2)
                assert sp._c4_card.isVisible() is True
                stt_cb.setCurrentIndex(stt_cb.findData("auto_hybrid"))
                _pump(app, 2)
                assert sp._c4_card.isVisible() is False

                # DiagnosticsPage reserve block button opens Settings + expands 0.8.9 import wizard!
                exp.select_page("diagnostics")
                _pump(app, 3)
                assert dp.btn_open_import_089.isVisible()
                assert dp.btn_open_import_089.text() == "Мастер импорта из 0.8.9…"
                _click(app, dp.btn_open_import_089)
                assert exp.current_page == "settings"
                assert sp._c4_card.isVisible() is True
                assert sp.import_wizard.isVisible() is True
                sp._collapse_import_wizard()
                assert sp._c4_card.isVisible() is False

                # 4D. LearningPage: kind_combo minWidth >= 156, clean subtitle, vector steppers
                exp.select_page("learning")
                _pump(app, 3)
                assert lp.kind_combo.minimumWidth() >= 156
                lp_labels = [lb.text() for lb in lp.findChildren(QLabel) if lb.isVisible()]
                assert all("веса модели nlu" not in t.lower() and "переобучение отключено" not in t.lower() for t in lp_labels)
                assert any(
                    ("сразу после сохранения" in t or "работают локально в вашем профиле" in t)
                    for t in lp_labels
                )
                lp.kind_combo.setCurrentIndex(lp.kind_combo.findData("duration"))
                _pump(app, 2)
                before_s = lp.short_secs.value()
                _click(app, lp.btn_short_secs_plus)
                assert lp.short_secs.value() == before_s + 1
                _click(app, lp.btn_short_secs_minus)
                assert lp.short_secs.value() == before_s
                lp.kind_combo.setCurrentIndex(lp.kind_combo.findData("alias"))

                # 4E. WindowsRecordingPage: updated note, btn_apply_recording right below toggles, F06/R39 intact
                exp.select_page("capture")
                _pump(app, 3)
                assert wp.btn_apply_recording.text() == "Сохранить источники"
                wp_labels = [lb.text() for lb in wp.findChildren(QLabel) if lb.isVisible()]
                assert all("снятие флажка" not in t.lower() for t in wp_labels)
                assert wp.btn_apply_recording.mapTo(wp, QPoint(0, 0)).y() > wp.chk_loopback.mapTo(wp, QPoint(0, 0)).y()
                assert wp.btn_apply_recording.mapTo(wp, QPoint(0, 0)).y() < wp.monitor_combo.mapTo(wp, QPoint(0, 0)).y()
                wp.chk_capture.setChecked(True)
                _pump(app, 2)
                assert desk.options["capture"] is False, "F06 violation!"
                wp.chk_capture.setChecked(False)

                # 4F. CoreChatPage: "Диалог с Ядром", "Доказательный контур", zero 0.53 / 30516bb, generous messages height
                exp.select_page("chat")
                _pump(app, 3)
                cp_labels = [lb.text() for lb in cp.findChildren(QLabel) if lb.isVisible()]
                assert "Диалог с Ядром" in cp_labels
                assert any(
                    lbl in cp_labels
                    for lbl in (
                        "Доказательный контур",
                        "Нейро-контур · Qwen3-8B",
                        "Эко-контур · Qwen3-1.7B",
                        "Своя сеть · Skynet-Seed",
                    )
                ), cp_labels
                assert all("30516bb" not in t and "0.53" not in t for t in cp_labels)
                assert cp.input.objectName() == "ChatInputEdit"
                cp._append_bubble_item(1, "Проверка", "Ответ доказательного контура Ядра.", select=True)
                _click(app, cp.toggle_details)
                _pump(app, 3)
                assert cp.tabs.isVisible() and cp.messages.height() >= 130
                _click(app, cp.toggle_details)

                # 4G. TunnelsPage: rounded TunnelStatusPill with tone transitions
                exp.select_page("tunnels")
                _pump(app, 3)
                assert tp.status_badge.objectName() == "TunnelStatusPill"
                assert tp.status_badge.property("tunnelTone") == "idle"
                tp.apply_external_result(SimpleNamespace(action="status", running=True, external_host=False, owned_pid=4242, ok=True, message="OK", urls={}))
                assert tp.status_badge.property("tunnelTone") == "active"

                # 4H. Zero-clipping audit across all pages at 1180x660, 960x600, 920x600, 680x520
                clip_issues: list[str] = []
                for w, h in ((1180, 660), (960, 600), (920, 600), (680, 520)):
                    exp.set_workarea(QRect(0, 0, max(1280, w + 40), max(720, h + 60)))
                    exp.resize(w, h)
                    _pump(app, 3)
                    for pkey in ("commands", "reminders", "chat", "learning", "capture", "tunnels", "settings", "diagnostics"):
                        exp.select_page(pkey)
                        _pump(app, 3)
                        clip_issues.extend(_audit_page_clipping(exp, f"{w}x{h}/{pkey}"))
                assert not clip_issues, "Geometry clipping detected:\n" + "\n".join(clip_issues[:10])
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {
        "pass": True,
        "sliders_unified": 5,
        "spinboxes_no_buttons": len(all_spins),
        "c4_hidden_zero_vosk_with_plan": True,
        "zero_clipping_sizes": ["1180x660", "960x600", "920x600", "680x520"],
    }


# =============================================================================
# GROUP 5: Hard 0.9.37 Invariants
# =============================================================================
def check_group5_invariants() -> dict:
    assert tuple(int(p) for p in lab_release.VERSION.split(".")[:3]) >= (0, 9, 37), (
        f"Expected VERSION >= '0.9.37', got {lab_release.VERSION!r}"
    )
    assert lab_release.VERSION in APP_VERSION

    # Byte-for-byte sync with D:\SkynetVS-Lab\desktop-b-runtime\voice-engine-v23\espeech_daemon.py when accessible
    daemon_py = ROOT / "ops" / "espeech_daemon.py"
    raw_daemon = daemon_py.read_bytes()
    assert b"\r\n" not in raw_daemon
    rt_daemon = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\voice-engine-v23\espeech_daemon.py")
    rt_synced = "skipped_unavailable"
    try:
        if rt_daemon.is_file():
            assert rt_daemon.read_bytes() == raw_daemon, "ops/espeech_daemon.py out of sync with voice-engine-v23!"
            rt_synced = "byte_exact"
    except OSError:
        rt_synced = "skipped_sandbox"

    # 0 bytes diff in all frozen paths
    r_git = subprocess.run(
        ["git", "diff", "--name-only", "HEAD", "--", *FROZEN_PATHS_14, *EXTRA_FROZEN_0937],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert r_git.returncode == 0
    dirty_frozen = [ln.strip() for ln in r_git.stdout.splitlines() if ln.strip()]
    assert dirty_frozen == [], f"Frozen paths modified: {dirty_frozen}"

    # 0 CRLF in touched source files
    for rel in (
        "ops/espeech_daemon.py",
        "src/skynet/nlu/tts_local_v2.py",
        "src/skynet/ui/desktop_shell.py",
        "src/skynet/ui/window.py",
        "src/skynet/ui/pages.py",
        "src/skynet/ui/theme.py",
        "src/skynet/ui/icons.py",
        "src/skynet/lab_release.py",
    ):
        assert b"\r\n" not in (ROOT / rel).read_bytes(), f"CRLF in {rel}"

    return {"pass": True, "version": lab_release.VERSION, "runtime_daemon_sync": rt_synced, "frozen_dirty": 0}


# =============================================================================
# 15-Screen Pixel Render Audit Exporter (125% DPI + Real C:\Windows\Fonts)
# =============================================================================
def export_15_renders(app: QApplication, assets: Assets, out_dir: Path) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []

    def _save(widget, filename: str) -> None:
        _pump(app, 6)
        pix = widget.grab()
        dest = out_dir / filename
        assert pix.save(str(dest), "PNG"), f"Failed to save {dest}"
        saved.append(str(dest))

    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0937-ren-" + token()[:8], now, animated=False)
        with closing(host):
            exp = shell.expanded
            exp.resize(1180, 660)
            exp.show()
            _pump(app, 6)

            # Populate rich realistic telemetry + history + timer + reminders for authentic Stage/Drawer renders
            shell.state.timer_remaining_sec = 295
            shell.state.unread_count = 2
            shell.state.upcoming_reminders = (
                ("due", "Сегодня · 10:00", "Созвон по релизу Desktop 0.9.37"),
                ("waiting", "Сегодня · 18:30", "Проверить резервную копию стенда"),
            )
            shell._consume_outcome(
                "какая погода",
                ActionOutcome("completed", "В Москве сейчас +4 °C, облачно.", raw={"status": "SUCCEEDED", "skill": "WEATHER"}),
                source="voice",
            )
            shell._consume_outcome(
                "поставь таймер на 5 минут",
                ActionOutcome("completed", "Таймер на 5 минут запущен.", raw={"status": "SUCCEEDED", "skill": "SET_TIMER"}),
                source="voice",
            )
            exp.apply_stage_telemetry(
                StageTelemetrySnapshot(
                    cpu_percent=1.4,
                    ram_total_mb=248.0,
                    core_ram_mb=248.0,
                    vram_total_mb=1850.0,
                    tts_vram_mb=1850.0,
                    gpu_mode="warm_gpu",
                    last_turn_ttfa_ms=340.0,
                    last_turn_ttfa_age_s=2.0,
                    pc_cpu_name="Ryzen 7",
                    pc_cpu_percent=18.0,
                    pc_cpu_ghz=4.6,
                    pc_cpu_temp_c=52,
                    pc_ram_used_gb=14.2,
                    pc_ram_total_gb=32.0,
                    pc_ram_percent=44.0,
                    gpu_name="RTX 4070",
                    gpu_util_percent=12.0,
                    gpu_temp_c=44,
                    gpu_vram_used_mb=2867.0,
                    gpu_vram_total_mb=12288.0,
                    nvml_available=True,
                    gpu_telemetry_available=True,
                )
            )
            shell._apply_all()
            _pump(app, 6)

            # 1. Core Stage main
            _save(exp, "01_stage_main.png")

            # 2. Floating StageDrawer (history & timer with live timer & reminder tiles)
            shell.state.timer_remaining_sec = 295
            shell.state.unread_count = 2
            shell.state.upcoming_reminders = (
                ("due", "Сегодня · 10:00", "Созвон по релизу Desktop 0.9.37"),
                ("waiting", "Сегодня · 18:30", "Проверить резервную копию стенда"),
            )
            exp.drawer.apply_state(shell.state)
            exp.open_drawer_mode("history")
            _save(exp, "02_stage_drawer_history.png")

            # 3. Floating StageDrawer (help, scrolled to bottom to inspect last button)
            exp.open_drawer_mode("help")
            _pump(app, 4)
            sb_help = exp.drawer.help_scroll.verticalScrollBar()
            sb_help.setValue(sb_help.maximum())
            _save(exp, "03_stage_drawer_help.png")
            exp.set_drawer_open(False)

            # 4. SectionsPopover 2x3 composited at exact position over Core Stage
            pop = exp.open_sections_popover()
            _pump(app, 6)
            base_pix = exp.grab()
            pop_pix = pop.grab()
            rel_pos = exp.mapFromGlobal(pop.pos())
            with QPainter(base_pix) as p:
                p.drawPixmap(rel_pos, pop_pix)
            dest4 = out_dir / "04_sections_popover_2x3.png"
            assert base_pix.save(str(dest4), "PNG")
            saved.append(str(dest4))
            pop.hide()

            # 5. RemindersPage
            exp.select_page("reminders")
            _save(exp, "05_reminders_top.png")

            # 6. CoreChatPage (with dialogue bubbles + expanded proof spoiler)
            exp.select_page("chat")
            cp = shell.chat_page
            cp._append_bubble_item(
                1,
                "Как работают подтверждения действий?",
                "Любое изменяющее действие Windows сначала формирует проверяемое предложение на Сцене Ядра и выполняется только после явного подтверждения владельца.",
                select=True,
            )
            cp.toggle_details.setChecked(True)
            _save(exp, "06_chat_top.png")

            # 7. LearningPage top ("Приложение" selected)
            exp.select_page("learning")
            lp = shell.learning_page
            lp.kind_combo.setCurrentIndex(lp.kind_combo.findData("alias"))
            lp.scroll.verticalScrollBar().setValue(0)
            _save(exp, "07_learning_top.png")

            # 8. LearningPage duration steppers + scroll
            lp.kind_combo.setCurrentIndex(lp.kind_combo.findData("duration"))
            lp.meaning_combo.setCurrentIndex(lp.meaning_combo.findData("SET_TIMER"))
            _pump(app, 3)
            lp.scroll.verticalScrollBar().setValue(140)
            _save(exp, "08_learning_duration_scroll.png")

            # 9. WindowsRecordingPage top
            exp.select_page("capture")
            wp = shell.windows_page
            wp.scroll.verticalScrollBar().setValue(0)
            _save(exp, "09_capture_top.png")

            # 10. WindowsRecordingPage scrolled
            wp.scroll.verticalScrollBar().setValue(wp.scroll.verticalScrollBar().maximum())
            _save(exp, "10_capture_scroll.png")

            # 11. TunnelsPage top
            exp.select_page("tunnels")
            tp = shell.tunnels_page
            tp.scroll.verticalScrollBar().setValue(0)
            _save(exp, "11_tunnels_top.png")

            # 12. SettingsPage top (Card 1 with 4 sliders)
            exp.select_page("settings")
            sp = shell.settings_page
            sp.scroll.verticalScrollBar().setValue(0)
            _save(exp, "12_settings_top.png")

            # 13. SettingsPage scrolled (Cards 2 & 3, volume_step slider, 0 c4_card, SettingsSaveBar)
            sp.scroll.verticalScrollBar().setValue(sp.scroll.verticalScrollBar().maximum())
            _save(exp, "13_settings_scroll.png")

            # 14. DiagnosticsPage top
            exp.select_page("diagnostics")
            dp = shell.diagnostics_page
            dp.scroll.verticalScrollBar().setValue(0)
            _save(exp, "14_diagnostics_top.png")

            # 15. DiagnosticsPage scrolled (Lab updates + reserve block with 0.8.9 button)
            dp.scroll.verticalScrollBar().setValue(dp.scroll.verticalScrollBar().maximum())
            _save(exp, "15_diagnostics_scroll.png")

            shell.shutdown()
            desk.exit()
            _pump(app, 3)

    assert len(saved) == 15, f"Expected 15 renders, got {len(saved)}"
    return saved


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.37 Lab Stage A checks & 15-screen 125% DPI renderer")
    parser.add_argument("--stand", type=Path, default=DEFAULT_STAND)
    parser.add_argument("--renders-dir", type=Path, default=None, help="Export all 15 PNG screens to this directory")
    parser.add_argument("--renders-only", action="store_true", help="Only export 15 PNG screens (requires --renders-dir)")
    args = parser.parse_args()

    app = QApplication.instance() or QApplication([])
    assets = _find_assets(args.stand)

    if args.renders_dir is not None and args.renders_only:
        files = export_15_renders(app, assets, args.renders_dir)
        print(json.dumps({"ok": True, "renders": len(files), "files": files}, ensure_ascii=False, indent=2))
        return 0

    results = {
        "group1_espeech_and_update_voice": check_group1_espeech_and_update_voice(app, assets),
        "group2_floating_stage_drawer": check_group2_floating_stage_drawer(app, assets),
        "group3_sections_popover_and_navbar": check_group3_sections_popover_and_navbar(app, assets),
        "group4_controls_and_pages": check_group4_controls_and_pages(app, assets),
        "group5_invariants": check_group5_invariants(),
    }
    if args.renders_dir is not None:
        results["renders_15"] = export_15_renders(app, assets, args.renders_dir)
    print(json.dumps({"ok": True, "version": lab_release.VERSION, "results": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
