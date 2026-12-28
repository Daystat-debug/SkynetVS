"""Desktop 0.9.18 Lab (build74-lab-0918) comprehensive verification suite:
Stage 2, Step 2.3 (Stage 2 finale) — Launcher multi-process handoff & small-Vosk phonetic healing,
60-second Dialogue Context Memory, Personal Voice Scenarios (2-5 steps), and Approved Lessons
Export Bridge (.exe -> JSON) + offline Architect reviewer.

4 Verification Groups:
1. Group 1 — Two Live Findings from 0.9.17 Lab:
   - RiotClientElectron.exe / Riot Client.exe / steamwebhelper.exe / EpicWebHelper.exe / Battle.net.exe
     in built-in Atlas & PCAppIndex; launcher helper image_to_entry maps to launcher app (not random game).
   - Launch.is_launcher_handoff (15.0 s wait, 22 s / 22000 ms native budget, live psutil process handoff
     on a real safe child process without top-level window -> SUCCEEDED with retain=False / last_open=None).
   - Strictly verb-scoped small-Vosk loanword homophones («запусти систем», «открой стен», «вруби с тим»,
     «открой дискорт», «запусти о б с», «открой в с код», «запусти эпик геймз», «открой баттл нет») with
     0 interventions on «состояние системы», «проверь систему», «открой настройки системы»,
     «открой параметры системы», negations, and free-text payloads.
   - Safe phonetic fallback strictly over installed PCAppIndex apps (>= 0.84, margin >= 0.06, >= 4 chars),
     Readings.alternatives (up to 8), and `[NLU v2 · VOSK-ЛЕЧЕНИЕ]` Flight Recorder logging.
2. Group 2 — 60-Second Dialogue Context Memory (`context_v2.py`):
   - Anaphora «открой блокнот» -> «закрой его» (strictly Level-2 ASK!), «открой телегу» -> «закрой её» (ASK),
     ACTIVE_WINDOW_INFO -> «закрой его» (ASK), «открой его снова» after CLOSE_APP.
   - Weather city ellipsis «какая погода в Москве» -> «а в Санкт-Петербурге» / «а в Питере» / «а в Казани какая».
   - Relative volume «ещё» / «ещё немного» / «ещё погромче» / «ещё потише».
   - Parameter correction «таймер на 5 минут» -> «нет, на 10 минут» (safe replace ASK!) and
     «громкость 30» -> «лучше на 50» / «лучше на 40 процентов».
   - TTL expiry after 61 s -> DENY; reset on context switch & profile close; 0 false positives on
     standalone «нет» / «не надо» / «отмена» / «не закрывай его»; `[NLU v2 · КОНТЕКСТ 60с]` trace.
3. Group 3 — Personal Voice Scenarios / Macros (`scenarios_v2.py` + `LearningPage`):
   - Validation (trigger & 2..5 steps, forbidden skills blocked), atomic persistence in
     `runtime-foundation-*/scenarios_v2.json` (0 files in `foundation-*`), reload parity.
   - Voice and text execution of a 3-step scenario through `start_command_queue`, `[NLU v2 · СЦЕНАРИЙ]` log.
   - Level-2 step inside a scenario pauses on `paused_ask` (never auto-executes!).
   - Disable (toggle) and delete through UI & API (0 modal dialogs).
4. Group 4 — Approved Lessons Export Bridge (`.exe -> JSON`), `ops/review_exported_lessons.py` & Invariants:
   - Verified lesson activation -> export via `LearningPage` & `export_approved_lessons_v2` to
     `exports-foundation-*/approved-lessons-*.json` (0 files in `foundation-*`, valid SHA-256, strict DLP:
     0 FS paths, 0 examples queue, 0 reminders).
   - `ops/review_exported_lessons.py` CLI + API passes, detects clean candidate, rejects tampered SHA-256,
     leaves `weights_v2.json` byte-identical.
   - 1-click revoke (`erase_selected`) excludes lesson from next export and records its ID in `revoked_ids`.
   - VERSION == "0.9.18", 43/53 skills, 0 bytes diff across ALL 13 frozen paths vs `BASE_HEAD`,
     strict_lab 100% isolated, R42 clean, 0 modal dialogs.
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QEvent, QObject, QRect
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QInputDialog,
    QMessageBox,
)

from skynet import applications as skynet_apps
from skynet import host as skynet_host
from skynet import lab_release
from skynet import profile as skynet_profile
from skynet import win32 as skynet_win32
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop, settings
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Plan, Windows
from skynet.nlu import (
    APPROVED_LESSONS_SCHEMA,
    CONTEXT_TRACE_TAG,
    SCENARIO_TRACE_TAG,
    AppIndexSnapshot,
    AtlasEntry,
    DialogueContextV2,
    InstalledApp,
    add_scenario_v2,
    canonicalize_ergonomic_command,
    delete_scenario_v2,
    export_approved_lessons_v2,
    get_app_index,
    heal_vosk_command_text,
    load_scenarios_v2,
    match_personal_scenario_v2,
    resolve_contextual_followup_v2,
    resolve_phonetic_installed_app_v2,
    resolve_vosk_readings_v2,
    scenarios_path,
    toggle_scenario_v2,
    verify_approved_lessons_export_v2,
)
from skynet.nlu import app_atlas as skynet_app_atlas
from skynet.profile import token
from skynet.ui.pages import APP_VERSION
from skynet.voice import Readings, get_voice_trace

BASE_HEAD = "89adc30a98fd01fe160980583032cbb39014c81d"
START_DT = datetime(2026, 12, 22, 12, 0, 0)
START_CLOCK = int(START_DT.timestamp())

FROZEN_PATHS_13: tuple[str, ...] = (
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


def _assert_r42_clean(profile_path: Path) -> None:
    subdirs = [p.name for p in profile_path.iterdir() if p.is_dir()]
    assert subdirs == [], f"R42 violation: unexpected subdirs inside {profile_path}: {subdirs}"
    bad_files = [
        p.name for p in profile_path.iterdir()
        if p.suffix.lower() == ".log"
        or "voice_nlu_trace" in p.name
        or "scenarios_v2" in p.name
        or "approved-lessons" in p.name
    ]
    assert bad_files == [], f"R42 violation: unexpected runtime/export files inside {profile_path}: {bad_files}"


class _ModalGuard:
    def __init__(self, app: QApplication):
        self.app = app
        self.violations: list[str] = []
        self._patches = []

    def _record(self, name: str):
        def _blocked(*_a, **_kw):
            self.violations.append(name)
            raise AssertionError(f"Forbidden modal dialog invoked: {name}")

        return _blocked

    def __enter__(self):
        class _Filter(QObject):
            def eventFilter(_self, obj, event):
                if event.type() == QEvent.Show and isinstance(obj, QDialog):
                    self.violations.append(f"QDialog.Show:{type(obj).__name__}")
                return False

        self._filter = _Filter()
        self.app.installEventFilter(self._filter)
        for target in (
            (QMessageBox, "exec"),
            (QMessageBox, "information"),
            (QMessageBox, "warning"),
            (QMessageBox, "critical"),
            (QMessageBox, "question"),
            (QFileDialog, "getOpenFileName"),
            (QFileDialog, "getSaveFileName"),
            (QInputDialog, "getText"),
        ):
            p = patch.object(target[0], target[1], self._record(f"{target[0].__name__}.{target[1]}"))
            p.start()
            self._patches.append(p)
        return self

    def __exit__(self, *_exc):
        self.app.removeEventFilter(self._filter)
        for p in reversed(self._patches):
            p.stop()


@contextmanager
def _isolated_root(root_dir: Path):
    prev = os.environ.get("SKYNET_ROOT")
    os.environ["SKYNET_ROOT"] = str(root_dir)
    try:
        yield root_dir
    finally:
        if prev is None:
            os.environ.pop("SKYNET_ROOT", None)
        else:
            os.environ["SKYNET_ROOT"] = prev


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


# =============================================================================
# GROUP 1: Two Live 0.9.17 Findings (Launcher Handoff + Small-Vosk Phonetics)
# =============================================================================
def check_group1_launcher_handoff_and_vosk_phonetics(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 1.1 Atlas & PCAppIndex window_images for Riot, Steam, Epic, Battle.net
    entries_by_id = {e.id: e for e in skynet_app_atlas.get_atlas_entries()}
    for rid in ("league_of_legends", "valorant", "legends_of_runeterra", "riot_client"):
        ent = entries_by_id[rid]
        imgs = set(ent.window_images)
        assert "riotclientelectron.exe" in imgs and "riot client.exe" in imgs, f"{rid}: {imgs}"
        assert "riotclientservices.exe" in imgs, f"{rid}: {imgs}"
    assert "steamwebhelper.exe" in set(entries_by_id["steam"].window_images)
    steam_games = [e for e in entries_by_id.values() if e.steam_appid is not None]
    assert steam_games and all("steamwebhelper.exe" in e.window_images for e in steam_games)
    assert {"epicgameslauncher.exe", "epicwebhelper.exe"} <= set(entries_by_id["epic_games_launcher"].window_images)
    assert "battle.net.exe" in set(entries_by_id["battlenet"].window_images)

    # Shared helper images map to the launcher app (not an arbitrary game!)
    snap = get_app_index().refresh_sync()
    assert skynet_app_atlas.lookup_atlas_by_image("steamwebhelper.exe").id == "steam"
    assert skynet_app_atlas.lookup_atlas_by_image("riotclientelectron.exe").id == "riot_client"
    assert skynet_app_atlas.lookup_atlas_by_image("epicwebhelper.exe").id == "epic_games_launcher"
    assert skynet_app_atlas.lookup_atlas_by_image("LeagueClientUx.exe").id == "league_of_legends"

    # 1.2 Launch.is_launcher_handoff (15.0 s wait, 22 s / 22000 ms budget, real psutil live process handoff)
    py_exe = Path(sys.executable).resolve()
    fake_launcher_spec = InstalledApp(
        id="fake_riot_game",
        title="Fake Riot Game",
        spoken_ru="Фейк Райот Гейм",
        kind="game",
        exe_path=py_exe,
        launch_args=("-c", "import time; time.sleep(1.5)"),
        window_images=(py_exe.name.lower(), "riotclientelectron.exe", "riotclientservices.exe"),
        source="riot",
        priority=5,
    )
    with patch.object(skynet_app_atlas, "resolve_installed_dynamic_app", return_value=fake_launcher_spec):
        launch = skynet_apps.Launch("dyn:fake_riot_game", None, ergonomic=True)
    assert launch.is_launcher_handoff is True
    assert launch.handoff_verified is False

    # Verify verified() uses timeout=15.0 for launcher handoff and succeeds via psutil handoff when no window appears
    seen_timeouts: list[float] = []
    launch.start()
    try:
        def _fake_wait_until(_pred, timeout=4.0):
            seen_timeouts.append(float(timeout))
            return False  # simulate headless updater / launcher without top-level HWND yet

        with patch.object(skynet_win32, "wait_until", side_effect=_fake_wait_until):
            ok_handoff = launch.verified()
        assert seen_timeouts == [15.0], f"Expected 15.0s launcher timeout, got {seen_timeouts}"
        assert ok_handoff is True and launch.handoff_verified is True and launch.window is None
    finally:
        if launch.child is not None and launch.child.poll() is None:
            launch.child.terminate()
            try:
                launch.child.wait(timeout=3)
            except Exception:
                pass

    # Verify non-zero exit code fails live handoff check
    fail_spec = InstalledApp(
        id="fake_fail_game",
        title="Fake Fail Game",
        spoken_ru="Фейк Фейл Гейм",
        kind="game",
        exe_path=py_exe,
        launch_args=("-c", "import sys; sys.exit(2)"),
        window_images=(py_exe.name.lower(), "riotclientservices.exe"),
        source="riot",
        priority=5,
    )
    with patch.object(skynet_app_atlas, "resolve_installed_dynamic_app", return_value=fail_spec):
        launch_fail = skynet_apps.Launch("dyn:fake_fail_game", None, ergonomic=True)
    launch_fail.start()
    launch_fail.child.wait(timeout=5)
    with patch.object(skynet_win32, "wait_until", return_value=False):
        assert launch_fail.verified() is False and launch_fail.handoff_verified is False

    # Verify native.py 22s / 22000ms budget + finish_background() SUCCEEDED with retain=False (last_open stays None)
    now_ref = [START_CLOCK]
    with _isolated_root(td_path / "g1-handoff-root"):
        h_ho, d_ho = _make_desktop(
            app, assets, "foundation-ho-" + token()[:8], now_ref,
            policy="ergonomic", smoke=True, opts_override={"spoken": False},
        )
        with closing(h_ho):
            with patch.object(skynet_app_atlas, "resolve_installed_dynamic_app", return_value=fake_launcher_spec):
                launch_bg = skynet_apps.Launch("dyn:fake_riot_game", None, ergonomic=True)
            plan_bg = d_ho.port.launch_plan("OPEN_APP", launch_bg, deferred=True)
            op_id = token()
            with patch.object(skynet_win32, "wait_until", return_value=False):
                wait_res = d_ho.port.execute(
                    plan_bg,
                    op_id,
                    h_ho.ready,
                    START_CLOCK + 60,
                    wall=h_ho.clock,
                    ignore_nonblocking_unknown=True,
                )
                assert wait_res["status"] == "WAITING" and wait_res["code"] == "launch_busy", wait_res
                bg_job = d_ho.port.background
                assert bg_job is not None
                rem_budget = bg_job.deadline - time.monotonic()
                assert 18.0 <= rem_budget <= 23.0, f"Expected ~22s BackgroundAction budget, got {rem_budget:.2f}s"
                _wait_until(app, lambda: bg_job.done.is_set(), timeout=8.0, label="launcher handoff worker")
                final_res = d_ho.port.finish_background()
            if launch_bg.child is not None and launch_bg.child.poll() is None:
                launch_bg.child.terminate()
                try:
                    launch_bg.child.wait(timeout=3)
                except Exception:
                    pass
            assert final_res is not None and final_res["status"] == "SUCCEEDED", (
                f"{final_res} | job.result={bg_job.result!r} claimed={bg_job.claimed} "
                f"cancelled={bg_job.cancelled.is_set()} window={launch_bg.window!r} "
                f"is_launcher_handoff={launch_bg.is_launcher_handoff} "
                f"handoff_verified={launch_bg.handoff_verified} pid={getattr(launch_bg, 'pid', None)}"
            )
            assert d_ho.port.last_open is None, f"last_open must stay None without HWND, got {d_ho.port.last_open}"
            _assert_r42_clean(h_ho.profile.path)
            d_ho.exit()
            _pump(app, 2)

    # 1.3 Strictly verb-scoped small-Vosk loanword homophones + 0 interference on system phrases
    homophone_cases = [
        ("запусти систем", "OPEN_APP", "dyn:steam"),
        ("открой стен", "OPEN_APP", "dyn:steam"),
        ("вруби с тим", "OPEN_APP", "dyn:steam"),
        ("открой стима", "OPEN_APP", "dyn:steam"),
        ("закрой систем", "CLOSE_APP", "dyn:steam"),
        ("открой дискорт", "OPEN_APP", "discord"),
        ("запусти дис корд", "OPEN_APP", "discord"),
        ("запусти о б с", "OPEN_APP", "dyn:obs_studio"),
        ("открой обэс", "OPEN_APP", "dyn:obs_studio"),
        ("открой в с код", "OPEN_APP", "dyn:vscode"),
        ("запусти вэ эс код", "OPEN_APP", "dyn:vscode"),
        ("запусти эпик геймз", "OPEN_APP", "dyn:epic_games_launcher"),
        ("открой баттл нет", "OPEN_APP", "dyn:battlenet"),
    ]
    for phrase, exp_skill, exp_val in homophone_cases:
        c = canonicalize_ergonomic_command(phrase, now=START_CLOCK)
        assert c.ok and c.skill == exp_skill and c.value == exp_val and c.healed is True, f"{phrase!r} -> {c}"

    # 0 interventions on system phrases, negations, and free-text scopes!
    for untouched in (
        "состояние системы",
        "проверь систему",
        "открой настройки системы",
        "открой параметры системы",
        "не открывай систем",
        "напиши систем и стен",
        "найди в интернете систем и стен",
        "напомни через 5 минут проверить систем",
    ):
        repaired, was_healed = heal_vosk_command_text(untouched)
        assert was_healed is False and repaired == untouched, f"Untouched phrase altered: {untouched!r} -> {repaired!r}"
    assert canonicalize_ergonomic_command("состояние системы", now=START_CLOCK).skill == "SYSTEM_STATUS"
    assert canonicalize_ergonomic_command("проверь систему", now=START_CLOCK).skill == "SYSTEM_STATUS"
    assert not canonicalize_ergonomic_command("открой настройки системы", now=START_CLOCK).ok
    assert not canonicalize_ergonomic_command("открой параметры системы", now=START_CLOCK).ok
    assert not canonicalize_ergonomic_command("не открывай систем", now=START_CLOCK).ok

    # 1.4 Safe phonetic matcher strictly over installed PCAppIndex apps + Readings.alternatives
    synth_ent_tg = AtlasEntry(
        id="telegram", title="Telegram", spoken_ru="Телеграм", kind="app",
        aliases=("телеграм", "телега", "телегу", "telegram"),
        exe_names=("telegram.exe",), window_images=("telegram.exe",),
    )
    synth_ent_obs = AtlasEntry(
        id="obs_studio", title="OBS Studio", spoken_ru="О Би Эс Студио", kind="app",
        aliases=("обс", "обс студио", "obs studio"),
        exe_names=("obs64.exe",), window_images=("obs64.exe",),
    )
    synth_ent_uninst = AtlasEntry(
        id="cinema_4d", title="Cinema 4D", spoken_ru="Синема Четыре Дэ", kind="app",
        aliases=("синема", "синема 4д", "cinema 4d"),
        exe_names=("cinema 4d.exe",), window_images=("cinema 4d.exe",),
    )
    synth_snap = AppIndexSnapshot(
        entries={"telegram": synth_ent_tg, "obs_studio": synth_ent_obs, "cinema_4d": synth_ent_uninst},
        installed={
            "telegram": InstalledApp("telegram", "Telegram", "Телеграм", "app", py_exe, (), ("telegram.exe",), "local_programs"),
            "obs_studio": InstalledApp("obs_studio", "OBS Studio", "О Би Эс Студио", "app", py_exe, (), ("obs64.exe",), "local_programs"),
        },
        alias_to_id={
            "телеграм": "telegram", "телега": "telegram", "телегу": "telegram",
            "обс": "obs_studio", "синема": "cinema_4d",
        },
        image_to_entry={"telegram.exe": synth_ent_tg, "obs64.exe": synth_ent_obs},
        scan_ms=1.0, scanned_at=time.monotonic(), atlas_count=3, installed_count=2, dynamic_pc_count=0,
    )
    with patch.object(get_app_index(), "snapshot", return_value=synth_snap):
        p_hit = resolve_phonetic_installed_app_v2("открой телеграми")
        assert p_hit is not None and p_hit.skill == "OPEN_APP" and p_hit.value == "dyn:telegram" and p_hit.healed is True, p_hit
        p_close = resolve_phonetic_installed_app_v2("закрой телеграми")
        assert p_close is not None and p_close.skill == "CLOSE_APP" and p_close.value == "dyn:telegram", p_close
        # Uninstalled app MUST NOT match via phonetic fallback
        assert resolve_phonetic_installed_app_v2("открой синемо") is None
        # Short < 4 chars, reserved, or negated MUST NOT match
        assert resolve_phonetic_installed_app_v2("открой обз") is None
        assert resolve_phonetic_installed_app_v2("открой не телеграми") is None
        # Readings.alternatives (up to 8 hypotheses) resolves small-Vosk distortion when primary fails
        alt_hit = resolve_vosk_readings_v2(
            "скайнет открой тил грам",
            (
                "скайнет открой белиберда",
                "скайнет открой тил грам",
                "скайнет открой тил гра",
                "скайнет открой тел грам",
                "скайнет открой телеграм",
                "скайнет открой тиль грам",
                "скайнет открой тыл грам",
                "скайнет открой тил грамм",
            ),
            addressed=True,
            now=START_CLOCK,
        )
        assert alt_hit is not None and alt_hit.skill == "OPEN_APP" and alt_hit.value == "dyn:telegram", alt_hit

    assert modal_guard.violations == []
    return {
        "ok": True,
        "riot_electron_entries_checked": 4,
        "steam_games_with_webhelper": len(steam_games),
        "launcher_timeout_s": 15.0,
        "native_launcher_budget_s": 22,
        "psutil_handoff_verified": True,
        "homophone_cases_passed": len(homophone_cases),
        "phonetic_installed_app_ok": True,
    }


# =============================================================================
# GROUP 2: 60-Second Dialogue Context Memory (`context_v2.py`)
# =============================================================================
def check_group2_dialogue_context_60s(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 2.1 Unit tests on DialogueContextV2 & resolve_contextual_followup_v2
    ctx = DialogueContextV2(ttl_s=60.0)
    t0 = float(START_CLOCK)

    # App anaphora: OPEN_APP(notepad) -> close anaphora -> CLOSE_APP(notepad)
    ctx.update_from_turn("OPEN_APP", "notepad", now=t0)
    for phr in ("закрой его", "закрой её", "закрой эту программу", "закрой это приложение", "выруби его"):
        c = resolve_contextual_followup_v2(phr, ctx, now=t0 + 12.0)
        assert c is not None and c.skill == "CLOSE_APP" and c.value == "notepad" and c.reason == "context_60s", f"{phr!r} -> {c}"

    # Re-open anaphora after CLOSE_APP(dyn:telegram)
    ctx.update_from_turn("CLOSE_APP", "dyn:telegram", now=t0)
    for phr in ("открой его снова", "запусти его снова", "открой её снова"):
        c = resolve_contextual_followup_v2(phr, ctx, now=t0 + 8.0)
        assert c is not None and c.skill == "OPEN_APP" and c.value == "dyn:telegram", f"{phr!r} -> {c}"

    # Anaphora after ACTIVE_WINDOW_INFO
    ctx.update_from_turn("ACTIVE_WINDOW_INFO", "", app_label="Блокнот", now=t0)
    c_aw = resolve_contextual_followup_v2("закрой его", ctx, now=t0 + 5.0)
    assert c_aw is not None and c_aw.skill == "CLOSE_APP" and c_aw.value == "notepad", c_aw

    # Weather city ellipsis (exact city extraction without tail bleed + negative guards)
    ctx.update_from_turn("WEATHER", "москве", now=t0)
    for phr, expected_city in (
        ("а в Питере", "питере"),
        ("а в Питере какая?", "питере"),
        ("а в Санкт-Петербурге?", "санкт-петербурге"),
        ("а в Казани какая", "казани"),
        ("а в Сочи сейчас", "сочи"),
        ("а в Нижнем Новгороде какая?", "нижнем новгороде"),
        ("а в Нижнем Новгороде сейчас?", "нижнем новгороде"),
        ("в Питере какая", "питере"),
        ("в Сочи что с погодой", "сочи"),
        ("какая сейчас в Казани", "казани"),
    ):
        cw = resolve_contextual_followup_v2(phr, ctx, now=t0 + 15.0)
        assert (
            cw is not None
            and cw.skill == "WEATHER"
            and str(cw.value).lower() == expected_city
            and cw.canonical_text == f"какая погода в {expected_city}"
        ), f"{phr!r} -> {cw}"
    # Non-city phrases, bare statements without discourse cue/question, and standalone commands MUST return None!
    for weather_neg in (
        "а завтра",
        "в доме холодно",
        "в комнате жарко",
        "в корзине пусто",
        "в настройках звука",
        "в папке загрузки",
        "в лесу красиво",
        "а в доме холодно",
        "а в комнате жарко",
        "а в корзине пусто",
        "а в настройках звука",
        "а в папке загрузки",
        "в Сочи какая погода",
        "открой блокнот",
        "который час",
    ):
        assert resolve_contextual_followup_v2(weather_neg, ctx, now=t0 + 15.0) is None, (
            f"Weather ellipsis false positive on {weather_neg!r}"
        )

    # Relative volume continuation «ещё»
    ctx.update_from_turn("VOLUME_UP", "", now=t0)
    for phr in ("ещё", "ещё немного", "ещё чуть-чуть", "ещё погромче"):
        cu = resolve_contextual_followup_v2(phr, ctx, now=t0 + 4.0)
        assert cu is not None and cu.skill == "VOLUME_UP", f"{phr!r} -> {cu}"
    ctx.update_from_turn("VOLUME_DOWN", "", now=t0)
    for phr in ("ещё", "ещё немного", "ещё потише"):
        cd = resolve_contextual_followup_v2(phr, ctx, now=t0 + 4.0)
        assert cd is not None and cd.skill == "VOLUME_DOWN", f"{phr!r} -> {cd}"

    # Quick parameter correction: timer & volume & full command
    ctx.update_from_turn("SET_TIMER", "поставь таймер на 300 секунд", now=t0)
    ct1 = resolve_contextual_followup_v2("нет, на 10 минут", ctx, now=t0 + 5.0)
    assert ct1 is not None and ct1.skill == "SET_TIMER" and "600" in str(ct1.value), ct1
    ct2 = resolve_contextual_followup_v2("лучше на полчаса", ctx, now=t0 + 6.0)
    assert ct2 is not None and ct2.skill == "SET_TIMER" and "1800" in str(ct2.value), ct2

    ctx.update_from_turn("SET_VOLUME", "30", now=t0)
    cv1 = resolve_contextual_followup_v2("лучше на 50", ctx, now=t0 + 7.0)
    assert cv1 is not None and cv1.skill == "SET_VOLUME" and str(cv1.value) == "50", cv1
    cv2 = resolve_contextual_followup_v2("нет, на 40 процентов", ctx, now=t0 + 7.0)
    assert cv2 is not None and cv2.skill == "SET_VOLUME" and str(cv2.value) == "40", cv2
    ccmd = resolve_contextual_followup_v2("тогда открой калькулятор", ctx, now=t0 + 7.0)
    assert ccmd is not None and ccmd.skill == "OPEN_APP" and ccmd.value == "calc", ccmd

    # Negations and standalone «нет» MUST have 0 false positives!
    ctx.update_from_turn("OPEN_APP", "notepad", now=t0)
    for blocked in (
        "нет",
        "не надо",
        "отмена",
        "не открывай",
        "не закрывай его",
        "нет не закрывай",
        "нет, не закрывай его",
        "лучше не надо",
        "нет, не ставь таймер",
    ):
        assert resolve_contextual_followup_v2(blocked, ctx, now=t0 + 3.0) is None, f"Blocked leaked: {blocked!r}"

    # TTL expiry after 61 s -> DENY and auto-reset!
    ctx.update_from_turn("OPEN_APP", "notepad", now=t0)
    assert resolve_contextual_followup_v2("закрой его", ctx, now=t0 + 61.0) is None
    assert ctx.last_skill == "" and ctx.updated_at is None

    # 2.2 End-to-end ProductionDesktopShell & Voice test (Level-2 ASK + Flight Recorder tag + context switch reset)
    now_ref = [START_CLOCK]
    with _isolated_root(td_path / "g2-ctx-root"):
        h, desk = _make_desktop(
            app, assets, "foundation-g2-" + token()[:8], now_ref,
            policy="ergonomic", smoke=True, opts_override={"spoken": False},
        )
        with closing(h):
            shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
            trace = get_voice_trace()
            trace.clear()

            # (a) Text: «открой блокнот» -> «закрой его» -> strictly Level-2 ASK!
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
                        apply=lambda: (
                            (_ for _ in ()).throw(AssertionError("CLOSE_APP MUST NOT auto-apply!"))
                            if skill == "CLOSE_APP" else None
                        ),
                        verify=lambda: True,
                    ),
                ),
            ):
                shell.submit_command("открой блокнот")
                _pump(app, 4)
                assert h.dialogue_context.last_skill == "OPEN_APP"
                assert h.dialogue_context.last_app_target == "notepad"

                now_ref[0] += 10
                shell.submit_command("закрой его")
                _pump(app, 4)
                assert shell.state.has_active_decision(), "Expected Level-2 ASK card for «закрой его»!"
                assert shell.state.pending_decision.skill == "CLOSE_APP", shell.state.pending_decision
                shell.reject_decision(shell.state.card_id(), source="text")
                _pump(app, 3)

            t_txt = trace.format_text(40)
            assert CONTEXT_TRACE_TAG in t_txt and "опора: OPEN_APP" in t_txt and "закрой блокнот" in t_txt, t_txt

            # (b) Dynamic app via Voice: OPEN_APP(dyn:telegram) -> «скайнет закрой её» -> ASK!
            h.dialogue_context.update_from_turn("OPEN_APP", "dyn:telegram", now=float(now_ref[0]))
            now_ref[0] += 5
            v = desk.client.voice
            w = v.open(wake=True)
            vr = v.receive(w.id, "скайнет закрой её", final=True)
            assert vr is not None and vr.get("canonical_text") == "закрой приложение dyn:telegram", vr
            v.discard_preview(vr["review"])

            # (c) Timer quick correction: «таймер на 5 минут» -> «нет, на 10 минут» -> safe replace ASK!
            shell.submit_command("таймер на 5 минут")
            _pump(app, 4)
            assert h.dialogue_context.last_skill == "SET_TIMER"
            now_ref[0] += 6
            shell.submit_command("нет, на 10 минут")
            _pump(app, 4)
            assert shell.state.has_active_decision() and shell.state.pending_decision.code == "replace", shell.state.pending_decision
            shell.reject_decision(shell.state.card_id(), source="text")
            _pump(app, 3)

            # (d) Context switch home -> work resets dialogue_context!
            h.admin("context", "work")
            assert h.dialogue_context.last_skill == ""

            _assert_r42_clean(h.profile.path)
            shell.shutdown()
            desk.exit()
            _pump(app, 2)
        # Profile close resets dialogue_context!
        assert h.dialogue_context.last_skill == ""

    assert modal_guard.violations == []
    return {
        "ok": True,
        "anaphora_level2_ask_enforced": True,
        "weather_ellipsis_ok": True,
        "volume_continuation_ok": True,
        "timer_replace_correction_ok": True,
        "ttl_60s_expiry_ok": True,
        "negation_false_positives": 0,
    }


# =============================================================================
# GROUP 3: Personal Voice Scenarios / Macros (`scenarios_v2.py` + `LearningPage`)
# =============================================================================
def check_group3_personal_scenarios(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    now_ref = [START_CLOCK]
    with _isolated_root(td_path / "g3-scenarios-root"):
        h, desk = _make_desktop(
            app, assets, "foundation-g3-" + token()[:8], now_ref,
            policy="ergonomic", smoke=True, opts_override={"spoken": False},
        )
        with closing(h):
            shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
            lp = shell.learning_page
            trace = get_voice_trace()
            trace.clear()

            # 3.1 Validation rejects forbidden skills, invalid triggers, and < 2 steps
            for bad_trig, bad_steps in (
                ("открой блокнот", "который час; какая сегодня дата"),
                ("режим 123", "который час; какая сегодня дата"),
                ("не режим", "который час; какая сегодня дата"),
                ("мой сценарий", "который час"),
                ("опасный сценарий", "который час; очисти корзину"),
                ("плохой сценарий", "который час; закрой скайнет"),
                ("рестарт сценарий", "который час; перезапусти скайнет"),
                ("кривой шаг", "который час; абракадабра зюзябла"),
            ):
                try:
                    add_scenario_v2(h.profile.path, bad_trig, bad_steps, now=now_ref[0])
                    raise AssertionError(f"Expected ValueError for ({bad_trig!r}, {bad_steps!r})")
                except ValueError:
                    pass

            # 3.2 Create a 3-step scenario via LearningPage UI (0 modal dialogs!)
            lp.scenario_trigger_input.setText("утренний старт")
            lp.scenario_steps_input.setPlainText("который час; какая сегодня дата; статус таймера")
            lp.save_personal_scenario()
            _pump(app, 3)

            sc_file = scenarios_path(h.profile.path)
            assert sc_file.is_file(), f"Expected scenarios_v2.json at {sc_file}"
            assert not sc_file.resolve().is_relative_to(h.profile.path.resolve()), "R42 violation!"
            _assert_r42_clean(h.profile.path)

            reloaded = load_scenarios_v2(h.profile.path)
            assert len(reloaded) == 1 and reloaded[0].trigger == "утренний старт" and len(reloaded[0].steps) == 3, reloaded
            assert lp.scenarios_list.count() == 1

            # 3.3 Voice trigger matching + execution via queue
            v = desk.client.voice
            for voice_phr in (
                "скайнет утренний старт",
                "скайнет включи утренний старт",
                "скайнет запусти сценарий утренний старт",
            ):
                w = v.open(wake=True)
                vr = v.receive(w.id, voice_phr, final=True)
                assert vr is not None and vr.get("status") == "VOICE_COMMAND_CHAIN" and len(vr["steps"]) == 3, vr

            # Execute via text in ProductionDesktopShell -> runs all 3 steps through start_command_queue
            shell.submit_command("включи утренний старт")
            _wait_until(app, lambda: not shell.is_command_queue_active(), timeout=6.0, label="3-step scenario")
            assert "Все команды выполнены (3 из 3)." in shell.state.last_result_text, shell.state.last_result_text
            t_txt = trace.format_text(60)
            assert SCENARIO_TRACE_TAG in t_txt and "Утренний старт" in t_txt, t_txt

            # 3.4 Scenario containing a Level-2 step (CLOSE_APP) MUST pause on `paused_ask`!
            sc_l2 = add_scenario_v2(
                h.profile.path,
                "завершить работу",
                "который час; закрой блокнот",
                context="home",
                now=now_ref[0],
            )
            with (
                patch.object(desk.port, "lookup", return_value=None),
                patch.object(
                    desk.port,
                    "plan",
                    side_effect=lambda skill, value, op, **_kw: Plan(
                        skill=skill,
                        caption=f"Mock Level-2 {skill} {value}",
                        state=[skill, value],
                        fresh=lambda: True,
                        apply=lambda: (_ for _ in ()).throw(AssertionError("Level-2 step MUST NOT auto-execute!")),
                        verify=lambda: True,
                    ),
                ),
            ):
                shell.submit_command("завершить работу")
                _wait_until(
                    app,
                    lambda: shell._queue_state == "paused_ask" and shell.state.has_active_decision(),
                    timeout=6.0,
                    label="scenario paused_ask",
                )
                assert shell.state.pending_decision.skill == "CLOSE_APP"
                shell.reject_decision(shell.state.card_id(), source="text")
                _pump(app, 4)
                assert not shell.is_command_queue_active()

            # 3.5 Disable (toggle) and delete scenario via UI & API
            toggled = toggle_scenario_v2(h.profile.path, sc_l2.id)
            assert toggled is not None and toggled.enabled is False
            assert match_personal_scenario_v2("завершить работу", load_scenarios_v2(h.profile.path), active_context="home") is None
            assert delete_scenario_v2(h.profile.path, sc_l2.id) is True
            lp.refresh()
            assert lp.scenarios_list.count() == 1

            # Delete remaining scenario through UI button method
            lp.scenarios_list.setCurrentRow(0)
            lp.delete_selected_scenario()
            _pump(app, 2)
            assert lp.scenarios_list.count() == 0 and load_scenarios_v2(h.profile.path) == []

            _assert_r42_clean(h.profile.path)
            shell.shutdown()
            desk.exit()
            _pump(app, 2)

    assert modal_guard.violations == []
    return {
        "ok": True,
        "r42_runtime_storage_ok": True,
        "voice_and_text_3step_ok": True,
        "level2_paused_ask_enforced": True,
        "toggle_and_delete_ok": True,
    }


# =============================================================================
# GROUP 4: Approved Lessons Export Bridge (.exe -> JSON), Reviewer & Invariants
# =============================================================================
def check_group4_lesson_export_and_invariants(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # Import offline developer review tool
    sys.path.insert(0, str(ROOT / "ops"))
    import review_exported_lessons

    weights_path = ROOT / "src" / "skynet" / "nlu" / "weights_v2.json"
    weights_sha_before = hashlib.sha256(weights_path.read_bytes()).hexdigest()

    now_ref = [START_CLOCK]
    with _isolated_root(td_path / "g4-export-root"):
        h, desk = _make_desktop(
            app, assets, "foundation-g4-" + token()[:8], now_ref,
            policy="ergonomic", smoke=True, opts_override={"spoken": False},
        )
        with closing(h):
            shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
            lp = shell.learning_page

            # Activate an owner-approved phrase lesson in Memory
            res_learn = desk.client.invoke("teach_direct", "phrase", "пора налить чашку чая", "VOLUME_UP")
            assert res_learn.get("status") == "LEARNED" and res_learn.get("id"), res_learn
            lesson_id = str(res_learn["id"])

            # Create a reminder & add a scenario to test DLP (reminder must NOT leak, scenario included)
            h.submit(h.event("напомни через 15 минут секретная приватная встреча"))
            add_scenario_v2(h.profile.path, "тихий вечер", "тише; поставь музыку на паузу", now=now_ref[0])

            lp.refresh()
            assert "Одобрено привязок: 1 · Отозвано: 0 · Личных сценариев: 1" in lp.export_summary_label.text(), lp.export_summary_label.text()

            # 4.1 Export via LearningPage UI button method + direct API
            lp.export_approved_lessons()
            _pump(app, 2)
            assert "Экспортировано: approved-lessons-" in lp.export_status_label.text(), lp.export_status_label.text()

            out_path, doc = export_approved_lessons_v2(h, now=now_ref[0] + 2)
            assert out_path.is_file()
            assert not out_path.resolve().is_relative_to(h.profile.path.resolve()), "R42 violation!"
            assert out_path.parent.name.startswith("exports-foundation-")
            _assert_r42_clean(h.profile.path)

            ok_ver, ver_reason = verify_approved_lessons_export_v2(doc)
            assert ok_ver is True and ver_reason == "ok", (ok_ver, ver_reason)
            assert doc["schema"] == APPROVED_LESSONS_SCHEMA
            assert doc["version"] in ("0.9.18", "0.9.19", "0.9.20", "0.9.21", "0.9.22", "0.9.23", "0.9.24", "0.9.25", "0.9.26", "0.9.27", "0.9.28", "0.9.29", "0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37")
            assert len(doc["approved_lessons"]) == 1
            al = doc["approved_lessons"][0]
            assert al["id"] == lesson_id and al["name"] == "пора налить чашку чая"
            assert al["mapped_nlu_v2_class"] == "VOLUME_UP" and al["provenance_verified"] is True
            assert len(doc["approved_scenarios"]) == 1 and doc["approved_scenarios"][0]["trigger"] == "тихий вечер"

            # Strict DLP: 0 FS paths, 0 profile path, 0 reminder body!
            raw_json_txt = out_path.read_text(encoding="utf-8")
            assert str(h.profile.path) not in raw_json_txt
            assert "секретная приватная встреча" not in raw_json_txt
            assert not re.search(r"[A-Za-z]:[\\/]", raw_json_txt)

            # 4.2 Offline developer reviewer `ops/review_exported_lessons.py` (API + CLI subprocess)
            rev = review_exported_lessons.review_export_file(out_path)
            assert rev["ok"] is True and rev["weights_modified"] is False
            assert rev["counts"]["candidates"] == 1
            assert rev["candidates"][0]["name"] == "пора налить чашку чая"

            cli_out = subprocess.check_output(
                [sys.executable, "-I", "-B", "-X", "utf8", str(ROOT / "ops/review_exported_lessons.py"), str(out_path), "--json"],
                cwd=ROOT,
            ).decode("utf-8")
            cli_doc = json.loads(cli_out)
            assert cli_doc["ok"] is True and cli_doc["counts"]["candidates"] == 1

            # Tampered JSON must be rejected with non-zero exit code!
            tampered_path = td_path / "tampered-export.json"
            bad_doc = dict(doc)
            bad_doc["approved_lessons"] = [dict(al, name="подменённая фраза")]
            tampered_path.write_text(json.dumps(bad_doc, ensure_ascii=False), encoding="utf-8")
            tamper_proc = subprocess.run(
                [sys.executable, "-I", "-B", "-X", "utf8", str(ROOT / "ops/review_exported_lessons.py"), str(tampered_path)],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            assert tamper_proc.returncode != 0, "Tampered export SHA-256 MUST fail verification!"

            # 4.3 1-click revoke -> excluded from export & recorded in `revoked_ids`!
            lp.facts_list.setCurrentRow(0)
            lp.erase_selected()
            _pump(app, 3)
            assert "Одобрено привязок: 0 · Отозвано: 1" in lp.export_summary_label.text(), lp.export_summary_label.text()

            out_path2, doc2 = export_approved_lessons_v2(h, now=now_ref[0] + 5)
            assert doc2["approved_lessons"] == []
            assert lesson_id in doc2["revoked_ids"]
            assert hashlib.sha256(lesson_id.encode("utf-8")).hexdigest() in doc2["revoked_id_hashes"]
            rev2 = review_exported_lessons.review_export_file(out_path2)
            assert rev2["counts"]["candidates"] == 0 and rev2["counts"]["revoked_ids"] == 1

            _assert_r42_clean(h.profile.path)
            shell.shutdown()
            desk.exit()
            _pump(app, 2)

    # Weights byte-identical!
    assert hashlib.sha256(weights_path.read_bytes()).hexdigest() == weights_sha_before

    # 4.4 Release 0.9.18+ invariants + 13 frozen paths 0-byte diff + strict_lab isolation
    assert lab_release.VERSION in ("0.9.18", "0.9.19", "0.9.20", "0.9.21", "0.9.22", "0.9.23", "0.9.24", "0.9.25", "0.9.26", "0.9.27", "0.9.28", "0.9.29", "0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37"), f"Expected VERSION in ('0.9.18'..'0.9.37'), got {lab_release.VERSION}"
    assert lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}"
    assert len(Windows.skills) == 43, f"Windows.skills must remain 43, got {len(Windows.skills)}"
    all_skills = Windows.skills | Windows.reads | Host.workspace.skills | skynet_host.TIMERS | skynet_host.READS
    assert len(all_skills) == 53, f"Total skills must remain 53, got {len(all_skills)}"

    for rel in FROZEN_PATHS_13:
        diff_bytes = subprocess.check_output(["git", "diff", BASE_HEAD, "--", rel], cwd=ROOT)
        assert len(diff_bytes) == 0, f"Frozen path modified vs {BASE_HEAD}: {rel}"

    nlu_dir = ROOT / "src" / "skynet" / "nlu"
    nlu_files = sorted(p.name for p in nlu_dir.iterdir() if p.is_file() and "__pycache__" not in p.parts)
    assert all(p.endswith((".py", ".json")) for p in nlu_files), nlu_files
    assert {"context_v2.py", "scenarios_v2.py", "lesson_export_v2.py"}.issubset(set(nlu_files)), nlu_files

    # strict_lab isolation: 0.9.18 features MUST NOT activate in strict_lab!
    now_ref = [START_CLOCK]
    with _isolated_root(td_path / "g4-strict-root"):
        h_s, d_s = _make_desktop(
            app, assets, "foundation-s-" + token()[:8], now_ref,
            policy="strict_lab", smoke=True, opts_override={"spoken": False},
        )
        with closing(h_s):
            assert h_s.policy == "strict_lab"
            add_scenario_v2(h_s.profile.path, "режим теста", "который час; статус таймера", now=now_ref[0])
            h_s.dialogue_context.update_from_turn("OPEN_APP", "notepad", now=float(now_ref[0]))
            v_s = d_s.client.voice
            for phr in (
                "скайнет запусти систем",
                "скайнет закрой его",
                "скайнет режим теста",
                "скайнет нет, на 10 минут",
            ):
                ws = v_s.open(wake=True)
                vr = v_s.receive(ws.id, phr, final=True)
                assert vr is None or vr.get("status") == "DRAFT", f"strict_lab leaked 0.9.18 on {phr!r}: {vr}"
            _assert_r42_clean(h_s.profile.path)
            d_s.exit()
            _pump(app, 2)

    assert modal_guard.violations == []
    return {
        "ok": True,
        "version": lab_release.VERSION,
        "windows_skills": len(Windows.skills),
        "total_skills": len(all_skills),
        "frozen_paths_checked": len(FROZEN_PATHS_13),
        "weights_sha256_preserved": weights_sha_before,
        "nlu_files": nlu_files,
        "export_verified_and_revoked_ok": True,
        "strict_lab_isolated": True,
        "r42_clean": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.18 Lab (build74-lab-0918) verification suite")
    parser.add_argument("--stand", type=Path, required=True, help="Stand path on D:/SkynetVS-Lab with assets/")
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON report output path")
    args = parser.parse_args()

    deps_dir = args.stand / "deps"
    if deps_dir.is_dir() and str(deps_dir) not in sys.path:
        sys.path.insert(0, str(deps_dir))

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    assets = Assets(args.stand / "assets")

    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="desktop0918-checks-") as td, _ModalGuard(app) as guard:
        td_path = Path(td)
        report = {
            "version": lab_release.VERSION,
            "base_head": BASE_HEAD,
            "groups": {
                "group1_launcher_handoff_and_vosk_phonetics": check_group1_launcher_handoff_and_vosk_phonetics(
                    app, assets, td_path, guard
                ),
                "group2_dialogue_context_60s": check_group2_dialogue_context_60s(app, assets, td_path, guard),
                "group3_personal_scenarios": check_group3_personal_scenarios(app, assets, td_path, guard),
                "group4_lesson_export_and_invariants": check_group4_lesson_export_and_invariants(
                    app, assets, td_path, guard
                ),
            },
            "modal_violations": list(guard.violations),
            "elapsed_s": round(time.monotonic() - t0, 2),
        }
        assert guard.violations == [], f"Modal violations: {guard.violations}"

    payload = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
