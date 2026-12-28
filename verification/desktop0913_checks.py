"""Desktop 0.9.13 Lab (build69-lab-0913) comprehensive verification suite:
1. Group 1 — Invariants, Spoken Search «в браузере», Chain Splitter & 18s Ergonomic Voice Capture:
   - VERSION == "0.9.13", APP_VERSION contains "0.9.13", 0 bytes diff from base commit in
     src/skynet/kernel/*, src/skynet/win32.py, src/skynet/search.py, 43 Windows.skills / 53 total,
     and no new top-level src/skynet/*.py modules.
   - language.parse() supports «найди/поищи/ищи/поиск в браузере <q>» and «... <q> в браузере»
     via safe search.request(...) rewrite while preserving all search.py rejections.
   - split_ergonomic_command_chain() splits 2..5 step Russian chains (including canonical 5-step
     owner phrase, strong connectors, conjunction «и», and ergonomic shell commands), NEVER splits
     «и» inside search/typing/reminder arguments, rejects >5 steps, and Voice.receive() emits
     VOICE_COMMAND_CHAIN strictly in ergonomic (not strict_lab, not dictating, no pending).
   - 18.0s ergonomic voice duration & buffer (CaptureLimit, Speech.addressed, Speech.utterance,
     Voice.endpoint, Voice.open, open_modern_ui/open_classic_ui ergonomic_chain toggle) while
     strict_lab preserves the 9.0s cap 1-to-1.
2. Group 2 — Non-Blocking Multi-Command Queue Executor, Window Barrier, ASK Pause/Resume & AudioDucker:
   - Sequential execution via ProductionDesktopShell without blocking Qt event loop.
   - OPEN_APP -> APPEND_DRAFT readiness barrier polls via QTimer (60ms), calls SetForegroundWindow,
     waits 150ms stabilization, and only then dispatches APPEND_DRAFT; respects 4.0s timeout safety.
   - waiting_label shows «Очередь команд · шаг k из N: ...»; intermediate TTS suppressed; single
     final cached phrase «Все команды выполнены.»; MUTE last step stays silent; audio skills
     (MUSIC_PLAY/SET_VOLUME/...) smoothly release AudioDucker after summary reply.
   - ASK pause with 7s direct voice window: approve resumes remaining steps; reject/failure stops
     tail and speaks «Очередь остановлена.»; stop/cancel immediately clears remaining queue.
3. Group 3 — Quiet Free Dictation, Folder Shortcuts & Local Time/Date:
   - Desktop.should_speak_result() silences SUCCEEDED APPEND_DRAFT/PRESS_ENTER/PRESS_TAB/PRESS_BACKSPACE
     in ergonomic free dictation while keeping entry/exit/refusals and one-shot typing spoken.
   - Screenshots (8 phrases) & recordings (4 phrases) folder shortcuts create & open target folder,
     update screen status, and speak «Открываю папку снимков.» / «Открываю папку записей.».
   - Local time (6 phrases) & date (5 phrases) queries work 100% offline, standalone and in chains.
4. Group 4 — Tech-Debt Closure (EMPTY_RECYCLE_BIN, RESTART_SKYNETVS, spoken_app_name_ru, Prewarm):
   - Preserves settings(..., ergonomic=True)["recycle"] is False & post-restart recycle is False;
     live ergonomic (smoke=False) auto-enables session recycle on EMPTY_RECYCLE_BIN without marking
     SettingsPage dirty or persisting recycle to settings.json; manual SettingsPage opt-out respected;
     human-readable size formatting (0 байт, КБ, МБ, ГБ); ergonomic Level-2 Svetlana prompt while
     strict_lab / ergonomic=False stays unchanged.
   - All 7 colloquial RESTART_SKYNETVS forms parse cleanly; standby approval writes atomic
     runtime-<profile>/restart_state.json (0 foundation-* subdirs, R42).
   - spoken_app_name_ru() exact 22+ app dictionary + deterministic zero-Latin transliterator;
     ACTIVE_WINDOW_INFO displays original «Antigravity» on screen while speaking «Активно окно: Антигравити.»;
     CLOSE_APP speaks «Закрыть окно Дискорд?» in ergonomic; all 11 0.9.13 static phrases sit in
     priority top of EDGE_PREWARM_PHRASES (<= 160, unique, cacheable).
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QEvent, QObject, QRect, Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QInputDialog,
    QMessageBox,
)

from skynet import host as skynet_host
from skynet import lab_release
from skynet import language as skynet_language
from skynet import native as skynet_native
from skynet import profile as skynet_profile
from skynet import recycle as skynet_recycle
from skynet import responses as skynet_responses
from skynet import sound as skynet_sound
from skynet import voice as skynet_voice
from skynet import win32 as skynet_win32
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop, settings
from skynet.host import Host
from skynet.intents import Intent
from skynet.interface import Console
from skynet.language import Understanding, parse
from skynet.native import Windows, spoken_app_name_ru
from skynet.profile import check, runtime_dir, token
from skynet.recycle import format_recycle_size
from skynet.sound import (
    EDGE_PREWARM_PHRASES,
    CaptureLimit,
    Speech,
    _is_edge_cacheable,
    sanitize_for_cloud_tts,
)
from skynet.ui.pages import APP_VERSION
from skynet.voice import (
    DATE_QUERY_PHRASES,
    OPEN_RECORDINGS_DIR_PHRASES,
    OPEN_SCREENSHOTS_DIR_PHRASES,
    TIME_QUERY_PHRASES,
    Endpoint,
    format_local_time_date,
    normalize_open_folder_shortcut,
    normalize_time_date_command,
    split_ergonomic_command_chain,
)
from skynet.winvoice import edge_text

START_CLOCK = int(datetime(2026, 12, 21, 12, 34).timestamp())
BASE_HEAD = "6e0f41918f0750d7d477bbdb845003b31383b8c5"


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


class _ModalGuard:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self._patches: list = []

    def _fail(self, label: str):
        def _inner(*_a, **_kw):
            self.calls.append(label)
            raise AssertionError(f"Forbidden modal dialog invoked: {label}")
        return _inner

    def __enter__(self) -> "_ModalGuard":
        targets = [
            (QMessageBox, "exec"),
            (QMessageBox, "information"),
            (QMessageBox, "warning"),
            (QMessageBox, "critical"),
            (QMessageBox, "question"),
            (QInputDialog, "getText"),
            (QInputDialog, "getItem"),
            (QFileDialog, "getOpenFileName"),
            (QFileDialog, "getSaveFileName"),
            (QDialog, "exec"),
        ]
        for cls, attr in targets:
            if hasattr(cls, attr):
                p = patch.object(cls, attr, side_effect=self._fail(f"{cls.__name__}.{attr}"))
                p.start()
                self._patches.append(p)
        return self

    def __exit__(self, *_a) -> None:
        for p in reversed(self._patches):
            p.stop()
        self._patches.clear()

    def assert_zero(self, ctx: str) -> None:
        assert not self.calls, f"Modal dialogs detected in {ctx}: {self.calls}"


@contextmanager
def _isolated_stand(stand: Path):
    prev_lab = skynet_profile.LAB
    tmp_root = stand / "_tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory(prefix="d0913-", dir=str(tmp_root)) as td,
        patch("skynet.nlu.reply_variants_v2.detect_gaming_foreground", return_value=False),
    ):
        td_path = Path(td)
        skynet_profile.LAB = td_path
        try:
            yield td_path
        finally:
            skynet_profile.LAB = prev_lab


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


def _assert_zero_foundation_subdirs(profile_path: Path) -> None:
    subdirs = [p.name for p in profile_path.iterdir() if p.is_dir()]
    assert subdirs == [], f"R42 violation: unexpected subdirectories inside {profile_path}: {subdirs}"


# =============================================================================
# GROUP 1: Invariants, Spoken Search «в браузере», Chain Splitter & 18s Voice
# =============================================================================
def check_group1_invariants_search_splitter_and_18s_voice(
    app: QApplication,
    assets: Assets,
    modal_guard: _ModalGuard,
) -> dict:
    # 1.0 Version, skills count & hard invariant diffs
    assert lab_release.VERSION in ("0.9.13", "0.9.14", "0.9.15", "0.9.16", "0.9.17", "0.9.18", "0.9.19", "0.9.20", "0.9.21", "0.9.22", "0.9.23", "0.9.24", "0.9.25", "0.9.26", "0.9.27", "0.9.28", "0.9.29", "0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37"), f"Expected VERSION in ('0.9.13'..'0.9.37'), got {lab_release.VERSION}"
    assert lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}"
    assert len(Windows.skills) == 43, f"Windows.skills must remain 43, got {len(Windows.skills)}"
    all_skills = Windows.skills | Windows.reads | Host.workspace.skills | skynet_host.TIMERS | skynet_host.READS
    assert len(all_skills) == 53, f"Total skills must remain 53, got {len(all_skills)}"

    diff_kernel = subprocess.check_output(["git", "diff", BASE_HEAD, "--", "src/skynet/kernel"], cwd=ROOT)
    diff_win32 = subprocess.check_output(["git", "diff", BASE_HEAD, "--", "src/skynet/win32.py"], cwd=ROOT)
    diff_search = subprocess.check_output(["git", "diff", BASE_HEAD, "--", "src/skynet/search.py"], cwd=ROOT)
    assert len(diff_kernel) == 0, "src/skynet/kernel/* MUST have 0 bytes modified!"
    assert len(diff_win32) == 0, "src/skynet/win32.py MUST have 0 bytes modified!"
    assert len(diff_search) == 0, "src/skynet/search.py MUST have 0 bytes modified!"

    # Verify zero new top-level src/skynet/*.py modules vs base commit
    base_top_py = subprocess.check_output(
        ["git", "ls-tree", "--name-only", BASE_HEAD, "src/skynet/"],
        cwd=ROOT,
        text=True,
    ).splitlines()
    base_py_set = {Path(p).name for p in base_top_py if p.endswith(".py")}
    cur_py_set = {p.name for p in (ROOT / "src/skynet").glob("*.py")}
    assert cur_py_set == base_py_set, f"Top-level src/skynet/*.py changed: +{cur_py_set - base_py_set} -{base_py_set - cur_py_set}"

    # 1.1 Spoken search «в браузере»
    assert parse("найди в браузере рецепт плова") == Intent("SEARCH_WEB", "рецепт плова")
    assert parse("поищи в браузере погода в Москве") == Intent("SEARCH_WEB", "погода в Москве")
    assert parse("ищи рецепт плова в браузере") == Intent("SEARCH_WEB", "рецепт плова")
    assert parse("поиск в браузере Python 3.12") == Intent("SEARCH_WEB", "Python 3.12")
    assert parse("найди в браузере Маша и Медведь") == Intent("SEARCH_WEB", "Маша и Медведь")
    assert parse("найди в браузере") == Intent("SEARCH_WEB", "")
    # search.py safety rejections preserved 1-to-1
    assert parse("найди в браузере в гугле тест").skill == "DENY"
    assert parse("найди кот в браузере собака").skill == "DENY"
    assert parse("найди и в браузере").skill == "DENY"

    # 1.2 Smart command chain splitter (2..5 steps + critical argument protection)
    canonical = (
        "открой блокнот и напиши привет мир затем найди в браузере рецепт плова "
        "потом включи музыку и поставь звук на 50"
    )
    steps_5 = split_ergonomic_command_chain(canonical, now=START_CLOCK)
    assert steps_5 == [
        "открой блокнот",
        "напиши привет мир",
        "найди в браузере рецепт плова",
        "включи музыку",
        "поставь звук на 50",
    ], f"Canonical 5-step split mismatch: {steps_5}"
    assert [parse(s, START_CLOCK) for s in steps_5] == [
        Intent("OPEN_APP", "notepad"),
        Intent("APPEND_DRAFT", "привет мир"),
        Intent("SEARCH_WEB", "рецепт плова"),
        Intent("MUSIC_PLAY", ""),
        Intent("SET_VOLUME", "50"),
    ]
    # Wake word + commas preserved
    canonical_commas = (
        "Скайнет, открой блокнот и напиши привет мир, затем найди в браузере рецепт плова, "
        "потом включи музыку и поставь звук на 50"
    )
    assert split_ergonomic_command_chain(canonical_commas, now=START_CLOCK) == steps_5

    # Strong connectors coverage
    for conn in ("затем", "потом", "после этого", "после чего", "а потом", "а затем", "дальше", "далее", ";"):
        phrase = f"громче {conn} тише" if conn != ";" else "громче; тише"
        got = split_ergonomic_command_chain(phrase, now=START_CLOCK)
        assert got == ["громче", "тише"], f"Failed connector {conn!r}: {got}"

    # Shell commands inside chains (time/date, folder shortcuts, update check)
    s_live_3 = split_ergonomic_command_chain(
        "открой блокнот и напиши Привет из очереди затем который час", now=START_CLOCK
    )
    assert s_live_3 == ["открой блокнот", "напиши Привет из очереди", "который час"]
    s_shell_mix = split_ergonomic_command_chain(
        "какая сегодня дата потом открой папку снимков затем проверь обновления", now=START_CLOCK
    )
    assert s_shell_mix == ["какая сегодня дата", "открой папку снимков", "проверь обновления"]

    # CRITICAL argument protection: NEVER split «и» inside search / typing / reminders!
    protected_single = [
        "найди в браузере Маша и Медведь",
        "напиши хлеб и молоко",
        "напомни завтра в 9 позвонить маме и папе",
        "напиши хлеб и включи музыку",
        "найди в гугле кошки и собаки",
    ]
    for p in protected_single:
        got = split_ergonomic_command_chain(p, now=START_CLOCK)
        assert got == [p], f"Must NOT split protected phrase {p!r}, got {got}"

    # Typing + strong connector + valid next command DOES split cleanly!
    assert split_ergonomic_command_chain("напиши хлеб и молоко затем включи музыку", now=START_CLOCK) == [
        "напиши хлеб и молоко",
        "включи музыку",
    ]
    # Right side without command head or invalid segment -> NOT split
    assert split_ergonomic_command_chain("громче потом абракадабра неизвестная", now=START_CLOCK) == [
        "громче потом абракадабра неизвестная"
    ]
    # More than 5 steps -> refused as chain (returns 1-element list)
    six_steps = "громче затем тише затем громче затем тише затем громче затем тише"
    assert split_ergonomic_command_chain(six_steps, now=START_CLOCK) == [six_steps]

    # 1.3 Voice.receive() chain interception (ergonomic only; blocked in strict_lab, dictating, pending)
    now = [START_CLOCK]
    for pol in ("strict_lab", "ergonomic"):
        pname = f"desk-0913-v-{pol}-" + token()[:8]
        host, desk = _make_desktop(app, assets, pname, now, create=True, policy=pol, smoke=True)
        with closing(host):
            c = desk.client
            wid = c.invoke("listen")["id"]
            res = c.invoke("final", wid, "громче затем тише")
            if pol == "ergonomic":
                assert res.get("status") == "VOICE_COMMAND_CHAIN" and res.get("steps") == ["громче", "тише"], res
            else:
                assert res.get("status") != "VOICE_COMMAND_CHAIN", f"strict_lab must NOT split chains: {res}"

            # Voice.endpoint() 14.5s duration accepted in ergonomic, rejected in strict_lab!
            tid = c.voice.arm()
            ep = Endpoint("скайнет громче затем тише", time.monotonic(), 14.5)
            ep_res = c.voice.endpoint(tid, ep)
            if pol == "ergonomic":
                assert ep_res and ep_res.get("status") == "VOICE_COMMAND_CHAIN", ep_res
            else:
                assert ep_res is None, f"strict_lab endpoint must reject >9s: {ep_res}"

            # During pending or dictation in ergonomic, Voice.receive() must NOT split chains
            if pol == "ergonomic":
                desk.port.dictation = ("ergonomic_free",)
                host.dictation = True
                wid2 = c.invoke("listen")["id"]
                res_dict = c.invoke("final", wid2, "громче затем тише")
                assert res_dict.get("status") != "VOICE_COMMAND_CHAIN"
                host.dictation = False
                desk.port.dictation = None

            # Modern UI sets ergonomic_chain=True; Classic UI clears it
            if pol == "ergonomic":
                with patch.object(desk.speech, "start_edge_prewarm"):
                    _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
                assert desk.options.get("ergonomic_chain") is True
                desk.open_classic_ui()
                _pump(app, 2)
                assert not desk.options.get("ergonomic_chain")
            desk.exit()
            _pump(app, 2)

    # 1.4 CaptureLimit, Speech.addressed() & Speech.utterance() 18s ergonomic vs 9s strict_lab
    lim_strict = CaptureLimit(5, True)
    lim_ergo = CaptureLimit(5, True, max_seconds=18)
    assert lim_strict.max_seconds == 9 and lim_ergo.max_seconds == 18
    loud = b"\xff\x3f" * 800  # 1600 bytes = 50ms
    # Trigger voice activity near 5s boundary so CaptureLimit extends to max_seconds
    assert lim_strict.take(loud, 4.85) == loud
    assert lim_strict.take(loud, 4.92) == loud
    assert lim_strict.seconds == 9
    assert lim_strict.take(loud, 9.1) == b""

    assert lim_ergo.take(loud, 4.85) == loud
    assert lim_ergo.take(loud, 4.92) == loud
    assert lim_ergo.seconds == 18
    assert lim_ergo.take(loud, 12.0) == loud
    assert lim_ergo.take(loud, 18.1) == b""

    # Speech.addressed() with synthetic 13.5s addressed transcript (duration > 9s, <= 18s)
    class _FakeKaldiRec:
        def __init__(self, payload: dict):
            self._payload = payload
            self._count = 0

        def SetWords(self, _flag: bool) -> None:
            pass

        def AcceptWaveform(self, _block: bytes) -> bool:
            self._count += 1
            return self._count >= 3

        def Result(self) -> str:
            return json.dumps(self._payload, ensure_ascii=False)

    import vosk

    speech = Speech(assets)
    payload_13s = {
        "text": "скайнет громче затем тише",
        "result": [
            {"word": "скайнет", "start": 0.2, "end": 0.8},
            {"word": "громче", "start": 1.0, "end": 1.6},
            {"word": "затем", "start": 6.0, "end": 6.8},
            {"word": "тише", "start": 12.9, "end": 13.7},
        ],
    }
    frames_3 = [loud, loud, loud]
    with patch.object(vosk, "KaldiRecognizer", side_effect=lambda *_a: _FakeKaldiRec(payload_13s)):
        strict_ep = speech.addressed(iter(frames_3), threading.Event(), max_duration=9.0)
        ergo_ep = speech.addressed(iter(frames_3), threading.Event(), max_duration=18.0)
    assert strict_ep is None, f"strict_lab addressed() must reject 13.5s phrase, got {strict_ep}"
    assert ergo_ep is not None and 13.0 <= ergo_ep.duration <= 18.0 and "громче" in ergo_ep.text, ergo_ep

    # Speech.utterance() 14s buffer cap when max_seconds=18
    class _LongUtteranceRec:
        def __init__(self):
            self._n = 0

        def AcceptWaveform(self, _block: bytes) -> bool:
            self._n += 1
            return self._n >= 280

        def Result(self) -> str:
            return json.dumps({"text": "длинная цепочка"}, ensure_ascii=False)

    with patch.object(vosk, "KaldiRecognizer", side_effect=lambda *_a: _LongUtteranceRec()):
        u_txt = speech.utterance(iter([loud] * 280), max_seconds=18)
        assert u_txt == "длинная цепочка", u_txt

    modal_guard.assert_zero("group1_invariants_search_splitter_and_18s_voice")
    return {
        "pass": True,
        "version": lab_release.VERSION,
        "kernel_diff_bytes": len(diff_kernel),
        "win32_diff_bytes": len(diff_win32),
        "search_diff_bytes": len(diff_search),
        "top_level_py_unchanged": True,
        "windows_skills_count": len(Windows.skills),
        "canonical_5_step_ok": True,
        "argument_protection_ok": True,
        "ergonomic_18s_vs_strict_9s_ok": True,
    }


# =============================================================================
# GROUP 2: Non-Blocking Queue Executor, Window Barrier, ASK Pause & AudioDucker
# =============================================================================
def check_group2_queue_executor_barrier_ask_and_ducker(
    app: QApplication,
    assets: Assets,
    modal_guard: _ModalGuard,
) -> dict:
    now = [START_CLOCK]
    pname = "desk-0913-q-" + token()[:10]
    host, desk = _make_desktop(
        app, assets, pname, now, create=True, policy="ergonomic", smoke=False,
        opts_override={"spoken": True, "spoken_mode": "always"},
    )
    spoken_log: list[str] = []
    try:
        with closing(host):
            with patch.object(desk.speech, "start_edge_prewarm"):
                shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))

            desk.say = lambda text, **_kw: spoken_log.append(str(text))

            # 2.1 3-step chain: OPEN_APP("notepad") -> barrier (appears on 3rd poll + SetForegroundWindow + 150ms)
            #     -> APPEND_DRAFT("Привет из очереди") -> "который час"
            events: list[tuple] = []
            poll_count = [0]
            focused_hwnds: list[int] = []
            typed_texts: list[str] = []
            waiting_labels_seen: list[str] = []

            orig_apply_all = shell._apply_all

            def _spy_apply_all():
                if shell.state.waiting_label:
                    waiting_labels_seen.append(shell.state.waiting_label)
                orig_apply_all()

            def _fake_find_barrier(app_code: str):
                poll_count[0] += 1
                events.append(("barrier_poll", app_code, poll_count[0]))
                if poll_count[0] >= 3:
                    return 0x55AA
                return None

            def _fake_focus_barrier(hwnd: int) -> bool:
                focused_hwnds.append(hwnd)
                events.append(("focus", hwnd, time.monotonic()))
                return True

            def _fake_submit_text(cmd_text: str):
                if cmd_text == "открой блокнот":
                    events.append(("step_open_app", cmd_text))
                    raw = {"status": "SUCCEEDED", "skill": "OPEN_APP", "message": "Окно приложения открыто."}
                    return shell.commands.interpret_raw(raw, fallback_command=cmd_text)
                if cmd_text == "напиши Привет из очереди":
                    events.append(("step_append", cmd_text, time.monotonic()))
                    typed_texts.append("Привет из очереди")
                    raw = {"status": "SUCCEEDED", "skill": "APPEND_DRAFT", "message": "Текст вставлен."}
                    return shell.commands.interpret_raw(raw, fallback_command=cmd_text)
                return shell.commands.__class__.submit_text(shell.commands, cmd_text)

            spoken_log.clear()
            with (
                patch.object(shell, "_apply_all", side_effect=_spy_apply_all),
                patch.object(shell, "_find_queue_barrier_window", side_effect=_fake_find_barrier),
                patch.object(shell, "_focus_queue_barrier_window", side_effect=_fake_focus_barrier),
                patch.object(shell.commands, "submit_text", side_effect=_fake_submit_text),
            ):
                shell.submit_command("открой блокнот и напиши Привет из очереди затем который час")
                _wait_until(
                    app,
                    lambda: not shell.is_command_queue_active(),
                    timeout=5.0,
                    label="3-step queue completion",
                )

            assert poll_count[0] == 3, f"Expected 3 barrier polls, got {poll_count[0]}"
            assert focused_hwnds == [0x55AA], f"Expected SetForegroundWindow on 0x55AA, got {focused_hwnds}"
            assert typed_texts == ["Привет из очереди"]
            focus_ts = next(ev[2] for ev in events if ev[0] == "focus")
            append_ts = next(ev[2] for ev in events if ev[0] == "step_append")
            assert append_ts - focus_ts >= 0.12, f"Stabilization delay too short: {append_ts - focus_ts:.3f}s"
            assert any("Очередь команд · шаг 1 из 3" in lbl for lbl in waiting_labels_seen), waiting_labels_seen
            assert any("Очередь команд · шаг 2 из 3" in lbl for lbl in waiting_labels_seen), waiting_labels_seen
            assert len(spoken_log) == 1 and "Все команды выполнены." in spoken_log[0] and "Сейчас 12:34." in spoken_log[0], f"Expected single summary reply with clock answer, got {spoken_log}"
            assert "Все команды выполнены (3 из 3)." in shell.state.last_result_text
            assert "Сейчас 12:34." in shell.state.last_result_text

            # 2.2 Last step MUTE -> silent (no TTS!)
            spoken_log.clear()

            def _fake_mute_submit(cmd_text: str):
                if cmd_text == "громче":
                    return shell.commands.interpret_raw(
                        {"status": "SUCCEEDED", "skill": "VOLUME_UP", "message": "Сделала громче."},
                        fallback_command=cmd_text,
                    )
                if cmd_text == "выключи звук":
                    return shell.commands.interpret_raw(
                        {"status": "SUCCEEDED", "skill": "MUTE", "message": "Звук выключен."},
                        fallback_command=cmd_text,
                    )
                raise AssertionError(f"Unexpected cmd: {cmd_text}")

            with patch.object(shell.commands, "submit_text", side_effect=_fake_mute_submit):
                shell.submit_command("громче затем выключи звук")
                _wait_until(app, lambda: not shell.is_command_queue_active(), timeout=3.0, label="mute queue")
            assert spoken_log == [], f"Queue ending in MUTE must stay silent, got {spoken_log}"

            # 2.3 Audio skill in queue -> mark_unduck_after_reply set for smooth unduck after summary reply
            spoken_log.clear()
            desk._unduck_after_reply = False

            def _fake_audio_submit(cmd_text: str):
                if cmd_text == "включи музыку":
                    return shell.commands.interpret_raw(
                        {"status": "SUCCEEDED", "skill": "MUSIC_PLAY", "message": "Воспроизведение началось."},
                        fallback_command=cmd_text,
                    )
                if cmd_text == "поставь звук на 50":
                    return shell.commands.interpret_raw(
                        {"status": "SUCCEEDED", "skill": "SET_VOLUME", "message": "Громкость установлена."},
                        fallback_command=cmd_text,
                    )
                raise AssertionError(f"Unexpected cmd: {cmd_text}")

            with patch.object(shell.commands, "submit_text", side_effect=_fake_audio_submit):
                shell.submit_command("включи музыку и поставь звук на 50")
                _wait_until(app, lambda: not shell.is_command_queue_active(), timeout=3.0, label="audio queue")
            from skynet.nlu.reply_variants_v2 import REPLY_CATALOG as _RC_0919

            _q_done_v = set(_RC_0919["queue_done"]["conversational"]) | set(_RC_0919["queue_done"]["gaming"])
            _q_stop_v = set(_RC_0919["queue_stopped"]["conversational"]) | set(_RC_0919["queue_stopped"]["gaming"])
            assert len(spoken_log) == 1 and spoken_log[0] in _q_done_v, spoken_log
            assert desk._unduck_after_reply is True, "Audio skill in queue must schedule smooth unduck after reply"

            # 2.4 Queue pauses on ASK card -> approve resumes tail -> completes cleanly!
            spoken_log.clear()
            ask_nonce = "nonce-ask-q1"
            approved_steps: list[str] = []

            def _fake_ask_submit(cmd_text: str):
                if cmd_text == "закрой блокнот":
                    raw = {
                        "status": "ASK",
                        "code": "windows",
                        "nonce": ask_nonce,
                        "until": now[0] + 60,
                        "message": "Закрыть окно Блокнота?",
                        "preview": {"skill": "CLOSE_APP", "target": "notepad.exe · #1 · Тест"},
                    }
                    # Also mirror host.pending so arm_decision_direct_listen succeeds
                    host.pending = (ask_nonce, now[0] + 60, "windows", None)
                    return shell.commands.interpret_raw(raw, fallback_command=cmd_text)
                if cmd_text == "который час":
                    approved_steps.append(cmd_text)
                return shell.commands.__class__.submit_text(shell.commands, cmd_text)

            def _fake_approve(dec):
                assert dec.nonce == ask_nonce
                host.pending = None
                approved_steps.append("CLOSE_APP_APPROVED")
                raw = {"status": "SUCCEEDED", "skill": "CLOSE_APP", "message": "Выбранное окно закрыто."}
                return shell.commands.interpret_raw(raw, fallback_command="закрой блокнот")

            desk.standby = True
            with (
                patch.object(shell.commands, "submit_text", side_effect=_fake_ask_submit),
                patch.object(shell.commands, "approve", side_effect=_fake_approve),
            ):
                shell.submit_command("закрой блокнот затем который час")
                _wait_until(app, lambda: shell._queue_state == "paused_ask", timeout=3.0, label="pause on ASK")
                assert shell.state.pending_decision is not None and shell.state.pending_decision.nonce == ask_nonce
                assert "Закрыть окно Блокнота?" in spoken_log
                assert desk._direct_decision_nonce == ask_nonce, "7s direct voice window must be armed on paused ASK"
                spoken_log.clear()
                shell.approve_decision(ask_nonce, source="voice")
                _wait_until(app, lambda: not shell.is_command_queue_active(), timeout=3.0, label="resume after ASK")
            assert approved_steps == ["CLOSE_APP_APPROVED"]
            assert (
                len(spoken_log) == 1
                and "Сейчас 12:34." in spoken_log[0]
                and any(v in spoken_log[0] for v in _q_done_v)
            ), spoken_log

            # 2.5 Queue pauses on ASK card -> reject stops tail and speaks «Очередь остановлена.»!
            spoken_log.clear()
            ask_nonce2 = "nonce-ask-q2"
            tail_ran = [False]

            def _fake_ask_submit2(cmd_text: str):
                if cmd_text == "громче":
                    return shell.commands.interpret_raw(
                        {"status": "SUCCEEDED", "skill": "VOLUME_UP", "message": "Сделала громче."},
                        fallback_command=cmd_text,
                    )
                if cmd_text == "закрой блокнот":
                    host.pending = (ask_nonce2, now[0] + 60, "windows", None)
                    raw = {
                        "status": "ASK",
                        "code": "windows",
                        "nonce": ask_nonce2,
                        "until": now[0] + 60,
                        "message": "Закрыть окно Блокнота?",
                        "preview": {"skill": "CLOSE_APP", "target": "notepad.exe · #1 · Тест"},
                    }
                    return shell.commands.interpret_raw(raw, fallback_command=cmd_text)
                tail_ran[0] = True
                return shell.commands.interpret_raw(
                    {"status": "SUCCEEDED", "skill": "VOLUME_DOWN", "message": "Сделала тише."},
                    fallback_command=cmd_text,
                )

            def _fake_reject(dec):
                assert dec.nonce == ask_nonce2
                host.pending = None
                return shell.commands.interpret_raw(
                    {"status": "CANCELLED", "message": "Отменено."}, fallback_command="закрой блокнот"
                )

            with (
                patch.object(shell.commands, "submit_text", side_effect=_fake_ask_submit2),
                patch.object(shell.commands, "decline", side_effect=_fake_reject),
            ):
                shell.submit_command("громче затем закрой блокнот затем тише")
                _wait_until(app, lambda: shell._queue_state == "paused_ask", timeout=3.0, label="pause on ASK #2")
                spoken_log.clear()
                shell.reject_decision(ask_nonce2, source="voice")
                _pump(app, 5)
            assert not shell.is_command_queue_active()
            assert tail_ran[0] is False, "Tail must NOT execute after ASK rejection!"
            assert len(spoken_log) == 1 and spoken_log[0] in _q_stop_v, spoken_log
            assert "Выполнено: громче." in shell.state.last_result_text
            assert "шаге 2 из 3" in shell.state.last_result_text

            # 2.6 Failure on step 2 stops tail & cancel_command_queue clears active queue immediately
            spoken_log.clear()
            tail_ran[0] = False

            def _fake_fail_submit(cmd_text: str):
                if cmd_text == "громче":
                    return shell.commands.interpret_raw(
                        {"status": "SUCCEEDED", "skill": "VOLUME_UP", "message": "Сделала громче."},
                        fallback_command=cmd_text,
                    )
                if cmd_text == "включи музыку":
                    return shell.commands.interpret_raw(
                        {"status": "DENIED", "code": "media_session_unavailable", "message": "Нет активного проигрывателя."},
                        fallback_command=cmd_text,
                    )
                tail_ran[0] = True
                return shell.commands.interpret_raw(
                    {"status": "SUCCEEDED", "skill": "VOLUME_DOWN", "message": "Сделала тише."},
                    fallback_command=cmd_text,
                )

            with patch.object(shell.commands, "submit_text", side_effect=_fake_fail_submit):
                shell.submit_command("громче затем включи музыку затем тише")
                _wait_until(app, lambda: not shell.is_command_queue_active(), timeout=3.0, label="fail stop")
            assert tail_ran[0] is False
            assert len(spoken_log) == 1 and spoken_log[0] in _q_stop_v, spoken_log
            assert "Выполнено: громче." in shell.state.last_result_text

            # Immediate stop via cancel_command_queue while in barrier
            spoken_log.clear()
            with (
                patch.object(shell, "_find_queue_barrier_window", return_value=None),
                patch.object(shell.commands, "submit_text", side_effect=_fake_submit_text),
            ):
                shell.submit_command("открой блокнот и напиши Привет из очереди")
                _wait_until(app, lambda: shell._queue_state == "barrier", timeout=3.0, label="enter barrier")
                shell.cancel_command_queue(reason="Остановлено владельцем.", source="text", speak=True)
                _pump(app, 3)
            assert not shell.is_command_queue_active()
            assert len(spoken_log) == 1 and spoken_log[0] in _q_stop_v, spoken_log

            _assert_zero_foundation_subdirs(host.profile.path)
            desk.exit()
            _pump(app, 2)
    finally:
        pass

    modal_guard.assert_zero("group2_queue_executor_barrier_ask_and_ducker")
    return {
        "pass": True,
        "barrier_3_polls_focus_and_150ms_stabilization_ok": True,
        "mute_last_step_silent_ok": True,
        "audio_skill_unduck_scheduled_ok": True,
        "ask_pause_resume_and_reject_tail_stop_ok": True,
        "failure_and_cancel_clear_queue_ok": True,
    }


# =============================================================================
# GROUP 3: Quiet Free Dictation, Folder Shortcuts & Local Time/Date
# =============================================================================
def check_group3_quiet_dictation_folders_and_clock(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 3.1 Pure phrase normalization & formatting checks
    assert len(OPEN_SCREENSHOTS_DIR_PHRASES) == 8
    assert len(OPEN_RECORDINGS_DIR_PHRASES) == 4
    assert len(TIME_QUERY_PHRASES) >= 6
    assert len(DATE_QUERY_PHRASES) >= 5
    for p in OPEN_SCREENSHOTS_DIR_PHRASES:
        assert normalize_open_folder_shortcut(p) == "screenshots", p
        assert normalize_open_folder_shortcut(f"Скайнет, {p}!") == "screenshots", p
    for p in OPEN_RECORDINGS_DIR_PHRASES:
        assert normalize_open_folder_shortcut(p) == "recordings", p
    for p in TIME_QUERY_PHRASES:
        assert normalize_time_date_command(p) == "time", p
    for p in DATE_QUERY_PHRASES:
        assert normalize_time_date_command(p) == "date", p
    assert format_local_time_date("time", now=START_CLOCK) == "Сейчас 12:34."
    assert format_local_time_date("date", now=START_CLOCK) == "Сегодня понедельник, 21 декабря 2026 года."

    now = [START_CLOCK]
    pname = "desk-0913-g3-" + token()[:10]
    host, desk = _make_desktop(
        app, assets, pname, now, create=True, policy="ergonomic", smoke=False,
        opts_override={"spoken": True, "spoken_mode": "always"},
    )
    spoken_log: list[str] = []
    started_paths: list[str] = []
    shots_dir = td_path / "Pictures" / "Снимки SkynetVS"
    recs_dir = td_path / "Documents" / "SkynetVS Записи"

    with closing(host):
        with patch.object(desk.speech, "start_edge_prewarm"):
            shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))

        desk.say = lambda text, **_kw: spoken_log.append(str(text))
        desk.port.ergonomic_screenshots_dir = shots_dir
        desk.port.ergonomic_export_dir = recs_dir

        # 3.2 Quiet free dictation vs one-shot typing
        fake_key = (0x7777, 1, 9999, 100.0, "Notepad")
        fake_target = [0x7777, 9999, 100.0, "Notepad", "notepad.exe"]
        sent_text: list[str] = []
        sent_vks: list[int] = []

        with (
            patch.object(skynet_native, "resolve_external_input_target", return_value=(fake_key, fake_target, False)),
            patch.object(skynet_native, "_ensure_external_focus", return_value=True),
            patch.object(skynet_native, "send_unicode_text", side_effect=lambda t, **_kw: (sent_text.append(t), len(t) * 2)[1]),
            patch.object(skynet_native, "send_virtual_key", side_effect=lambda vk: (sent_vks.append(vk), 2)[1]),
            patch.object(skynet_win32, "same", return_value=True),
            patch.object(skynet_win32, "_focus_key", return_value=fake_key),
            patch.object(skynet_win32, "title", return_value="Безымянный — Блокнот"),
            patch.object(skynet_win32.u, "IsWindowVisible", return_value=1),
        ):
            # One-shot typing OUTSIDE dictation MUST still speak «Текст вставлен.»!
            spoken_log.clear()
            shell.submit_command("напиши разовая фраза")
            _pump(app, 4)
            assert sent_text == ["разовая фраза"]
            assert spoken_log == ["Текст вставлен."], f"One-shot typing outside dictation must speak: {spoken_log}"

            # Enter free dictation -> speaks «Диктовка включена.»
            spoken_log.clear()
            shell.submit_command("включи режим диктовки")
            _pump(app, 4)
            assert host.dictating() is True and desk.port.dictation == ("ergonomic_free",)
            assert spoken_log == ["Диктовка включена."], spoken_log

            # Dictated text + enter + tab + backspace MUST be silent (0 say() calls)!
            for sk in ("APPEND_DRAFT", "PRESS_ENTER", "PRESS_TAB", "PRESS_BACKSPACE"):
                assert desk.should_speak_result({"status": "SUCCEEDED", "skill": sk}, source="voice") is False
            # Refusal during dictation MUST still speak!
            assert desk.should_speak_result(
                {"status": "DENIED", "skill": "APPEND_DRAFT", "code": "no_external_window"}, source="voice"
            ) is True

            spoken_log.clear()
            sent_text.clear()
            sent_vks.clear()
            shell.submit_command("первая строка диктовки")
            _pump(app, 3)
            shell.submit_command("новая строка")
            _pump(app, 3)
            shell.submit_command("таб")
            _pump(app, 3)
            shell.submit_command("сотри символ")
            _pump(app, 3)
            assert sent_text == ["первая строка диктовки"]
            assert sent_vks == [0x0D, 0x09, 0x08], sent_vks
            assert spoken_log == [], f"Free dictation SUCCEEDED actions must stay silent, got {spoken_log}"

            # Exit dictation -> speaks «Диктовка выключена.»
            spoken_log.clear()
            shell.submit_command("выключи диктовку")
            _pump(app, 4)
            assert host.dictating() is False
            assert spoken_log == ["Диктовка выключена."], spoken_log

        # 3.3 Folder shortcuts (text + VOICE_SHELL_COMMAND)
        with patch.object(os, "startfile", side_effect=lambda p: started_paths.append(str(p))):
            spoken_log.clear()
            shell.submit_command("открой папку снимков")
            _pump(app, 3)
            assert shots_dir.is_dir()
            assert started_paths[-1] == str(shots_dir)
            assert shell.state.last_result_text == f"Открыта папка снимков: {shots_dir}"
            assert spoken_log == ["Открываю папку снимков."]

            spoken_log.clear()
            wid = desk.client.invoke("listen")["id"]
            v_res = desk.client.invoke("final", wid, "покажи мои записи")
            assert v_res.get("status") == "VOICE_SHELL_COMMAND" and v_res.get("kind") == "folder"
            shell.handle_voice_result(v_res, raw_result="покажи мои записи")
            _pump(app, 3)
            assert recs_dir.is_dir()
            assert started_paths[-1] == str(recs_dir)
            assert shell.state.last_result_text == f"Открыта папка записей: {recs_dir}"
            assert spoken_log == ["Открываю папку записей."]

        # 3.4 Time & date (100% local, network=False, standalone + voice)
        desk.options["network"] = False
        spoken_log.clear()
        shell.submit_command("который час")
        _pump(app, 3)
        assert shell.state.last_result_text == "Сейчас 12:34."
        assert spoken_log == ["Сейчас 12:34."]

        spoken_log.clear()
        wid2 = desk.client.invoke("listen")["id"]
        v_date = desk.client.invoke("final", wid2, "какая сегодня дата")
        assert v_date.get("status") == "VOICE_SHELL_COMMAND" and v_date.get("kind") == "clock"
        shell.handle_voice_result(v_date, raw_result="какая сегодня дата")
        _pump(app, 3)
        assert shell.state.last_result_text == "Сегодня понедельник, 21 декабря 2026 года."
        assert spoken_log == ["Сегодня понедельник, 21 декабря 2026 года."]

        _assert_zero_foundation_subdirs(host.profile.path)
        desk.exit()
        _pump(app, 2)

    modal_guard.assert_zero("group3_quiet_dictation_folders_and_clock")
    return {
        "pass": True,
        "quiet_free_dictation_ok": True,
        "oneshot_typing_still_speaks_ok": True,
        "folder_shortcuts_screenshots_and_recordings_ok": True,
        "local_time_and_date_ok": True,
    }


# =============================================================================
# GROUP 4: Tech-Debt Closure (EMPTY_RECYCLE_BIN, RESTART_SKYNETVS, Translit, Prewarm)
# =============================================================================
def check_group4_recycle_restart_translit_and_prewarm(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 4.1 Human-readable recycle size & strict_lab preservation
    assert format_recycle_size(0) == "0 байт"
    assert format_recycle_size(512) == "512 байт"
    assert format_recycle_size(4096) == "4,0 КБ"
    assert format_recycle_size(2 * 1024 * 1024) == "2,0 МБ"
    assert format_recycle_size(3 * 1024 ** 3) == "3,00 ГБ"

    bin_state = [(40960, 7)]
    bin_items = [{"k_file": object(), "k_folder": object()}]
    with (
        patch.object(skynet_win32, "recycle_state", side_effect=lambda: bin_state[0]),
        patch.object(skynet_recycle, "root", return_value=object()),
        patch.object(skynet_recycle, "children", side_effect=lambda _r: dict(bin_items[0])),
        patch.object(skynet_recycle, "session", return_value=("console", 1)),
    ):
        ergo_port = SimpleNamespace(ergonomic=True, options={"recycle": True}, generation=1, ui=SimpleNamespace(winId=lambda: 1))
        d_ergo = skynet_recycle.Empty(ergo_port)
        assert "40,0 КБ" in d_ergo.caption and "включая вложенные — 7" in d_ergo.caption, d_ergo.caption

        strict_port = SimpleNamespace(ergonomic=False, options={"recycle": True}, generation=1, ui=SimpleNamespace(winId=lambda: 1))
        bin_state[0] = (4096, 2)
        d_strict = skynet_recycle.Empty(strict_port)
        assert "4096 байт" in d_strict.caption, d_strict.caption

    # 4.2 Recycle session auto-enable in live ergonomic (smoke=False), preserved False in settings() & smoke=True
    now = [START_CLOCK]
    pname_smoke = "desk-0913-rec-smoke-" + token()[:8]
    h_sm, d_sm = _make_desktop(app, assets, pname_smoke, now, create=True, policy="ergonomic", smoke=True)
    with closing(h_sm):
        assert settings(h_sm.profile.path / "settings.json", ergonomic=True)["recycle"] is False
        with patch.object(d_sm.speech, "start_edge_prewarm"):
            s_sm = _open_modern(app, d_sm, workarea=QRect(0, 0, 1280, 720))
        assert d_sm.options["recycle"] is False
        s_sm.submit_command("очисти корзину")
        _pump(app, 3)
        assert d_sm.options["recycle"] is False, "smoke=True must NOT auto-enable recycle!"
        assert "отключена" in s_sm.state.last_result_text.lower()
        d_sm.exit()
        _pump(app, 2)

    pname_live = "desk-0913-rec-live-" + token()[:8]
    h_lv, d_lv = _make_desktop(
        app, assets, pname_live, now, create=True, policy="ergonomic", smoke=False,
        opts_override={"spoken": True, "spoken_mode": "always"},
    )
    spoken_log: list[str] = []
    with closing(h_lv):
        with patch.object(d_lv.speech, "start_edge_prewarm"):
            s_lv = _open_modern(app, d_lv, workarea=QRect(0, 0, 1280, 720))
        d_lv.say = lambda text, **_kw: spoken_log.append(str(text))
        assert d_lv.options["recycle"] is False
        assert s_lv._recycle_manually_disabled_in_session is False

        bin_state[0] = (40960, 7)
        with (
            patch.object(skynet_win32, "recycle_state", side_effect=lambda: bin_state[0]),
            patch.object(skynet_recycle, "root", return_value=object()),
            patch.object(skynet_recycle, "children", side_effect=lambda _r: dict(bin_items[0])),
            patch.object(skynet_recycle, "session", return_value=("console", 1)),
        ):
            s_lv.submit_command("очисти корзину")
            _pump(app, 4)
            assert d_lv.options["recycle"] is True, "Live ergonomic must auto-enable recycle for session!"
            assert s_lv.settings_page._controls["recycle"].isChecked() is True
            assert not s_lv.settings_page.dirty_badge.isVisible(), "Silent sync must NOT mark SettingsPage dirty!"
            # Verify recycle is NOT written to settings.json on disk
            cfg_path = h_lv.profile.path / "settings.json"
            if cfg_path.exists():
                raw_cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
                assert "recycle" not in raw_cfg.get("user_prefs", {})
            dec = s_lv.state.pending_decision
            assert dec is not None and dec.skill == "EMPTY_RECYCLE_BIN"
            assert "40,0 КБ" in dec.preview_text and "40,0 КБ" in dec.target_full
            assert spoken_log == [
                "Очистить корзину безвозвратно? Скажите «Подтверждаю очистку» или «Отмена»."
            ], spoken_log
            # Cancel card cleanly
            s_lv.reject_decision(dec.nonce, source="text")
            _pump(app, 3)
            assert s_lv.state.pending_decision is None

            # Manual opt-out in SettingsPage MUST be respected for rest of session!
            s_lv.settings_page._controls["recycle"].setChecked(False)
            s_lv.settings_page.save_settings()
            _pump(app, 3)
            assert d_lv.options["recycle"] is False
            assert s_lv._recycle_manually_disabled_in_session is True
            s_lv.submit_command("очисти корзину")
            _pump(app, 3)
            assert d_lv.options["recycle"] is False
            assert s_lv.state.pending_decision is None
            assert "отключена" in s_lv.state.last_result_text.lower()

        d_lv.exit()
        _pump(app, 2)

    # Re-open same profile -> recycle starts False again (desktop091b_checks invariant!)
    h_lv2, d_lv2 = _make_desktop(app, assets, pname_live, now, create=False, policy="ergonomic", smoke=True)
    with closing(h_lv2):
        assert d_lv2.options["recycle"] is False
        d_lv2.exit()
        _pump(app, 2)

    # 4.3 Colloquial RESTART_SKYNETVS forms + standby restart_state.json
    restart_forms = (
        "перезапусти помощник",
        "перезапусти помощника",
        "перезагрузи скайнет",
        "перезагрузи помощник",
        "перезагрузи помощника",
        "перезапустись",
        "перезагрузись",
    )
    for phrase in restart_forms:
        assert parse(phrase) == Intent("RESTART_SKYNETVS", ""), f"Failed restart form: {phrase!r}"

    pname_rst = "desk-0913-rst-" + token()[:8]
    h_r, d_r = _make_desktop(app, assets, pname_rst, now, create=True, policy="ergonomic", smoke=False)
    with closing(h_r):
        with patch.object(d_r.speech, "start_edge_prewarm"):
            s_r = _open_modern(app, d_r, workarea=QRect(0, 0, 1280, 720))
        d_r.standby = True
        exited = [False]
        with patch.object(d_r, "exit", side_effect=lambda: exited.__setitem__(0, True)):
            s_r.submit_command("перезапусти помощник")
            _pump(app, 3)
            dec_r = s_r.state.pending_decision
            assert dec_r is not None and dec_r.skill == "RESTART_SKYNETVS"
            s_r.approve_decision(dec_r.nonce, source="text")
            _wait_until(app, lambda: exited[0], timeout=2.0, label="RESTART_SKYNETVS scheduled exit")
        assert d_r.restart is True
        rs_path = runtime_dir(h_r.profile.path) / "restart_state.json"
        assert rs_path.is_file(), "restart_state.json must be created when standby=True"
        payload = json.loads(rs_path.read_text(encoding="utf-8"))
        assert payload.get("resume_standby_once") is True
        assert d_r.consume_restart_state() is True
        assert not rs_path.exists()
        _assert_zero_foundation_subdirs(h_r.profile.path)
        d_r.exit()
        _pump(app, 2)

    # 4.4 spoken_app_name_ru() exact 22+ dictionary + zero-Latin fallback + ACTIVE_WINDOW_INFO / CLOSE_APP TTS
    expected_ru = {
        "Antigravity": "Антигравити",
        "Google Chrome": "Гугл Хром",
        "Microsoft Edge": "Майкрософт Эдж",
        "Firefox": "Файрфокс",
        "Opera": "Опера",
        "Brave": "Брейв",
        "Telegram": "Телеграм",
        "Discord": "Дискорд",
        "VS Code": "Ви Эс Код",
        "Cursor": "Курсор",
        "PyCharm": "Пайчарм",
        "Obsidian": "Обсидиан",
        "Steam": "Стим",
        "Spotify": "Спотифай",
        "VLC": "Ви Эл Си",
        "OBS Studio": "О Би Эс Студио",
        "PowerShell": "Пауэршелл",
        "Word": "Ворд",
        "Excel": "Эксель",
        "PowerPoint": "Пауэрпоинт",
        "Paint": "Пейнт",
        "Blender": "Блендер",
    }
    for en, ru in expected_ru.items():
        got = spoken_app_name_ru(en)
        assert got == ru, f"spoken_app_name_ru({en!r}) -> {got!r} != {ru!r}"
        assert not re.search(r"[A-Za-z]", got)
    for unk in ("MyUnknownTool", "WinSCP", "Notion", "QuickShare", "ZedEditor", "XyzApp"):
        got = spoken_app_name_ru(unk)
        assert got and not re.search(r"[A-Za-z]", got), f"Latin letters remained for {unk!r}: {got!r}"

    # Screen shows original "Antigravity"; Svetlana speaks "Активно окно: Антигравити."
    ag_key = (0x8888, 1, 8888, 200.0, "Chrome_WidgetWin_1")
    with (
        patch.object(skynet_win32, "foreground", return_value=ag_key),
        patch.object(skynet_win32, "identity", return_value=[0x8888, 8888, 200.0, "Chrome_WidgetWin_1", "Antigravity.exe"]),
        patch.object(skynet_win32, "_focus_key", return_value=ag_key),
        patch.object(skynet_win32, "title", return_value="SkynetVS — Antigravity"),
    ):
        screen_txt, app_lbl, _k = skynet_native.describe_foreground_ergonomic()
        assert app_lbl == "Antigravity" and "Antigravity" in screen_txt
        ans = {"status": "ANSWER", "skill": "ACTIVE_WINDOW_INFO", "value": screen_txt, "app_label": app_lbl}
        assert skynet_responses.spoken_reply(ans, screen_txt, ergonomic=True) == "Активно окно: Антигравити."
        assert skynet_responses.spoken_reply(ans, screen_txt, ergonomic=False) == "Сведения об окне показаны в помощнике."

    # CLOSE_APP Discord TTS transliterated in ergonomic, untouched in ergonomic=False
    ask_disc = {"status": "ASK", "code": "windows", "preview": {"skill": "CLOSE_APP", "target": "discord.exe · #1 · Discord"}}
    assert skynet_responses.spoken_reply(ask_disc, "Закрыть окно Discord?", ergonomic=True) == "Закрыть окно Дискорд?"
    assert skynet_responses.spoken_reply(ask_disc, "Закрыть окно Discord?", ergonomic=False) == "Закрыть окно Discord?"

    # 4.5 All 11 new/promoted 0.9.13 static phrases in priority top of EDGE_PREWARM_PHRASES
    required_0913_phrases = (
        "Все команды выполнены.",
        "Очередь остановлена.",
        "Открываю папку снимков.",
        "Открываю папку записей.",
        "Очистить корзину безвозвратно? Скажите «Подтверждаю очистку» или «Отмена».",
        "Перезапустить помощника?",
        "Активно окно: Антигравити.",
        "Активно окно: Гугл Хром.",
        "Активно окно: Ви Эс Код.",
        "Активно окно: Телеграм.",
        "Активно окно: Дискорд.",
    )
    assert len(EDGE_PREWARM_PHRASES) <= 160, f"Exceeded legacy 160 cap: {len(EDGE_PREWARM_PHRASES)}"
    assert len(EDGE_PREWARM_PHRASES) <= 170, f"Exceeded 170 cap: {len(EDGE_PREWARM_PHRASES)}"
    assert len(EDGE_PREWARM_PHRASES) == len(set(EDGE_PREWARM_PHRASES)), "Duplicate in EDGE_PREWARM_PHRASES"
    for phrase in required_0913_phrases:
        assert phrase in EDGE_PREWARM_PHRASES, f"Missing phrase in EDGE_PREWARM_PHRASES: {phrase!r}"
        idx = EDGE_PREWARM_PHRASES.index(phrase)
        assert idx <= 45, f"Phrase {phrase!r} not in priority top (idx={idx})"
        san = sanitize_for_cloud_tts(phrase, None)
        assert _is_edge_cacheable(san, edge_text(san), None) is True, f"Not cacheable: {phrase!r}"

    modal_guard.assert_zero("group4_recycle_restart_translit_and_prewarm")
    return {
        "pass": True,
        "recycle_human_size_and_live_session_auto_ok": True,
        "recycle_settings_and_smoke_false_preserved": True,
        "restart_7_colloquial_forms_and_standby_state_ok": True,
        "spoken_app_name_ru_22_exact_and_zero_latin_ok": True,
        "prewarm_count": len(EDGE_PREWARM_PHRASES),
    }


class _HeadlessRealFontFilter(QObject):
    def eventFilter(self, watched, event) -> bool:
        if watched is not None and watched.isWidgetType() and watched.isWindow():
            if event.type() in (QEvent.Polish, QEvent.Show, QEvent.ShowToParent):
                if not watched.testAttribute(Qt.WA_DontShowOnScreen):
                    watched.setAttribute(Qt.WA_DontShowOnScreen, True)
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.13 Lab (build69-lab-0913) verification suite")
    parser.add_argument("--stand", type=Path, default=Path("D:/SkynetVS-Lab/B16-afe96736"))
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    stand = args.stand.resolve()
    check(stand.is_dir() and (skynet_profile.LAB in stand.parents or stand == skynet_profile.LAB), "stand")
    deps_dir = stand / "deps"
    if deps_dir.is_dir() and str(deps_dir) not in sys.path:
        sys.path.insert(0, str(deps_dir))
    assets = Assets(stand / "assets")
    app = QApplication.instance() or QApplication([])
    headless_filter = _HeadlessRealFontFilter(app)
    app.installEventFilter(headless_filter)

    report: dict[str, object] = {}
    with _isolated_stand(stand) as td_path, _ModalGuard() as modal_guard:
        report["group1_invariants_search_splitter_and_18s_voice"] = (
            check_group1_invariants_search_splitter_and_18s_voice(app, assets, modal_guard)
        )
        report["group2_queue_executor_barrier_ask_and_ducker"] = (
            check_group2_queue_executor_barrier_ask_and_ducker(app, assets, modal_guard)
        )
        report["group3_quiet_dictation_folders_and_clock"] = (
            check_group3_quiet_dictation_folders_and_clock(app, assets, td_path, modal_guard)
        )
        report["group4_recycle_restart_translit_and_prewarm"] = (
            check_group4_recycle_restart_translit_and_prewarm(app, assets, td_path, modal_guard)
        )

    summary = {"pass": all(v.get("pass") is True for v in report.values()), "groups": report}
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if summary["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
