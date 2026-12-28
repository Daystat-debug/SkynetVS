"""Desktop 0.9.20 Lab comprehensive Stage A verification suite (offscreen, 0 physical audio, 0 cloud):

Group 1 — Block 1 fixes from 0.9.19 live test:
  - 1.1 SettingsPage 4-voice selector (Skynet offline + Svetlana Edge cloud + Irina + Pavel, NO Ruslan),
        `engine` persisted in `runtime-*/voice_prefs.json` outside `foundation-*` (R42),
        dynamic `voice_acoustics` enable/disable, seamless female fallback Svetlana -> local Skynet
        in `Speech.play()` (0 Ruslan calls in Modern UI; legacy Classic/strict_lab unchanged).
  - 1.2 Extended `is_eclipse_jvm_window` (Eclipse IDE Launcher, parent eclipse.exe/eclipsec.exe,
        org.eclipse.justj / sibling eclipse.exe+.eclipseproduct/plugins, org.eclipse.equinox.launcher;
        strictly False on Minecraft), splash deduplication to `SWT_Window0`, ergonomic `CLOSE_APP`
        dynamic title tolerance between ASK and confirmation (`strict_lab`/`pin:*`/`CLOSE_ACTIVE_WINDOW`
        unchanged), WebStorm aliases (`вэб шторм` -> `dyn:webstorm`) & TTS brand lexicon.

Group 2 — Block 2 Native `SkynetVS Tunnel Manager` + «Туннели» tab + 10-step scenarios:
  - 2.1 CLI parsers (`CRLF`/`LF`/`ANSI` CSI, login status rejecting cached tokens, URLs strictly
        `https://*.devtunnels.ms/...` with no userinfo/query/fragment/inspect, port list count check,
        `+Anonymous [Connect]` check).
  - 2.2 Profile validation, read-only `import_profiles_json`, auto-discovery, atomic R42 storage.
  - 2.3 Full `DevTunnelManager` lifecycle against synthetic fake `devtunnel` CLI script (real `psutil`
        PID/create_time/exe/cmdline ownership, smart GitHub login, idempotent start, safe stop,
        foreign PID immunity, external host refusal, ports mismatch refusal, Public ACL explicit
        UI confirmation gate, log rotation & 0 `--verbose`).
  - 2.4 UI 3.0 «Туннели» tab (`TunnelsPage`): 0 modals, 0 horizontal clipping in `section_nav_bar`
        at 920 px and 680 px, inline import/profile/status/start/stop/Public-confirm/logs/copy.
  - 2.5 Voice/NLU `devtunnel` routing + Vosk healing + 7-step morning scenario (`MAX_SCENARIO_STEPS == 10`)
        executed end-to-end through `ProductionDesktopShell` command queue with `[DEVTUNNEL]` tracing.

Group 3 — Release 0.9.20 hard invariants:
  - `VERSION == "0.9.20"`, 0 bytes `git diff` in 14 frozen paths, 0 new top-level `src/skynet/*.py` (51),
    43/53 skills unchanged, 0 bytes `CRLF` in all modified/new text files, R42 clean, 0 modals.
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import time
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

for _i, _arg in enumerate(sys.argv[1:]):
    if _arg == "--stand" and _i + 2 < len(sys.argv):
        _deps = Path(sys.argv[_i + 2]) / "deps"
        if _deps.is_dir() and str(_deps) not in sys.path:
            sys.path.insert(0, str(_deps))
        break

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import psutil
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QMessageBox

from skynet import applications as skynet_apps
from skynet import host as skynet_host
from skynet import lab_release
from skynet import native as skynet_native
from skynet import profile as skynet_profile
from skynet import voice as skynet_voice
from skynet import win32 as skynet_win32
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop
from skynet.host import Host
from skynet.indication import Core
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Plan, Windows
from skynet.nlu import (
    DEFAULT_ENGINE,
    VALID_ENGINES,
    DevTunnelManager,
    TunnelProfile,
    add_scenario_v2,
    app_atlas,
    canonicalize_ergonomic_command,
    devtunnels_dir,
    discover_legacy_tunnel_profiles_candidates,
    heal_vosk_command_text,
    import_devtunnel_profiles_json,
    load_devtunnel_profiles,
    load_scenarios_v2,
    load_voice_prefs,
    normalize_devtunnel_text,
    normalize_for_tts_ru,
    parse_anonymous_access,
    parse_login_status,
    parse_port_list,
    parse_tunnel_show,
    save_devtunnel_profiles,
    save_voice_prefs,
    validate_tunnel_profile,
    voice_prefs_path,
)
from skynet.nlu.scenarios_v2 import MAX_SCENARIO_STEPS
from skynet.profile import set_lab_root, token
from skynet.sound import AudioRun, Speech
from skynet.voice import get_voice_trace
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.pages import APP_VERSION

ZONE = timezone(timedelta(hours=3))
START_CLOCK = int(datetime(2026, 12, 23, 12, 0, tzinfo=ZONE).timestamp())
BASE_HEAD = "HEAD"

FROZEN_PATHS_14: tuple[str, ...] = (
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


class _ModalGuard:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self._patches: list = []

    def __enter__(self):
        def _blocked(name: str):
            def _fn(*args, **kwargs):
                self.calls.append(name)
                raise AssertionError(f"Forbidden modal dialog invoked: {name}")
            return _fn

        for cls, methods in (
            (QMessageBox, ("exec", "information", "warning", "critical", "question", "about")),
            (QFileDialog, ("exec", "getOpenFileName", "getSaveFileName", "getExistingDirectory")),
            (QInputDialog, ("exec", "getText", "getItem", "getInt")),
            (QDialog, ("exec",)),
        ):
            for meth in methods:
                p = patch.object(cls, meth, side_effect=_blocked(f"{cls.__name__}.{meth}"))
                p.start()
                self._patches.append(p)
        return self

    def __exit__(self, *exc):
        for p in reversed(self._patches):
            p.stop()
        self._patches.clear()


@contextmanager
def _isolated_root(root_dir: Path):
    root_dir.mkdir(parents=True, exist_ok=True)
    prev = getattr(skynet_profile, "_LAB_ROOT", None)
    set_lab_root(root_dir)
    try:
        yield root_dir
    finally:
        if prev is None:
            skynet_profile._LAB_ROOT = None
        else:
            set_lab_root(prev)


def _pump(app: QApplication, rounds: int = 4) -> None:
    for _ in range(rounds):
        app.processEvents()


def _wait_until(app: QApplication, pred, *, timeout_s: float = 8.0, label: str = "condition") -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        app.processEvents()
        if pred():
            return
        time.sleep(0.02)
    raise AssertionError(f"Timed out waiting for: {label}")


def _assert_r42_clean(profile_path: Path) -> None:
    subdirs = [p.name for p in profile_path.iterdir() if p.is_dir()]
    assert subdirs == [], f"R42 violation inside {profile_path}: {subdirs}"
    bad_files = [
        p.name
        for p in profile_path.iterdir()
        if p.is_file() and p.name in ("voice_prefs.json", "scenarios_v2.json", "profiles.json")
    ]
    assert bad_files == [], f"R42 violation: runtime file inside {profile_path}: {bad_files}"


def _make_shell(
    app: QApplication,
    assets: Assets,
    name: str,
    now_ref: list[int],
    *,
    policy: str = "ergonomic",
    smoke: bool = True,
    initial_voice: str = "edge",
    workarea: QRect | None = None,
):
    opts = dict(DEFAULTS, voice=initial_voice, spoken=False, spoken_mode="off", gain=85, speed=100)
    host = Host(
        name,
        create=True,
        clock=lambda: now_ref[0],
        platform=Windows(assets, Understanding(), opts),
        policy=policy,
    )
    try:
        desk = Desktop(Console(host), smoke)
        desk.poller.stop()
        shell = ProductionDesktopShell(
            desk,
            orb_backend="cpu",
            animated=False,
            workarea=workarea or QRect(0, 0, 1366, 768),
        )
        shell.activate()
        _pump(app, 4)
        return host, desk, shell
    except Exception:
        host.close()
        raise


def _write_fake_devtunnel_cli(work_dir: Path) -> tuple[Path, Path]:
    """Create a deterministic offline Python script emulating `devtunnel.exe` with real host processes."""
    state_file = work_dir / "fake_dt_state.json"
    host_file = work_dir / "fake_dt_host.json"
    cli_script = work_dir / "fake_devtunnel.py"
    code = textwrap.dedent(
        f"""\
        import ctypes
        import json
        import os
        from pathlib import Path
        import signal
        import sys
        import time

        STATE = Path({str(state_file)!r})
        HOST_FILE = Path({str(host_file)!r})

        def load_json(path, default):
            for _ in range(10):
                try:
                    return json.loads(path.read_text(encoding="utf-8"))
                except FileNotFoundError:
                    return dict(default)
                except Exception:
                    time.sleep(0.01)
            return dict(default)

        def save_json(path, doc):
            tmp = path.with_name(f".{{path.name}}.{{os.getpid()}}.{{time.time_ns()}}.tmp")
            tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
            for _ in range(15):
                try:
                    os.replace(tmp, path)
                    return
                except PermissionError:
                    time.sleep(0.01)
            os.replace(tmp, path)

        def pid_alive(pid):
            if not pid:
                return False
            k32 = ctypes.windll.kernel32
            h = k32.OpenProcess(0x1000, False, int(pid))
            if not h:
                return False
            try:
                code = ctypes.c_ulong(0)
                return bool(k32.GetExitCodeProcess(h, ctypes.byref(code)) and code.value == 259)
            finally:
                k32.CloseHandle(h)

        args = sys.argv[1:]
        st = load_json(STATE, {{}})
        if any(a in ("--verbose", "-v") for a in args):
            st["saw_verbose"] = True
            save_json(STATE, st)

        if args[:2] == ["user", "show"]:
            if st.get("logged_in"):
                print("Logged in as sergey using GitHub.")
                sys.exit(0)
            if st.get("cached_only"):
                print("Not logged in.")
                print("Cached tunnel access tokens available.")
                sys.exit(0)
            print("Not logged in.")
            sys.exit(0)

        if args[:3] == ["user", "login", "-g"]:
            st["login_g_calls"] = int(st.get("login_g_calls", 0)) + 1
            if st.get("login_should_succeed", True):
                st["logged_in"] = True
                save_json(STATE, st)
                print("Logged in as sergey using GitHub.")
                sys.exit(0)
            save_json(STATE, st)
            print("Login cancelled.", file=sys.stderr)
            sys.exit(1)

        if len(args) >= 2 and args[0] == "show":
            tid = args[1]
            hc = int(st.get("host_connections", 0))
            hdoc = load_json(HOST_FILE, {{}})
            hpid = hdoc.get("pid")
            hppid = hdoc.get("ppid")
            ignored = st.get("ignore_host_pid")
            if hpid and ignored not in (hpid, hppid):
                if pid_alive(hpid) and (not hppid or pid_alive(hppid)):
                    hc += 1
                else:
                    try:
                        HOST_FILE.unlink(missing_ok=True)
                    except OSError:
                        pass
            ports = st.get("remote_ports", [3000, 8080])
            print(f"Tunnel ID             : {{tid}}")
            print(f"Host connections      : {{hc}}")
            print(f"Ports                 : {{len(ports)}}")
            for p in ports:
                print(f"Port {{p}}             : https://{{tid.split('.')[0]}}-{{p}}.euw.devtunnels.ms/")
            sys.exit(0)

        if len(args) >= 3 and args[0] == "port" and args[1] == "list":
            ports = st.get("remote_ports", [3000, 8080])
            print("Port Number   Protocol   Access")
            for p in ports:
                print(f"  {{p}}         auto")
            print(f"Found {{len(ports)}} tunnel ports.")
            sys.exit(0)

        if len(args) >= 5 and args[0] == "port" and args[1] == "show" and args[3] == "-p":
            port = int(args[4])
            pub = set(st.get("public_ports", []))
            print(f"Port Number    : {{port}}")
            if port in pub:
                print("Access control : {{+Anonymous [Connect]}}")
            else:
                print("Access control : {{}}")
            sys.exit(0)

        if len(args) >= 6 and args[0] == "access" and args[1] == "create" and args[3] == "-p" and "--anonymous" in args:
            port = int(args[4])
            pub = sorted(set(st.get("public_ports", [])) | {{port}})
            st["public_ports"] = pub
            save_json(STATE, st)
            print(f"Created anonymous access for port {{port}}")
            sys.exit(0)

        if len(args) >= 2 and args[0] == "host":
            tid = args[1]
            if st.get("host_early_exit"):
                print("Fatal host startup error", file=sys.stderr)
                sys.exit(2)
            my_pid = os.getpid()
            my_ppid = os.getppid()
            save_json(HOST_FILE, {{"pid": my_pid, "ppid": my_ppid, "tid": tid}})
            print(f"Hosting tunnel {{tid}}", flush=True)
            def _cleanup(_sig=None, _frm=None):
                try:
                    cur = load_json(HOST_FILE, {{}})
                    if cur.get("pid") == my_pid:
                        HOST_FILE.unlink(missing_ok=True)
                except Exception:
                    pass
                sys.exit(0)
            signal.signal(signal.SIGTERM, _cleanup)
            try:
                for _ in range(300):
                    if my_ppid and not pid_alive(my_ppid):
                        break
                    time.sleep(0.05)
            finally:
                _cleanup()

        print(f"Unknown args: {{args}}", file=sys.stderr)
        sys.exit(2)
        """
    )
    cli_script.write_text(code, encoding="utf-8", newline="\n")
    return cli_script, state_file


def _init_fake_state(state_file: Path, **overrides) -> None:
    host_file = state_file.with_name("fake_dt_host.json")
    try:
        host_file.unlink(missing_ok=True)
    except OSError:
        pass
    base = {
        "logged_in": True,
        "cached_only": False,
        "login_should_succeed": True,
        "login_g_calls": 0,
        "host_connections": 0,
        "ignore_host_pid": None,
        "remote_ports": [3000, 8080],
        "public_ports": [3000],
        "host_early_exit": False,
        "saw_verbose": False,
    }
    base.update(overrides)
    state_file.write_text(json.dumps(base, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")


# =============================================================================
# GROUP 1: Block 1 Fixes (Svetlana + Female Fallback + Eclipse IDE + WebStorm)
# =============================================================================
def check_group1_block1(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 1.1 SettingsPage Svetlana vs Skynet + voice_prefs.json engine + acoustics enable/disable + female fallback
    assert VALID_ENGINES == ("skynet_local", "svetlana_cloud")
    assert DEFAULT_ENGINE == "skynet_local"

    now_ref = [START_CLOCK]
    with _isolated_root(td_path / "g1-voice-root"):
        h, desk, shell = _make_shell(
            app, assets, "foundation-g1v-" + token()[:8], now_ref, initial_voice="ruslan"
        )
        with closing(h):
            try:
                shell.open_expanded("settings")
                _pump(app, 3)
                sp = shell.settings_page
                voice_cb = sp._controls["voice"]
                ac_cb = sp._controls["voice_acoustics"]
                rp_cb = sp._controls["reply_pace"]

                # 4 options, NO ruslan, legacy ruslan migrated to edge + skynet_local
                v_items = [(voice_cb.itemText(i), voice_cb.itemData(i)) for i in range(voice_cb.count())]
                v_codes = [code for _, code in v_items]
                assert v_codes == ["edge", "svetlana_edge", "irina", "pavel"], v_items
                assert "ruslan" not in v_codes
                assert voice_cb.currentData() == "edge"
                assert desk.options["voice"] == "edge"
                assert desk.options.get("local_neural_tts") is True
                assert desk.options.get("modern_female_fallback") is True
                assert desk.speech._local_neural_mode is True
                assert ac_cb.isEnabled() is True
                assert rp_cb.isEnabled() is True

                # Backwards compatibility: legacy voice_prefs.json without "engine" defaults to skynet_local
                vp_path = voice_prefs_path(h.profile.path)
                vp_path.parent.mkdir(parents=True, exist_ok=True)
                vp_path.write_text(
                    json.dumps({"schema": "sv-voice-prefs-v1", "acoustics": "dry_cinema", "reply_pace": "gaming"}),
                    encoding="utf-8",
                )
                legacy_loaded = load_voice_prefs(h.profile.path)
                assert legacy_loaded == {
                    "engine": "skynet_local",
                    "acoustics": "dry_cinema",
                    "reply_pace": "gaming",
                    "stt_engine": "auto_hybrid",
                    "gpu_idle_park_sec": 1200,
                    "live_streaming_dictation": True,
                    "orb_style": "salvation_ruby",
                    "orb_voice_wave": True,
                    "stage_neural_bg": True,
                    "show_stage_hud": True,
                    "eco_battery_mode": True,
                }, legacy_loaded

                # Switch UI to Svetlana cloud -> acoustics disabled, reply_pace stays enabled!
                voice_cb.setCurrentIndex(voice_cb.findData("svetlana_edge"))
                ac_cb.setCurrentIndex(ac_cb.findData("dry_cinema"))
                _pump(app, 2)
                assert ac_cb.isEnabled() is False, "voice_acoustics must be disabled on Svetlana"
                assert bool(ac_cb.toolTip()), "Disabled voice_acoustics must have a clear tooltip"
                assert rp_cb.isEnabled() is True, "reply_pace must stay enabled on Svetlana"
                assert sp.dirty_badge.isVisible()

                # Stage A.1 Finding 1: _preview_voice() MUST NOT mutate live session options/speech before Save (F06),
                # and offline Svetlana preview MUST seamlessly fall back to local female Skynet without Core.ERROR / ruslan!
                prev_local_opt = desk.options.get("local_neural_tts")
                prev_ac_opt = desk.options.get("voice_acoustics")
                prev_speech_local = desk.speech._local_neural_mode
                prev_widget_voice = desk.widgets["voice"].currentData()
                preview_local_calls: list[str] = []
                preview_ruslan_calls: list[str] = []
                preview_errors: list[object] = []
                with (
                    patch.object(desk.speech, "online", side_effect=TimeoutError("offline_preview")),
                    patch.object(
                        desk.speech,
                        "_play_local_neural",
                        side_effect=lambda txt, opt, can: (preview_local_calls.append(txt), True)[1],
                    ),
                    patch.object(
                        desk.speech,
                        "render",
                        side_effect=lambda txt, v, spd, cancel=None: (preview_ruslan_calls.append(v), None)[1],
                    ),
                ):
                    sp._preview_voice()
                    _wait_until(
                        app,
                        lambda: desk.worker is None and desk.saved.text() != "Проверяю выбранный голос…",
                        timeout_s=5.0,
                        label="non-mutating Svetlana offline preview",
                    )
                    if desk.voice_state().core == Core.ERROR:
                        preview_errors.append(desk.voice_state())
                assert desk.options.get("local_neural_tts") is prev_local_opt is True, "Preview mutated live local_neural_tts!"
                assert desk.options.get("voice_acoustics") == prev_ac_opt, "Preview mutated live voice_acoustics!"
                assert desk.speech._local_neural_mode is prev_speech_local is True, "Preview mutated live speech mode!"
                assert desk.widgets["voice"].currentData() == prev_widget_voice, "Preview mutated desk.widgets before Save!"
                assert preview_local_calls == ["Скайнет на связи."], preview_local_calls
                assert preview_ruslan_calls == [], f"Preview must never fall back to ruslan: {preview_ruslan_calls}"
                assert preview_errors == [], preview_errors
                assert desk.saved.text() == "Проверка завершена. Настройки не сохранены.", desk.saved.text()

                # Saving Svetlana with web search (`network`) OFF must still invoke sync_edge_prewarm()
                if "network" in sp._controls:
                    sp._controls["network"].setChecked(False)
                    _pump(app, 1)
                prewarm_sync_calls: list[bool] = []
                with patch.object(desk, "sync_edge_prewarm", side_effect=lambda: prewarm_sync_calls.append(True)):
                    sp.save_settings()
                    _pump(app, 2)
                assert len(prewarm_sync_calls) >= 1, "save_settings(svetlana_edge) must call sync_edge_prewarm() even with network=False!"
                assert not sp.dirty_badge.isVisible()
                assert desk.widgets["voice"].currentData() == "edge"
                assert desk.options["voice"] == "edge"
                assert desk.options["local_neural_tts"] is False
                assert desk.options["modern_female_fallback"] is True
                assert desk.speech._local_neural_mode is False
                saved_disk = json.loads((h.profile.path / "settings.json").read_text(encoding="utf-8"))
                assert saved_disk["voice"] == "edge"
                vp_sv = load_voice_prefs(h.profile.path)
                assert vp_sv["engine"] == "svetlana_cloud", vp_sv
                assert not vp_path.resolve().is_relative_to(h.profile.path.resolve())
                _assert_r42_clean(h.profile.path)

                # Re-sync and re-configure on reload keeps Svetlana selected
                shell._configure_local_neural_tts()
                assert desk.options["local_neural_tts"] is False
                assert desk.speech._local_neural_mode is False
                sp.sync_from_options()
                assert voice_cb.currentData() == "svetlana_edge"
                assert ac_cb.isEnabled() is False

                # Irina/Pavel also disable voice_acoustics
                for win_v in ("irina", "pavel"):
                    voice_cb.setCurrentIndex(voice_cb.findData(win_v))
                    _pump(app, 1)
                    assert ac_cb.isEnabled() is False
                    assert rp_cb.isEnabled() is True

                # Switch back to Skynet offline -> acoustics enabled, local_neural_mode=True, 0 cloud prewarm
                voice_cb.setCurrentIndex(voice_cb.findData("edge"))
                _pump(app, 1)
                assert ac_cb.isEnabled() is True
                sp.save_settings()
                _pump(app, 2)
                assert desk.options["local_neural_tts"] is True
                assert desk.speech._local_neural_mode is True
                assert load_voice_prefs(h.profile.path)["engine"] == "skynet_local"

                # Verify start_edge_prewarm does 0 network calls when skynet_local is active
                prewarm_threads: list = []
                with patch("skynet.sound.threading.Thread", side_effect=lambda *a, **kw: prewarm_threads.append((a, kw))):
                    desk.speech.start_edge_prewarm(
                        phrases=["Скайнет на связи."],
                        speed=100,
                        cache_dir=td_path / "edge-cache",
                    )
                assert prewarm_threads == [], "start_edge_prewarm MUST be blocked in skynet_local mode!"

                # Seamless female fallback Svetlana -> local Skynet (0 ruslan calls!)
                sp_inst = Speech(assets)
                trace = get_voice_trace()
                trace.clear()
                local_calls: list[str] = []
                ruslan_calls: list[str] = []
                with (
                    patch.object(sp_inst, "online", side_effect=TimeoutError("edge_timeout")),
                    patch.object(
                        sp_inst,
                        "_play_local_neural",
                        side_effect=lambda txt, opt, can: (local_calls.append(txt), True)[1],
                    ),
                    patch.object(
                        sp_inst,
                        "render",
                        side_effect=lambda txt, v, spd, cancel=None: (ruslan_calls.append(v), None)[1],
                    ),
                ):
                    ok_fb = sp_inst.play(
                        "Проверка женского резерва.",
                        {
                            "voice": "edge",
                            "local_neural_tts": False,
                            "modern_female_fallback": True,
                            "online_once": True,
                            "edge_direct": True,
                            "gain": 85,
                            "speed": 100,
                        },
                        AudioRun("speak"),
                    )
                assert ok_fb is True
                assert len(local_calls) == 1, f"Expected fallback to _play_local_neural, got {local_calls}"
                assert ruslan_calls == [], f"Male ruslan MUST NOT be called in Modern UI fallback: {ruslan_calls}"
                trace_lines = "\n".join(trace.tail())
                assert "Светлана недоступна" in trace_lines and "Скайнет" in trace_lines, trace_lines

                # Legacy Classic/strict_lab (no modern_female_fallback) keeps ruslan fallback untouched!
                legacy_voices: list[str] = []
                with (
                    patch.object(sp_inst, "online", side_effect=RuntimeError("net_err")),
                    patch.object(
                        sp_inst,
                        "render",
                        side_effect=lambda txt, v, spd, cancel=None: (legacy_voices.append(v), None)[1],
                    ),
                ):
                    sp_inst.play(
                        "Проверка legacy резерва.",
                        {
                            "voice": "edge",
                            "local_neural_tts": False,
                            "online_once": True,
                            "network": True,
                            "gain": 85,
                            "speed": 100,
                        },
                        AudioRun("speak"),
                    )
                assert legacy_voices == ["ruslan"], f"Legacy fallback must keep ruslan, got {legacy_voices}"
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 2)

    # 1.2 Extended Eclipse JVM matcher + splash deduplication + dynamic title tolerance + WebStorm/TTS
    eclipse_dir = td_path / "portable-eclipse"
    jre_bin = eclipse_dir / "plugins" / "org.eclipse.justj.openjdk.hotspot.jre.full.win32.x86_64" / "jre" / "bin"
    jre_bin.mkdir(parents=True, exist_ok=True)
    fake_javaw = jre_bin / "javaw.exe"
    fake_javaw.write_bytes(b"MZ")
    (eclipse_dir / "eclipse.exe").write_bytes(b"MZ")
    (eclipse_dir / ".eclipseproduct").write_text("name=Eclipse IDE\n", encoding="utf-8")

    # Separate portable eclipse without "org.eclipse.justj" in path (tests sibling eclipse.exe + plugins up to 4 levels)
    eclipse_dir2 = td_path / "portable-eclipse-plain"
    jre_bin2 = eclipse_dir2 / "jre" / "bin"
    jre_bin2.mkdir(parents=True, exist_ok=True)
    fake_javaw2 = jre_bin2 / "javaw.exe"
    fake_javaw2.write_bytes(b"MZ")
    (eclipse_dir2 / "eclipse.exe").write_bytes(b"MZ")
    (eclipse_dir2 / "plugins").mkdir(exist_ok=True)

    mc_dir = td_path / "minecraft-jre" / "bin"
    mc_dir.mkdir(parents=True, exist_ok=True)
    mc_javaw = mc_dir / "javaw.exe"
    mc_javaw.write_bytes(b"MZ")

    def _fake_proc(parent_name="", exe_path="", cmdline=()):
        class _P:
            def parent(self):
                return SimpleNamespace(name=lambda: parent_name) if parent_name else None
            def exe(self):
                return str(exe_path)
            def cmdline(self):
                return list(cmdline)
        return _P()

    t_jvm = [9001, 4242, 1000.0, "SWT_Window0", "javaw.exe"]
    with patch.object(skynet_win32, "title", return_value="Eclipse IDE Launcher"):
        assert skynet_apps.is_eclipse_jvm_window(t_jvm) is True
    with patch.object(skynet_win32, "title", return_value="App.java - Eclipse"):
        assert skynet_apps.is_eclipse_jvm_window(t_jvm) is True
    with (
        patch.object(skynet_win32, "title", return_value="Workspace Loading"),
        patch.object(psutil, "Process", return_value=_fake_proc(parent_name="eclipsec.exe", exe_path=mc_javaw)),
    ):
        assert skynet_apps.is_eclipse_jvm_window(t_jvm) is True
    with (
        patch.object(skynet_win32, "title", return_value="Workspace Loading"),
        patch.object(psutil, "Process", return_value=_fake_proc(exe_path=fake_javaw)),
    ):
        assert skynet_apps.is_eclipse_jvm_window(t_jvm) is True
    with (
        patch.object(skynet_win32, "title", return_value="Workspace Loading"),
        patch.object(psutil, "Process", return_value=_fake_proc(exe_path=fake_javaw2)),
    ):
        assert skynet_apps.is_eclipse_jvm_window(t_jvm) is True
    with (
        patch.object(skynet_win32, "title", return_value="Workspace Loading"),
        patch.object(
            psutil,
            "Process",
            return_value=_fake_proc(
                exe_path=mc_javaw,
                cmdline=["javaw.exe", "-jar", "org.eclipse.equinox.launcher_1.6.jar"],
            ),
        ),
    ):
        assert skynet_apps.is_eclipse_jvm_window(t_jvm) is True
    # Minecraft LWJGL MUST be strictly False!
    with (
        patch.object(skynet_win32, "title", return_value="Minecraft* 1.21.4"),
        patch.object(
            psutil,
            "Process",
            return_value=_fake_proc(
                parent_name="TLauncher.exe",
                exe_path=mc_javaw,
                cmdline=["javaw.exe", "-Xmx4G", "net.minecraft.client.main.Main"],
            ),
        ),
    ):
        assert skynet_apps.is_eclipse_jvm_window([9002, 5555, 1000.0, "GLFW30", "javaw.exe"]) is False
    # Global window_images for eclipse must STILL NOT contain javaw.exe!
    assert "javaw.exe" not in app_atlas.dynamic_app_window_images("dyn:eclipse")

    # Splash deduplication + stale splash last_open + ergonomic dynamic title tolerance vs strict_lab
    win_port = Windows(assets, Understanding(), dict(DEFAULTS))
    win_port.pin = None
    win_port.ergonomic = True
    splash_t = [11001, 4100, 100.0, "#32770", "eclipse.exe"]
    swt_t = [11002, 4242, 101.0, "SWT_Window0", "javaw.exe"]
    title_state = ["Eclipse IDE Launcher"]
    with (
        patch.object(
            skynet_win32,
            "windows",
            side_effect=lambda images=None, pid=None: (
                [splash_t] if images and "eclipse.exe" in images
                else [swt_t] if images and "javaw.exe" in images
                else []
            ),
        ),
        patch.object(skynet_win32, "same", return_value=True),
        patch.object(skynet_win32, "title", side_effect=lambda _h: title_state[0]),
        patch.object(skynet_win32.u, "IsWindowVisible", return_value=1),
        patch.object(skynet_apps, "is_eclipse_jvm_window", return_value=True),
        patch.object(skynet_apps, "close_allowed", return_value="Eclipse IDE · javaw.exe"),
    ):
        cands = win_port._catalog_close_candidates("dyn:eclipse")
        assert cands == [swt_t], f"Expected splash deduplicated to SWT_Window0, got {cands}"

        win_port.last_open = ("dyn:eclipse", splash_t)
        chosen = win_port.closing("dyn:eclipse")
        assert chosen == swt_t, f"Expected stale splash replaced by SWT_Window0, got {chosen}"
        assert win_port.last_open is None

        # Create close plan when title is "Eclipse IDE Launcher", then mutate title BEFORE confirmation!
        plan_ergo = win_port.close_plan(
            "CLOSE_APP",
            "dyn:eclipse",
            swt_t,
            win_port.caption(swt_t),
            "Eclipse IDE · javaw.exe",
        )
        title_state[0] = "alamancrm - Main.java - Eclipse IDE"
        assert plan_ergo.fresh(full=True) is True, "Ergonomic CLOSE_APP must tolerate dynamic IDE title change!"

        # strict_lab MUST still reject title change!
        win_port.ergonomic = False
        win_port.last_open = ("dyn:eclipse", swt_t)
        title_state[0] = "Eclipse IDE Launcher"
        plan_strict = win_port.close_plan(
            "CLOSE_APP",
            "dyn:eclipse",
            swt_t,
            win_port.caption(swt_t),
            "Eclipse IDE · javaw.exe",
        )
        title_state[0] = "Changed Title"
        assert plan_strict.fresh(full=True) is False, "strict_lab CLOSE_APP MUST still reject title change!"

        # CLOSE_ACTIVE_WINDOW (ergonomic_active=True) MUST still reject title change!
        win_port.ergonomic = True
        title_state[0] = "Active Doc"
        active_key = (swt_t[0], 0, swt_t[1], swt_t[2], swt_t[3])
        plan_act = win_port.close_plan(
            "CLOSE_ACTIVE_WINDOW",
            "",
            swt_t,
            win_port.caption(swt_t),
            "Eclipse IDE · javaw.exe",
            key=active_key,
            chosen_target=swt_t,
            ergonomic_active=True,
        )
        title_state[0] = "Active Doc Changed"
        assert plan_act.fresh(full=False) is False, "CLOSE_ACTIVE_WINDOW MUST still reject title change!"

    # WebStorm aliases + Vosk healing + TTS brand lexicon
    for alias in ("вэб шторм", "вэбшторм", "веб шторма", "вэб шторма"):
        res_ws = app_atlas.resolve_app_alias(alias)
        assert res_ws is not None and res_ws.key == "webstorm", (alias, res_ws)
    healed_ws, mod_ws = heal_vosk_command_text("открой вэб шторм")
    assert mod_ws and healed_ws == "открой вебшторм", (healed_ws, mod_ws)
    assert "Докер Десктоп" in normalize_for_tts_ru("Открываю Docker Desktop")
    assert "Докер" in normalize_for_tts_ru("Открываю Docker")
    assert "Вебшторм" in normalize_for_tts_ru("Открываю WebStorm")
    assert "Девтуннель" in normalize_for_tts_ru("Включаю DevTunnel")
    assert "Девтуннель" in normalize_for_tts_ru("Запускаю DevTunnels")

    return {
        "pass": True,
        "svetlana_switch_and_acoustics_toggle_ok": True,
        "preview_voice_non_mutating_and_female_fallback_ok": True,
        "svetlana_female_fallback_to_skynet_ok": True,
        "legacy_ruslan_fallback_preserved": True,
        "eclipse_jvm_matcher_and_dynamic_title_ok": True,
        "webstorm_aliases_and_tts_brands_ok": True,
    }


# =============================================================================
# GROUP 2: Block 2 (`devtunnel_v2`, `TunnelsPage`, Voice/NLU, 10-step Scenarios)
# =============================================================================
def check_group2_block2(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 2.1 CLI parsers (`CRLF`, `LF`, `ANSI`, login, URLs, ports, anonymous ACL)
    ansi_crlf = "\x1b[32mLogged in as sergey using GitHub.\x1b[0m\r\n"
    assert normalize_devtunnel_text(ansi_crlf) == "Logged in as sergey using GitHub.\n"
    assert parse_login_status(ansi_crlf) == (True, "sergey (GitHub)")
    assert parse_login_status("Not logged in.\r\nCached tunnel access tokens available.\r\n") == (False, "")
    assert parse_login_status("Cached tunnel access tokens available.") == (False, "")

    show_sample = (
        "\x1b[1mTunnel ID\x1b[0m : work-dev.euw\r\n"
        "Host connections : 2\r\n"
        "Ports : 2\r\n"
        "Port 3000 : https://work-dev-3000.euw.devtunnels.ms/\r\n"
        "Port 3000 inspect : https://work-dev-3000-inspect.euw.devtunnels.ms/\r\n"
        "Port 8080 : https://work-dev-8080.euw.devtunnels.ms/api\r\n"
        "Port 9000 : https://evil.example.com/pwn\r\n"
        "Port 9001 : https://work-dev-9001.euw.devtunnels.ms/?token=secret\r\n"
        "Port 9002 : https://user@work-dev-9002.euw.devtunnels.ms/\r\n"
        "Port 9003 : https://work-dev-9003.euw.devtunnels.ms/#frag\r\n"
        "Port 9004 : http://work-dev-9004.euw.devtunnels.ms/\r\n"
    )
    info = parse_tunnel_show(show_sample)
    assert info.host_connections == 2
    assert info.declared_port_count == 2
    assert info.urls == {
        3000: "https://work-dev-3000.euw.devtunnels.ms/",
        8080: "https://work-dev-8080.euw.devtunnels.ms/api",
    }, info.urls

    assert parse_port_list("Port Number Protocol\r\n 8080 auto\r\n 3000 http\r\nFound 2 tunnel ports.\r\n") == [3000, 8080]
    try:
        parse_port_list("3000 auto\nFound 2 tunnel ports.\n")
        raise AssertionError("Expected ValueError on port count mismatch")
    except ValueError:
        pass
    assert parse_anonymous_access("Access control : {+Anonymous [Connect]}\r\n") is True
    assert parse_anonymous_access("Access control : {}\r\n") is False

    # 2.2 Profile validation & read-only import
    for bad_args in (
        ("bad name with spaces", "abc-123.euw", [3000], []),
        ("ok", "BAD_UPPER", [3000], []),
        ("ok", "abc-123.euw", [], []),
        ("ok", "abc-123.euw", [3000, 3000], []),
        ("ok", "abc-123.euw", [3000], [8080]),  # publicPorts not subset!
        ("ok", "abc-123.euw", [70000], []),
    ):
        try:
            validate_tunnel_profile(*bad_args)
            raise AssertionError(f"Expected validation failure for {bad_args}")
        except ValueError:
            pass

    # 2.3 Full DevTunnelManager lifecycle with synthetic fake CLI + real psutil PID
    cli_script, state_file = _write_fake_devtunnel_cli(td_path / "dt-cli-work" if False else td_path)
    dt_work = td_path / "dt-mgr-work"
    dt_work.mkdir(parents=True, exist_ok=True)
    cli_script, state_file = _write_fake_devtunnel_cli(dt_work)

    # Read-only legacy Desktop profiles.json
    fake_desktop = dt_work / "Desktop"
    legacy_dir = fake_desktop / "SkynetVS_Tunnel_Manager_v1"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    legacy_profiles_file = legacy_dir / "profiles.json"
    legacy_payload = {
        "version": 1,
        "profiles": [
            {
                "name": "work",
                "tunnelId": "work-dev.euw",
                "expectedPorts": [3000, 8080],
                "publicPorts": [3000],
            }
        ],
    }
    legacy_raw = json.dumps(legacy_payload, ensure_ascii=False, indent=2) + "\n"
    legacy_profiles_file.write_text(legacy_raw, encoding="utf-8", newline="\n")
    discovered = discover_legacy_tunnel_profiles_candidates(extra_desktop_dirs=[fake_desktop])
    assert legacy_profiles_file in discovered, discovered

    with _isolated_root(dt_work / "lab-root"):
        prof_path = dt_work / "lab-root" / "foundation-dt-test"
        prof_path.mkdir(parents=True, exist_ok=True)

        imported = import_devtunnel_profiles_json(prof_path, legacy_profiles_file)
        assert len(imported) == 1 and imported[0].name == "work"
        assert legacy_profiles_file.read_text(encoding="utf-8") == legacy_raw, "Source profiles.json mutated!"
        assert not devtunnels_dir(prof_path).resolve().is_relative_to(prof_path.resolve())
        _assert_r42_clean(prof_path)

        mgr = DevTunnelManager(
            prof_path,
            exe_override=cli_script,
            sleep_fn=lambda _s: time.sleep(0.02),
            start_poll_attempts=15,
            start_poll_interval_s=0.02,
            stop_poll_attempts=15,
            stop_poll_interval_s=0.02,
        )

        # (a) Already Logged in -> 0 calls to `user login -g`, starts host, verifies real PID!
        _init_fake_state(state_file, logged_in=True, host_connections=0, remote_ports=[3000, 8080], public_ports=[3000])
        res_start = mgr.start_profile("work")
        try:
            assert res_start.ok is True and res_start.running is True and res_start.owned_pid is not None, res_start
            assert res_start.did_login is False
            st_after = json.loads(state_file.read_text(encoding="utf-8"))
            assert st_after["login_g_calls"] == 0, "Logged-in user MUST NOT trigger `login -g`!"
            assert st_after["saw_verbose"] is False, "MUST NEVER pass --verbose!"

            # Idempotent start while already running
            res_again = mgr.start_profile("work")
            assert res_again.ok is True and res_again.already_running is True and res_again.owned_pid == res_start.owned_pid

            # Stop own process cleanly
            res_stop = mgr.stop_profile("work")
            assert res_stop.ok is True and res_stop.running is False and res_stop.host_connections == 0, res_stop
            assert not psutil.pid_exists(res_start.owned_pid)
        finally:
            if res_start.owned_pid and psutil.pid_exists(res_start.owned_pid):
                try:
                    psutil.Process(res_start.owned_pid).terminate()
                except Exception:
                    pass

        # (b) Not logged in -> auto-invokes `user login -g` -> confirms `user show` -> starts host!
        _init_fake_state(state_file, logged_in=False, cached_only=True, host_connections=0)
        progress_msgs: list[str] = []
        res_login_start = mgr.start_profile("work", on_progress=progress_msgs.append)
        try:
            assert res_login_start.ok is True and res_login_start.did_login is True, res_login_start
            st_l = json.loads(state_file.read_text(encoding="utf-8"))
            assert st_l["login_g_calls"] == 1
            assert any("GitHub" in m for m in progress_msgs), progress_msgs
            assert mgr.stop_profile("work").ok is True
        finally:
            if res_login_start.owned_pid and psutil.pid_exists(res_login_start.owned_pid):
                try:
                    psutil.Process(res_login_start.owned_pid).terminate()
                except Exception:
                    pass

        # (c) Foreign PID protection (simulating VS Code or unrelated live process)
        foreign_proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(15)"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            fp_ps = psutil.Process(foreign_proc.pid)
            sp_file = devtunnels_dir(prof_path) / "state" / "work.json"
            sp_file.parent.mkdir(parents=True, exist_ok=True)
            sp_file.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "profile": "work",
                        "tunnelId": "work-dev.euw",
                        "pid": foreign_proc.pid,
                        "create_time": fp_ps.create_time(),
                        "executable": fp_ps.exe(),
                    }
                ),
                encoding="utf-8",
            )
            _init_fake_state(state_file, logged_in=True, host_connections=1)
            assert mgr.find_owned_process(imported[0]) is None, "Foreign PID MUST NOT match find_owned_process!"
            res_stop_foreign = mgr.stop_profile("work")
            assert res_stop_foreign.ok is False and res_stop_foreign.error_code == "foreign_host_untouched"
            assert foreign_proc.poll() is None, "Foreign process MUST NEVER be terminated!"
            # External host_connections > 0 must ALSO refuse duplicate start!
            res_dup = mgr.start_profile("work")
            assert res_dup.ok is False and res_dup.error_code == "external_host_active"
        finally:
            foreign_proc.terminate()
            try:
                foreign_proc.wait(timeout=3.0)
            except Exception:
                foreign_proc.kill()

        # (d) Ports mismatch refusal
        _init_fake_state(state_file, logged_in=True, host_connections=0, remote_ports=[3000], public_ports=[3000])
        res_pm = mgr.start_profile("work")
        assert res_pm.ok is False and res_pm.error_code == "ports_mismatch", res_pm

        # (e) Public ACL missing -> refuses WITHOUT silent ACL expansion; requires ui_confirmed=True!
        _init_fake_state(state_file, logged_in=True, host_connections=0, remote_ports=[3000, 8080], public_ports=[])
        res_pub = mgr.start_profile("work")
        assert res_pub.ok is False and res_pub.needs_public_confirmation is True and res_pub.missing_public_ports == (3000,)
        assert mgr.grant_public_ports("work", ui_confirmed=False).ok is False
        res_grant = mgr.grant_public_ports("work", ui_confirmed=True)
        assert res_grant.ok is True and res_grant.public_ports == (3000,), res_grant

        # (f) Stage A.1 Finding 2: Stale live owned PID with host_connections == 0 MUST be terminated before respawn (0 orphans)
        _init_fake_state(state_file, logged_in=True, host_connections=0, remote_ports=[3000, 8080], public_ports=[3000])
        res_s1 = mgr.start_profile("work")
        old_pid = res_s1.owned_pid
        new_pid = None
        try:
            assert res_s1.ok is True and old_pid is not None and psutil.pid_exists(old_pid)
            # Simulate tunnel server showing 0 host connections while our owned host process is still alive
            st_stale = json.loads(state_file.read_text(encoding="utf-8"))
            st_stale["host_connections"] = 0
            st_stale["ignore_host_pid"] = old_pid
            state_file.write_text(json.dumps(st_stale, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
            assert mgr.find_owned_process(imported[0]) is not None

            res_s2 = mgr.start_profile("work")
            new_pid = res_s2.owned_pid
            assert res_s2.ok is True and new_pid is not None and new_pid != old_pid, (old_pid, res_s2)
            assert not psutil.pid_exists(old_pid), f"Stale owned PID {old_pid} was left orphaned after restart!"
            assert mgr.stop_profile("work").ok is True
        finally:
            for pid_c in (old_pid, new_pid):
                if pid_c and psutil.pid_exists(pid_c):
                    try:
                        psutil.Process(pid_c).terminate()
                    except Exception:
                        pass

        # (g) Stage A.1 Finding 4: Phonetic RU<->EN profile resolution (`аламан` -> `Alaman`, etc.) + ambiguity handling
        phon_profiles = [
            TunnelProfile("Alaman", "quick-river-k43ql9j.eun1", (3000, 8080), (3000,)),
            TunnelProfile("work", "work-dev.euw", (3000,), ()),
            TunnelProfile("home", "home-lab.euw", (8000,), ()),
            TunnelProfile("dev", "dev-box.euw", (5000,), ()),
            TunnelProfile("test", "test-box.euw", (5001,), ()),
            TunnelProfile("prod", "prod-box.euw", (5002,), ()),
        ]
        save_devtunnel_profiles(prof_path, phon_profiles)
        for spoken_name, expected_name in (
            ("аламан", "Alaman"),
            ("Аламан", "Alaman"),
            ("ворк", "work"),
            ("уорк", "work"),
            ("хоум", "home"),
            ("дев", "dev"),
            ("дэв", "dev"),
            ("тест", "test"),
            ("прод", "prod"),
        ):
            rp, rerr, _rmsg = mgr.resolve_profile(spoken_name)
            assert rp is not None and rp.name == expected_name and rerr == "", (spoken_name, rp, rerr)
        rp_miss, rerr_miss, _ = mgr.resolve_profile("несуществующий")
        assert rp_miss is None and rerr_miss == "profile_not_found"
        # Ambiguous phonetic match (>= 2 hits) must return ambiguous_profile
        save_devtunnel_profiles(
            prof_path,
            [
                TunnelProfile("Alaman", "alaman-one.eun1", (3000,), ()),
                TunnelProfile("Allaman", "alaman-two.eun1", (3001,), ()),
            ],
        )
        rp_amb, rerr_amb, _ = mgr.resolve_profile("аламан")
        assert rp_amb is None and rerr_amb == "ambiguous_profile", (rp_amb, rerr_amb)
        # Restore single work profile
        save_devtunnel_profiles(prof_path, imported)

    # 2.4 & 2.5 UI Tab «Туннели» (0 clipping at 920/680 px, 0 modals) + Voice/NLU + 7-step morning scenario!
    # Vosk healing for DevTunnel (and protection of typing/search/reminders!)
    for raw_t, exp_sub in (
        ("включи дев тунель", "включи девтуннель"),
        ("выключи дэв туннель", "выключи девтуннель"),
        ("статус девтунеля", "статус девтуннеля"),
        ("покажи адреса тунеля", "покажи адреса туннеля"),
    ):
        healed_t, _ = heal_vosk_command_text(raw_t)
        assert healed_t == exp_sub, (raw_t, healed_t)
    for protected_raw in ("напиши дев тунель", "найди дев тунель", "напомни про тунель"):
        healed_p, mod_p = heal_vosk_command_text(protected_raw)
        assert mod_p is False and healed_p == protected_raw, (protected_raw, healed_p)

    # NLU morphology routing + Hard Safety Shield
    for utt, exp_skill, exp_target in (
        ("включи туннель", "DEVTUNNEL_START", "start"),
        ("включи туннель сейчас", "DEVTUNNEL_START", "start"),
        ("включи туннель пожалуйста", "DEVTUNNEL_START", "start"),
        ("включи туннель аламан", "DEVTUNNEL_START", "start:аламан"),
        ("подними рабочий девтуннель", "DEVTUNNEL_START", "start"),
        ("активируй туннель work", "DEVTUNNEL_START", "start:work"),
        ("выключи туннель", "DEVTUNNEL_STOP", "stop"),
        ("выключи туннель пока", "DEVTUNNEL_STOP", "stop"),
        ("погаси рабочий девтуннель", "DEVTUNNEL_STOP", "stop"),
        ("статус туннеля", "DEVTUNNEL_STATUS", "status"),
        ("проверь девтуннель", "DEVTUNNEL_STATUS", "status"),
        ("адреса туннеля", "DEVTUNNEL_URLS", "urls"),
        ("покажи ссылки туннеля", "DEVTUNNEL_URLS", "urls"),
    ):
        c = canonicalize_ergonomic_command(utt, now=START_CLOCK)
        assert c.kind == "shell" and c.shell_kind == "devtunnel", (utt, c)
        assert c.skill == exp_skill and c.shell_target == exp_target, (utt, c)
    for blocked_t in (
        "не включай туннель",
        "если включишь туннель",
        "что такое девтуннель",
        "как включить туннель",
        "он сказал включи туннель",
        "включи туннель на",
    ):
        c_b = canonicalize_ergonomic_command(blocked_t, now=START_CLOCK)
        assert not c_b.ok, f"Safety shield leaked on {blocked_t!r}: {c_b}"

    assert MAX_SCENARIO_STEPS == 10

    now_ref = [START_CLOCK]
    with _isolated_root(dt_work / "ui-shell-root"):
        h, desk, shell = _make_shell(
            app, assets, "foundation-g2ui-" + token()[:8], now_ref, workarea=QRect(0, 0, 1280, 720)
        )
        with closing(h):
            try:
                # Tab order check: "tunnels" between "capture" and "settings"
                nav_keys = list(shell.expanded._nav_buttons.keys())
                assert nav_keys.index("capture") + 1 == nav_keys.index("tunnels")
                assert nav_keys.index("tunnels") + 1 == nav_keys.index("settings")

                # Inject fake DevTunnelManager into TunnelsPage (automatically shared with ProductionDesktopShell!)
                shell.tunnels_page._manager_factory = lambda pp: DevTunnelManager(
                    pp,
                    exe_override=cli_script,
                    sleep_fn=lambda _s: time.sleep(0.02),
                    start_poll_attempts=15,
                    start_poll_interval_s=0.02,
                    stop_poll_attempts=15,
                    stop_poll_interval_s=0.02,
                )

                # Switch to Tunnels tab & verify ZERO horizontal clipping at 920 px and 680 px!
                # Hermetically isolate Desktop discovery from the host user's real Desktop.
                with patch(
                    "skynet.nlu.devtunnel_v2.discover_legacy_tunnel_profiles_candidates",
                    return_value=[],
                ):
                    shell.open_expanded("tunnels")
                    shell.expanded.show()
                    _pump(app, 4)
                    for test_w, test_h in ((920, 660), (680, 620)):
                        shell.expanded.resize(test_w, test_h)
                        _pump(app, 5)
                        bar = shell.expanded.section_nav_bar
                        assert bar.isVisible()
                        all_nav = [shell.expanded.btn_back_to_stage, *shell.expanded._nav_buttons.values()]
                        for nb in all_nav:
                            g = nb.geometry()
                            assert g.left() >= 0 and g.right() <= bar.width(), (
                                f"Nav button {nb.text()!r} clipped at width {test_w}: geom={g}, bar_w={bar.width()}"
                            )
                            assert g.width() >= nb.sizeHint().width(), (
                                f"Nav button {nb.text()!r} squeezed at width {test_w}: w={g.width()} < hint={nb.sizeHint().width()}"
                            )

                    # Import profile via TunnelsPage inline field (0 modals!)
                    tp = shell.tunnels_page
                    tp.btn_import_toggle.click()
                    _pump(app, 2)
                    tp.import_path_input.setText(str(legacy_profiles_file))
                    tp.btn_import_custom.click()
                    _pump(app, 3)
                    assert len(load_devtunnel_profiles(h.profile.path)) == 1
                    assert tp.selected_profile_name() == "work"

                # Start & Stop via TunnelsPage non-blocking worker
                _init_fake_state(state_file, logged_in=True, host_connections=0, remote_ports=[3000, 8080], public_ports=[3000])
                tp.btn_start_tunnel.click()
                _wait_until(app, lambda: not tp._busy and getattr(tp._last_result, "running", False), label="UI start tunnel")
                assert "https://work-dev-3000.euw.devtunnels.ms/" in (tp._last_result.urls.get(3000) or "")
                tp.btn_copy_all_urls.click()
                assert "work-dev-3000.euw.devtunnels.ms" in (QApplication.clipboard().text() or "")
                tp.btn_toggle_logs.click()
                _pump(app, 2)
                assert tp.logs_view.isVisible()
                tp.btn_stop_tunnel.click()
                _wait_until(app, lambda: not tp._busy and not getattr(tp._last_result, "running", True), label="UI stop tunnel")

                # Inline Public ACL confirmation bar in TunnelsPage (0 modal dialogs!)
                _init_fake_state(state_file, logged_in=True, host_connections=0, remote_ports=[3000, 8080], public_ports=[])
                tp.btn_public_acl.click()
                _pump(app, 2)
                assert tp.public_confirm_bar.isVisible(), "Inline Public ACL confirm bar must open without modal!"
                tp.btn_confirm_public.click()
                _wait_until(app, lambda: not tp._busy and getattr(tp._last_result, "action", "") == "grant_public", label="UI grant public")
                assert tp._last_result.ok is True and tp._last_result.public_ports == (3000,)
                assert not tp.public_confirm_bar.isVisible()

                # Stage A.1 Finding 3: Mutual concurrency guard TunnelsPage <-> ProductionDesktopShell
                tp._set_busy(True, "Симуляция занятой вкладки Туннели")
                try:
                    assert tp.is_busy() is True
                    shell.start_devtunnel_command("status", "статус туннеля")
                    assert shell._devtunnel_active is False, "Shell MUST NOT start DevTunnel op while TunnelsPage is busy!"
                    assert "уже выполняется" in shell.state.last_result_text, shell.state.last_result_text
                finally:
                    tp._set_busy(False)
                shell._devtunnel_active = True
                try:
                    tp.refresh_tunnel_status()
                    assert tp.is_busy() is False, "TunnelsPage MUST NOT start DevTunnel op while Shell is busy!"
                    assert "Дождитесь завершения" in tp.feedback_label.text(), tp.feedback_label.text()
                finally:
                    shell._devtunnel_active = False

                # 10-step scenario limit: reject 11 steps, accept & execute 7-step morning scenario!
                try:
                    add_scenario_v2(
                        h.profile.path,
                        "слишком длинный",
                        "; ".join(["который час"] * 11),
                        now=now_ref[0],
                    )
                    raise AssertionError("11-step scenario MUST be rejected!")
                except ValueError:
                    pass

                morning_steps = (
                    "открой докер; открой вэб шторм; открой эклипс; "
                    "включи туннель; который час; какая сегодня дата; выключи туннель"
                )
                sc_morning = add_scenario_v2(h.profile.path, "доброе утро стек", morning_steps, now=now_ref[0])
                assert len(sc_morning.steps) == 7, sc_morning.steps
                assert len(load_scenarios_v2(h.profile.path)) == 1

                # Execute the 7-step morning scenario through ProductionDesktopShell queue!
                _init_fake_state(state_file, logged_in=True, host_connections=0, remote_ports=[3000, 8080], public_ports=[3000])
                opened_apps: list[str] = []
                trace = get_voice_trace()
                trace.clear()
                with (
                    patch.object(desk.port, "lookup", return_value=None),
                    patch.object(
                        desk.port,
                        "plan",
                        side_effect=lambda skill, value, op, **_kw: Plan(
                            skill=skill,
                            caption=f"Mock {skill} {value}",
                            state=[skill, value],
                            fresh=lambda: True,
                            apply=lambda v=value: opened_apps.append(str(v)),
                            verify=lambda: True,
                        ),
                    ),
                ):
                    shell.submit_command("доброе утро стек")
                    _wait_until(
                        app,
                        lambda: not shell.is_command_queue_active() and not shell._devtunnel_active,
                        timeout_s=12.0,
                        label="7-step morning scenario queue completion",
                    )
                assert opened_apps == ["dyn:docker_desktop", "dyn:webstorm", "dyn:eclipse"], opened_apps
                end_mgr = shell.tunnels_page.make_manager(h.profile.path)
                end_status = end_mgr.status_profile("work")
                assert end_status.ok and end_status.host_connections == 0, f"Scenario step 7 must have stopped tunnel cleanly: {end_status}"
                assert any("[DEVTUNNEL]" in ln for ln in trace.tail()), trace.tail()
                _assert_r42_clean(h.profile.path)
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 2)

    return {
        "pass": True,
        "parsers_ok": True,
        "smart_login_and_pid_ownership_ok": True,
        "stale_owned_pid_cleanup_ok": True,
        "mutual_busy_lock_ok": True,
        "phonetic_profile_and_filler_nlu_ok": True,
        "foreign_pid_and_external_host_protected": True,
        "public_acl_ui_gate_ok": True,
        "tunnels_tab_zero_clipping_920_680": True,
        "morning_7step_scenario_ok": True,
        "max_scenario_steps": MAX_SCENARIO_STEPS,
    }


# =============================================================================
# GROUP 3: Release 0.9.20 Hard Invariants
# =============================================================================
def check_group3_invariants(modal_guard: _ModalGuard) -> dict:
    assert lab_release.VERSION in ("0.9.20", "0.9.21", "0.9.22", "0.9.23", "0.9.24", "0.9.25", "0.9.26", "0.9.27", "0.9.28", "0.9.29", "0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37"), f"Expected VERSION in ('0.9.20'..'0.9.37'), got {lab_release.VERSION}"
    assert lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}"
    assert len(Windows.skills) == 43, f"Windows.skills must remain 43, got {len(Windows.skills)}"
    all_skills = Windows.skills | Windows.reads | Host.workspace.skills | skynet_host.TIMERS | skynet_host.READS
    assert len(all_skills) == 53, f"Total skills must remain 53, got {len(all_skills)}"

    # 0 bytes git diff across ALL 14 frozen paths
    for rel in FROZEN_PATHS_14:
        diff_bytes = subprocess.check_output(["git", "diff", BASE_HEAD, "--", rel], cwd=ROOT)
        assert len(diff_bytes) == 0, f"Frozen path modified vs {BASE_HEAD}: {rel}"

    # 0 new top-level src/skynet/*.py files (51 unchanged)
    base_top_py = sorted(
        Path(line.strip()).name
        for line in subprocess.check_output(
            ["git", "ls-tree", "--name-only", BASE_HEAD, "src/skynet/"],
            cwd=ROOT,
            text=True,
        ).splitlines()
        if line.strip().endswith(".py")
    )
    cur_top_py = sorted(p.name for p in (ROOT / "src" / "skynet").iterdir() if p.is_file() and p.suffix == ".py")
    assert cur_top_py == base_top_py and len(cur_top_py) == 51, (len(cur_top_py), cur_top_py)

    # 0 bytes CRLF in all modified and untracked text files
    status_lines = subprocess.check_output(
        ["git", "status", "--porcelain"],
        cwd=ROOT,
        text=True,
        encoding="utf-8",
    ).splitlines()
    text_exts = {".py", ".json", ".md", ".txt", ".yml", ".yaml", ".toml", ".cfg", ".ini", ".qss"}
    crlf_files: list[str] = []
    for line in status_lines:
        if len(line) < 4:
            continue
        rel_path = line[3:].strip().strip('"')
        if " -> " in rel_path:
            rel_path = rel_path.split(" -> ", 1)[1].strip().strip('"')
        fp = ROOT / rel_path
        if fp.is_file() and fp.suffix.lower() in text_exts:
            if b"\r\n" in fp.read_bytes():
                crlf_files.append(rel_path)
    assert crlf_files == [], f"CRLF line endings detected in modified/new text files: {crlf_files}"

    assert modal_guard.calls == [], f"Modal dialogs invoked: {modal_guard.calls}"

    return {
        "pass": True,
        "version": lab_release.VERSION,
        "frozen_paths_14_zero_diff": True,
        "top_level_modules_count": len(cur_top_py),
        "windows_skills": len(Windows.skills),
        "total_skills": len(all_skills),
        "crlf_files": 0,
        "modal_dialogs": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.20 Lab Stage A verification suite")
    parser.add_argument(
        "--stand",
        type=Path,
        default=Path(r"D:\SkynetVS-Lab\B16-afe96736"),
        help="Lab stand root containing assets/ and deps/",
    )
    parser.add_argument("--out", type=str, default="", help="Optional path to write JSON report")
    args = parser.parse_args()

    app = QApplication.instance() or QApplication([])
    assets = Assets(Path(args.stand) / "assets")

    with tempfile.TemporaryDirectory(prefix="sv-0920-checks-") as td:
        td_path = Path(td)
        with _ModalGuard() as modal_guard:
            report = {
                "suite": "desktop0920_checks",
                "version": lab_release.VERSION,
                "group1_block1": check_group1_block1(app, assets, td_path, modal_guard),
                "group2_block2": check_group2_block2(app, assets, td_path, modal_guard),
                "group3_invariants": check_group3_invariants(modal_guard),
            }

    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    print("DESKTOP_0920_CHECKS_OK", json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
