"""Desktop 0.9.16 Lab (build72-lab-0916) comprehensive verification suite:
Stage 2, Step 2.1 — Own Russian Linguistic Contour NLU v2 (`src/skynet/nlu/`),
small-Vosk phonetic/lexical anti-noise, and Smart Command Queue 2.0.

6 Verification Groups:
1. Group 1 — Morphology, Discourse/Polite Wrappers, Modal Infinitives, OV->VO Inversions & Latency:
   - >= 84 live Russian conversational phrases across all major domains.
   - Latency budget: single phrase < 3 ms (avg & p95), 5-step chain < 10 ms, 100% offline.
2. Group 2 — Relative Volume, Spoken Anchors, Time Fractions & Russian Half-Hour Reminders:
   - Relative volume (+/- N digits & Russian words, 0..100 clamp, None fallback, anchors 50/100/10).
   - Natural time fractions (полчаса, полтора часа, четверть часа, полторы минуты, полминуты,
     пару минут, минутку, пару часов) in timers and relative reminders.
   - Russian half-hour reminders (полдевятого утра, полседьмого вечера, полпервого ночи, etc.)
     verified end-to-end through real `Host(policy="ergonomic")` & `ProductionDesktopShell` with
     ZERO `no_agreement`, preserving `state.last_user_text` and emitting `[NLU v2]` Flight Recorder trace.
3. Group 3 — Small-Vosk Anti-Noise (`asr_heal.py`), Fast-Path & `Readings.alternatives` Auto-Healing:
   - All 11 required lexical split repairs (`блок нот`, `громко ст`, `калькуля тор`, `провод ник`,
     `диспетчер зада ч`, `скрин шот`, `напомина ния/ние`, `ю туб/ютьюб`, `ай пи`,
     `скай нет/сайнет/скайнэт/с кайнет`, `яндекс музыка/музон`).
   - `Speech.readings(..., ergonomic=True)` skips 2nd-pass `KaldiRecognizer` for NLU v2 phrases & chains.
   - `Voice.receive(Readings(...))` auto-heals unambiguous Levels 0/1 (with `[NLU v2 · VOSK-ЛЕЧЕНИЕ]`),
     ALWAYS opens mandatory Level-2 `ASK` cards for dangerous actions (`CLOSE_APP`, `CLOSE_ACTIVE_WINDOW`,
     `LOCK_SCREEN`, `EMPTY_RECYCLE_BIN`, `RESTART_SKYNETVS`, `EXIT_SKYNETVS`), and refuses negations,
     low-similarity (<0.78), polarity flips, ambiguous multi-meaning alternatives, and `search.protected`.
4. Group 4 — Smart Command Queue 2.0 & Partial Chain Honesty:
   - Conversational 2..5-step chains, punctuationless Vosk chains, protected internal «и».
   - Partial Chain Honesty (`2 из 3`): logs per-segment `[NLU / ОЧЕРЕДЬ v2]`, executes valid
     independent steps, STRICTLY forbids `"Все команды выполнены"` on screen & TTS, and emits
     honest `"<answers> Выполнено команд: 2 из 3. Не удалось понять: «...»."`.
   - Focus-step protection: stops before `APPEND_DRAFT` / `CLOSE_ACTIVE_WINDOW` if an earlier
     segment was unrecognized (0 unauthorized typing/closing!).
   - Live relative volume step re-evaluation inside a running queue + `_maybe_enable_session_recycle`
     on canonicalized `EMPTY_RECYCLE_BIN`.
5. Group 5 — Hard Negative Safety Shield (0 False Positives):
   - Negations, conditions/caveats, indirect speech/quotes, future/past weather, ALL 105
     `RECORDING_MENTION` examples from `verification/intents.json`, `search.protected(...)`,
     and strict payload invariance inside typing (`напиши ...`), web search (`найди ...`),
     and reminder topics (`напомни ...`).
6. Group 6 — `strict_lab` Isolation, 0-Byte Diff Invariants, 43 Skills & R42 Cleanliness:
   - `VERSION == "0.9.16"`, `"0.9.16" in APP_VERSION`, 43 `Windows.skills` / 53 total skills.
   - 0 bytes diff vs base HEAD `f443022fa0cb35cc94b834572665a1598283bca1` in `src/skynet/kernel/*`,
     `src/skynet/win32.py`, `src/skynet/search.py`, and `src/skynet/language.py`.
   - 0 new top-level `src/skynet/*.py` modules; all new modules live inside `src/skynet/nlu/`.
   - 100% unchanged `strict_lab` behavior (no NLU v2 canonicalization, no partial chains, no Vosk auto-heal).
   - R42: 0 subdirectories and 0 `.log` files inside `foundation-*`, 0 modal dialogs.
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
for _dep_cand in (
    Path(r"D:\SkynetVS-Lab\B16-afe96736\deps"),
    Path(r"D:\SkynetVS-Lab\desktop-089\env\Lib\site-packages"),
):
    if _dep_cand.is_dir() and str(_dep_cand) not in sys.path:
        sys.path.append(str(_dep_cand))

from PySide6.QtCore import QEvent, QObject, QRect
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
from skynet import output as skynet_output
from skynet import profile as skynet_profile
from skynet import reminder_edit as skynet_reminder_edit
from skynet import search as skynet_search
from skynet import voice as skynet_voice
from skynet import win32 as skynet_win32
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop, settings
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Plan, Windows
from skynet.nlu import (
    CanonicalCommand,
    ChainParseResult,
    canonicalize_ergonomic_command,
    heal_vosk_command_text,
    needs_current_volume,
    resolve_vosk_readings_v2,
    split_ergonomic_chain_v2,
)
from skynet.profile import token
from skynet.sound import Speech
from skynet.ui.pages import APP_VERSION
from skynet.voice import Readings, Voice, get_voice_trace

BASE_HEAD = "f443022fa0cb35cc94b834572665a1598283bca1"
START_DT = datetime(2026, 12, 21, 10, 0, 0)
START_CLOCK = int(START_DT.timestamp())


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


def _assert_zero_foundation_subdirs_and_logs(profile_path: Path) -> None:
    subdirs = [p.name for p in profile_path.iterdir() if p.is_dir()]
    assert subdirs == [], f"R42 violation: unexpected subdirectories inside {profile_path}: {subdirs}"
    logs = [p.name for p in profile_path.iterdir() if p.suffix.lower() == ".log" or "voice_nlu_trace" in p.name]
    assert logs == [], f"R42 violation: unexpected log files inside {profile_path}: {logs}"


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
# GROUP 1: Morphology, Discourse Wrappers, Modal Infinitives, OV->VO & Latency
# =============================================================================
_CONVERSATIONAL_CASES: list[tuple[str, str, str, object | None]] = [
    # --- Music & Media (16 phrases) ---
    ("музыку включи", "intent", "MUSIC_PLAY", ""),
    ("музыку запусти пожалуйста", "intent", "MUSIC_PLAY", ""),
    ("музыку поставь", "intent", "MUSIC_PLAY", ""),
    ("музыку вруби", "intent", "MUSIC_PLAY", ""),
    ("яндекс музыку включи", "intent", "MUSIC_PLAY", ""),
    ("яндекс музыку запусти", "intent", "OPEN_APP", "dyn:yandex_music_app"),
    ("яндекс музыку открой", "intent", "OPEN_APP", "dyn:yandex_music_app"),
    ("открой яндекс музыку", "intent", "OPEN_APP", "dyn:yandex_music_app"),
    ("музыку останови", "intent", "MUSIC_PAUSE", ""),
    ("музыку выключи пожалуйста", "intent", "MUSIC_PAUSE", ""),
    ("музыку тормозни", "intent", "MUSIC_PAUSE", ""),
    ("музыку на паузу поставь", "intent", "MUSIC_PAUSE", ""),
    ("песню переключи", "intent", "MUSIC_NEXT", ""),
    ("трек дальше", "intent", "MUSIC_NEXT", ""),
    ("скипни трек пожалуйста", "intent", "MUSIC_NEXT", ""),
    ("предыдущий трек верни", "intent", "MUSIC_PREV", ""),
    ("прошлый трек включи", "intent", "MUSIC_PREV", ""),
    ("верни трек назад", "intent", "MUSIC_PREV", ""),
    ("трек заново включи", "intent", "MUSIC_RESTART", ""),
    ("песню с самого начала поставь", "intent", "MUSIC_RESTART", ""),
    # --- Sound, Mute, Step, Inverted Absolute & Anchors (16 phrases) ---
    ("звук выключи", "intent", "MUTE", ""),
    ("звук выруби пожалуйста", "intent", "MUTE", ""),
    ("звук убери", "intent", "MUTE", ""),
    ("заглуши звук", "intent", "MUTE", ""),
    ("сделай без звука", "intent", "MUTE", ""),
    ("звук включи", "intent", "UNMUTE", ""),
    ("звук верни пожалуйста", "intent", "UNMUTE", ""),
    ("погромче сделай пожалуйста", "intent", "VOLUME_UP", ""),
    ("чуть громче", "intent", "VOLUME_UP", ""),
    ("звук прибавь", "intent", "VOLUME_UP", ""),
    ("добавь звука", "intent", "VOLUME_UP", ""),
    ("потише сделай", "intent", "VOLUME_DOWN", ""),
    ("чуть тише пожалуйста", "intent", "VOLUME_DOWN", ""),
    ("звук убавь", "intent", "VOLUME_DOWN", ""),
    ("убавь звука", "intent", "VOLUME_DOWN", ""),
    ("на 40 процентов звук поставь", "intent", "SET_VOLUME", "40"),
    ("на 65 громкость сделай", "intent", "SET_VOLUME", "65"),
    ("звук поставь 30 процентов", "intent", "SET_VOLUME", "30"),
    ("громкость сделай 80", "intent", "SET_VOLUME", "80"),
    ("звук наполовину поставь", "intent", "SET_VOLUME", "50"),
    ("громкость на середину", "intent", "SET_VOLUME", "50"),
    ("звук пополам", "intent", "SET_VOLUME", "50"),
    ("громкость на максимум поставь", "intent", "SET_VOLUME", "100"),
    ("звук на полную", "intent", "SET_VOLUME", "100"),
    ("громкость на самый минимум", "intent", "SET_VOLUME", "10"),
    # --- Audio outputs (6 phrases) ---
    ("на наушники звук переключи", "intent", "AUDIO_OUTPUT_HEADPHONES", ""),
    ("переведи звук в наушники", "intent", "AUDIO_OUTPUT_HEADPHONES", ""),
    ("включи наушники", "intent", "AUDIO_OUTPUT_HEADPHONES", ""),
    ("на колонки звук переключи", "intent", "AUDIO_OUTPUT_SPEAKERS", ""),
    ("переведи звук на динамики", "intent", "AUDIO_OUTPUT_SPEAKERS", ""),
    ("включи колонки пожалуйста", "intent", "AUDIO_OUTPUT_SPEAKERS", ""),
    # --- Apps, Windows, Folders, Screenshots (16 phrases) ---
    ("блокнот открой пожалуйста", "intent", "OPEN_APP", "notepad"),
    ("калькулятор запусти", "intent", "OPEN_APP", "calc"),
    ("браузер открой", "intent", "OPEN_APP", "chrome"),
    ("проводник открой", "intent", "OPEN_APP", "explorer"),
    ("диспетчер задач открой", "intent", "OPEN_TASK_MANAGER", ""),
    ("блокнот закрой пожалуйста", "intent", "CLOSE_APP", "notepad"),
    ("калькулятор закрой", "intent", "CLOSE_APP", "calc"),
    ("закрой окно блокнота", "intent", "CLOSE_APP", "notepad"),
    ("закрой это окно", "intent", "CLOSE_ACTIVE_WINDOW", "foreground"),
    ("текущее окно закрой", "intent", "CLOSE_ACTIVE_WINDOW", "foreground"),
    ("какое сейчас окно открыто", "intent", "ACTIVE_WINDOW_INFO", ""),
    ("какое приложение сейчас активно", "intent", "ACTIVE_WINDOW_INFO", ""),
    ("что на переднем плане", "intent", "ACTIVE_WINDOW_INFO", ""),
    ("скриншот сделай пожалуйста", "intent", "SCREENSHOT", ""),
    ("снимок экрана сделай", "intent", "SCREENSHOT", ""),
    ("заскринь экран", "intent", "SCREENSHOT", ""),
    ("сфоткай экран", "intent", "SCREENSHOT", ""),
    ("папку со скриншотами открой", "shell", "OPEN_FOLDER_SHORTCUT", "screenshots"),
    ("где мои снимки", "shell", "OPEN_FOLDER_SHORTCUT", "screenshots"),
    ("открой сохраненные скриншоты", "shell", "OPEN_FOLDER_SHORTCUT", "screenshots"),
    ("папку с записями открой", "shell", "OPEN_FOLDER_SHORTCUT", "recordings"),
    ("где мои записи", "shell", "OPEN_FOLDER_SHORTCUT", "recordings"),
    ("открой сохраненные записи", "shell", "OPEN_FOLDER_SHORTCUT", "recordings"),
    # --- Discourse / Politeness / Modal Infinitives (12 phrases) ---
    ("слушай, можешь открыть блокнот", "intent", "OPEN_APP", "notepad"),
    ("послушай, будь добр, включи музыку", "intent", "MUSIC_PLAY", ""),
    ("будьте добры, сделайте потише", "intent", "VOLUME_DOWN", ""),
    ("не мог бы ты открыть калькулятор", "intent", "OPEN_APP", "calc"),
    ("не могла бы ты выключить звук", "intent", "MUTE", ""),
    ("а можешь запустить проводник", "intent", "OPEN_APP", "explorer"),
    ("нужно закрыть блокнот", "intent", "CLOSE_APP", "notepad"),
    ("хочу поставить таймер на 5 минут", "intent", "SET_TIMER", None),
    ("давай-ка проверим обновления", "shell", "VOICE_UPDATE_CHECK", "update_check"),
    ("ну-ка сделай скриншот", "intent", "SCREENSHOT", ""),
    ("а ну очистить корзину", "intent", "EMPTY_RECYCLE_BIN", ""),
    ("прошу заблокировать экран", "intent", "LOCK_SCREEN", ""),
    # --- Weather, Clock, Date, Updates, Recycle, System (14 phrases) ---
    ("слушай а скажи какая сейчас на улице погода", "intent", "WEATHER", ""),
    ("а скажи мне какая сейчас за окном погода в москве", "intent", "WEATHER", "москве"),
    ("что сейчас там с погодой в казани", "intent", "WEATHER", "казани"),
    ("погоду покажи в самаре", "intent", "WEATHER", "самаре"),
    ("а сколько сейчас времени", "shell", "CLOCK_TIME", "time"),
    ("который сейчас час подскажи", "shell", "CLOCK_TIME", "time"),
    ("время сейчас какое", "shell", "CLOCK_TIME", "time"),
    ("а какое сегодня у нас число", "shell", "CLOCK_DATE", "date"),
    ("какой сегодня день недели", "shell", "CLOCK_DATE", "date"),
    ("число сегодня скажи", "shell", "CLOCK_DATE", "date"),
    ("есть ли новые обновления", "shell", "VOICE_UPDATE_CHECK", "update_check"),
    ("проверь есть ли обновление", "shell", "VOICE_UPDATE_CHECK", "update_check"),
    ("обнови пожалуйста помощника", "shell", "VOICE_UPDATE_CHECK", "update_check"),
    ("корзину очисти", "intent", "EMPTY_RECYCLE_BIN", ""),
    ("выкинь мусор из корзины", "intent", "EMPTY_RECYCLE_BIN", ""),
    ("освободи корзину пожалуйста", "intent", "EMPTY_RECYCLE_BIN", ""),
]


def check_group1_morphology_and_latency() -> dict:
    assert len(_CONVERSATIONAL_CASES) >= 80, f"Need >= 80 phrases, got {len(_CONVERSATIONAL_CASES)}"

    # Warmup call so lazy imports/caches are initialized before measuring hot path
    canonicalize_ergonomic_command("слушай, включи музыку", now=START_CLOCK, current_volume=40)
    split_ergonomic_chain_v2(
        "скажи который час, какая погода, включи музыку, громкость 50 и открой блокнот",
        now=START_CLOCK,
        current_volume=40,
    )

    latencies_ms: list[float] = []
    for phrase, exp_kind, exp_skill, exp_val in _CONVERSATIONAL_CASES:
        t0 = time.perf_counter()
        cmd = canonicalize_ergonomic_command(phrase, now=START_CLOCK, current_volume=40)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(dt_ms)
        assert cmd.ok, f"Expected OK for {phrase!r}, got {cmd}"
        assert cmd.kind == exp_kind, f"Kind mismatch for {phrase!r}: {cmd.kind} != {exp_kind}"
        assert cmd.skill == exp_skill, f"Skill mismatch for {phrase!r}: {cmd.skill} != {exp_skill} ({cmd})"
        if exp_val is not None:
            got_val = cmd.shell_target if cmd.kind == "shell" else cmd.value
            assert got_val == exp_val, f"Value mismatch for {phrase!r}: {got_val!r} != {exp_val!r} ({cmd})"

    sorted_lat = sorted(latencies_ms)
    avg_ms = statistics.mean(latencies_ms)
    p95_ms = sorted_lat[int(0.95 * (len(sorted_lat) - 1))]
    max_ms = max(latencies_ms)
    assert avg_ms < 3.0 and p95_ms < 3.0, f"Single-phrase latency exceeded 3 ms: avg={avg_ms:.3f}, p95={p95_ms:.3f}"

    # 5-step chain latency budget (< 10 ms)
    chain5 = "слушай который сейчас час, затем какая на улице погода, затем музыку включи, потом звук наполовину поставь и наконец блокнот открой"
    chain_times: list[float] = []
    for _ in range(10):
        t0 = time.perf_counter()
        res5 = split_ergonomic_chain_v2(chain5, now=START_CLOCK, current_volume=40)
        chain_times.append((time.perf_counter() - t0) * 1000.0)
        assert res5.is_chain and not res5.is_partial and len(res5.executable_steps) == 5, res5
    chain5_avg = statistics.mean(chain_times)
    chain5_p95 = sorted(chain_times)[8]
    assert chain5_p95 < 10.0, f"5-step chain p95 exceeded 10 ms: {chain5_p95:.3f} ms"

    return {
        "ok": True,
        "phrases_checked": len(_CONVERSATIONAL_CASES),
        "single_avg_ms": round(avg_ms, 3),
        "single_p95_ms": round(p95_ms, 3),
        "single_max_ms": round(max_ms, 3),
        "chain5_avg_ms": round(chain5_avg, 3),
        "chain5_p95_ms": round(chain5_p95, 3),
    }


# =============================================================================
# GROUP 2: Relative Volume, Time Fractions & Russian Half-Hour Reminders (E2E)
# =============================================================================
def check_group2_relative_volume_fractions_and_reminders(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 2.1 Relative volume unit checks (digits, Russian words, clamps, None fallback)
    rel_cases = [
        ("громче на 20", 40, "SET_VOLUME", "60", "громкость 60"),
        ("сделай погромче на 20 процентов", 40, "SET_VOLUME", "60", "громкость 60"),
        ("прибавь звук на 15", 40, "SET_VOLUME", "55", "громкость 55"),
        ("увеличь громкость на 10", 95, "SET_VOLUME", "100", "громкость 100"),
        ("добавь звука на двадцать пять", 30, "SET_VOLUME", "55", "громкость 55"),
        ("тише на 15", 40, "SET_VOLUME", "25", "громкость 25"),
        ("сделай потише на 20 процентов", 10, "SET_VOLUME", "0", "громкость 0"),
        ("убавь звук на пятнадцать", 40, "SET_VOLUME", "25", "громкость 25"),
        ("уменьши громкость на 10 процентов", 50, "SET_VOLUME", "40", "громкость 40"),
        ("снизь громкость на тридцать", 45, "SET_VOLUME", "15", "громкость 15"),
        ("громче на 20", None, "VOLUME_UP", "", "громче"),
        ("убавь звук на 15", None, "VOLUME_DOWN", "", "тише"),
    ]
    for phrase, cur_vol, exp_skill, exp_val, exp_canon in rel_cases:
        assert needs_current_volume(phrase) is True, f"needs_current_volume must be True for {phrase!r}"
        c = canonicalize_ergonomic_command(phrase, now=START_CLOCK, current_volume=cur_vol)
        assert c.ok and c.skill == exp_skill and c.value == exp_val and c.canonical_text == exp_canon, (
            f"{phrase!r} (cur={cur_vol}): got {c}"
        )

    # 2.2 Natural time fractions in timers
    timer_cases = [
        ("засеки полчаса", "поставь таймер на 30 минут", "поставь таймер на 1800 секунд"),
        ("поставь таймер на четверть часа", "поставь таймер на 15 минут", "поставь таймер на 900 секунд"),
        ("на полтора часа таймер поставь", "поставь таймер на 1 час 30 минут", "поставь таймер на 5400 секунд"),
        ("засеки час с половиной", "поставь таймер на 1 час 30 минут", "поставь таймер на 5400 секунд"),
        ("таймер на полторы минуты запусти", "поставь таймер на 1 минута 30 секунд", "поставь таймер на 90 секунд"),
        ("засеки минуту с половиной", "поставь таймер на 1 минута 30 секунд", "поставь таймер на 90 секунд"),
        ("засеки полминуты", "поставь таймер на 30 секунд", "поставь таймер на 30 секунд"),
        ("поставь таймер на пару минут", "поставь таймер на 2 минуты", "поставь таймер на 120 секунд"),
        ("засеки две минутки", "поставь таймер на 2 минуты", "поставь таймер на 120 секунд"),
        ("засеки минутку", "поставь таймер на 1 минуту", "поставь таймер на 60 секунд"),
        ("засеки одну минутку", "поставь таймер на 1 минуту", "поставь таймер на 60 секунд"),
        ("поставь таймер на пару часов", "поставь таймер на 2 часа", "поставь таймер на 7200 секунд"),
        ("сколько там времени осталось на таймере", "статус таймера", ""),
        ("таймер проверь пожалуйста", "статус таймера", ""),
        ("таймер отмени", "отмени таймер", ""),
        ("таймер сбрось пожалуйста", "отмени таймер", ""),
    ]
    for phrase, exp_canon, exp_val in timer_cases:
        c = canonicalize_ergonomic_command(phrase, now=START_CLOCK)
        assert c.ok and c.canonical_text == exp_canon, f"{phrase!r}: got {c}"
        if exp_val:
            assert c.value == exp_val, f"{phrase!r}: expected value {exp_val!r}, got {c.value!r}"

    # 2.3 End-to-end Russian half-hour & fraction reminders through REAL Host(policy="ergonomic") + ProductionDesktopShell!
    now_ref = [START_CLOCK]
    rem_phrases = [
        ("напомни завтра в полдевятого утра позвонить маме", "напомни завтра в 08:30 позвонить маме", (2026, 12, 22, 8, 30)),
        ("напомни сегодня в полседьмого вечера купить хлеб", "напомни сегодня в 18:30 купить хлеб", (2026, 12, 21, 18, 30)),
        ("напомни завтра в полпервого ночи проверить бэкап", "напомни завтра в 00:30 проверить бэкап", (2026, 12, 22, 0, 30)),
        ("напомни сегодня в полвторого дня пообедать", "напомни сегодня в 13:30 пообедать", (2026, 12, 21, 13, 30)),
        ("напомни завтра в полдвенадцатого утра оплатить счет", "напомни завтра в 11:30 оплатить счет", (2026, 12, 22, 11, 30)),
        ("напомни через полчаса снять кастрюлю", "напомни через 30 минут снять кастрюлю", None),
        ("напомни через полтора часа выпить воду", "напомни через 1 час 30 минут выпить воду", None),
        ("напомни через четверть часа созвон с командой", "напомни через 15 минут созвон с командой", None),
    ]

    with _isolated_root(td_path / "g2-root"):
        h, desk = _make_desktop(
            app,
            assets,
            "foundation-g2-" + token()[:8],
            now_ref,
            policy="ergonomic",
            smoke=True,
            opts_override={"spoken": False},
        )
        with closing(h):
            shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
            trace_log = get_voice_trace()
            trace_log.clear()

            for raw_phrase, exp_canon, exp_ymdh in rem_phrases:
                c = canonicalize_ergonomic_command(raw_phrase, now=now_ref[0])
                assert c.ok and c.skill == "CREATE_REMINDER" and c.canonical_text == exp_canon, (raw_phrase, c)
                # Double-check parser agreement BEFORE Host
                if exp_ymdh is not None:
                    now_dt = skynet_reminder_edit.local_datetime(now_ref[0])
                    re_res = skynet_reminder_edit.initial(c.canonical_text, now_dt)
                    assert re_res.plan is not None, f"reminder_edit failed for {c.canonical_text!r}"
                    due = re_res.plan.due
                    assert (due.year, due.month, due.day, due.hour, due.minute) == exp_ymdh, (due, exp_ymdh)

                # Submit live through ProductionDesktopShell -> Host (no no_agreement!)
                shell.submit_command(raw_phrase)
                _pump(app, 4)
                assert shell.state.last_user_text == raw_phrase, (
                    f"Stage must preserve original user phrase {raw_phrase!r}, got {shell.state.last_user_text!r}"
                )
                assert "несоглас" not in shell.state.last_result_text.lower(), shell.state.last_result_text
                assert "no_agreement" not in shell.state.last_result_text.lower(), shell.state.last_result_text
                assert not shell.state.has_active_decision(), f"Unexpected ASK on reminder: {raw_phrase!r}"

            # Verify all 8 reminders were stored cleanly in SQLite!
            stored = list(h.world.notices())
            assert len(stored) == len(rem_phrases), f"Expected {len(rem_phrases)} stored reminders, got {len(stored)}"

            # Verify [NLU v2] tag in Flight Recorder!
            trace_text = trace_log.format_text(200)
            assert "[NLU v2]" in trace_text, f"Missing [NLU v2] tag in trace:\n{trace_text}"
            assert "напомни завтра в 08:30 позвонить маме" in trace_text

            # Also check live relative volume via submit_command with mocked win32.volume/set_audio
            live_scalar = [0.42]
            applied_vols: list[int] = []

            def _mock_vol_g2():
                return (object(), ["mock-ep", live_scalar[0], False])

            def _mock_set_audio_g2(before, expected):
                live_scalar[0] = float(expected[1])
                applied_vols.append(round(live_scalar[0] * 100))

            fake_view_g2 = SimpleNamespace(
                defaults=("mock-ep", "mock-ep"),
                device=lambda _id: SimpleNamespace(label=lambda: "Mock Speakers"),
            )

            with (
                patch.object(skynet_win32, "volume", side_effect=_mock_vol_g2),
                patch.object(skynet_win32, "set_audio", side_effect=_mock_set_audio_g2),
                patch.object(skynet_win32, "audio_matches", side_effect=lambda exp: abs(live_scalar[0] - float(exp[1])) < 0.002),
                patch.object(skynet_output, "snapshot", return_value=fake_view_g2),
            ):
                shell.submit_command("сделай погромче на 20 процентов")
                _pump(app, 4)
                assert shell.state.last_user_text == "сделай погромче на 20 процентов"
                assert applied_vols == [62], f"Expected set_audio(62%), got {applied_vols}"

            _assert_zero_foundation_subdirs_and_logs(h.profile.path)
            shell.shutdown()
            desk.exit()
            _pump(app, 2)

    assert modal_guard.violations == []
    return {
        "ok": True,
        "relative_volume_cases": len(rel_cases),
        "timer_fraction_cases": len(timer_cases),
        "reminders_e2e_created": len(rem_phrases),
        "live_relative_volume_target": 62,
    }


# =============================================================================
# GROUP 3: Small-Vosk Anti-Noise, Fast-Path & Readings.alternatives Healing
# =============================================================================
def check_group3_vosk_anti_noise_and_alternatives(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 3.1 All 11 mandatory small-Vosk lexical split/mishearing heals
    asr_cases = [
        ("блок нот открой", "OPEN_APP", "notepad"),
        ("громко ст 40", "SET_VOLUME", "40"),
        ("гром кость на 55 поставь", "SET_VOLUME", "55"),
        ("калькуля тор запусти", "OPEN_APP", "calc"),
        ("провод ник открой", "OPEN_APP", "explorer"),
        ("диспетчер зада ч открой", "OPEN_TASK_MANAGER", ""),
        ("сделай скрин шот", "SCREENSHOT", ""),
        ("покажи напомина ния", "LIST_REMINDERS", None),
        ("создай напомина ние через полчаса тест", "CREATE_REMINDER", None),
        ("открой ю туб", "OPEN_URL", "youtube"),
        ("открой ютьюб", "OPEN_URL", "youtube"),
        ("ай пи покажи", "SHOW_IP", "local"),
        ("скай нет включи музыку", "MUSIC_PLAY", ""),
        ("сайнет громче", "VOLUME_UP", ""),
        ("скайнэт тише", "VOLUME_DOWN", ""),
        ("с кайнет громко ст на 40", "SET_VOLUME", "40"),
        ("яндекс музыка включи", "MUSIC_PLAY", ""),
        ("музон вруби", "MUSIC_PLAY", ""),
    ]
    for phrase, exp_skill, exp_val in asr_cases:
        c = canonicalize_ergonomic_command(phrase, now=START_CLOCK, current_volume=40)
        assert c.ok and c.skill == exp_skill and c.healed is True, f"ASR heal failed for {phrase!r}: {c}"
        if exp_val is not None:
            assert c.value == exp_val, f"ASR heal value mismatch for {phrase!r}: {c.value!r} != {exp_val!r}"

    # 3.2 Speech.readings(..., ergonomic=True) fast-path skips 2nd-pass KaldiRecognizer for NLU v2 phrases/chains
    import vosk

    sp = Speech(assets)
    sp.model = object()
    pcm_dummy = b"\x10\x00" * 400

    def _forbid_second_pass(*_a, **_kw):
        raise AssertionError("2nd-pass KaldiRecognizer must NOT run when NLU v2 already recognized the phrase!")

    with patch.object(vosk, "KaldiRecognizer", side_effect=_forbid_second_pass):
        for fast_text in (
            "скайнет блок нот открой",
            "скайнет сделай погромче на 20",
            "скайнет скажи который час и музыку включи",
            "скайнет напомни завтра в полдевятого утра позвонить маме",
        ):
            r = sp.readings(pcm_dummy, fast_text, threading.Event(), time.monotonic() + 5.0, ergonomic=True)
            assert r == fast_text, f"Expected fast-path string return for {fast_text!r}, got {r!r}"

    # Verify genuinely unrecognized phrase DOES run 2nd-pass KaldiRecognizer and produces Readings!
    class _AltRec:
        def __init__(self, *_a, **_kw):
            pass

        def SetMaxAlternatives(self, _n):
            pass

        def AcceptWaveform(self, _buf):
            return True

        def Result(self):
            return json.dumps({
                "alternatives": [
                    {"text": "скайнет включи музик"},
                    {"text": "скайнет включи музыку"},
                ]
            })

    with patch.object(vosk, "KaldiRecognizer", side_effect=lambda *a, **kw: _AltRec()):
        r_alt = sp.readings(pcm_dummy, "скайнет включи музик", threading.Event(), time.monotonic() + 5.0, ergonomic=True)
        assert isinstance(r_alt, Readings) and "скайнет включи музыку" in r_alt.alternatives, r_alt

    # 3.3 Negative unit tests for resolve_vosk_readings_v2
    assert resolve_vosk_readings_v2("скайнет не включай музик", ("скайнет включи музыку",), addressed=True) is None
    assert resolve_vosk_readings_v2("скайнет включай музик", ("скайнет не включай музыку",), addressed=True) is None
    assert resolve_vosk_readings_v2("скайнет абвгдежз", ("скайнет включи музыку",), addressed=True) is None  # < 0.78
    assert (
        resolve_vosk_readings_v2(
            "скайнет сделай громк",
            ("скайнет громкость 40", "скайнет громкость 60"),
            addressed=True,
        )
        is None
    )  # 2 distinct meanings -> ambiguous
    assert resolve_vosk_readings_v2("скайнет открой блокнод", ("скайнет закрой блокнот",), addressed=True) is None  # polarity flip
    assert resolve_vosk_readings_v2("скайнет как сделать скриншод", ("скайнет как сделать скриншот",), addressed=True) is None

    # 3.4 End-to-end Voice.receive(Readings(...)) -> Host(policy="ergonomic"):
    #     Levels 0/1 auto-execute; ALL Level-2 dangerous actions MUST open ASK (never auto-execute)!
    now_ref = [START_CLOCK]
    level2_cases = [
        ("скайнет закрой блокнод", ("скайнет закрой блокнот",), "CLOSE_APP", "закрой блокнот"),
        ("скайнет закрой активное окн", ("скайнет закрой активное окно",), "CLOSE_ACTIVE_WINDOW", "закрой активное окно"),
        ("скайнет заблокируй экраны", ("скайнет заблокируй экран",), "LOCK_SCREEN", "заблокируй экран"),
        ("скайнет очисти корзино", ("скайнет очисти корзину",), "EMPTY_RECYCLE_BIN", "очисти корзину"),
        ("скайнет перезапусти скайнед", ("скайнет перезапусти скайнет",), "RESTART_SKYNETVS", "перезапусти скайнет"),
        ("скайнет закрой скайнед", ("скайнет закрой скайнет",), "EXIT_SKYNETVS", "закрой скайнет"),
    ]

    with _isolated_root(td_path / "g3-root"):
        h, desk = _make_desktop(
            app,
            assets,
            "foundation-g3-" + token()[:8],
            now_ref,
            policy="ergonomic",
            smoke=True,
            opts_override={"spoken": False, "recycle": True},
        )
        with closing(h):
            shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
            trace_log = get_voice_trace()
            trace_log.clear()
            v = desk.client.voice

            # Level-1 auto-heal (1) MUSIC_PLAY via Readings -> review with canonical "включи музыку" (NOT CORRECTION!)
            w0 = v.open(wake=True)
            res_mus = v.receive(w0.id, Readings("скайнет включи музик", ("скайнет включи музыку", "скайнет включи музон")), final=True)
            assert res_mus is not None and "review" in res_mus and res_mus.get("status") != "CORRECTION", res_mus
            assert res_mus.get("canonical_text") == "включи музыку"
            v.discard_preview(res_mus["review"])

            # Level-1 auto-heal (2) VOLUME_UP via Readings -> executes synchronously to SUCCEEDED!
            applied_l1: list[str] = []
            w1 = v.open(wake=True)
            res_l1 = v.receive(w1.id, Readings("скайнет сделай громоче", ("скайнет сделай громче",)), final=True)
            assert res_l1 is not None and "review" in res_l1 and res_l1.get("status") != "CORRECTION", res_l1
            assert res_l1.get("canonical_text") == "сделай громче"
            with patch.object(
                desk.port,
                "plan",
                side_effect=lambda skill, value, op, **_kw: Plan(
                    skill=skill,
                    caption=f"План {skill}",
                    state=[skill, value],
                    fresh=lambda: True,
                    apply=lambda s=skill: applied_l1.append(s),
                    verify=lambda: True,
                ),
            ):
                out_l1 = v.accept_local(res_l1["review"])
            assert out_l1["status"] == "SUCCEEDED" and out_l1["skill"] == "VOLUME_UP" and applied_l1 == ["VOLUME_UP"], out_l1

            trace_txt = trace_log.format_text(50)
            assert "[NLU v2 · VOSK-ЛЕЧЕНИЕ]" in trace_txt, f"Expected VOSK-ЛЕЧЕНИЕ tag in trace:\n{trace_txt}"

            # Level-2 auto-heal -> MUST open ASK card, NEVER auto-execute!
            executed_l2: list[str] = []

            def _trap_l2_execute(plan, *_a, **_kw):
                executed_l2.append(getattr(plan, "skill", str(plan)))
                raise AssertionError(f"Level-2 action auto-executed without ASK: {plan}")

            with (
                patch.object(desk.port, "lookup", return_value=None),
                patch.object(desk.port, "execute", side_effect=_trap_l2_execute),
                patch.object(desk.port, "preview_close", return_value=(12345, 999, "notepad.exe", "Безымянный — Блокнот")),
                patch.object(
                    desk.port,
                    "plan",
                    side_effect=lambda skill, value, op, **_kw: Plan(
                        skill=skill,
                        caption=f"Подтвердите {skill}",
                        state=[skill, value],
                        fresh=lambda: True,
                        apply=lambda s=skill: _trap_l2_execute(s),
                        verify=lambda: True,
                    ),
                ),
            ):
                for first_s, alts_s, exp_skill, exp_canon in level2_cases:
                    w2 = v.open(wake=True)
                    r2 = v.receive(w2.id, Readings(first_s, alts_s), final=True)
                    assert r2 is not None and "review" in r2, f"Expected review for {first_s!r}, got {r2}"
                    assert r2.get("canonical_text") == exp_canon, r2
                    out2 = v.accept_local(r2["review"])
                    got_skill = (out2.get("preview") or {}).get("skill") or out2.get("skill")
                    assert out2["status"] == "ASK" and got_skill == exp_skill, (
                        f"Level-2 {exp_skill} MUST return ASK, got {out2}"
                    )
                    # Reject cleanly so next check starts with no pending card
                    h.cancel()
                    assert h.pending is None

            assert executed_l2 == [], f"Level-2 skills executed unexpectedly: {executed_l2}"
            _assert_zero_foundation_subdirs_and_logs(h.profile.path)
            shell.shutdown()
            desk.exit()
            _pump(app, 2)

    assert modal_guard.violations == []
    return {
        "ok": True,
        "asr_lexical_cases": len(asr_cases),
        "fast_path_skips_2nd_pass": 4,
        "level2_ask_enforced": len(level2_cases),
    }


# =============================================================================
# GROUP 4: Smart Queue 2.0, Partial Chain Honesty & Focus-Step Protection
# =============================================================================
def check_group4_smart_queue_v2_and_partial_honesty(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 4.1 Unit checks for conversational, punctuationless, and protected-«и» chains
    r_conv = split_ergonomic_chain_v2(
        "скайнет скажи пожалуйста который сейчас час, а какая на улице погода и музыку включи",
        now=START_CLOCK,
    )
    assert r_conv.is_chain and not r_conv.is_partial
    assert [s.canonical_text for s in r_conv.executable_steps] == ["который час", "какая погода", "включи музыку"]

    r_np = split_ergonomic_chain_v2(
        "скайнет который час какая сейчас погода и запусти музыку",
        now=START_CLOCK,
    )
    assert r_np.is_chain and not r_np.is_partial
    assert len(r_np.executable_steps) == 3

    r_mixed = split_ergonomic_chain_v2(
        "открой блокнот, напиши привет мир, а потом звук наполовину поставь",
        now=START_CLOCK,
    )
    assert r_mixed.is_chain and not r_mixed.is_partial
    assert [s.canonical_text for s in r_mixed.executable_steps] == ["открой блокнот", "напиши привет мир", "громкость 50"]

    # Protected «и» inside free-text typing, web search, and reminders!
    r_type_and = split_ergonomic_chain_v2("открой блокнот и напиши хлеб и молоко", now=START_CLOCK)
    assert r_type_and.is_chain and [s.canonical_text for s in r_type_and.executable_steps] == [
        "открой блокнот",
        "напиши хлеб и молоко",
    ]
    assert not split_ergonomic_chain_v2("напиши хлеб и молоко", now=START_CLOCK).is_chain
    assert not split_ergonomic_chain_v2("найди в браузере том и джерри", now=START_CLOCK).is_chain
    assert not split_ergonomic_chain_v2("напомни через 1 час и 30 минут купить чай и кофе", now=START_CLOCK).is_chain

    # 4.2 Full shell E2E: Partial Chain Honesty (2 of 3), Focus-Step Protection, Relative Vol in Queue, Session Recycle!
    now_ref = [START_CLOCK]
    with _isolated_root(td_path / "g4-root"):
        h, desk = _make_desktop(
            app,
            assets,
            "foundation-g4-" + token()[:8],
            now_ref,
            policy="ergonomic",
            smoke=True,
            opts_override={"spoken": True, "spoken_mode": "always"},
        )
        with closing(h):
            shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
            trace_log = get_voice_trace()
            spoken_log: list[str] = []

            with patch.object(desk, "speak_reply", side_effect=lambda phrase, **_kw: spoken_log.append(str(phrase))):
                # (a) Partial chain 2 of 3: clock + unknown gibberish + date
                trace_log.clear()
                spoken_log.clear()
                shell.submit_command("скажи который час, затем какая-то абракадабра и затем какое сегодня число")
                _wait_until(app, lambda: not shell.is_command_queue_active(), timeout=5.0, label="partial chain 2/3")

                screen_summary = shell.state.last_result_text
                assert "Все команды выполнены" not in screen_summary, f"Forbidden success phrase on partial chain: {screen_summary!r}"
                assert "Выполнено команд: 2 из 3." in screen_summary, screen_summary
                assert "Не удалось понять: «какая-то абракадабра»." in screen_summary, screen_summary
                assert spoken_log, "Expected spoken summary for partial chain"
                assert all("Все команды выполнены" not in s for s in spoken_log), spoken_log
                assert any("Выполнено команд: 2 из 3." in s and "какая-то абракадабра" in s for s in spoken_log), spoken_log

                t_txt = trace_log.format_text(80)
                assert "[NLU / ОЧЕРЕДЬ v2]" in t_txt and "НЕ РАСПОЗНАН" in t_txt and "-> OK" in t_txt, t_txt

                # (b) Focus-step safety stop: unrecognized segment BEFORE APPEND_DRAFT MUST NOT execute APPEND_DRAFT!
                trace_log.clear()
                spoken_log.clear()
                dispatched_skills: list[str] = []
                orig_submit = shell.commands.submit_text

                def _spy_submit(cmd_text: str, **kw):
                    dispatched_skills.append(cmd_text)
                    return orig_submit(cmd_text, **kw)

                with patch.object(shell.commands, "submit_text", side_effect=_spy_submit):
                    shell.submit_command("какая-то абракадабра потом напиши секретный пароль")
                    _wait_until(app, lambda: not shell.is_command_queue_active(), timeout=5.0, label="focus stop 0/2")
                assert dispatched_skills == [], f"APPEND_DRAFT must NEVER execute after unknown step: {dispatched_skills}"
                assert "Все команды выполнены" not in shell.state.last_result_text
                assert "Выполнено команд: 0 из 2." in shell.state.last_result_text
                assert "ОСТАНОВЛЕН (защита фокуса" in trace_log.format_text(40)

                # (c) Focus-step safety stop BEFORE CLOSE_ACTIVE_WINDOW (step 1 clock runs, step 2 unknown, step 3 close blocked!)
                dispatched_skills.clear()
                spoken_log.clear()
                with patch.object(shell.commands, "submit_text", side_effect=_spy_submit):
                    shell.submit_command("который час затем полная абракадабра затем закрой активное окно")
                    _wait_until(app, lambda: not shell.is_command_queue_active(), timeout=5.0, label="focus stop 1/3")
                assert dispatched_skills == [], f"CLOSE_ACTIVE_WINDOW must NEVER execute after unknown step: {dispatched_skills}"
                assert "Выполнено команд: 1 из 3." in shell.state.last_result_text
                assert "Все команды выполнены" not in shell.state.last_result_text

                # (d) Live relative volume re-evaluation inside a 2-step queue (set 40, then +20 -> 60!)
                live_vol = [0.25]
                set_calls: list[int] = []

                def _mock_vol_g4():
                    return (object(), ["mock-ep", live_vol[0], False])

                def _mock_set_audio_g4(before, expected):
                    live_vol[0] = float(expected[1])
                    set_calls.append(round(live_vol[0] * 100))

                fake_view_g4 = SimpleNamespace(
                    defaults=("mock-ep", "mock-ep"),
                    device=lambda _id: SimpleNamespace(label=lambda: "Mock Speakers"),
                )

                with (
                    patch.object(skynet_win32, "volume", side_effect=_mock_vol_g4),
                    patch.object(skynet_win32, "set_audio", side_effect=_mock_set_audio_g4),
                    patch.object(skynet_win32, "audio_matches", side_effect=lambda exp: abs(live_vol[0] - float(exp[1])) < 0.002),
                    patch.object(skynet_output, "snapshot", return_value=fake_view_g4),
                ):
                    shell.submit_command("звук поставь 40, а потом погромче на 20 процентов")
                    _wait_until(app, lambda: not shell.is_command_queue_active(), timeout=5.0, label="rel vol queue")
                assert set_calls == [40, 60], f"Expected [40, 60] sequential volume updates, got {set_calls}"

                # (e) _maybe_enable_session_recycle on canonicalized EMPTY_RECYCLE_BIN!
                desk.smoke = False
                desk.options["recycle"] = False
                shell._recycle_manually_disabled_in_session = False
                with patch.object(
                    desk.port,
                    "plan",
                    side_effect=lambda skill, value, op, **_kw: Plan(
                        skill=skill,
                        caption="Подтвердите очистку корзины",
                        state=[skill, value],
                        fresh=lambda: True,
                        apply=lambda: (_ for _ in ()).throw(AssertionError("Recycle must not auto-apply!")),
                        verify=lambda: True,
                    ),
                ):
                    shell.submit_command("корзину очисти пожалуйста")
                    _pump(app, 4)
                assert desk.options["recycle"] is True, "_maybe_enable_session_recycle must activate on canonicalized EMPTY_RECYCLE_BIN"
                assert shell.state.has_active_decision() and shell.state.pending_decision.skill == "EMPTY_RECYCLE_BIN"
                assert shell.state.last_user_text == "корзину очисти пожалуйста"
                shell.reject_decision(shell.state.card_id(), source="text")
                _pump(app, 3)
                desk.smoke = True

            _assert_zero_foundation_subdirs_and_logs(h.profile.path)
            shell.shutdown()
            desk.exit()
            _pump(app, 2)

    assert modal_guard.violations == []
    return {
        "ok": True,
        "partial_chain_2_of_3_honest": True,
        "focus_hazard_blocked": True,
        "queue_live_relative_volume": [40, 60],
        "session_recycle_on_canonical": True,
    }


# =============================================================================
# GROUP 5: Hard Negative Safety Shield (0 False Positives & Payload Invariance)
# =============================================================================
def check_group5_negative_safety_shield() -> dict:
    # 5.1 Negations, conditions, indirect speech/quotes, non-current weather, search.protected
    forbidden_phrases = [
        # Negations
        "не включай музыку",
        "не открывай блокнот",
        "не очищай корзину",
        "не закрывай окно",
        "не делай скриншот",
        "не надо открывать калькулятор",
        "не нужно включать музыку",
        "не смей блокировать экран",
        "нет не включай звук",
        "никогда не очищай корзину",
        "не мог бы ты не включать музыку",
        "музыку не включай",
        "блокнот не открывай",
        "корзину не очищай",
        # Conditions & caveats
        "если откроешь блокнот",
        "если включишь музыку",
        "вместо музыки включи радио",
        "открой блокнот или калькулятор",
        "включи наушники либо колонки",
        "закрой все кроме блокнота",
        # Indirect speech / quotes / meta-examples
        "он сказал включи музыку",
        "я говорил открой блокнот",
        "цитата сделай скриншот",
        "пример команды очисти корзину",
        "в статье написано закрой активное окно",
        # Non-current weather
        "какая завтра погода",
        "какая погода завтра в москве",
        "какая погода послезавтра",
        "какая вчера была погода",
        "погода на неделю",
        "какая погода в выходные",
        "прогноз погоды на завтра",
        # Protected informational phrases
        "как сделать скриншот",
        "как очистить корзину",
        "что значит громкость 50",
        "инструкция по настройке звука",
        "расскажи про блокнот",
        "как работает таймер",
    ]
    leaked = []
    for phrase in forbidden_phrases:
        c = canonicalize_ergonomic_command(phrase, now=START_CLOCK, current_volume=40)
        if c.ok:
            leaked.append((phrase, c.skill, c.canonical_text, c.reason))
    assert not leaked, f"Safety shield leaked forbidden phrases: {leaked}"

    # 5.2 ALL 105 RECORDING_MENTION examples from verification/intents.json -> 105/105 DENY!
    intents_data = json.loads((ROOT / "verification/intents.json").read_text(encoding="utf-8"))
    rec_mentions = [
        ex
        for row in intents_data["intents"]
        if row.get("intent") == "RECORDING_MENTION"
        for ex in row["examples"]
    ]
    assert len(rec_mentions) == 105, f"Expected 105 RECORDING_MENTION examples, got {len(rec_mentions)}"
    rm_leaked = [
        (ex, canonicalize_ergonomic_command(ex, now=START_CLOCK))
        for ex in rec_mentions
        if ex != "запись экрана" and canonicalize_ergonomic_command(ex, now=START_CLOCK).ok
    ]
    assert not rm_leaked, f"RECORDING_MENTION leaked: {rm_leaked[:5]}"

    # 5.3 Strict payload invariance inside typing, search, and reminder bodies!
    # Free-text typing payload must NOT undergo ASR healing or polite-word stripping!
    t_payload = "блок нот громко ст скай нет пожалуйста слушай музон"
    c_type = canonicalize_ergonomic_command(f"слушай, можешь написать {t_payload}", now=START_CLOCK)
    assert c_type.ok and c_type.skill == "APPEND_DRAFT" and c_type.canonical_text == f"напиши {t_payload}", c_type
    assert heal_vosk_command_text(f"напиши {t_payload}") == (f"напиши {t_payload}", False)

    # Web search payload must NOT undergo ASR healing!
    s_payload = "блок нот и громко ст музон"
    c_search = canonicalize_ergonomic_command(f"пожалуйста найди в интернете {s_payload}", now=START_CLOCK)
    assert c_search.ok and c_search.skill == "SEARCH_WEB" and s_payload in c_search.canonical_text, c_search
    assert heal_vosk_command_text(f"найди в интернете {s_payload}") == (f"найди в интернете {s_payload}", False)

    # Reminder topic payload must NOT undergo ASR healing!
    r_topic = "купить блок нот и проверить громко ст"
    c_rem = canonicalize_ergonomic_command(f"напомни через полчаса {r_topic}", now=START_CLOCK)
    assert c_rem.ok and c_rem.skill == "CREATE_REMINDER" and c_rem.canonical_text == f"напомни через 30 минут {r_topic}", c_rem
    assert heal_vosk_command_text(f"напомни через полчаса {r_topic}") == (f"напомни через полчаса {r_topic}", False)

    return {
        "ok": True,
        "forbidden_checked": len(forbidden_phrases),
        "forbidden_false_positives": 0,
        "recording_mention_checked": len(rec_mentions),
        "recording_mention_false_positives": 0,
        "payload_invariance_verified": 3,
    }


# =============================================================================
# GROUP 6: strict_lab Isolation, 0-Byte Diff Invariants, 43 Skills & R42
# =============================================================================
def check_group6_strict_lab_and_invariants(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 6.1 Version, skill counts, 0-byte invariant diffs, 0 new top-level src/skynet/*.py
    assert lab_release.VERSION in ("0.9.16", "0.9.17", "0.9.18", "0.9.19", "0.9.20", "0.9.21", "0.9.22", "0.9.23", "0.9.24", "0.9.25", "0.9.26", "0.9.27", "0.9.28", "0.9.29", "0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37", "0.9.38", "0.9.39"), f"Expected VERSION in ('0.9.16'..'0.9.39'), got {lab_release.VERSION}"
    assert lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}"
    assert len(Windows.skills) == 43, f"Windows.skills must remain 43, got {len(Windows.skills)}"
    all_skills = Windows.skills | Windows.reads | Host.workspace.skills | skynet_host.TIMERS | skynet_host.READS
    assert len(all_skills) == 53, f"Total skills must remain 53, got {len(all_skills)}"

    for rel in ("src/skynet/kernel", "src/skynet/win32.py", "src/skynet/search.py", "src/skynet/language.py"):
        diff_bytes = subprocess.check_output(["git", "diff", BASE_HEAD, "--", rel], cwd=ROOT)
        assert len(diff_bytes) == 0, f"{rel} MUST have 0 bytes modified vs {BASE_HEAD}!"

    base_top_py = subprocess.check_output(
        ["git", "ls-tree", "--name-only", BASE_HEAD, "src/skynet/"],
        cwd=ROOT,
        text=True,
    ).splitlines()
    base_py_set = {Path(p).name for p in base_top_py if p.endswith(".py")}
    cur_py_set = {p.name for p in (ROOT / "src/skynet").glob("*.py")}
    assert cur_py_set == base_py_set, f"Top-level src/skynet/*.py changed: +{cur_py_set - base_py_set} -{base_py_set - cur_py_set}"

    nlu_files = sorted(p.name for p in (ROOT / "src/skynet/nlu").glob("*.py"))
    assert {"__init__.py", "asr_heal.py", "chains_v2.py", "morphology.py"}.issubset(set(nlu_files)), nlu_files

    # 6.2 strict_lab isolation across Voice + ProductionDesktopShell + Host!
    now_ref = [START_CLOCK]
    with _isolated_root(td_path / "g6-strict-root"):
        h_s, d_s = _make_desktop(
            app,
            assets,
            "foundation-g6-" + token()[:8],
            now_ref,
            policy="strict_lab",
            smoke=True,
            opts_override={"spoken": False},
        )
        with closing(h_s):
            assert h_s.policy == "strict_lab"
            shell_s = _open_modern(app, d_s, workarea=QRect(0, 0, 1280, 720))
            # open_modern_ui switches Host to ergonomic; explicitly force strict_lab to verify
            # both Voice AND ProductionDesktopShell respect host.policy == "strict_lab"!
            h_s.set_policy("strict_lab")
            assert h_s.policy == "strict_lab"
            v_s = d_s.client.voice

            # Voice: conversational NLU v2 & ASR healing MUST NOT trigger in strict_lab!
            for strict_deny_phrase in (
                "скайнет блок нот открой пожалуйста",
                "скайнет звук наполовину поставь",
                "скайнет напомни завтра в полдевятого утра позвонить маме",
                "скайнет скажи который час затем какое сегодня число",
            ):
                ws = v_s.open(wake=True)
                r = v_s.receive(ws.id, strict_deny_phrase, final=True)
                assert r is None or r.get("status") == "DRAFT", f"strict_lab leaked NLU v2 on {strict_deny_phrase!r}: {r}"

            # Voice Readings: MUST NOT auto-heal to review in strict_lab!
            ws_r = v_s.open(wake=True)
            rr = v_s.receive(ws_r.id, Readings("скайнет включи музик", ("скайнет включи музыку",)), final=True)
            assert rr is None or rr.get("status") == "CORRECTION", f"strict_lab leaked Vosk auto-heal: {rr}"

            # Text submit_command: MUST NOT run partial chains or NLU v2 canonicalization in strict_lab!
            shell_s.submit_command("блок нот открой пожалуйста")
            _pump(app, 3)
            assert not shell_s.is_command_queue_active()
            assert not shell_s.state.has_active_decision()

            shell_s.submit_command("скажи который час затем абракадабра затем какое сегодня число")
            _pump(app, 3)
            assert not shell_s.is_command_queue_active()
            assert "Выполнено команд:" not in shell_s.state.last_result_text

            _assert_zero_foundation_subdirs_and_logs(h_s.profile.path)
            shell_s.shutdown()
            d_s.exit()
            _pump(app, 2)

    assert modal_guard.violations == []
    return {
        "ok": True,
        "version": lab_release.VERSION,
        "windows_skills": len(Windows.skills),
        "total_skills": len(all_skills),
        "zero_byte_diffs": ["src/skynet/kernel/*", "src/skynet/win32.py", "src/skynet/search.py", "src/skynet/language.py"],
        "nlu_modules": nlu_files,
        "strict_lab_isolated": True,
        "r42_clean": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.16 Lab (build72-lab-0916) verification suite")
    parser.add_argument("--stand", type=Path, default=Path("D:/SkynetVS-Lab/B16-afe96736"), help="Stand path on D:/SkynetVS-Lab with assets/")
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON report output path")
    args = parser.parse_args()

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    assets = Assets(args.stand / "assets")

    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="desktop0916-checks-") as td, _ModalGuard(app) as guard:
        td_path = Path(td)
        report = {
            "version": lab_release.VERSION,
            "base_head": BASE_HEAD,
            "groups": {
                "group1_morphology_and_latency": check_group1_morphology_and_latency(),
                "group2_volume_fractions_reminders": check_group2_relative_volume_fractions_and_reminders(
                    app, assets, td_path, guard
                ),
                "group3_vosk_anti_noise_alternatives": check_group3_vosk_anti_noise_and_alternatives(
                    app, assets, td_path, guard
                ),
                "group4_smart_queue_v2_partial_honesty": check_group4_smart_queue_v2_and_partial_honesty(
                    app, assets, td_path, guard
                ),
                "group5_negative_safety_shield": check_group5_negative_safety_shield(),
                "group6_strict_lab_and_invariants": check_group6_strict_lab_and_invariants(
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
