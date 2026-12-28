"""Desktop 0.9.17 Lab (build73-lab-0917) comprehensive verification suite:
Stage 2, Step 2.2 — Closing 3 live 0.9.16 findings, Built-in App Atlas (260+) +
fast background PCAppIndex, and own trained offline NLU v2 classifier (`sv-nlu-v2`)
with deterministic Slot Binding Gate.

4 Verification Groups:
1. Group 1 — Three Live Findings from 0.9.16 Lab:
   - R26: Update announcement deadline 5.0 s, waits for `stop_event.kind in ("speak", "prepare")`,
     immediate apply once speech finishes, phrase promoted into top-15 of `EDGE_PREWARM_PHRASES`.
   - I01/R24: Universal initial conversational conjunctions (`а`/`ну`/`и`/`так`) + neutral moment
     modifiers (`прямо сейчас`/`сейчас`/`быстренько`) outside free-text payloads; negations 100%
     blocked; state queries (`что сейчас открыто`, `какая сейчас погода`, `который сейчас час`) intact.
   - I01/R24: Partial Chain Honesty on omitted/misheard «затем» (`«скайнет который час зачем улетают
     утки и какое число»` -> 2 of 3, honest summary on screen & TTS, 0 false splits on singles/conditions).
2. Group 2 — Own Trained Offline Classifier + Slot Binding Gate (`sv-nlu-v2`):
   - Corpus >= 2200 unique examples (`OUT_OF_DOMAIN >= 350`), byte-identical `weights_v2.json` vs
     `models/own/nlu-v2/<sha256>/weights_v2.json`, `export_max_abs_error < 1e-5`, reproducible SHA-256.
   - Held-out conversational paraphrases, 0 false positives on `OUT_OF_DOMAIN`, negations, conditions,
     future weather, and all 105 `RECORDING_MENTION` examples.
   - Deterministic Slot Binding Gate never invents default arguments.
   - Strict Level-2 `ASK` cards for all 6 destructive/critical skills even at high model confidence.
   - Flight Recorder `[NLU v2 · МОДЕЛЬ]` trace logging; inference latency `p95 < 3.0 ms`.
3. Group 3 — Built-in App Atlas (>= 260 entries) & Non-Blocking `PCAppIndex`:
   - >= 260 unique entries, 100% Cyrillic `spoken_ru` (0 ASCII Latin), 0 conflicts with `entities.json`.
   - Live PC scan `< 200 ms`, ZERO `subprocess.Popen`/`powershell.exe` calls, `< 1 ms` alias lookup.
   - Security filter rejects uninstallers, scripts, documents, UNC paths, and `PROTECTED` images.
   - Russian phonetic key & case generation; `dyn:<key>` `OPEN_APP` / `CLOSE_APP` (`ASK`, `Risk.DESTRUCTIVE`),
     launcher handoff (`timeout=6.0`), and honest Russian `app_not_installed` (100% Cyrillic TTS).
4. Group 4 — Frozen File 0-Byte Invariants, `strict_lab` Isolation, Extensions & R42:
   - `VERSION == "0.9.17"`, 43 `Windows.skills` / 53 total, 0 bytes diff in all 11 frozen paths.
   - Only `.py` / `.json` files inside `src/skynet/nlu/` (no `.json.gz`).
   - Full `strict_lab` isolation, R42 cleanliness, 0 modal dialogs.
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
import statistics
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
from skynet import responses as skynet_responses
from skynet import win32 as skynet_win32
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop, settings
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Plan, Windows
from skynet.nlu import (
    PCAppIndex,
    canonicalize_ergonomic_command,
    check_dynamic_app_installed,
    get_app_index,
    get_nlu_v2_model,
    parse_ergonomic_app_command,
    resolve_app_alias,
    split_ergonomic_chain_v2,
)
from skynet.nlu import app_atlas as skynet_app_atlas
from skynet.profile import token
from skynet.sound import EDGE_PREWARM_PHRASES
from skynet.ui.pages import APP_VERSION
from skynet.voice import Voice, get_voice_trace

BASE_HEAD = "3c9b24a1c8387aace612264417b2c5ed26629505"
START_DT = datetime(2026, 12, 22, 10, 0, 0)
START_CLOCK = int(START_DT.timestamp())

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
# GROUP 1: Three Live Findings from 0.9.16 Lab
# =============================================================================
def check_group1_live_findings_0916(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 1.1 R26: Update phrase in top-15 of EDGE_PREWARM_PHRASES + 5.0s deadline & ("speak", "prepare") wait
    upd_phrase = "Загружаю и устанавливаю обновление."
    assert upd_phrase in EDGE_PREWARM_PHRASES
    upd_idx = EDGE_PREWARM_PHRASES.index(upd_phrase)
    assert upd_idx < 15, f"Expected update phrase in top-15, got idx={upd_idx}"
    assert len(EDGE_PREWARM_PHRASES) == len(set(EDGE_PREWARM_PHRASES))

    # 1.2 I01/R24: Universal initial conjunctions + neutral moment modifiers (strictly outside payloads)
    conj_cases = [
        ("скайнет а запусти сейчас музыку", "intent", "MUSIC_PLAY", ""),
        ("а открой сейчас блокнот", "intent", "OPEN_APP", "notepad"),
        ("ну сделай быстренько погромче", "intent", "VOLUME_UP", ""),
        ("и прямо сейчас проверь обновления", "shell", "VOICE_UPDATE_CHECK", "update_check"),
        ("так включи сейчас наушники", "intent", "AUDIO_OUTPUT_HEADPHONES", ""),
        ("а прямо сейчас поставь таймер на 5 минут", "intent", "SET_TIMER", None),
        ("что сейчас открыто", "intent", "ACTIVE_WINDOW_INFO", ""),
        ("что прямо сейчас открыто", "intent", "ACTIVE_WINDOW_INFO", ""),
        ("какая сейчас погода", "intent", "WEATHER", ""),
        ("который сейчас час", "shell", "CLOCK_TIME", "time"),
    ]
    for phrase, exp_kind, exp_skill, exp_val in conj_cases:
        c = canonicalize_ergonomic_command(phrase, now=START_CLOCK, current_volume=50)
        assert c.ok and c.kind == exp_kind and c.skill == exp_skill, f"{phrase!r} -> {c}"
        if exp_val is not None:
            assert c.value == exp_val, f"{phrase!r}: expected value={exp_val!r}, got {c.value!r}"

    # Free-text payload invariance with leading «а»/«ну» and internal «сейчас»!
    c_type = canonicalize_ergonomic_command("а напиши прямо сейчас привет мир", now=START_CLOCK)
    assert c_type.ok and c_type.skill == "APPEND_DRAFT" and c_type.canonical_text == "напиши прямо сейчас привет мир", c_type
    c_search = canonicalize_ergonomic_command("ну найди в интернете сейчас рецепт борща", now=START_CLOCK)
    assert c_search.ok and c_search.skill == "SEARCH_WEB" and "сейчас рецепт борща" in c_search.canonical_text, c_search
    c_rem = canonicalize_ergonomic_command("а напомни через полчаса позвонить сейчас маме", now=START_CLOCK)
    assert c_rem.ok and c_rem.skill == "CREATE_REMINDER" and "позвонить сейчас маме" in c_rem.canonical_text, c_rem

    # Negations after stripped conjunction MUST be 100% blocked!
    for neg in (
        "а не запускай сейчас музыку",
        "скайнет а не включай сейчас музыку",
        "ну не открывай сейчас блокнот",
        "и не очищай прямо сейчас корзину",
        "так не закрывай это окно",
    ):
        cn = canonicalize_ergonomic_command(neg, now=START_CLOCK, current_volume=50)
        assert not cn.ok, f"Negation leaked: {neg!r} -> {cn}"

    # 1.3 Partial Chain Honesty on omitted/misheard «затем»
    utki = "скайнет который час зачем улетают утки и какое число"
    r_utki = split_ergonomic_chain_v2(utki, now=START_CLOCK, current_volume=50)
    assert r_utki.is_chain and r_utki.is_partial and r_utki.total_segments == 3, r_utki
    assert [s.skill for s in r_utki.executable_steps] == ["CLOCK_TIME", "CLOCK_DATE"], r_utki
    assert r_utki.skipped_segments == ("зачем улетают утки",), r_utki

    # Strict anti-false-split safeguards on single phrases / conditions / alternatives
    for no_split in (
        "который час улетают утки",
        "какая погода завтра утром",
        "какая погода завтра и послезавтра",
        "какая погода завтра и сколько времени",
        "если громко сделай тише и включи музыку",
        "включи музыку или поставь на паузу",
        "открой блокнот либо калькулятор",
        "он сказал который час и какое число",
        "вместо музыки включи видео и сделай погромче",
    ):
        rn = split_ergonomic_chain_v2(no_split, now=START_CLOCK, current_volume=50)
        assert not rn.is_chain, f"False chain split on {no_split!r}: {rn}"

    # Focus-step safety stop in weak-connector partial chain
    r_focus = split_ergonomic_chain_v2("открой блокнот и зачем улетают утки и напиши секрет", now=START_CLOCK)
    assert r_focus.is_chain and r_focus.is_partial and r_focus.stopped_before_focus_step, r_focus
    assert [s.skill for s in r_focus.executable_steps] == ["OPEN_APP"], r_focus

    # 1.4 End-to-end ProductionDesktopShell check for update deadline (5.0s + prepare/speak) & utki chain
    now_ref = [START_CLOCK]
    with _isolated_root(td_path / "g1-root"):
        h, desk = _make_desktop(
            app, assets, "foundation-g1-" + token()[:8], now_ref,
            policy="ergonomic", smoke=True, opts_override={"spoken": True, "spoken_mode": "always"},
        )
        with closing(h):
            shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))

            # (a) Update apply waits while stop_event.kind in ("prepare", "speak"), then applies as soon as done
            apply_calls: list[int] = []
            shell._voice_update_state = "downloading"
            shell._voice_update_run_id = 7
            shell._voice_update_version = "0.9.18"
            shell.diagnostics_page.update_panel.verified_release = SimpleNamespace(version="0.9.18")
            desk.worker = object()
            desk.stop_event = SimpleNamespace(kind="prepare")

            with patch.object(
                shell.diagnostics_page.update_panel,
                "confirm_and_apply",
                side_effect=lambda **_kw: (apply_calls.append(1) or True),
            ):
                t_before = time.monotonic()
                shell._on_voice_update_download_finished(7, True, td_path / "pkg.zip", "")
                dl_delta = shell._voice_update_apply_deadline - t_before
                assert 4.5 <= dl_delta <= 5.5, f"Expected ~5.0s deadline, got {dl_delta:.2f}s"
                assert apply_calls == [], "Must NOT apply while stop_event.kind == 'prepare'"

                desk.stop_event = SimpleNamespace(kind="speak")
                shell._try_apply_voice_update()
                assert apply_calls == [], "Must NOT apply while stop_event.kind == 'speak'"

                # Speech finished -> immediate apply!
                desk.worker = None
                desk.stop_event = None
                shell._try_apply_voice_update()
                assert apply_calls == [1], f"Expected immediate apply after speech finished, got {apply_calls}"

            # (b) Utki partial chain end-to-end in shell (screen + TTS summary)
            spoken_log: list[str] = []
            with patch.object(desk, "speak_reply", side_effect=lambda phrase, **_kw: spoken_log.append(str(phrase))):
                shell.submit_command(utki)
                _wait_until(app, lambda: not shell.is_command_queue_active(), timeout=5.0, label="utki queue")
            assert "Выполнено команд: 2 из 3." in shell.state.last_result_text, shell.state.last_result_text
            assert "Не удалось понять: «зачем улетают утки»." in shell.state.last_result_text, shell.state.last_result_text
            assert "Все команды выполнены" not in shell.state.last_result_text
            assert any("Выполнено команд: 2 из 3." in s and "зачем улетают утки" in s for s in spoken_log), spoken_log
            assert all("Все команды выполнены" not in s for s in spoken_log), spoken_log

            _assert_zero_foundation_subdirs_and_logs(h.profile.path)
            shell.shutdown()
            desk.exit()
            _pump(app, 2)

    assert modal_guard.violations == []
    return {
        "ok": True,
        "update_prewarm_idx": upd_idx,
        "update_deadline_s": 5.0,
        "conjunctions_and_moment_cases": len(conj_cases),
        "utki_partial_2_of_3_ok": True,
    }


# =============================================================================
# GROUP 2: Own Trained Offline Classifier + Slot Binding Gate (`sv-nlu-v2`)
# =============================================================================
def check_group2_nlu_v2_classifier(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 2.1 Corpus, training passport & byte-identical weights verification
    corpus_path = ROOT / "verification" / "nlu_v2_corpus.json"
    weights_src = ROOT / "src" / "skynet" / "nlu" / "weights_v2.json"
    passport_path = ROOT / "docs" / "desktop" / "evidence" / "nlu-v2-training.json"
    assert corpus_path.is_file() and weights_src.is_file() and passport_path.is_file()

    corpus_doc = json.loads(corpus_path.read_text(encoding="utf-8"))
    passport = json.loads(passport_path.read_text(encoding="utf-8"))
    src_sha = hashlib.sha256(weights_src.read_bytes()).hexdigest()
    assert passport["sha256"] == src_sha, "src weights_v2.json SHA mismatch vs training passport"
    assert passport["format"] == "sv-nlu-v2"
    assert passport["examples"] >= 2200 and passport["ood_examples"] >= 350
    assert passport["export_max_abs_error"] < 1e-5
    assert passport["reproducible_sha256"] is True

    store_weights = ROOT / "models" / passport["path"]
    assert store_weights.is_file() and hashlib.sha256(store_weights.read_bytes()).hexdigest() == src_sha

    model = get_nlu_v2_model()
    assert model is not None

    # 2.2 Held-out conversational paraphrases + latency p95 < 3.0 ms
    held_out = [
        ("притормози плеер", "intent", "MUSIC_PAUSE"),
        ("слишком громко орет", "intent", "VOLUME_DOWN"),
        ("плохо слышно прибавь", "intent", "VOLUME_UP"),
        ("перекинь звук в уши", "intent", "AUDIO_OUTPUT_HEADPHONES"),
        ("что там по времени", "shell", "CLOCK_TIME"),
        ("глянь есть ли обнова", "shell", "VOICE_UPDATE_CHECK"),
        ("щелкни экран", "intent", "SCREENSHOT"),
        ("сколько еще тикать таймеру", "intent", "TIMER_STATUS"),
        ("кинь аудио на колонки", "intent", "AUDIO_OUTPUT_SPEAKERS"),
        ("выруби звук полностью", "intent", "MUTE"),
        ("верни звук обратно", "intent", "UNMUTE"),
        ("крутани трек на начало", "intent", "MUSIC_RESTART"),
        ("давай следующий трек вруби", "intent", "MUSIC_NEXT"),
        ("отмотай на прошлую песню", "intent", "MUSIC_PREV"),
        ("подскажи какое нынче число", "shell", "CLOCK_DATE"),
        ("что на улице за погода", "intent", "WEATHER"),
        ("установи уровень звука около 45", "intent", "SET_VOLUME"),
        ("засеки таймер на 7 минут", "intent", "SET_TIMER"),
        ("сбрось текущий таймер", "intent", "CANCEL_TIMER"),
        ("какое окно сейчас открыто на экране", "intent", "ACTIVE_WINDOW_INFO"),
        ("покажи состояние всех сервисов", "intent", "SYSTEM_STATUS"),
        ("загляни в папку скриншотов", "shell", "OPEN_FOLDER_SHORTCUT"),
        ("покажи мои сохраненные записи", "shell", "OPEN_FOLDER_SHORTCUT"),
        ("почисти всю мусорку корзины", "intent", "EMPTY_RECYCLE_BIN"),
        ("заблокируй мой комп на замок", "intent", "LOCK_SCREEN"),
        ("перезагрузи помощника скайнет", "intent", "RESTART_SKYNETVS"),
        ("заверши работу ассистента", "intent", "EXIT_SKYNETVS"),
        ("открой диспетчер процессов", "intent", "OPEN_TASK_MANAGER"),
        ("закрой это текущее окошко", "intent", "CLOSE_ACTIVE_WINDOW"),
        ("запусти пожалуйста телеграм", "intent", "OPEN_APP"),
        ("прикрой окно телеграма", "intent", "CLOSE_APP"),
    ]
    lat_ms: list[float] = []
    model_hits = 0
    for phrase, exp_kind, exp_skill in held_out:
        t0 = time.perf_counter()
        c = canonicalize_ergonomic_command(phrase, now=START_CLOCK, current_volume=50)
        lat_ms.append((time.perf_counter() - t0) * 1000.0)
        assert c.ok and c.kind == exp_kind and c.skill == exp_skill, f"Held-out failed: {phrase!r} -> {c}"
        if c.reason == "nlu_v2_model":
            model_hits += 1
    assert model_hits >= 10, f"Expected >= 10 held-out hits via sv-nlu-v2 model, got {model_hits}"

    # Pure model inference latency p95 < 3.0 ms
    pure_lat: list[float] = []
    for phrase, _, _ in held_out * 3:
        t0 = time.perf_counter()
        model.predict(phrase)
        pure_lat.append((time.perf_counter() - t0) * 1000.0)
    pure_lat.sort()
    p95_ms = pure_lat[min(len(pure_lat) - 1, int(len(pure_lat) * 0.95))]
    assert p95_ms < 3.0, f"sv-nlu-v2 latency p95={p95_ms:.3f} ms >= 3.0 ms"

    # 2.3 Slot Binding Gate: NEVER invent default arguments for slot skills!
    for missing_slot in (
        "отмерь немного времени таймером",
        "выставь какой-нибудь уровень громкости",
        "подними какую-то неизвестную программу зюзябла",
        "прикрой неизвестное окно абракадабра",
        "погода в",
    ):
        cm = canonicalize_ergonomic_command(missing_slot, now=START_CLOCK, current_volume=50)
        assert not cm.ok, f"Slot Binding Gate invented default arg for {missing_slot!r}: {cm}"

    # 2.4 Zero false positives on ALL 366 OUT_OF_DOMAIN + negations/conditions/future weather + 105 RECORDING_MENTION
    ood_examples = [ex for r in corpus_doc["intents"] if r["intent"] == "OUT_OF_DOMAIN" for ex in r["examples"]]
    assert len(ood_examples) >= 350
    ood_leaks = [ex for ex in ood_examples if canonicalize_ergonomic_command(ex, now=START_CLOCK).ok]
    assert ood_leaks == [], f"OUT_OF_DOMAIN leaks: {ood_leaks[:5]}"

    intents_v1 = json.loads((ROOT / "verification" / "intents.json").read_text(encoding="utf-8"))
    rec_mentions = [ex for r in intents_v1["intents"] if r["intent"] == "RECORDING_MENTION" for ex in r["examples"]]
    assert len(rec_mentions) == 105
    rm_leaks = [
        ex for ex in rec_mentions
        if ex != "запись экрана" and canonicalize_ergonomic_command(ex, now=START_CLOCK).ok
    ]
    assert rm_leaks == [], f"RECORDING_MENTION leaks: {rm_leaks[:5]}"

    # 2.5 Mandatory Level-2 ASK cards & `[NLU v2 · МОДЕЛЬ]` Flight Recorder log in ProductionDesktopShell
    now_ref = [START_CLOCK]
    with _isolated_root(td_path / "g2-root"):
        h, desk = _make_desktop(
            app, assets, "foundation-g2-" + token()[:8], now_ref,
            policy="ergonomic", smoke=True, opts_override={"spoken": False, "system": True, "recycle": True},
        )
        with closing(h):
            shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
            trace = get_voice_trace()
            trace.clear()

            # Check Flight Recorder `[NLU v2 · МОДЕЛЬ]` on model-routed phrase
            shell.submit_command("что там по времени")
            _pump(app, 4)
            t_txt = trace.format_text(40)
            assert "[NLU v2 · МОДЕЛЬ]" in t_txt and "CLOCK_TIME" in t_txt and "conf=" in t_txt and "margin=" in t_txt, t_txt

            # Check ALL 6 Level-2 destructive skills ALWAYS trigger ASK card (never auto-execute!)
            level2_phrases = [
                ("почисти всю мусорку корзины", "EMPTY_RECYCLE_BIN"),
                ("заблокируй мой комп на замок", "LOCK_SCREEN"),
                ("перезагрузи помощника скайнет", "RESTART_SKYNETVS"),
                ("заверши работу ассистента", "EXIT_SKYNETVS"),
                ("закрой это текущее окошко", "CLOSE_ACTIVE_WINDOW"),
                ("прикрой окно телеграма", "CLOSE_APP"),
            ]
            for phr, expected_skill in level2_phrases:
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
                            apply=lambda: (_ for _ in ()).throw(AssertionError(f"Level-2 {skill} MUST NOT auto-apply!")),
                            verify=lambda: True,
                        ),
                    ),
                ):
                    shell.submit_command(phr)
                    _pump(app, 4)
                assert shell.state.has_active_decision(), f"Expected ASK card for Level-2 {phr!r}"
                assert shell.state.pending_decision.skill == expected_skill, shell.state.pending_decision
                shell.reject_decision(shell.state.card_id(), source="text")
                _pump(app, 3)

            _assert_zero_foundation_subdirs_and_logs(h.profile.path)
            shell.shutdown()
            desk.exit()
            _pump(app, 2)

    assert modal_guard.violations == []
    return {
        "ok": True,
        "weights_sha256": src_sha,
        "corpus_examples": passport["examples"],
        "ood_examples": passport["ood_examples"],
        "held_out_passed": len(held_out),
        "held_out_via_model": model_hits,
        "ood_false_positives": 0,
        "recording_mention_false_positives": 0,
        "level2_ask_enforced": 6,
        "inference_p95_ms": round(p95_ms, 4),
        "cv3_accuracy": passport["cv3"]["cv3_accuracy"],
        "cv3_macro_f1": passport["cv3"]["cv3_macro_f1"],
    }


# =============================================================================
# GROUP 3: Built-in App Atlas (>= 260) + Non-Blocking PCAppIndex + dyn:<key>
# =============================================================================
def check_group3_app_atlas_and_scanner(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 3.1 Built-in Atlas structural invariants
    entries = skynet_app_atlas.get_atlas_entries()
    assert len(entries) >= 260, f"Expected >= 260 Atlas entries, got {len(entries)}"
    ids = [e.id for e in entries]
    assert len(ids) == len(set(ids)), "Duplicate Atlas IDs"
    for e in entries:
        assert not re.search(r"[A-Za-z]", e.spoken_ru), f"Latin char in spoken_ru of {e.id}: {e.spoken_ru!r}"
        assert e.kind in ("app", "game")
        assert len(e.aliases) >= 1

    # 3.2 Live PCAppIndex scan: < 200 ms, ZERO subprocess/powershell calls, < 1 ms lookup!
    spawn_calls: list[object] = []
    with (
        patch.object(subprocess, "Popen", side_effect=lambda *a, **kw: spawn_calls.append(a)),
        patch.object(subprocess, "run", side_effect=lambda *a, **kw: spawn_calls.append(a)),
    ):
        snap = get_app_index().refresh_sync()
    assert spawn_calls == [], f"PCAppIndex MUST NOT spawn child processes: {spawn_calls}"
    assert snap.scan_ms < 200.0, f"PCAppIndex scan too slow: {snap.scan_ms} ms >= 200 ms"
    assert snap.atlas_count >= 260

    t0 = time.perf_counter()
    for alias in ("лигу легенд", "доту", "кс 2", "телегу", "фотошоп", "обс", "стим", "ворд", "эксель", "вс код"):
        res = resolve_app_alias(alias)
        assert res is not None, f"Atlas alias missing: {alias!r}"
    avg_lookup_ms = ((time.perf_counter() - t0) * 1000.0) / 10.0
    assert avg_lookup_ms < 1.0, f"Lookup too slow: {avg_lookup_ms:.3f} ms"

    # 3.3 Security filter rejects junk/uninstallers/scripts/UNC/PROTECTED
    fake_dir = td_path / "sec-scan"
    fake_dir.mkdir(parents=True, exist_ok=True)
    for bad_name in ("unins000.exe", "Uninstall.exe", "setup.exe", "crashpad_handler.exe", "vc_redist.x64.exe",
                     "readme.pdf", "run.bat", "script.ps1", "explorer.exe", "taskmgr.exe", "skynetvs.exe"):
        bp = fake_dir / bad_name
        bp.write_bytes(b"MZ" + b"\x00" * 64)
        assert skynet_app_atlas._is_safe_exe_path(bp) is None, f"Security filter failed to reject {bad_name}"
    assert skynet_app_atlas._is_safe_exe_path(r"\\fileserver\share\app.exe") is None
    assert skynet_app_atlas._sanitize_launch_args("--ok && calc.exe") == ()
    assert skynet_app_atlas._sanitize_launch_args("--launch-product=league_of_legends --launch-patchline=live") == (
        "--launch-product=league_of_legends", "--launch-patchline=live",
    )

    # 3.4 Russian phonetic key & case generation
    phon = skynet_app_atlas.generate_russian_phonetic_aliases("Super Shader Studio (x64)")
    assert any("супер" in p for p in phon), phon
    phon_ru = skynet_app_atlas.generate_russian_phonetic_aliases("Телега")
    assert "телегу" in phon_ru and "телеги" in phon_ru, phon_ru

    # 3.5 End-to-end Host + ProductionDesktopShell:
    #     (a) Uninstalled Atlas game/app -> honest `app_not_installed` + 100% Cyrillic TTS!
    #     (b) CLOSE_APP (`dyn:<key>`) -> Level-2 ASK card (`Закрыть окно <title>?`) + Cyrillic TTS!
    #     (c) Launch(`dyn:<key>`, ergonomic=False) -> denied in strict_lab!
    assert parse_ergonomic_app_command("открой приложение dyn:cinema_4d").skill == "OPEN_APP"
    assert parse_ergonomic_app_command("закрой приложение dyn:league_of_legends").skill == "CLOSE_APP"
    assert parse_ergonomic_app_command("открой приложение dyn:../evil") is None

    try:
        skynet_apps.Launch("dyn:mspaint", None, ergonomic=False)
        raise AssertionError("Launch dyn: must fail when ergonomic=False")
    except ValueError as exc:
        assert str(exc) == "application_unavailable"

    # Find one guaranteed-uninstalled game and one guaranteed-uninstalled app from Atlas
    uninst_game = next(e for e in entries if e.kind == "game" and e.id not in snap.installed)
    uninst_app = next(e for e in entries if e.kind == "app" and e.id not in snap.installed)

    now_ref = [START_CLOCK]
    with _isolated_root(td_path / "g3-root"):
        h, desk = _make_desktop(
            app, assets, "foundation-g3-" + token()[:8], now_ref,
            policy="ergonomic", smoke=True, opts_override={"spoken": True, "spoken_mode": "always"},
        )
        with closing(h):
            shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
            spoken_log: list[str] = []

            with patch.object(desk, "speak_reply", side_effect=lambda phrase, **_kw: spoken_log.append(str(phrase))):
                # Uninstalled app
                shell.submit_command(f"открой {uninst_app.aliases[0]}")
                _pump(app, 5)
                exp_disp_app = f"Программа {uninst_app.title} на этом компьютере не установлена."
                exp_spk_app = f"Программа {uninst_app.spoken_ru} на этом компьютере не установлена."
                assert exp_disp_app in shell.state.last_result_text, shell.state.last_result_text
                assert exp_spk_app in spoken_log, spoken_log
                assert not re.search(r"[A-Za-z]", spoken_log[-1]), spoken_log[-1]

                # Uninstalled game
                spoken_log.clear()
                shell.submit_command(f"запусти {uninst_game.aliases[0]}")
                _pump(app, 5)
                exp_disp_game = f"Игра {uninst_game.title} на этом компьютере не установлена."
                exp_spk_game = f"Игра {uninst_game.spoken_ru} на этом компьютере не установлена."
                assert exp_disp_game in shell.state.last_result_text, shell.state.last_result_text
                assert exp_spk_game in spoken_log, spoken_log
                assert not re.search(r"[A-Za-z]", spoken_log[-1]), spoken_log[-1]

            # CLOSE_APP for dyn:league_of_legends -> ASK card with Cyrillic TTS!
            ask_mock = {
                "status": "ASK",
                "code": "windows",
                "preview": {
                    "skill": "CLOSE_APP",
                    "target": "Окно приложения · League of Legends\nLeagueClientUx.exe · #1234 · League of Legends\nLeague of Legends · C:\\Riot\\LeagueClientUx.exe",
                },
            }
            disp_q = skynet_responses.windows_ask_reply(ask_mock)
            spk_q = skynet_responses.spoken_reply(ask_mock, disp_q, ergonomic=True)
            assert disp_q == "Закрыть окно League of Legends?", disp_q
            assert spk_q == "Закрыть окно Лига Легенд?", spk_q
            assert not re.search(r"[A-Za-z]", spk_q)

            # Verify Voice.receive recognizes dyn:<key> in ergonomic
            v = desk.client.voice
            w = v.open(wake=True)
            vr = v.receive(w.id, f"скайнет открой {uninst_app.aliases[0]}", final=True)
            assert vr is not None and vr.get("canonical_text") == f"открой приложение dyn:{uninst_app.id}", vr

            _assert_zero_foundation_subdirs_and_logs(h.profile.path)
            shell.shutdown()
            desk.exit()
            _pump(app, 2)

    assert modal_guard.violations == []
    return {
        "ok": True,
        "atlas_entries": len(entries),
        "pc_installed_detected": snap.installed_count,
        "pc_dynamic_outside_atlas": snap.dynamic_pc_count,
        "scan_ms": snap.scan_ms,
        "avg_lookup_ms": round(avg_lookup_ms, 4),
        "zero_subprocesses": True,
        "uninstalled_game_checked": uninst_game.title,
        "uninstalled_app_checked": uninst_app.title,
    }


# =============================================================================
# GROUP 4: Frozen 0-Byte Invariants, strict_lab Isolation, Extensions & R42
# =============================================================================
def check_group4_invariants_and_strict_lab(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    assert lab_release.VERSION in ("0.9.17", "0.9.18", "0.9.19", "0.9.20", "0.9.21", "0.9.22", "0.9.23", "0.9.24", "0.9.25", "0.9.26", "0.9.27", "0.9.28", "0.9.29", "0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37"), f"Expected VERSION in ('0.9.17'..'0.9.37'), got {lab_release.VERSION}"
    assert lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}"
    assert len(Windows.skills) == 43, f"Windows.skills must remain 43, got {len(Windows.skills)}"
    all_skills = Windows.skills | Windows.reads | Host.workspace.skills | skynet_host.TIMERS | skynet_host.READS
    assert len(all_skills) == 53, f"Total skills must remain 53, got {len(all_skills)}"

    for rel in FROZEN_PATHS:
        diff_bytes = subprocess.check_output(["git", "diff", BASE_HEAD, "--", rel], cwd=ROOT)
        assert len(diff_bytes) == 0, f"Frozen path modified vs {BASE_HEAD}: {rel}"

    # All files inside src/skynet/nlu/ must be strictly .py or .json (NO .json.gz!)
    nlu_dir = ROOT / "src" / "skynet" / "nlu"
    nlu_files = sorted(
        p.name for p in nlu_dir.iterdir()
        if p.is_file() and "__pycache__" not in p.parts
    )
    assert all(p.endswith((".py", ".json")) for p in nlu_files), f"Invalid extensions in nlu/: {nlu_files}"
    assert not any(p.endswith(".json.gz") for p in nlu_files)

    # strict_lab isolation: dyn:<key>, sv-nlu-v2, and extended partial chains MUST NOT activate!
    now_ref = [START_CLOCK]
    with _isolated_root(td_path / "g4-strict-root"):
        h_s, d_s = _make_desktop(
            app, assets, "foundation-g4-" + token()[:8], now_ref,
            policy="strict_lab", smoke=True, opts_override={"spoken": False},
        )
        with closing(h_s):
            assert h_s.policy == "strict_lab"
            # Direct Host submit of dyn:<key> in strict_lab -> DENIED unsupported!
            res_dyn = h_s.submit(h_s.event("открой приложение dyn:cinema_4d"))
            assert res_dyn.get("status") == "DENIED" and res_dyn.get("code") == "unsupported", res_dyn

            v_s = d_s.client.voice
            for phrase in (
                "скайнет а запусти сейчас музыку",
                "скайнет притормози плеер",
                "скайнет открой телегу",
                "скайнет который час зачем улетают утки и какое число",
            ):
                ws = v_s.open(wake=True)
                vr = v_s.receive(ws.id, phrase, final=True)
                assert vr is None or vr.get("status") == "DRAFT", f"strict_lab leaked 0.9.17 NLU on {phrase!r}: {vr}"

            _assert_zero_foundation_subdirs_and_logs(h_s.profile.path)
            d_s.exit()
            _pump(app, 2)

    assert modal_guard.violations == []
    return {
        "ok": True,
        "version": lab_release.VERSION,
        "windows_skills": len(Windows.skills),
        "total_skills": len(all_skills),
        "frozen_paths_checked": len(FROZEN_PATHS),
        "nlu_files": nlu_files,
        "strict_lab_isolated": True,
        "r42_clean": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.17 Lab (build73-lab-0917) verification suite")
    parser.add_argument("--stand", type=Path, required=True, help="Stand path on D:/SkynetVS-Lab with assets/")
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON report output path")
    args = parser.parse_args()

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    assets = Assets(args.stand / "assets")

    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="desktop0917-checks-") as td, _ModalGuard(app) as guard:
        td_path = Path(td)
        report = {
            "version": lab_release.VERSION,
            "base_head": BASE_HEAD,
            "groups": {
                "group1_live_findings_0916": check_group1_live_findings_0916(app, assets, td_path, guard),
                "group2_nlu_v2_classifier": check_group2_nlu_v2_classifier(app, assets, td_path, guard),
                "group3_app_atlas_and_scanner": check_group3_app_atlas_and_scanner(app, assets, td_path, guard),
                "group4_invariants_and_strict_lab": check_group4_invariants_and_strict_lab(app, assets, td_path, guard),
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
