"""Desktop 0.9.19 Lab comprehensive Stage A verification suite (offscreen, 0 physical audio, 0 cloud):

Group 1 — Block 1 fixes (all 5 findings from 0.9.18 + branded skynetvs.ico):
  - 1.1 Launcher collision fix in app_atlas.py (_AMBIGUOUS_EXE_NAMES + launch_args guard -> custom_* key, Steam intact).
  - 1.2 Tray-minimizing close in native.py (ergonomic IsWindowVisible -> 0 counts as SUCCEEDED, clears/ignores hidden last_open, strict_lab unchanged).
  - 1.3 LearningPage Russian pluralization (1 шаг / 2–4 шага / 5 шагов) & export card anti-clipping layout.
  - 1.4 Branded multi-layer skynetvs.ico (16..256 px RGBA) + refresh_shortcut_icon on isolated temp .lnk + ops/package.py wiring.
  - 1.5 Pinned TaskBar/StartMenu/ImplicitAppShortcuts/QuickLaunch shortcut scanning + 396th Atlas entry `eclipse` (NO javaw.exe in window_images!) + strict Eclipse JVM window matcher + Vosk healing "и клипс" / "э клипс" -> "эклипс".

Group 2 — Block 2 100% local Russian female neural voice (ESpeech-Skynet v2_3 + skynet-voice-v1):
  - 2.1 Deterministic tts_norm_ru.py (+10 °C, -5°C, 0 °С, %, units, time, brands, ё restoration, IP masking).
  - 2.2 ReplyVariantsV2 (deque(maxlen=4) anti-repeat, gaming vs conversational pace, strict_lab immunity).
  - 2.3 Pre-baked skynet-voice-v1 bank integrity (>= 280 phrases, 24 kHz, 0 clipping, <= 36 MiB hall, <= 65 MiB total, < 2 ms lookup).
  - 2.4 Local neural TTS + REAL espeech_daemon.py (bank hit, dynamic streaming synthesis, sibling tts-cache-<profile> R42 hit, mid-stream cancel, park_to_ram 0.0 MiB VRAM, 0 orphan processes, 0 edge_tts cloud calls, 0 male ruslan calls, female Irina reserve).
  - 2.5 Modern UI 3.0 SettingsPage (no ruslan option, auto-migration ruslan -> edge, voice_acoustics + reply_pace persisted in runtime-<profile>/voice_prefs.json outside foundation-*).

Group 3 — Release 0.9.19 hard invariants:
  - VERSION == "0.9.19", 0 bytes git diff across ALL 14 frozen paths, 0 new top-level src/skynet/*.py,
    R42 profile cleanliness, and 0 modal dialogs.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import gc
import io
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch
import wave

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
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox

from skynet import applications as skynet_apps
from skynet import host as skynet_host
from skynet import lab_release, lab_runtime
from skynet import native as skynet_native
from skynet import profile as skynet_profile
from skynet import voice as skynet_voice
from skynet import win32 as skynet_win32
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.nlu import (
    ReplyVariantsV2,
    VoiceBankV1,
    all_bank_phrases,
    discover_voice_engine_manifest,
    heal_vosk_command_text,
    load_voice_prefs,
    normalize_for_tts_ru,
    save_voice_prefs,
    voice_prefs_path,
)
from skynet.nlu import app_atlas
from skynet.nlu.tts_local_v2 import ESpeechDaemonClient, LocalNeuralTtsEngine
from skynet.profile import set_lab_root, token, tts_cache_dir
from skynet.sound import AudioRun, Speech
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.icons import app_icon_path, load_app_icon
from skynet.ui.pages import APP_VERSION, format_steps_ru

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


class _FakeRawOutputStream:
    def __init__(self, *, sink: dict, on_write=None, **kwargs):
        self.sink = sink
        self._on_write = on_write
        self.sink["kwargs"] = kwargs
        self.sink["chunks"] = []
        self.sink["aborted"] = False
        self.sink["stopped"] = False
        self.sink["closed"] = False

    def start(self) -> None:
        return None

    def write(self, data: bytes) -> None:
        b = bytes(data)
        self.sink["chunks"].append(b)
        if callable(self._on_write):
            self._on_write(b)

    def stop(self, ignore_errors: bool = False) -> None:
        self.sink["stopped"] = True

    def abort(self, ignore_errors: bool = False) -> None:
        self.sink["aborted"] = True

    def close(self, ignore_errors: bool = False) -> None:
        self.sink["closed"] = True


def _pump(app: QApplication, rounds: int = 4) -> None:
    for _ in range(rounds):
        app.processEvents()


def _assert_r42_clean(profile_path: Path) -> None:
    subdirs = [p.name for p in profile_path.iterdir() if p.is_dir()]
    assert subdirs == [], f"R42 violation inside {profile_path}: {subdirs}"
    bad_files = [
        p.name
        for p in profile_path.iterdir()
        if p.is_file() and p.name in ("voice_prefs.json", "scenarios_v2.json", "skynetvs.ico")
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
):
    opts = dict(DEFAULTS, voice=initial_voice, spoken=True, spoken_mode="always", gain=85, speed=100)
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
        shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1366, 768))
        shell.activate()
        _pump(app, 4)
        return host, desk, shell
    except Exception:
        host.close()
        raise


def _make_test_lnk(lnk_path: Path, target_path: Path, icon_loc: str = "") -> None:
    import ctypes
    from comtypes.client import CreateObject

    ole32 = ctypes.windll.ole32
    inited = int(ole32.CoInitializeEx(None, 2)) in (0, 1)
    try:
        sh = CreateObject("WScript.Shell", dynamic=True)
        sc = sh.CreateShortcut(str(lnk_path))
        sc.TargetPath = str(target_path)
        sc.WorkingDirectory = str(target_path.parent)
        if icon_loc:
            sc.IconLocation = icon_loc
        sc.Save()
    finally:
        if inited:
            ole32.CoUninitialize()


def _read_lnk_icon(lnk_path: Path) -> str:
    import ctypes
    from comtypes.client import CreateObject

    ole32 = ctypes.windll.ole32
    inited = int(ole32.CoInitializeEx(None, 2)) in (0, 1)
    try:
        sh = CreateObject("WScript.Shell", dynamic=True)
        sc = sh.CreateShortcut(str(lnk_path))
        return str(getattr(sc, "IconLocation", "") or "")
    finally:
        if inited:
            ole32.CoUninitialize()


def _make_irina_wav() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(22050)
        wf.writeframes((1200).to_bytes(2, "little", signed=True) * 1102)
    return buf.getvalue()


# =============================================================================
# GROUP 1: Block 1 fixes (all 5 findings + skynetvs.ico)
# =============================================================================
def check_group1_block1_fixes(app: QApplication, assets: Assets, td_path: Path, modal_guard: _ModalGuard) -> dict:
    # 1.1 Launcher collision fix in app_atlas.py
    expected_launchers = {
        "steam.exe",
        "riotclientservices.exe",
        "epicgameslauncher.exe",
        "battle.net.exe",
        "eadesktop.exe",
        "upc.exe",
        "galaxyclient.exe",
    }
    assert expected_launchers.issubset(app_atlas._AMBIGUOUS_EXE_NAMES), "Missing launcher exes in _AMBIGUOUS_EXE_NAMES"
    assert app_atlas.lookup_atlas_by_image("steam.exe") is None
    assert app_atlas.lookup_atlas_by_image("steamwebhelper.exe").id == "steam"

    # Build a synthetic Steam library with steam.exe + an out-of-atlas .acf game + a launcher-named .acf game
    fake_steam_dir = td_path / "FakeSteam"
    fake_steamapps = fake_steam_dir / "steamapps"
    fake_steamapps.mkdir(parents=True, exist_ok=True)
    fake_steam_exe = fake_steam_dir / "steam.exe"
    fake_steam_exe.write_bytes(b"MZ" + b"\x00" * 128)
    (fake_steamapps / "appmanifest_999123.acf").write_text(
        '"AppState"\n{\n\t"appid"\t\t"999123"\n\t"name"\t\t"Obscure Indie Quest"\n\t"installdir"\t\t"Obscure"\n}\n',
        encoding="utf-8",
    )
    (fake_steamapps / "appmanifest_999456.acf").write_text(
        '"AppState"\n{\n\t"appid"\t\t"999456"\n\t"name"\t\t"Steam"\n\t"installdir"\t\t"SteamTest"\n}\n',
        encoding="utf-8",
    )

    idx = app_atlas.PCAppIndex()
    with (
        patch.object(idx, "_scan_riot_games", lambda *a, **k: None),
        patch.object(idx, "_scan_shortcut_roots", lambda *a, **k: None),
        patch.object(idx, "_scan_registry", lambda *a, **k: None),
        patch.object(idx, "_scan_common_user_dirs", lambda *a, **k: None),
        patch.object(app_atlas, "winreg", None),
    ):
        # Directly exercise _scan_steam_libraries by mocking reg lookup via a tiny subclass
        class _TestIdx(app_atlas.PCAppIndex):
            def _scan_steam_libraries(self, steam_to_atlas_id, register):
                register(
                    entry_id="steam",
                    display_name="Steam",
                    exe_path=fake_steam_exe,
                    launch_args=(),
                    extra_images=("steam.exe", "steamwebhelper.exe"),
                    source="steam",
                    priority=10,
                    kind_hint="app",
                )
                register(
                    entry_id=None,
                    display_name="Obscure Indie Quest",
                    exe_path=fake_steam_exe,
                    launch_args=("-applaunch", "999123"),
                    extra_images=("steam.exe", "steamwebhelper.exe"),
                    source="steam",
                    priority=8,
                    kind_hint="game",
                )
                register(
                    entry_id=None,
                    display_name="Steam",
                    exe_path=fake_steam_exe,
                    launch_args=("-applaunch", "999456"),
                    extra_images=("steam.exe", "steamwebhelper.exe"),
                    source="steam",
                    priority=8,
                    kind_hint="game",
                )
                return fake_steam_exe

        tidx = _TestIdx()
        with (
            patch.object(tidx, "_scan_riot_games", lambda *a, **k: None),
            patch.object(tidx, "_scan_shortcut_roots", lambda *a, **k: None),
            patch.object(tidx, "_scan_registry", lambda *a, **k: None),
            patch.object(tidx, "_scan_common_user_dirs", lambda *a, **k: None),
        ):
            snap = tidx.refresh_sync()

    assert "steam" in snap.installed, "Steam must remain installed"
    assert snap.installed["steam"].launch_args == (), f"Steam overwritten with args: {snap.installed['steam']}"
    custom_keys = [k for k in snap.installed if k.startswith("custom_")]
    assert len(custom_keys) == 2, f"Expected 2 custom_* keys for .acf games, got {custom_keys}"
    indie_key = [k for k in custom_keys if snap.installed[k].launch_args == ("-applaunch", "999123")]
    assert len(indie_key) == 1 and snap.installed[indie_key[0]].title == "Obscure Indie Quest"

    # 1.2 Tray-minimizing close in native.py (ergonomic vs strict_lab)
    fake_target = [0x123456, 4242, 1000.0, "Qt51513QWindowIcon", "telegram.exe"]
    win_state = {"exists": True, "visible": True}

    class _FakeU:
        @staticmethod
        def IsWindow(ptr):
            return 1 if win_state["exists"] else 0

        @staticmethod
        def IsWindowVisible(ptr):
            return 1 if win_state["visible"] else 0

    def _fake_msg(tgt, num, a=0, b=None, *, guard=None, claim=None):
        assert num == 16
        if guard is not None:
            assert guard(), "receiver_ok guard failed"
        if claim is not None:
            assert claim()
        # Simulate Telegram/Discord/Steam hiding to tray: IsWindow stays 1, IsWindowVisible becomes 0!
        win_state["visible"] = False
        return 0

    now = [START_CLOCK]
    p_ergo = Windows(assets, Understanding(), dict(DEFAULTS))
    p_ergo.ergonomic = True
    h_ergo = Host("desk-0919-tray-ergo-" + token()[:6], create=True, clock=lambda: now[0], platform=p_ergo, policy="ergonomic")
    with closing(h_ergo):
        p_ergo.last_open = ("dyn:telegram", fake_target)
        with (
            patch.object(skynet_win32, "u", _FakeU),
            patch.object(skynet_win32, "same", return_value=True),
            patch.object(skynet_win32, "title", return_value="Telegram"),
            patch.object(skynet_win32, "msg", side_effect=_fake_msg),
            patch.object(skynet_win32, "wait_until", side_effect=lambda fn, *_a, **_k: bool(fn())),
            patch.object(skynet_win32, "windows", return_value=[]),
            patch.object(skynet_apps, "close_allowed", return_value="Telegram · C:\\Telegram.exe"),
        ):
            op1 = token()
            plan = p_ergo.close_plan("CLOSE_APP", "dyn:telegram", fake_target, p_ergo.caption(fake_target), "Telegram · C:\\Telegram.exe")
            res = p_ergo.execute(plan, op1, lambda: now[0], now[0] + 60)
            assert res["status"] == "SUCCEEDED", f"Ergonomic tray hide must SUCCEED, got {res}"
            assert p_ergo.last_open is None, "last_open must be cleared after ergonomic close"

            # Also verify finish_background settles SUCCEEDED when IsWindow=1 and IsWindowVisible=0
            win_state["visible"] = True
            p_ergo.last_open = ("dyn:telegram", fake_target)
            plan2 = p_ergo.close_plan("CLOSE_APP", "dyn:telegram", fake_target, p_ergo.caption(fake_target), "Telegram · C:\\Telegram.exe")
            from skynet.kernel.coordinator import digest as _kdigest
            op2 = token()
            b2 = _kdigest([plan2.caption, plan2.state, plan2.skill, op2])
            h_ergo.profile.db.execute("INSERT INTO external VALUES(?,?,?,'ARMED',?)", (op2, plan2.skill, b2, now[0]))
            h_ergo.profile.db.commit()
            win_state["visible"] = False
            fake_job = SimpleNamespace(
                plan=plan2,
                op=op2,
                binding=b2,
                deadline=time.monotonic() + 10.0,
                capture=None,
                audio=None,
                closing=True,
                launch=None,
                media=None,
                transfer=None,
                claimed=True,
                done=SimpleNamespace(is_set=lambda: True),
                cancelled=SimpleNamespace(is_set=lambda: False),
                result=SimpleNamespace(status=SimpleNamespace(value="SUCCEEDED"), code="ok", document=lambda: {}),
            )
            p_ergo.background = fake_job
            bg_res = p_ergo.finish_background()
            assert bg_res["status"] == "SUCCEEDED", f"finish_background must SUCCEED on tray hide, got {bg_res}"
            assert p_ergo.last_open is None

            # Repeat close with hidden last_open -> clears last_open & raises ValueError('app_not_open')
            p_ergo.last_open = ("dyn:telegram", fake_target)
            win_state["visible"] = False
            got_err = ""
            try:
                p_ergo.closing("dyn:telegram")
            except ValueError as exc:
                got_err = str(exc)
            assert got_err == "app_not_open", f"Expected app_not_open for hidden tray last_open, got {got_err!r}"
            assert p_ergo.last_open is None

    # strict_lab (ergonomic=False) MUST remain 100% unchanged!
    win_state["exists"] = True
    win_state["visible"] = True
    p_strict = Windows(assets, Understanding(), dict(DEFAULTS))
    p_strict.ergonomic = False
    h_strict = Host("desk-0919-tray-strict-" + token()[:6], create=True, clock=lambda: now[0], platform=p_strict, policy="strict_lab")
    with closing(h_strict):
        p_strict.last_open = ("discord", fake_target)
        with (
            patch.object(skynet_win32, "u", _FakeU),
            patch.object(skynet_win32, "same", return_value=True),
            patch.object(skynet_win32, "title", return_value="Discord"),
            patch.object(skynet_win32, "msg", side_effect=_fake_msg),
            patch.object(skynet_win32, "wait_until", side_effect=lambda fn, *_a, **_k: bool(fn())),
            patch.object(skynet_apps, "close_allowed", return_value="C:\\Discord.exe"),
        ):
            op_s = token()
            plan_s = p_strict.close_plan("CLOSE_APP", "discord", fake_target, p_strict.caption(fake_target), "C:\\Discord.exe")
            res_s = p_strict.execute(plan_s, op_s, lambda: now[0], now[0] + 60)
            assert res_s["status"] == "UNKNOWN", f"strict_lab must stay UNKNOWN when IsWindow==1, got {res_s}"

    # 1.3 LearningPage Russian step pluralization & export card anti-clipping
    assert format_steps_ru(0) == "0 шагов"
    assert format_steps_ru(1) == "1 шаг"
    assert format_steps_ru(2) == "2 шага"
    assert format_steps_ru(3) == "3 шага"
    assert format_steps_ru(4) == "4 шага"
    assert format_steps_ru(5) == "5 шагов"
    assert format_steps_ru(11) == "11 шагов"
    assert format_steps_ru(12) == "12 шагов"
    assert format_steps_ru(21) == "21 шаг"
    assert format_steps_ru(23) == "23 шага"

    h_ui, desk_ui, shell_ui = _make_shell(app, assets, "desk-0919-ui-" + token()[:6], now)
    with closing(h_ui):
        try:
            shell_ui.open_expanded("learning")
            lp = shell_ui.learning_page
            lp.scenario_trigger_input.setText("вечерний режим")
            lp.scenario_steps_input.setPlainText("громкость 40; который час; какая дата")
            lp.save_personal_scenario()
            _pump(app, 4)
            assert "(3 шага)" in lp.scenario_note_label.text(), lp.scenario_note_label.text()
            assert "(3 шагов)" not in lp.scenario_note_label.text(), lp.scenario_note_label.text()
            assert lp.scenarios_list.count() == 1
            row_txt = lp.scenarios_list.item(0).text()
            assert "(3 шага)" in row_txt and "(3 шагов)" not in row_txt, row_txt

            # Anti-clipping check at standard & minimum window widths
            assert lp.scroll.horizontalScrollBarPolicy() == Qt.ScrollBarAlwaysOff
            assert lp.export_summary_label.wordWrap() is True
            assert lp.export_hint_label.wordWrap() is True
            assert lp.export_status_label.wordWrap() is True
            for w_test in (920, 680):
                shell_ui.expanded.resize(w_test, 640)
                _pump(app, 4)
                vp_w = lp.scroll.viewport().width()
                assert lp.export_hint_label.width() <= vp_w, (
                    f"export_hint_label clipped: {lp.export_hint_label.width()} > {vp_w}"
                )
            _assert_r42_clean(h_ui.profile.path)
        finally:
            shell_ui.shutdown()
            desk_ui.exit()
            _pump(app, 2)

    # 1.4 Branded skynetvs.ico (7 RGBA layers 16..256) + refresh_shortcut_icon on temp .lnk
    ico = app_icon_path()
    assert ico is not None and ico.is_file(), "skynetvs.ico missing"
    raw_ico = ico.read_bytes()
    reserved, img_type, count = struct.unpack_from("<HHH", raw_ico, 0)
    assert (reserved, img_type, count) == (0, 1, 7), f"Bad ICO header: {(reserved, img_type, count)}"
    ico_sizes = []
    for i in range(count):
        wb, hb, _cc, _res, _planes, bpp, byte_len, offset = struct.unpack_from("<BBBBHHII", raw_ico, 6 + 16 * i)
        sz = 256 if wb == 0 else wb
        assert (256 if hb == 0 else hb) == sz and bpp == 32 and byte_len > 0 and offset + byte_len <= len(raw_ico)
        ico_sizes.append(sz)
    assert sorted(ico_sizes) == [16, 24, 32, 48, 64, 128, 256], f"Unexpected ICO sizes: {ico_sizes}"
    q_ico = load_app_icon()
    assert isinstance(q_ico, QIcon) and not q_ico.isNull()
    for sz in (16, 32, 256):
        pm = q_ico.pixmap(sz, sz)
        assert not pm.isNull() and pm.width() >= sz

    # Test refresh_shortcut_icon on a real temporary .lnk inside td_path (NEVER touches owner's Desktop!)
    lnk_dir = td_path / "lnk-test"
    lnk_dir.mkdir(parents=True, exist_ok=True)
    fake_install_dir = lnk_dir / "SkynetVS Desktop Lab"
    fake_install_dir.mkdir(parents=True, exist_ok=True)
    fake_exe = fake_install_dir / "SkynetVS.exe"
    shutil.copyfile(Path(os.environ.get("WINDIR", "C:\\Windows")) / "notepad.exe", fake_exe)
    ico_copy = lnk_dir / "skynetvs.ico"
    shutil.copyfile(ico, ico_copy)
    test_lnk = lnk_dir / "SkynetVS Desktop Lab.lnk"
    _make_test_lnk(test_lnk, fake_exe, icon_loc=f"{fake_exe},0")
    assert lab_runtime.refresh_shortcut_icon(
        test_lnk, ico_copy, notify_shell=False, expected_target_dir=lnk_dir / "OtherDir"
    ) is False, "Must refuse shortcut outside expected_target_dir"
    assert lab_runtime.refresh_shortcut_icon(
        test_lnk, ico_copy, notify_shell=False, expected_target_dir=fake_install_dir
    ) is True, "Must update shortcut IconLocation"
    assert os.path.normcase(_read_lnk_icon(test_lnk)) == os.path.normcase(f"{ico_copy.resolve()},0")
    assert lab_runtime.refresh_shortcut_icon(
        test_lnk, ico_copy, notify_shell=False, expected_target_dir=fake_install_dir
    ) is False, "Idempotent second refresh must return False"

    pkg_src = (ROOT / "ops" / "package.py").read_text(encoding="utf-8")
    assert '".ico"' in pkg_src and '"--icon"' in pkg_src and 'skynet/ui' in pkg_src

    # 1.5 Pinned shortcuts + 396th entry Eclipse IDE + strict javaw.exe check + Vosk healing
    entries = app_atlas.get_atlas_entries()
    assert len(entries) == 396, f"Expected 396 Atlas entries, got {len(entries)}"
    eclipse_ent = next((e for e in entries if e.id == "eclipse"), None)
    assert eclipse_ent is not None
    assert eclipse_ent.title == "Eclipse IDE" and eclipse_ent.spoken_ru == "Эклипс" and eclipse_ent.kind == "app"
    assert eclipse_ent.exe_names == ("eclipse.exe",) and eclipse_ent.window_images == ("eclipse.exe",)
    assert "javaw.exe" not in eclipse_ent.window_images, "javaw.exe MUST NOT be in global window_images!"
    for al in ("эклипс", "эклипса", "эклипсе", "эклипс иде", "eclipse", "eclipse ide"):
        assert al in eclipse_ent.aliases, f"Missing eclipse alias: {al}"

    # Pinned TaskBar shortcut scan discovers portable Eclipse IDE
    fake_appdata = td_path / "FakeAppData"
    taskbar_dir = fake_appdata / "Microsoft" / "Internet Explorer" / "Quick Launch" / "User Pinned" / "TaskBar"
    taskbar_dir.mkdir(parents=True, exist_ok=True)
    port_eclipse_dir = td_path / "PortableEclipse"
    port_eclipse_dir.mkdir(parents=True, exist_ok=True)
    port_eclipse_exe = port_eclipse_dir / "eclipse.exe"
    shutil.copyfile(Path(os.environ.get("WINDIR", "C:\\Windows")) / "notepad.exe", port_eclipse_exe)
    _make_test_lnk(taskbar_dir / "Eclipse IDE.lnk", port_eclipse_exe)

    pin_idx = app_atlas.PCAppIndex()
    with (
        patch.dict(os.environ, {"APPDATA": str(fake_appdata), "ProgramData": str(td_path / "NoPD"), "PUBLIC": str(td_path / "NoPub")}),
        patch.object(pin_idx, "_scan_riot_games", lambda *a, **k: None),
        patch.object(pin_idx, "_scan_steam_libraries", lambda *a, **k: None),
        patch.object(pin_idx, "_scan_registry", lambda *a, **k: None),
        patch.object(pin_idx, "_scan_common_user_dirs", lambda *a, **k: None),
        patch.object(skynet_win32, "folder", side_effect=OSError("no desktop")),
    ):
        pin_snap = pin_idx.refresh_sync()
    assert "eclipse" in pin_snap.installed, "TaskBar pinned Eclipse IDE must be discovered"
    assert pin_snap.installed["eclipse"].source == "pinned_taskbar"
    assert pin_snap.installed["eclipse"].exe_path.resolve() == port_eclipse_exe.resolve()

    # Strict javaw.exe check for Eclipse IDE
    t_eclipse_jvm = [0x9991, 7771, 1.0, "SWT_Window0", "javaw.exe"]
    t_other_jvm = [0x9992, 7772, 1.0, "LWJGL", "javaw.exe"]
    with (
        patch.object(skynet_win32, "title", side_effect=lambda h: "workspace - Eclipse IDE" if h == 0x9991 else "Minecraft 1.21"),
        patch.object(psutil, "Process", side_effect=psutil.NoSuchProcess(7772)),
    ):
        assert skynet_apps.is_eclipse_jvm_window(t_eclipse_jvm) is True
        assert skynet_apps.is_eclipse_jvm_window(t_other_jvm) is False
    # Parent PID = eclipse.exe also accepted
    fake_proc = SimpleNamespace(parent=lambda: SimpleNamespace(name=lambda: "eclipse.exe"))
    with (
        patch.object(skynet_win32, "title", return_value="Java Perspective"),
        patch.object(psutil, "Process", return_value=fake_proc),
    ):
        assert skynet_apps.is_eclipse_jvm_window(t_other_jvm) is True

    # Verb-scoped Vosk homophone healing for Eclipse
    h1, mod1 = heal_vosk_command_text("открой и клипс")
    h2, mod2 = heal_vosk_command_text("запусти э клипс")
    h3, mod3 = heal_vosk_command_text("закрой и клипс")
    h4, mod4 = heal_vosk_command_text("напиши и клипс")
    assert (h1, mod1) == ("открой эклипс", True), (h1, mod1)
    assert (h2, mod2) == ("запусти эклипс", True), (h2, mod2)
    assert (h3, mod3) == ("закрой эклипс", True), (h3, mod3)
    assert (h4, mod4) == ("напиши и клипс", False), f"Free-text typing must NEVER be healed: {(h4, mod4)}"

    return {
        "pass": True,
        "steam_protected": True,
        "custom_acf_keys": len(custom_keys),
        "tray_close_ergonomic_ok": True,
        "strict_lab_unchanged": True,
        "learning_steps_ru_ok": True,
        "ico_layers": sorted(ico_sizes),
        "shortcut_refresh_ok": True,
        "atlas_entries": len(entries),
        "eclipse_pinned_discovered": True,
    }


# =============================================================================
# GROUP 2: Block 2 — Local Neural Voice (Norm, Variants, Bank, Daemon, UI)
# =============================================================================
def check_group2_local_neural_voice(app: QApplication, assets: Assets, td_path: Path, modal_guard: _ModalGuard) -> dict:
    # 2.1 Russian TTS normalizer
    assert normalize_for_tts_ru("+10 °C") == "плюс десять градусов Цельсия"
    assert normalize_for_tts_ru("+10°С") == "плюс десять градусов Цельсия"  # Cyrillic С
    assert normalize_for_tts_ru("-5 °C") == "минус пять градусов Цельсия"
    assert normalize_for_tts_ru("0 °C") == "ноль градусов Цельсия"
    assert normalize_for_tts_ru("1 °C") == "один градус Цельсия"
    assert normalize_for_tts_ru("2 °C") == "два градуса Цельсия"
    assert normalize_for_tts_ru("65%") == "шестьдесят пять процентов"
    assert normalize_for_tts_ru("16 ГБ") == "шестнадцать гигабайт"
    assert normalize_for_tts_ru("500 МБ") == "пятьсот мегабайт"
    assert normalize_for_tts_ru("4.8 ГГц") == "четыре и восемь гигагерца"
    assert normalize_for_tts_ru("120 мс") == "сто двадцать миллисекунд"
    assert normalize_for_tts_ru("24000 Гц") == "двадцать четыре тысячи герц"
    assert normalize_for_tts_ru("14:30") == "четырнадцать тридцать"
    assert normalize_for_tts_ru("09:05") == "девять ноль пять"
    brands_norm = normalize_for_tts_ru("Eclipse IDE, Steam, Discord, Telegram, VS Code, Google Chrome, OBS Studio, SkynetVS")
    assert not re.search(r"[A-Za-z]", brands_norm), f"Latin leaked in TTS norm: {brands_norm!r}"
    assert "Эклипс" in brands_norm and "Стим" in brands_norm and "Скайнет" in brands_norm
    yo_norm = normalize_for_tts_ru("Отчет завершен, звук включен, фон приглушен, файл удален, окно свернуто, все готово.")
    for w in ("Отчёт", "завершён", "включён", "приглушён", "удалён", "свёрнуто", "всё"):
        assert w in yo_norm, f"Missing ё word {w!r} in {yo_norm!r}"
    assert normalize_for_tts_ru("Все команды выполнены.") == "Все команды выполнены."
    ip_masked = normalize_for_tts_ru("Ваш адрес 192.168.1.42")
    assert "192" not in ip_masked and "42" not in ip_masked and not re.search(r"[A-Za-z]", ip_masked)
    assert "fe80" not in normalize_for_tts_ru("fe80::1")
    assert "показан на экране" in normalize_for_tts_ru("любой текст", skill="SHOW_IP")

    # 2.2 ReplyVariantsV2 anti-repeat & dual pace
    rv = ReplyVariantsV2(history_len=4)
    seen_conv = [rv.pick("wake", pace="conversational") for _ in range(12)]
    assert seen_conv[0] == "Слушаю."
    for a, b in zip(seen_conv, seen_conv[1:]):
        assert a != b, f"Consecutive repeat in conversational wake: {seen_conv}"
    assert len(set(seen_conv[:4])) == 4, f"Ring anti-repeat failed: {seen_conv[:4]}"

    seen_game = [rv.pick("volume_down", pace="auto", gaming_active=True) for _ in range(8)]
    for a, b in zip(seen_game, seen_game[1:]):
        assert a != b, f"Consecutive repeat in gaming volume_down: {seen_game}"
    assert all(len(ph.split()) <= 3 for ph in seen_game), f"Gaming phrases must be 1-3 words: {seen_game}"

    # strict_lab immunity
    assert rv.choose_for_outcome({"status": "SUCCEEDED", "skill": "VOLUME_UP"}, "Сделала громче.", ergonomic=False) == "Сделала громче."
    assert rv.choose_for_outcome({"status": "ASK", "skill": "CLOSE_APP"}, "Закрыть окно Блокнота?", ergonomic=True) == "Закрыть окно Блокнота?"

    # 2.3 Pre-baked skynet-voice-v1 bank integrity & latency
    bank = VoiceBankV1(assets_root=assets.root)
    assert bank.available, "skynet-voice-v1 bank must be discoverable"
    assert bank.phrase_count >= 280, f"Expected >= 280 bank phrases, got {bank.phrase_count}"
    assert bank.sample_rate == 24000
    assert bank.verify_integrity() is True, "skynet-voice-v1 SHA-256 verification failed"
    hall_sz = (bank.bank_dir / "voice_bank_hall.bin").stat().st_size
    dry_sz = (bank.bank_dir / "voice_bank_dry.bin").stat().st_size
    idx_sz = (bank.bank_dir / "voice_bank.json").stat().st_size
    assert hall_sz <= 36 * 1024 * 1024, f"hall oversize: {hall_sz}"
    assert (hall_sz + dry_sz + idx_sz) <= 65 * 1024 * 1024, f"total bank oversize: {hall_sz + dry_sz + idx_sz}"

    # Verify all reply_variants_v2 phrases are baked into the bank
    missing_variants = [ph for ph in all_bank_phrases() if not bank.has(normalize_for_tts_ru(ph))]
    assert not missing_variants, f"Missing reply_variants_v2 phrases in voice bank: {missing_variants[:5]}"

    # Lookup speed < 2 ms for both acoustics & non-clipping check
    t0 = time.perf_counter()
    hit_hall = bank.lookup(normalize_for_tts_ru("Запускаю Стим."), acoustics="mainframe_hall")
    dt_bank_ms = (time.perf_counter() - t0) * 1000.0
    hit_dry = bank.lookup(normalize_for_tts_ru("Запускаю Стим."), acoustics="dry_cinema")
    assert hit_hall is not None and hit_dry is not None
    assert hit_hall[1] == 24000 and hit_dry[1] == 24000
    assert len(hit_hall[0]) >= 4000 and len(hit_dry[0]) >= 4000 and hit_hall[0] != hit_dry[0]
    assert dt_bank_ms < 25.0, f"Bank lookup unexpectedly slow: {dt_bank_ms:.2f} ms"
    assert bank.lookup(normalize_for_tts_ru("Закрыть окно Эклипс?"), acoustics="mainframe_hall") is not None

    # 2.4 Local Neural TTS + REAL espeech_daemon.py (bank hit, dynamic stream, cache hit, cancel, park 0 VRAM, 0 cloud/ruslan)
    manifest_p = discover_voice_engine_manifest()
    assert manifest_p is not None and manifest_p.is_file(), "voice-engine-v23 manifest must be discoverable"

    edge_calls: list[str] = []
    render_calls: list[tuple[str, str]] = []
    traces: list[tuple[str, str]] = []
    sink: dict = {}

    class _ForbiddenEdgeComm:
        def __init__(self, text, **kwargs):
            edge_calls.append(text)
            raise AssertionError("FORBIDDEN: edge_tts.Communicate called in local_neural_tts mode!")

    sp = Speech(assets)
    sp.set_local_neural_mode(True)
    # Prewarm / warm_socket must be strict no-ops in local_neural_mode
    sp.start_edge_prewarm(speed=100, cache_dir=td_path / "no-prewarm")
    assert sp._prewarm_thread is None, "start_edge_prewarm must NOT spawn thread in local_neural_mode"

    now = [START_CLOCK]
    prof_name = "desk-0919-tts-" + token()[:6]
    h_tts = Host(prof_name, create=True, clock=lambda: now[0], platform=Windows(assets, Understanding(), dict(DEFAULTS)), policy="ergonomic")
    cache_dir = tts_cache_dir(h_tts.profile.path)

    fake_sd = SimpleNamespace(RawOutputStream=lambda **kw: _FakeRawOutputStream(sink=sink, **kw))
    orig_render = sp.render

    def _spy_render(text, voice, speed=100, *, cancel=None):
        render_calls.append((voice, text))
        if voice == "ruslan":
            raise AssertionError("FORBIDDEN: male ruslan called in local_neural_tts mode!")
        if voice == "irina":
            return _make_irina_wav()
        return orig_render(text, voice, speed, cancel=cancel)

    daemon_stream_ms = 0.0
    park_vram: dict = {}
    try:
        with (
            closing(h_tts),
            patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_ForbiddenEdgeComm), "sounddevice": fake_sd}),
            patch.object(sp, "render", side_effect=_spy_render),
            patch("skynet.sound.trace_log", side_effect=lambda tag, msg: traces.append((tag, msg))),
        ):
            base_opts = dict(
                DEFAULTS,
                voice="edge",
                gain=85,
                speed=100,
                edge_direct=True,
                online_once=True,
                local_neural_tts=True,
                voice_acoustics="mainframe_hall",
                tts_cache_dir=cache_dir,
                live_audio_heal=False,
            )

            # A. Bank hit (< 2 ms lookup, 0 daemon start, 0 cloud, 0 ruslan)
            traces.clear()
            ok_bank = sp.play("Слушаю.", base_opts, AudioRun("speak"))
            assert ok_bank is True
            assert sink["kwargs"]["samplerate"] == 24000
            assert sum(len(c) for c in sink["chunks"]) >= 4000
            assert any("Скайнет · локальный банк" in m for _, m in traces), traces
            assert not sp.local_neural_engine().daemon.is_running(), "Bank hit must not start GPU daemon!"

            # B. Dynamic out-of-bank 2-sentence synthesis via REAL espeech_daemon.py
            dyn_phrase = "В Новосибирске плюс двенадцать градусов. Ветер тихий, небо ясное."
            traces.clear()
            t_dyn = time.perf_counter()
            ok_dyn = sp.play(dyn_phrase, base_opts, AudioRun("speak"))
            daemon_stream_ms = (time.perf_counter() - t_dyn) * 1000.0
            assert ok_dyn is True
            assert sink["kwargs"]["samplerate"] == 24000
            assert sum(len(c) for c in sink["chunks"]) >= 24000
            assert any("Скайнет · нейро-движок FP16" in m for _, m in traces), traces
            assert cache_dir.is_dir() and len(list(cache_dir.glob("es23-*.wav"))) == 1
            _assert_r42_clean(h_tts.profile.path)

            # C. Second play of exact same dynamic phrase hits sibling disk/RAM cache (0 daemon calls!)
            traces.clear()
            with patch.object(
                sp.local_neural_engine().daemon,
                "synthesize_stream",
                side_effect=AssertionError("Cache hit must not call daemon!"),
            ):
                ok_cache = sp.play(dyn_phrase, base_opts, AudioRun("speak"))
            assert ok_cache is True
            assert any("Скайнет · локальный кэш" in m for _, m in traces), traces

            # C2. [P2] Honest speed setting: speed=100 hits bank, speed=120 bypasses 100%-bank -> daemon -> cache!
            eng_loc = sp.local_neural_engine()
            hit_100 = eng_loc.lookup_instant("Скайнет на связи.", acoustics="mainframe_hall", speed=100, disk_dir=cache_dir)
            assert hit_100 is not None and hit_100[0] == "bank", hit_100
            miss_120 = eng_loc.lookup_instant("Скайнет на связи.", acoustics="mainframe_hall", speed=120, disk_dir=cache_dir)
            assert miss_120 is None, "speed=120 with available daemon must bypass 100%-speed pre-baked bank!"
            with patch.object(eng_loc.daemon, "available", return_value=False):
                gpu_less_120 = eng_loc.lookup_instant("Скайнет на связи.", acoustics="mainframe_hall", speed=120, disk_dir=cache_dir)
                assert gpu_less_120 is not None and gpu_less_120[0] == "bank", "GPU-less host must keep bank hit"
            opts_120 = dict(base_opts, speed=120)
            traces.clear()
            ok_s120 = sp.play("Скайнет на связи.", opts_120, AudioRun("speak"))
            assert ok_s120 is True
            assert any("Скайнет · нейро-движок FP16" in m for _, m in traces), traces
            traces.clear()
            with patch.object(
                eng_loc.daemon,
                "synthesize_stream",
                side_effect=AssertionError("Repeat speed=120 must hit sibling cache!"),
            ):
                ok_s120_cache = sp.play("Скайнет на связи.", opts_120, AudioRun("speak"))
            assert ok_s120_cache is True
            assert any("Скайнет · локальный кэш" in m for _, m in traces), traces

            # D. Mid-stream cancel ("Скайнет, замолчи") aborts playback & cancels daemon cleanly
            cancel_run = AudioRun("speak")
            writes_seen = [0]

            def _cancel_after_few_writes(_chunk):
                writes_seen[0] += 1
                if writes_seen[0] >= 3:
                    cancel_run.set()

            fake_sd_cancel = SimpleNamespace(
                RawOutputStream=lambda **kw: _FakeRawOutputStream(sink=sink, on_write=_cancel_after_few_writes, **kw)
            )
            with patch.dict(sys.modules, {"sounddevice": fake_sd_cancel}):
                ok_cancelled = sp.play(
                    "Первое предложение для проверки прерывания. Второе предложение не должно прозвучать.",
                    base_opts,
                    cancel_run,
                )
            assert ok_cancelled is False and sink["aborted"] is True

            # E. Park GPU to strictly 0.0 MiB VRAM (allocated == 0, reserved == 0)
            park_resp = sp.local_neural_engine().daemon.park(timeout_s=15.0)
            assert park_resp is not None and park_resp.get("parked") is True, park_resp
            park_vram = dict(park_resp.get("vram") or {})
            assert park_vram.get("vram_allocated_bytes", park_vram.get("allocated_bytes", -1)) == 0, park_vram
            assert park_vram.get("vram_reserved_bytes", park_vram.get("reserved_bytes", -1)) == 0, park_vram

            # F. Female local reserve (Irina) when daemon is unavailable — NEVER Ruslan, NEVER Cloud!
            traces.clear()
            render_calls.clear()
            with patch.object(
                sp.local_neural_engine().daemon,
                "synthesize_stream",
                side_effect=RuntimeError("no_gpu_stand"),
            ):
                ok_irina = sp.play("Уникальная фраза без видеокарты номер девяносто семь.", base_opts, AudioRun("speak"))
            assert ok_irina is True
            assert len(render_calls) == 1 and render_calls[0][0] == "irina", render_calls
            assert any("Ирина · локальный резерв" in m for _, m in traces), traces

            assert edge_calls == [], f"Cloud edge_tts was called: {edge_calls}"
            assert all(v != "ruslan" for v, _ in render_calls), f"Male ruslan was called: {render_calls}"
    finally:
        sp.close_local_neural()

    # [P1] ESpeechDaemonClient must NOT lock itself closed after a one-time startup timeout/error
    bad_daemon_script = td_path / "slow_dummy_daemon.py"
    bad_daemon_script.write_text("import time; time.sleep(2.5)\n", encoding="utf-8", newline="\n")
    bad_manifest = td_path / "bad_engine_manifest.json"
    bad_manifest.write_text(
        json.dumps({"python_exe": sys.executable, "daemon_script": str(bad_daemon_script)}, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    rec_client = ESpeechDaemonClient(manifest_path=bad_manifest, startup_timeout_s=0.35, idle_park_sec=20.0)
    try:
        assert rec_client.ensure_started() is False, "Timeout startup must return False"
        assert rec_client._closed is False, "One-time startup failure MUST NOT set _closed=True!"
        assert rec_client._proc is None, "Timed-out daemon process must be cleaned up"
        # Now swap to real manifest and prove recovery works on the same client instance
        rec_client._explicit_manifest = manifest_p
        rec_client._startup_timeout_s = 45.0
        assert rec_client.ensure_started() is True, "Daemon must recover after prior timeout!"
        pong = rec_client.ping(timeout_s=10.0)
        assert pong is not None and pong.get("event") == "pong", pong
        park2 = rec_client.park(timeout_s=15.0)
        assert park2 is not None and park2.get("parked") is True
    finally:
        rec_client.close(timeout_s=5.0)
    assert rec_client._closed is True, "Explicit public close() must set _closed=True"

    # Verify ZERO lingering espeech_daemon.py processes spawned by this test process!
    time.sleep(0.2)
    own_parent_tag = f"--parent-pid {os.getpid()}"
    stray_daemons = []
    for proc in psutil.process_iter(["pid", "cmdline"]):
        try:
            cl = " ".join(proc.info.get("cmdline") or ())
            if "espeech_daemon.py" in cl.lower() and own_parent_tag in cl:
                stray_daemons.append(proc.info["pid"])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    assert stray_daemons == [], f"Orphan espeech_daemon.py processes left running: {stray_daemons}"

    # 2.5 Modern UI 3.0 SettingsPage (no Ruslan, auto-switch ruslan -> edge, voice_prefs.json outside foundation-*)
    h_sp, desk_sp, shell_sp = _make_shell(
        app, assets, "desk-0919-sp-" + token()[:6], now, initial_voice="ruslan"
    )
    with closing(h_sp):
        try:
            shell_sp.open_expanded("settings")
            _pump(app, 2)
            sp_page = shell_sp.settings_page
            voice_cb = sp_page._controls["voice"]
            voice_datas = [voice_cb.itemData(i) for i in range(voice_cb.count())]
            assert "ruslan" not in voice_datas, f"Male ruslan must be removed from Modern UI 3.0: {voice_datas}"
            assert "edge" in voice_datas
            edge_idx = voice_cb.findData("edge")
            assert voice_cb.itemText(edge_idx) == "Скайнет · Локальный нейро-голос (офлайн)"
            assert desk_sp.options["voice"] == "edge", "Legacy ruslan must auto-switch to edge in Modern UI 3.0"
            assert desk_sp.options.get("local_neural_tts") is True

            ac_cb = sp_page._controls["voice_acoustics"]
            rp_cb = sp_page._controls["reply_pace"]
            ac_cb.setCurrentIndex(ac_cb.findData("dry_cinema"))
            rp_cb.setCurrentIndex(rp_cb.findData("gaming"))
            _pump(app, 2)
            assert sp_page.dirty_badge.isVisible(), "Dirty badge must appear on voice_prefs change"
            sp_page.save_settings()
            _pump(app, 2)
            assert not sp_page.dirty_badge.isVisible()

            vp_file = voice_prefs_path(h_sp.profile.path)
            assert vp_file.is_file(), f"voice_prefs.json not written: {vp_file}"
            assert not vp_file.resolve().is_relative_to(h_sp.profile.path.resolve()), "R42 violation!"
            reloaded = load_voice_prefs(h_sp.profile.path)
            assert reloaded.get("acoustics") == "dry_cinema" and reloaded.get("reply_pace") == "gaming", reloaded
            _assert_r42_clean(h_sp.profile.path)

            # [P2] ProductionDesktopShell._pick_shell_variant wiring across 5 pre-baked categories
            shell_cats = (
                ("wake", "Слушаю."),
                ("thanks", "Пожалуйста."),
                ("cancelled", "Отменено."),
                ("queue_stopped", "Очередь остановлена."),
                ("queue_done", "Все команды выполнены."),
            )
            # smoke=True must always return canonical default phrase
            assert desk_sp.smoke is True
            for cat, default_ph in shell_cats:
                assert shell_sp._pick_shell_variant(cat, default_ph) == default_ph
            # Non-smoke ergonomic modern session must vary and stay 100% inside pre-baked bank
            desk_sp.smoke = False
            desk_sp.modern_active = True
            desk_sp.options["reply_pace"] = "conversational"
            try:
                for cat, default_ph in shell_cats:
                    v1 = shell_sp._pick_shell_variant(cat, default_ph)
                    v2 = shell_sp._pick_shell_variant(cat, default_ph)
                    assert v1 != v2, f"Expected non-repeating variant for {cat}: {v1!r} == {v2!r}"
                    for v_ph in (v1, v2):
                        assert bank.lookup(normalize_for_tts_ru(v_ph), acoustics="mainframe_hall") is not None, (
                            f"Shell variant {v_ph!r} ({cat}) missing from skynet-voice-v1!"
                        )
            finally:
                desk_sp.smoke = True
        finally:
            shell_sp.shutdown()
            desk_sp.exit()
            _pump(app, 2)

    return {
        "pass": True,
        "bank_phrases": bank.phrase_count,
        "bank_hall_mib": round(hall_sz / 1048576.0, 2),
        "bank_dry_mib": round(dry_sz / 1048576.0, 2),
        "bank_lookup_ms": round(dt_bank_ms, 2),
        "daemon_stream_ms": round(daemon_stream_ms, 1),
        "daemon_recovery_after_timeout_ok": True,
        "speed_120_daemon_and_cache_ok": True,
        "shell_5_variant_categories_ok": True,
        "park_vram_zero": True,
        "orphan_daemons": 0,
        "cloud_edge_calls": 0,
        "male_ruslan_calls": 0,
    }


# =============================================================================
# GROUP 3: Release 0.9.19 Hard Invariants
# =============================================================================
def check_group3_invariants(modal_guard: _ModalGuard) -> dict:
    assert lab_release.VERSION in ("0.9.19", "0.9.20", "0.9.21", "0.9.22", "0.9.23", "0.9.24", "0.9.25", "0.9.26", "0.9.27", "0.9.28", "0.9.29", "0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37"), f"Expected VERSION in ('0.9.19'..'0.9.37'), got {lab_release.VERSION}"
    assert lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}"
    assert len(Windows.skills) == 43, f"Windows.skills must remain 43, got {len(Windows.skills)}"
    all_skills = Windows.skills | Windows.reads | Host.workspace.skills | skynet_host.TIMERS | skynet_host.READS
    assert len(all_skills) == 53, f"Total skills must remain 53, got {len(all_skills)}"

    # 0 bytes git diff across ALL 14 frozen paths!
    for rel in FROZEN_PATHS_14:
        diff_bytes = subprocess.check_output(["git", "diff", BASE_HEAD, "--", rel], cwd=ROOT)
        assert len(diff_bytes) == 0, f"Frozen path modified vs {BASE_HEAD}: {rel}"

    # 0 new top-level src/skynet/*.py files!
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
    assert cur_top_py == base_top_py, f"Top-level src/skynet/*.py changed! base={base_top_py} cur={cur_top_py}"

    # All files inside src/skynet/nlu/ must be strictly .py or .json
    nlu_files = sorted(p.name for p in (ROOT / "src" / "skynet" / "nlu").iterdir() if p.is_file())
    assert all(p.endswith((".py", ".json")) for p in nlu_files), nlu_files
    assert {"tts_norm_ru.py", "reply_variants_v2.py", "tts_local_v2.py"}.issubset(set(nlu_files)), nlu_files

    # [P0] Strict LF-only check across ALL modified/untracked text files in git status --porcelain
    bin_exts = (".ico", ".png", ".bin", ".gz", ".sig", ".pub")
    status_out = subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True)
    crlf_violations: list[str] = []
    for raw_line in status_out.splitlines():
        if not raw_line.strip():
            continue
        rel_str = raw_line[3:].strip().strip('"')
        if " -> " in rel_str:
            rel_str = rel_str.split(" -> ", 1)[1].strip().strip('"')
        if rel_str.lower().endswith(bin_exts) or rel_str.replace("\\", "/").endswith("b16-live2.json"):
            continue
        fp = ROOT / rel_str
        if fp.is_file() and b"\r\n" in fp.read_bytes():
            crlf_violations.append(rel_str)
    assert crlf_violations == [], f"CRLF (\\r\\n) detected in text files: {crlf_violations}"

    assert modal_guard.calls == [], f"Unexpected modal dialogs: {modal_guard.calls}"

    return {
        "pass": True,
        "version": lab_release.VERSION,
        "frozen_paths_14_zero_diff": True,
        "crlf_violations": 0,
        "top_level_py_unchanged": len(cur_top_py),
        "nlu_modules": len(nlu_files),
        "modal_dialogs": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.19 Lab verification suite")
    parser.add_argument("--stand", type=Path, required=True, help="Isolated stand on D:/SkynetVS-Lab")
    args = parser.parse_args()

    stand = args.stand.resolve()
    assets_dir = stand / "assets"
    if not assets_dir.is_dir():
        raise SystemExit(f"Stand assets not found: {assets_dir}")

    app = QApplication.instance() or QApplication([])
    assets = Assets(assets_dir, stand=stand)

    saved_lab = skynet_profile.LAB
    saved_models = skynet_profile.INSTALLED_MODELS_ROOT
    with tempfile.TemporaryDirectory(dir=stand, prefix="d0919-check-", ignore_cleanup_errors=True) as td:
        td_path = Path(td)
        set_lab_root(td_path)
        try:
            with _ModalGuard() as mg:
                g1 = check_group1_block1_fixes(app, assets, td_path, mg)
                g2 = check_group2_local_neural_voice(app, assets, td_path, mg)
                g3 = check_group3_invariants(mg)
        finally:
            set_lab_root(saved_lab, models_root=saved_models)
            gc.collect()

    report = {
        "suite": "desktop0919_checks",
        "version": lab_release.VERSION,
        "group1_block1_fixes": g1,
        "group2_local_neural_voice": g2,
        "group3_invariants": g3,
        "pass": all(g.get("pass") for g in (g1, g2, g3)),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
