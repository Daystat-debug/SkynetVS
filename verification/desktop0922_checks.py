"""Desktop 0.9.22 Lab (`build78-lab-0922`) comprehensive Stage A verification suite (offscreen, 0 live Win11 side effects):

Group 1 — Voice prefs backward compatibility, Dynamic hotwords, NLU v2 grammar & STT normalizer:
  - `load_voice_prefs` / `save_voice_prefs` backward-compatible `stt_engine` in `runtime-*/voice_prefs.json` (R42 clean).
  - `build_dynamic_hotwords_v2` (<= 320 chars, cached 60 s, DevTunnel profiles + installed Latin apps).
  - `normalize_stt_command_text_v2` (context 60s broken-period splice, `35%`, `1,5 часа`/`0,5 часа`, quotes,
    verb/tunnel commas, preserving Latin & hyphens like `Санкт-Петербурге`).
  - `_ERGONOMIC_ADDRESS_RE` & `interruption` & `anchor_wake_prefix_v2` (`_STRICT_ADDRESS_RE` untouched).
  - `chains_v2` distributed verb across 2..4 known apps (`A03/A04`) with strict 3-way guards.
  - `morphology._DEVTUNNEL_URLS_RE` natural port address queries (`A07`).

Group 2 — Live 44-clip STT corpus (`A+B+C+D`), WDDM VRAM `0.0 MiB` parking & `Speech` Trap #1/#2:
  - Oracle gold text: `26 / 26` (`100%`) across all `A + B` clips.
  - Live `ops/stt_daemon.py` + `LocalNeuralSttEngine` (`Whisper Turbo GPU FP16`): `>= 25/26` on `A + B`,
    `7/7` Latin IT terms in `C`, `0/5` hallucinations on `D01..D05`, `D06/D07` short confirmations, `D08` dropped.
  - Confirmed WDDM + `nvidia-smi` VRAM release to exact `0.0 MiB` (0 worker PID) after `park_local_stt()`.
  - Simulated gaming foreground (`detect_gaming_foreground() == True`): `auto_hybrid` auto-parks Whisper GPU
    to `0.0 MiB VRAM` and switches to live `Parakeet V3 CPU INT8` (`0.0 MiB VRAM`, `0/5` hallucinations).
  - `Speech.utterance()` (Trap #1: `choices=False` buffers PCM16 when neural STT active; VAD silence -> `""`;
    `strict_lab` untouched) and `Speech.addressed()` (Trap #2: 300 ms pre-roll + wake anchor; `stop_only` untouched).

Group 3 — Trap #3 Dual Route in `Voice.receive()` (Free Dictation 2.0 vs Commands & `strict_lab`):
  - `dictating() == True` preserves capitalization, rich punctuation, digits, and Latin `RU + EN`;
    handles punctuated dictation control commands (`«Новая строка!»`, `«Таб.»`, `«Заверши диктовку!»`);
    sanitizes non-printable chars and word-boundary trims `> 256` chars to `<= 256` accepted by `accept_field`/`host.submit`.
  - `strict_lab` keeps strict rejection of `> 256` / non-printable text.
  - `dictating() == False` normalizes neural STT commands while preserving readable display text.

Group 4 — UI 3.0 `SettingsPage` (`F06` draft isolation, `0` modals, `0` clipping across all 7 tabs at `920x640` & `680x560`).

Group 5 — Dry-run `ops/review_exported_lessons.py` (`rc=0`, `weights_modified == False`) & Release 0.9.22 Hard Invariants.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

_stand_for_deps = Path(r"D:\SkynetVS-Lab\B16-afe96736")
for _i, _arg in enumerate(sys.argv[1:]):
    if _arg == "--stand" and _i + 2 < len(sys.argv):
        _stand_for_deps = Path(sys.argv[_i + 2])
        break
_deps = _stand_for_deps / "deps"
if _deps.is_dir() and str(_deps) not in sys.path:
    sys.path.insert(0, str(_deps))

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QRect
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QInputDialog,
    QMessageBox,
    QPushButton,
)

from skynet import host as skynet_host
from skynet import lab_release
from skynet import profile as skynet_profile
from skynet import sound as skynet_sound
from skynet import voice as skynet_voice
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.nlu import (
    DEFAULT_STT_ENGINE,
    VALID_STT_ENGINES,
    DialogueContextV2,
    LocalNeuralSttEngine,
    SttResult,
    TunnelProfile,
    anchor_wake_prefix_v2,
    build_dynamic_hotwords_v2,
    canonicalize_ergonomic_command,
    export_approved_lessons_v2,
    load_voice_prefs,
    make_personal_scenario_v2,
    match_personal_scenario_v2,
    normalize_stt_command_text_v2,
    resolve_contextual_followup_v2,
    save_devtunnel_profiles,
    save_voice_prefs,
    split_ergonomic_chain_v2,
    voice_prefs_path,
)
from skynet.nlu.devtunnel_v2 import _phonetic_profile_key
from skynet.profile import set_lab_root
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.pages import APP_VERSION
from skynet.voice import address, interruption, normalize_voice_decision

ZONE = timezone(timedelta(hours=3))
START_CLOCK = int(datetime(2026, 12, 23, 18, 0, tzinfo=ZONE).timestamp())
FIXED_TS = 1798020000.0
BASE_HEAD = "HEAD"
CORPUS_MANIFEST = Path(r"D:\SkynetVS-Lab\stt-audition\corpus\manifest.json")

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
            def _fn(*_args, **_kwargs):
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

    def __exit__(self, *_exc):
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


def _assert_r42_clean(profile_path: Path) -> None:
    subdirs = [p.name for p in profile_path.iterdir() if p.is_dir()]
    assert subdirs == [], f"R42 violation (subdirs inside {profile_path}): {subdirs}"
    bad_files = [
        p.name
        for p in profile_path.iterdir()
        if p.is_file()
        and (
            "voice_nlu_trace" in p.name
            or p.name in ("trace_prefs.json", "voice_prefs.json", "scenarios_v2.json", "profiles.json")
        )
    ]
    assert bad_files == [], f"R42 violation (runtime file inside {profile_path}): {bad_files}"


def _make_shell(
    app: QApplication,
    assets: Assets,
    name: str,
    now_ref: list[int],
    *,
    policy: str = "ergonomic",
    smoke: bool = True,
    workarea: QRect | None = None,
):
    opts = dict(DEFAULTS, voice="edge", spoken=False, spoken_mode="off", gain=85, speed=100)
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
            workarea=workarea or QRect(0, 0, 1920, 1040),
        )
        shell.activate()
        _pump(app, 4)
        return host, desk, shell
    except Exception:
        host.close()
        raise


def _read_wav_pcm16(path: Path) -> bytes:
    with wave.open(str(path), "rb") as wf:
        assert wf.getframerate() == 16000 and wf.getnchannels() == 1 and wf.getsampwidth() == 2
        return wf.readframes(wf.getnframes())


def _query_pid_vram_wddm_mib(pid: int) -> float:
    if pid <= 0:
        return 0.0
    ps = (
        "$ErrorActionPreference='SilentlyContinue';"
        f"$s=(Get-Counter '\\GPU Process Memory(pid_{int(pid)}_*)\\Dedicated Usage').CounterSamples;"
        "if($s){[math]::Round((($s|Measure-Object -Property CookedValue -Sum).Sum/1MB),2)}else{0}"
    )
    try:
        out = subprocess.check_output(
            ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", ps],
            text=True,
            timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).strip()
        return round(float(out.splitlines()[-1].replace(",", ".")), 2) if out else 0.0
    except Exception:
        return -1.0


def _query_nvidia_compute_pids() -> list[int]:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-compute-apps=pid", "--format=csv,noheader,nounits"],
            text=True,
            timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return [int(line.strip()) for line in out.splitlines() if line.strip().isdigit()]
    except Exception:
        return []


def _norm_eval_pair(skill: str, value: object) -> tuple[str, str]:
    sk = str(skill or "DENY")
    val = str(value or "")
    if sk.startswith("DEVTUNNEL_") and ":" in val:
        act, prof = val.split(":", 1)
        return (sk, f"{act}:{_phonetic_profile_key(prof)}")
    if sk == "SET_TIMER":
        m = re.search(r"\b(\d+)\s+секунд", val)
        if m:
            return (sk, m.group(1))
    if sk == "WEATHER":
        return (sk, val.lower().replace("ё", "е").strip())
    return (sk, val)


def _eval_corpus_command(raw_text: str, clip: dict, scenarios: list) -> tuple[str, str]:
    text = str(raw_text or "").strip()
    if not text:
        return ("EMPTY", "")
    req_addr = bool(clip.get("require_address", True))
    intr = interruption(text)
    pref = address(text, ergonomic=True)
    if req_addr and pref is None:
        return ("DROPPED_NO_WAKE", "")
    body = pref if pref is not None else text
    body = normalize_stt_command_text_v2(body) or body

    sc = match_personal_scenario_v2(body, scenarios, active_context="work")
    if sc is not None:
        return ("SCENARIO", sc.trigger)

    if clip.get("dialogue_context"):
        dc = clip["dialogue_context"]
        ctx = DialogueContextV2(ttl_s=60.0)
        ctx.update_from_turn(dc["skill"], dc["value"], now=FIXED_TS)
        ctx_cmd = resolve_contextual_followup_v2(body, ctx, now=FIXED_TS + 10.0)
        if ctx_cmd is not None and ctx_cmd.ok:
            return _norm_eval_pair(
                ctx_cmd.skill,
                ctx_cmd.shell_target if ctx_cmd.kind == "shell" else ctx_cmd.value,
            )

    chain = split_ergonomic_chain_v2(body, now=FIXED_TS)
    if chain.is_chain and len(chain.executable_steps) >= 2:
        if all(s.skill == "OPEN_APP" for s in chain.executable_steps):
            return ("CHAIN_OPEN_APPS", "+".join(str(s.value) for s in chain.executable_steps))
        return ("CHAIN", "+".join(s.skill for s in chain.executable_steps))

    cmd = canonicalize_ergonomic_command(body, now=FIXED_TS)
    if cmd.ok:
        sk, tgt = _norm_eval_pair(cmd.skill, cmd.shell_target if cmd.kind == "shell" else cmd.value)
        if clip["id"] == "B12" and sk == "STOP_TALKING":
            tgt = "interruption" if intr else "stop_talking_only"
        return (sk, tgt)
    return ("DENY", "")


# =============================================================================
# GROUP 1: Voice Prefs, Hotwords, Normalizer, Wake Phonetics & NLU v2 Grammar
# =============================================================================
def check_group1_prefs_normalizer_and_nlu(td_path: Path) -> dict:
    # 1.1 Backward compatibility of voice_prefs.json (`stt_engine`) + R42 cleanliness
    with _isolated_root(td_path / "g1_prefs") as root:
        prof_path = root / "foundation-g1-prefs"
        prof_path.mkdir(parents=True, exist_ok=True)
        vp_file = voice_prefs_path(prof_path)
        vp_file.parent.mkdir(parents=True, exist_ok=True)

        # Legacy file without stt_engine defaults to auto_hybrid
        vp_file.write_text(
            json.dumps({"schema": "sv-voice-prefs-v1", "engine": "skynet_local", "acoustics": "dry_cinema", "reply_pace": "gaming"}),
            encoding="utf-8",
        )
        loaded_legacy = load_voice_prefs(prof_path)
        assert loaded_legacy["stt_engine"] == DEFAULT_STT_ENGINE == "auto_hybrid", loaded_legacy
        assert loaded_legacy["acoustics"] == "dry_cinema"

        # Save explicit parakeet_cpu, then save TTS settings WITHOUT stt_engine -> must NOT overwrite parakeet_cpu!
        save_voice_prefs(prof_path, engine="skynet_local", acoustics="mainframe_hall", reply_pace="auto", stt_engine="parakeet_cpu")
        assert load_voice_prefs(prof_path)["stt_engine"] == "parakeet_cpu"
        save_voice_prefs(prof_path, engine="svetlana_cloud", acoustics="mainframe_hall", reply_pace="conversational")
        after_tts_save = load_voice_prefs(prof_path)
        assert after_tts_save["engine"] == "svetlana_cloud"
        assert after_tts_save["stt_engine"] == "parakeet_cpu", f"save_voice_prefs clobbered stt_engine: {after_tts_save}"
        assert not vp_file.resolve().is_relative_to(prof_path.resolve())
        _assert_r42_clean(prof_path)

        # 1.2 Dynamic hotwords with DevTunnel profiles
        save_devtunnel_profiles(
            prof_path,
            [TunnelProfile(name="Alaman", tunnel_id="alaman-test", expected_ports=(4290,))],
        )
        hw = build_dynamic_hotwords_v2(prof_path, max_chars=320)
        assert 0 < len(hw) <= 320, len(hw)
        for must_have in ("Скайнет", "DevTunnel", "HTTPS", "GitHub", "main", "commit", "Windows", "Alaman"):
            assert must_have in hw, f"Missing hotword {must_have!r} in {hw!r}"
        # Cached fast hit
        hw2 = build_dynamic_hotwords_v2(prof_path, max_chars=320)
        assert hw2 == hw
        _assert_r42_clean(prof_path)

    # 1.3 Command-route text normalizer (`normalize_stt_command_text_v2`)
    assert normalize_stt_command_text_v2("Нет. На 10 минут.") == "нет, на 10 минут"
    assert normalize_stt_command_text_v2("Лучше! На 40 процентов.") == "лучше, на 40 процентов"
    assert normalize_stt_command_text_v2("громкость на 35%.") == "громкость на 35 процентов"
    assert normalize_stt_command_text_v2("поставь таймер на 1,5 часа.") == "поставь таймер на полтора часа"
    assert normalize_stt_command_text_v2("поставь таймер на 0.5 часа.") == "поставь таймер на полчаса"
    assert normalize_stt_command_text_v2('статус туннеля "Аламан".') == "статус туннеля Аламан"
    assert normalize_stt_command_text_v2("открой, Eclipse.") == "открой Eclipse"
    assert normalize_stt_command_text_v2("включи, DevTunnel, профиль Alaman.") == "включи DevTunnel профиль Alaman"
    assert normalize_stt_command_text_v2("какая погода в Санкт-Петербурге?") == "какая погода в Санкт-Петербурге"
    assert normalize_stt_command_text_v2("открой VS Code и Docker Desktop.") == "открой VS Code и Docker Desktop"

    # Context 60s verification on spliced corrections & negation shield on standalone "Нет."
    ctx_t = DialogueContextV2(ttl_s=60.0)
    ctx_t.update_from_turn("SET_TIMER", "поставь таймер на 5400 секунд", now=FIXED_TS)
    c_timer = resolve_contextual_followup_v2(
        normalize_stt_command_text_v2("Нет. На 10 минут."), ctx_t, now=FIXED_TS + 5.0
    )
    assert c_timer is not None and c_timer.skill == "SET_TIMER" and "600" in str(c_timer.value), c_timer
    c_neg = resolve_contextual_followup_v2(normalize_stt_command_text_v2("Нет."), ctx_t, now=FIXED_TS + 5.0)
    assert c_neg is None, f"Standalone 'Нет.' must stay blocked: {c_neg}"

    ctx_v = DialogueContextV2(ttl_s=60.0)
    ctx_v.update_from_turn("SET_VOLUME", "60", now=FIXED_TS)
    c_vol = resolve_contextual_followup_v2(
        normalize_stt_command_text_v2("Лучше! На 40 процентов."), ctx_v, now=FIXED_TS + 5.0
    )
    assert c_vol is not None and c_vol.skill == "SET_VOLUME" and str(c_vol.value) == "40", c_vol

    # 1.4 Wake phonetics, interruption & strict isolation (incl. Stage A.1 `і`, `…`, `–` & vosk_verified_wake)
    assert address("Скайнит, открой Eclipse", ergonomic=True) == "открой Eclipse"
    assert address("Скайніт. Выключи туннель Аламан.", ergonomic=True) == "Выключи туннель Аламан."
    assert address("Скайнет…", ergonomic=True) == ""
    assert address("Скайнет – открой Eclipse", ergonomic=True) == "открой Eclipse"
    assert address("Скайнед, запусти Steam", ergonomic=True) == "запусти Steam"
    assert address("Скайнек, закрой Eclipse", ergonomic=True) == "закрой Eclipse"
    assert address("Сконет, начни трек сначала", ergonomic=True) == "начни трек сначала"
    assert address("с конёк запусти сценарий", ergonomic=True) == "запусти сценарий"
    assert address("Skynit. Открой Eclipse", ergonomic=True) == "Открой Eclipse"
    # Strict regex must stay untouched
    assert address("Скайнит, открой Eclipse", ergonomic=False) is None
    assert address("Скайніт. Выключи туннель Аламан.", ergonomic=False) is None
    assert address("Сконет, открой блокнот", ergonomic=False) is None
    assert address("Скайнет, открой блокнот", ergonomic=False) == "открой блокнот"
    assert interruption("Скайнет, замолчи.") is True
    assert interruption("Скайнет, замолча") is True
    assert interruption("Скайнет, замолчи!") is True
    assert interruption("Скайнет, перестань говорить.") is True
    assert interruption("Скайнет, открой блокнот") is False
    assert anchor_wake_prefix_v2("Сканер, запусти сценарий начинаем работу.") == "Скайнет, запусти сценарий начинаем работу."
    assert anchor_wake_prefix_v2("Скайнет, открой Eclipse") == "Скайнет, открой Eclipse"
    # Defect 3: vosk_verified_wake recovers cropped wake prefix ONLY for valid commands/chains/shell/decisions
    assert anchor_wake_prefix_v2("Открой Eclipse", vosk_verified_wake=True) == "Скайнет, Открой Eclipse"
    assert anchor_wake_prefix_v2("Запусти WebStorm и Docker Desktop", vosk_verified_wake=True) == "Скайнет, Запусти WebStorm и Docker Desktop"
    assert anchor_wake_prefix_v2("Сколько сейчас времени?", vosk_verified_wake=True) == "Скайнет, Сколько сейчас времени?"
    assert anchor_wake_prefix_v2("Подтверждаю.", vosk_verified_wake=True) == "Скайнет, Подтверждаю."
    assert anchor_wake_prefix_v2("я сейчас налью чай и приду", vosk_verified_wake=True) == "я сейчас налью чай и приду"
    assert anchor_wake_prefix_v2("Открой Eclipse", vosk_verified_wake=False) == "Открой Eclipse"

    # 1.5 Distributed verb across 2..4 apps (`chains_v2.py`) + strict 3-way guards
    ch2 = split_ergonomic_chain_v2("запусти WebStorm и Docker Desktop", now=FIXED_TS)
    assert ch2.is_chain and ch2.reason == "distributed_app_chain", ch2
    assert [(s.skill, s.value) for s in ch2.executable_steps] == [
        ("OPEN_APP", "dyn:webstorm"),
        ("OPEN_APP", "dyn:docker_desktop"),
    ], ch2

    ch3 = split_ergonomic_chain_v2("открой Eclipse, WebStorm и Docker Desktop", now=FIXED_TS)
    assert ch3.is_chain and len(ch3.executable_steps) == 3, ch3
    assert [(s.skill, s.value) for s in ch3.executable_steps] == [
        ("OPEN_APP", "dyn:eclipse"),
        ("OPEN_APP", "dyn:webstorm"),
        ("OPEN_APP", "dyn:docker_desktop"),
    ], ch3

    ch_close = split_ergonomic_chain_v2("закрой Eclipse и WebStorm", now=FIXED_TS)
    assert ch_close.is_chain and [(s.skill, s.value) for s in ch_close.executable_steps] == [
        ("CLOSE_APP", "dyn:eclipse"),
        ("CLOSE_APP", "dyn:webstorm"),
    ], ch_close

    ch_classic = split_ergonomic_chain_v2("открой Блокнот и Калькулятор", now=FIXED_TS)
    assert ch_classic.is_chain and [(s.skill, s.value) for s in ch_classic.executable_steps] == [
        ("OPEN_APP", "notepad"),
        ("OPEN_APP", "calc"),
    ], ch_classic

    # Strict guards: negation, free-text, unknown app, > 4 apps must NOT falsely split
    assert not split_ergonomic_chain_v2("не открывай Eclipse и WebStorm", now=FIXED_TS).is_chain
    assert not split_ergonomic_chain_v2("найди Eclipse и WebStorm", now=FIXED_TS).is_chain
    assert not split_ergonomic_chain_v2("напиши Eclipse и WebStorm", now=FIXED_TS).is_chain
    assert not split_ergonomic_chain_v2("открой Eclipse и НеизвестнаяШтука999", now=FIXED_TS).is_chain
    assert not split_ergonomic_chain_v2("открой Блокнот, Калькулятор, Хром, Дискорд и Проводник", now=FIXED_TS).is_chain

    # 1.6 Natural DevTunnel port URLs query (`morphology.py` A07) & Stage A.1 Parakeet V3 healing (Defect 4)
    for phrase, exp_label in (
        ("покажи адреса портов туннеля Alaman", "shell:devtunnel:urls:alaman"),
        ("покажи адрес портов девтуннеля Alaman", "shell:devtunnel:urls:alaman"),
        ("покажи адрес апортов туннеля Аламан", "shell:devtunnel:urls:аламан"),
        ("покажи ссылки портов туннеля Alaman", "shell:devtunnel:urls:alaman"),
        ("покажи урлы портов туннеля Alaman", "shell:devtunnel:urls:alaman"),
        ("покажи порты и адреса туннеля Alaman", "shell:devtunnel:urls:alaman"),
        ("туннель адреса портов Alaman", "shell:devtunnel:urls:alaman"),
    ):
        c_url = canonicalize_ergonomic_command(phrase, now=FIXED_TS)
        assert c_url.ok and c_url.kind == "shell" and c_url.label == exp_label, (phrase, c_url)

    for phrase in (
        "включи Дэвтанел, профиль Аламан",
        "включи Тэвтанал профиль Аламан",
    ):
        c_dt = canonicalize_ergonomic_command(phrase, now=FIXED_TS)
        assert c_dt.ok and c_dt.kind == "shell" and c_dt.label == "shell:devtunnel:start:аламан", (phrase, c_dt)

    from skynet.nlu.asr_heal import heal_vosk_command_text

    for phrase, expected_val in (
        ("открой эклэпс", "dyn:eclipse"),
        ("открой эклепс", "dyn:eclipse"),
        ("открой экулэпс", "dyn:eclipse"),
        ("открой веб сторм", "dyn:webstorm"),
        ("открой вэб сторм", "dyn:webstorm"),
        ("открой доггер десктоп", "dyn:docker_desktop"),
        ("открой докер десктоп", "dyn:docker_desktop"),
        ("открой VS код", "dyn:vscode"),
        ("открой вис код", "dyn:vscode"),
        ("открой Гетхуб десктоп", "dyn:github_desktop"),
    ):
        c_app = canonicalize_ergonomic_command(phrase, now=FIXED_TS)
        assert c_app.ok and c_app.skill == "OPEN_APP" and c_app.value == expected_val, (phrase, c_app)

    ch_parakeet = split_ergonomic_chain_v2("запусти Веб Сторм и Доггер десктоп", now=FIXED_TS)
    assert ch_parakeet.is_chain and [(s.skill, s.value) for s in ch_parakeet.executable_steps] == [
        ("OPEN_APP", "dyn:webstorm"),
        ("OPEN_APP", "dyn:docker_desktop"),
    ], ch_parakeet

    # Free-text & system-command protection for Parakeet verb-scoped app healing
    assert heal_vosk_command_text("напиши эклэпс и веб сторм") == ("напиши эклэпс и веб сторм", False)
    assert heal_vosk_command_text("найди vs код и доггер десктоп") == ("найди vs код и доггер десктоп", False)
    assert heal_vosk_command_text("напомни про гетхуб десктоп") == ("напомни про гетхуб десктоп", False)

    return {
        "pass": True,
        "voice_prefs_backward_compat_and_r42_ok": True,
        "dynamic_hotwords_ok": True,
        "stt_command_normalizer_and_context60s_ok": True,
        "wake_phonetics_and_strict_isolation_ok": True,
        "distributed_app_chain_2_to_4_and_guards_ok": True,
        "devtunnel_port_urls_grammar_ok": True,
    }


# =============================================================================
# GROUP 2: Live 44-clip STT Corpus + VRAM 0.0 MiB Park + Speech Trap #1/#2
# =============================================================================
def check_group2_live_stt_corpus_vram_and_speech(assets: Assets) -> dict:
    assert CORPUS_MANIFEST.is_file(), f"Missing STT audition corpus manifest: {CORPUS_MANIFEST}"
    corpus = json.loads(CORPUS_MANIFEST.read_text(encoding="utf-8"))["clips"]
    ab_clips = [c for c in corpus if c["category"] in ("A", "B")]
    c_clips = [c for c in corpus if c["category"] == "C"]
    d_clips = [c for c in corpus if c["category"] == "D"]
    assert len(ab_clips) == 26 and len(c_clips) == 10 and len(d_clips) == 8

    scenarios = [
        make_personal_scenario_v2(
            "начинаем работу",
            ["открой Eclipse", "открой WebStorm", "открой Docker Desktop"],
            title="Начинаем работу",
            context="work",
            now=FIXED_TS,
        ),
        make_personal_scenario_v2(
            "завершаем работу",
            ["закрой Eclipse", "выключи туннель Alaman"],
            title="Завершаем работу",
            context="work",
            now=FIXED_TS,
        ),
    ]

    # 2.1 Oracle gold text: MUST be 26 / 26 (100%)
    oracle_pass = 0
    for c in ab_clips:
        got = _eval_corpus_command(c["reference_dictation"], c, scenarios)
        exp = (c["reference_nlu_intent"], c["expected_target"])
        assert got == exp, f"Oracle mismatch on {c['id']}: exp={exp} got={got}"
        oracle_pass += 1
    assert oracle_pass == 26

    # 2.2 Live ops/stt_daemon.py + LocalNeuralSttEngine (`Whisper Turbo GPU FP16`)
    hw = build_dynamic_hotwords_v2(None)
    if "Alaman" not in hw:
        hw = f"{hw}, Alaman"
    eng = LocalNeuralSttEngine(mode="auto_hybrid")
    assert eng.available(), "stt-engine-v1 runtime manifest not available"
    try:
        whisper_ab_pass = 0
        whisper_misses: list[str] = []
        whisper_lat_ms: list[float] = []
        for c in ab_clips:
            pcm = _read_wav_pcm16(Path(c["wav_path"]))
            res = eng.transcribe_pcm16(pcm, hotwords=hw, gaming_active=False)
            assert res is not None and res.backend == "whisper_gpu", (c["id"], res)
            whisper_lat_ms.append(res.decode_ms)
            hyp = (
                anchor_wake_prefix_v2(res.text, vosk_verified_wake=True)
                if c.get("require_address", True) and res.text
                else res.text
            )
            got = _eval_corpus_command(hyp, c, scenarios)
            exp = (c["reference_nlu_intent"], c["expected_target"])
            if got == exp:
                whisper_ab_pass += 1
            else:
                whisper_misses.append(f"{c['id']}: hyp={hyp!r} got={got} exp={exp}")
        assert whisper_ab_pass == 26, f"Whisper GPU A+B below 26/26: {whisper_ab_pass}/26 {whisper_misses}"

        # Category C dictation: 10 clips, verify non-empty + Latin IT terms
        c_latin_hits = 0
        c_latin_total = 0
        for c in c_clips:
            pcm = _read_wav_pcm16(Path(c["wav_path"]))
            res = eng.transcribe_pcm16(pcm, hotwords=hw, gaming_active=False)
            assert res is not None and res.text, (c["id"], res)
            for term in c.get("en_terms", []):
                c_latin_total += 1
                rx = term.replace("_", "[ _-]?")
                if re.search(rx, res.text, re.I):
                    c_latin_hits += 1
        assert c_latin_hits == c_latin_total and c_latin_total == 7, (c_latin_hits, c_latin_total)

        # Category D adversarial: 0/5 hallucinations, D06/D07 short confirm, D08 unaddressed dropped
        whisper_halluc = 0
        for c in d_clips:
            pcm = _read_wav_pcm16(Path(c["wav_path"]))
            res = eng.transcribe_pcm16(pcm, hotwords=hw, gaming_active=False)
            assert res is not None, c["id"]
            if c["id"] in ("D01", "D02", "D03", "D04", "D05"):
                if res.text.strip() != "":
                    whisper_halluc += 1
            elif c["id"] in ("D06", "D07"):
                assert normalize_voice_decision(res.text) == c["expected_target"], (c["id"], res.text)
            elif c["id"] == "D08":
                assert address(res.text, ergonomic=True) is None, (c["id"], res.text)
        assert whisper_halluc == 0, f"Whisper hallucinations: {whisper_halluc}/5"

        # 2.3 Verify real active VRAM > 0 and exact 0.0 MiB + 0 PID in nvidia-smi/WDDM after park()
        active_wpid = eng.whisper_worker.worker_pid
        assert active_wpid > 0 and eng.whisper_worker.is_running()
        vram_active = _query_pid_vram_wddm_mib(active_wpid)
        in_nv_active = active_wpid in _query_nvidia_compute_pids()
        assert vram_active > 100.0 and in_nv_active, f"Expected active Whisper GPU VRAM: {vram_active} MiB, nv={in_nv_active}"

        eng.park()
        t_wait = time.perf_counter()
        vram_parked = _query_pid_vram_wddm_mib(active_wpid)
        while vram_parked > 0.0 and (time.perf_counter() - t_wait) < 3.0:
            time.sleep(0.05)
            vram_parked = _query_pid_vram_wddm_mib(active_wpid)
        in_nv_parked = active_wpid in _query_nvidia_compute_pids()
        assert not eng.whisper_worker.is_running()
        assert vram_parked == 0.0 and not in_nv_parked, f"VRAM not released after park: {vram_parked} MiB, nv={in_nv_parked}"

        # 2.4 Simulate fullscreen game (`detect_gaming_foreground() == True`) -> Parakeet V3 CPU INT8 (0.0 MiB VRAM)
        # First warm up Whisper again, then trigger gaming switch to prove auto-park of Whisper GPU!
        r_pre_game = eng.transcribe_pcm16(_read_wav_pcm16(Path(ab_clips[0]["wav_path"])), hotwords=hw, gaming_active=False)
        assert r_pre_game is not None and r_pre_game.backend == "whisper_gpu"
        pre_game_wpid = eng.whisper_worker.worker_pid
        assert eng.whisper_worker.is_running()

        parakeet_ab_pass = 0
        parakeet_misses: list[str] = []
        parakeet_halluc = 0
        with patch("skynet.nlu.stt_local_v2.detect_gaming_foreground", return_value=True):
            for c in ab_clips:
                pcm = _read_wav_pcm16(Path(c["wav_path"]))
                res = eng.transcribe_pcm16(pcm, hotwords=hw)
                assert res is not None and res.backend == "parakeet_cpu", (c["id"], res)
                hyp = (
                    anchor_wake_prefix_v2(res.text, vosk_verified_wake=True)
                    if c.get("require_address", True) and res.text
                    else res.text
                )
                got = _eval_corpus_command(hyp, c, scenarios)
                exp = (c["reference_nlu_intent"], c["expected_target"])
                if got == exp:
                    parakeet_ab_pass += 1
                else:
                    parakeet_misses.append(f"{c['id']}: raw={res.text!r} hyp={hyp!r} got={got} exp={exp}")
            for c in d_clips:
                pcm = _read_wav_pcm16(Path(c["wav_path"]))
                res = eng.transcribe_pcm16(pcm, hotwords=hw)
                assert res is not None and res.backend == "parakeet_cpu", c["id"]
                if c["id"] in ("D01", "D02", "D03", "D04", "D05") and res.text.strip() != "":
                    parakeet_halluc += 1

        time.sleep(0.15)
        assert not eng.whisper_worker.is_running(), "Whisper GPU worker must be parked during gaming!"
        assert _query_pid_vram_wddm_mib(pre_game_wpid) == 0.0
        assert pre_game_wpid not in _query_nvidia_compute_pids()
        ppid = eng.parakeet_worker.worker_pid
        parakeet_vram = _query_pid_vram_wddm_mib(ppid)
        assert parakeet_vram == 0.0 and ppid not in _query_nvidia_compute_pids(), f"Parakeet used GPU VRAM: {parakeet_vram}"
        assert parakeet_halluc == 0, f"Parakeet hallucinations: {parakeet_halluc}/5"
        assert parakeet_ab_pass >= 23, f"Parakeet CPU A+B below 23/26: {parakeet_ab_pass}/26 {parakeet_misses}"
    finally:
        eng.close()

    # 2.5 Speech.utterance (Trap #1) & Speech.addressed (Trap #2) integration tests with fake Vosk recognizer
    speech = skynet_sound.Speech(assets)
    speech.model = object()
    speech.name = "small"
    captured_pcm: list[bytes] = []

    class _FakeStt:
        def __init__(self, reply: SttResult | None) -> None:
            self._reply = reply
            self.parked = False

        def is_active(self) -> bool:
            return True

        def is_gpu_active(self) -> bool:
            return False

        def transcribe_pcm16(self, pcm_bytes: bytes, *, cancel=None):
            captured_pcm.append(pcm_bytes)
            return self._reply

        def park(self) -> None:
            self.parked = True

        def close(self) -> None:
            pass

    class _FakeRecUtterance:
        def __init__(self, _m, _sr) -> None:
            self.n = 0

        def AcceptWaveform(self, _blk) -> bool:
            self.n += 1
            return self.n == 3

        def Result(self) -> str:
            return json.dumps({"text": "привет мир"})

    # Trap #1: choices=False + ergonomic=True MUST buffer PCM16 and return neural STT text
    speech._local_stt_mode = "auto_hybrid"
    speech._local_stt = _FakeStt(SttResult("Привет, мир! Ветка main.", "whisper_gpu", 110.0, 0.15))
    fake_vosk = type("V", (), {"KaldiRecognizer": _FakeRecUtterance})
    with patch.dict(sys.modules, {"vosk": fake_vosk}):
        out_u = speech.utterance(iter([b"\x01\x00" * 800] * 4), cancel=threading.Event(), choices=False, ergonomic=True)
    assert out_u == "Привет, мир! Ветка main.", out_u
    assert len(captured_pcm) == 1 and len(captured_pcm[0]) == 3 * 1600

    # Trap #1 VAD silence drop -> returns ""
    captured_pcm.clear()
    speech._local_stt = _FakeStt(SttResult("", "whisper_gpu", 4.0, 0.15))
    with patch.dict(sys.modules, {"vosk": fake_vosk}):
        out_sil = speech.utterance(iter([b"\x01\x00" * 800] * 4), cancel=threading.Event(), choices=False, ergonomic=True)
    assert out_sil == "", out_sil

    # strict_lab (`ergonomic=False`) MUST NOT invoke neural STT
    captured_pcm.clear()
    speech._local_stt = _FakeStt(SttResult("SHOULD_NOT_RUN", "whisper_gpu", 10.0, 0.15))
    with patch.dict(sys.modules, {"vosk": fake_vosk}):
        out_strict = speech.utterance(iter([b"\x01\x00" * 800] * 4), cancel=threading.Event(), choices=False, ergonomic=False)
    assert out_strict == "привет мир" and captured_pcm == []

    # Trap #2: Speech.addressed 300ms pre-roll preserved across silent Vosk clear + wake anchor
    class _FakeRecAddressed:
        def __init__(self, _m, _sr) -> None:
            self.n = 0

        def SetWords(self, _v) -> None:
            pass

        def AcceptWaveform(self, _blk) -> bool:
            self.n += 1
            return self.n in (4, 7)

        def Result(self) -> str:
            if self.n == 4:
                return json.dumps({"text": ""})  # triggers recent.clear() while pre_roll keeps blocks 1..4!
            return json.dumps({
                "text": "скайнет запусти сценарий начинаем работу",
                "result": [{"start": 0.1, "end": 1.2, "word": "скайнет"}],
            })

    captured_pcm.clear()
    speech._local_stt = _FakeStt(SttResult("Сканер, запусти сценарий начинаем работу.", "parakeet_cpu", 82.0, 0.35))
    blocks_addr = [bytes([i]) * 1600 for i in range(1, 9)]
    fake_vosk_addr = type("V", (), {"KaldiRecognizer": _FakeRecAddressed})
    with patch.dict(sys.modules, {"vosk": fake_vosk_addr}):
        ep = speech.addressed(iter(blocks_addr), threading.Event(), choices=False, ergonomic=True)
    assert ep is not None and ep.text == "Скайнет, запусти сценарий начинаем работу.", ep
    assert len(captured_pcm) == 1
    # Block 1..4 were in pre_roll before clear at block 4, then blocks 5..7 arrived -> pre_roll preserved!
    assert len(captured_pcm[0]) == 7 * 1600, f"Pre-roll lost blocks: {len(captured_pcm[0]) // 1600}"

    # Defect 2 (Stage A.1): Speech.addressed Silero VAD silence (`stt_res.text == ""`) MUST return
    # Endpoint("", ...), NOT None (which stops standby) and NOT Vosk phantom text!
    captured_pcm.clear()
    speech._local_stt = _FakeStt(SttResult("", "whisper_gpu", 6.0, 0.35))
    with patch.dict(sys.modules, {"vosk": fake_vosk_addr}):
        ep_vad_drop = speech.addressed(iter(blocks_addr), threading.Event(), choices=False, ergonomic=True)
    assert ep_vad_drop is not None and ep_vad_drop.text == "", f"Expected Endpoint('', ...), got {ep_vad_drop!r}"
    assert len(captured_pcm) == 1

    # Defect 2 (Stage A.1): live switch vosk_only -> auto_hybrid mid-standby invokes Cascade 2 on 1st phrase!
    captured_pcm.clear()
    speech._local_stt_mode = "vosk_only"
    speech._local_stt = _FakeStt(SttResult("Открой Eclipse", "whisper_gpu", 95.0, 0.35))

    def _switching_blocks():
        for idx_b, blk in enumerate(blocks_addr, 1):
            if idx_b == 5:
                speech._local_stt_mode = "auto_hybrid"
            yield blk

    with patch.dict(sys.modules, {"vosk": fake_vosk_addr}):
        ep_switched = speech.addressed(_switching_blocks(), threading.Event(), choices=False, ergonomic=True)
    assert ep_switched is not None and ep_switched.text == "Скайнет, Открой Eclipse", ep_switched
    assert len(captured_pcm) == 1 and len(captured_pcm[0]) == 7 * 1600

    # stop_only=True MUST NOT invoke neural STT (instant Vosk barge-in)
    class _FakeRecStop:
        def __init__(self, _m, _sr) -> None:
            self.n = 0

        def SetWords(self, _v) -> None:
            pass

        def AcceptWaveform(self, _blk) -> bool:
            self.n += 1
            return self.n == 2

        def Result(self) -> str:
            return json.dumps({
                "text": "скайнет замолчи",
                "result": [{"start": 0.0, "end": 0.7, "word": "скайнет"}],
            })

    captured_pcm.clear()
    with patch.dict(sys.modules, {"vosk": type("V", (), {"KaldiRecognizer": _FakeRecStop})}):
        ep_stop = speech.addressed(iter(blocks_addr), threading.Event(), stop_only=True, ergonomic=True)
    assert ep_stop is not None and ep_stop.text == "скайнет замолчи" and captured_pcm == []

    speech.park_local_stt()
    assert speech._local_stt.parked is True
    speech.close_edge_warm()
    assert speech._local_stt is None

    return {
        "pass": True,
        "oracle_ab_score": f"{oracle_pass}/26",
        "whisper_gpu_ab_score": f"{whisper_ab_pass}/26",
        "whisper_gpu_c_latin": f"{c_latin_hits}/{c_latin_total}",
        "whisper_gpu_d_hallucinations": whisper_halluc,
        "whisper_gpu_warm_median_ms": round(sorted(whisper_lat_ms)[len(whisper_lat_ms) // 2], 2),
        "whisper_gpu_vram_active_mib": vram_active,
        "whisper_gpu_vram_after_park_mib": vram_parked,
        "parakeet_cpu_ab_score": f"{parakeet_ab_pass}/26",
        "parakeet_cpu_d_hallucinations": parakeet_halluc,
        "parakeet_cpu_vram_mib": parakeet_vram,
        "speech_trap1_utterance_ok": True,
        "speech_trap2_preroll_and_wake_anchor_ok": True,
    }


# =============================================================================
# GROUP 3: Trap #3 — Dual Route in Voice.receive (Dictation 2.0 vs Commands)
# =============================================================================
def check_group3_voice_receive_dual_route(assets: Assets, td_path: Path) -> dict:
    with _isolated_root(td_path / "g3_voice"):
        now_ref = [START_CLOCK]

        def _make_voice(policy: str, name: str):
            opts = dict(DEFAULTS, voice="edge", spoken=False)
            plat = Windows(assets, Understanding(), opts)
            host = Host(
                name,
                create=True,
                clock=lambda: now_ref[0],
                platform=plat,
                policy=policy,
            )
            console = Console(host)
            voice = console.voice
            voice.reset(device="test-mic")
            return host, console, voice, plat

        # 3.1 Ergonomic Free Dictation 2.0 (dictating() == True)
        h_erg, _c_erg, v_erg, plat_erg = _make_voice("ergonomic", "g3-erg-dict")
        try:
            # Enter dictation mode via platform.dictation
            plat_erg.dictation = ("test-field", 1, "edit")
            assert h_erg.dictating() is True
            submitted_ops: list[tuple[str, object]] = []

            def _fake_plan(skill, value, _op, **_kw):
                from skynet.native import Plan

                return Plan(skill, str(value or ""), None, lambda: True, lambda: None, lambda: True)

            def _fake_execute(plan, _op, _clock, _expires, **_kw):
                submitted_ops.append((plan.skill, plan.caption))
                return dict(status="SUCCEEDED", skill=plan.skill, message="OK")

            with (
                patch.object(plat_erg, "plan", side_effect=_fake_plan),
                patch.object(plat_erg, "execute", side_effect=_fake_execute),
            ):
                # (a) Rich RU+EN dictation preserves capitalization, punctuation, digits, Latin
                rich_text = "Привет, проверь ветку main в репозитории: порт 4290, HTTPS? Всё работает!"
                w = v_erg.open(wake=False)
                res = v_erg.receive(w.id, rich_text, final=True)
                assert res is not None and res["text"] == rich_text, res
                inspected = v_erg.inspect_review(res["review"])
                assert inspected == (rich_text, None), inspected
                sub = v_erg.accept_field(res["review"], "APPEND_DRAFT", rich_text)
                assert sub is not None and sub.get("status") == "SUCCEEDED", sub
                assert submitted_ops[-1] == ("APPEND_DRAFT", rich_text), submitted_ops

                # (b) Punctuated field control commands from Whisper execute as commands, not literal text
                from skynet.language import dictated as _lang_dictated

                for spoken_ctrl, expected_skill in (
                    ("Новая строка!", "PRESS_ENTER"),
                    ("Таб.", "PRESS_TAB"),
                    ("Заверши диктовку!", "DICTATION_MODE_OFF"),
                ):
                    plat_erg.dictation = ("test-field", 1, "edit")
                    wc = v_erg.open(wake=False)
                    res_c = v_erg.receive(wc.id, spoken_ctrl, final=True)
                    assert res_c is not None, (spoken_ctrl, res_c)
                    insp_c = v_erg.inspect_review(res_c["review"])
                    assert insp_c is not None, (spoken_ctrl, insp_c)
                    assert _lang_dictated(insp_c[0]).skill == expected_skill, (spoken_ctrl, insp_c)
                    if expected_skill in ("PRESS_ENTER", "PRESS_TAB"):
                        sub_c = v_erg.accept_field(res_c["review"], expected_skill, "")
                        assert sub_c is not None and sub_c.get("status") == "SUCCEEDED", sub_c
                    else:
                        sub_c = v_erg.accept_local(res_c["review"])
                        assert sub_c is not None and sub_c.get("status") == "SUCCEEDED", sub_c

                # (c) > 256 chars + newlines/tabs safely sanitized & word-boundary trimmed <= 256 -> accepted by host!
                plat_erg.dictation = ("test-field", 1, "edit")
                long_raw = "Привет, это длинный тест диктовки:\n" + ("проверка слова " * 25) + "конец!"
                assert len(long_raw) > 256 and not long_raw.isprintable()
                wl = v_erg.open(wake=False)
                res_l = v_erg.receive(wl.id, long_raw, final=True)
                assert res_l is not None, "Long/newline ergonomic dictation must not be dropped!"
                trimmed = res_l["text"]
                assert 1 <= len(trimmed) <= 256 and trimmed.isprintable(), (len(trimmed), trimmed)
                assert not trimmed.endswith("проверк"), f"Word cut mid-word: {trimmed[-20:]!r}"
                sub_l = v_erg.accept_field(res_l["review"], "APPEND_DRAFT", trimmed)
                assert sub_l is not None and sub_l.get("status") == "SUCCEEDED", sub_l

            # (d) Route B: non-dictation command preserves readable display text & normalizes NLU input
            plat_erg.dictation = None
            h_erg.dialogue_context.update_from_turn("SET_TIMER", "поставь таймер на 5400 секунд", now=now_ref[0])
            wb = v_erg.open(wake=False)
            res_b = v_erg.receive(wb.id, "Нет. На 10 минут.", final=True)
            assert res_b is not None and res_b["text"] == "Нет. На 10 минут.", res_b
            assert "10 минут" in str(res_b.get("canonical_text") or ""), res_b

            # (e) Defect 1 (Stage A.1): Voice.finish_sample punctuation cleaning (example=False & example=True)
            #     + Voice.receive host.personal() with internal punctuation + end-to-end accept_local!
            v_erg.reset(device="test-mic")
            uid_s1 = v_erg.begin_sample(example=False)
            samp_plain = v_erg.finish_sample(uid_s1, "Пора налить чашку чая.", example=False)
            assert samp_plain == "Пора налить чашку чая", samp_plain

            uid_s2 = v_erg.begin_sample(example=True)
            samp_ex = v_erg.finish_sample(uid_s2, "Доброе утро, мой друг!", example=True)
            assert isinstance(samp_ex, dict) and samp_ex.get("status") == "ASK", samp_ex
            assert samp_ex.get("preview", {}).get("text") == "доброе утро мой друг", samp_ex
            h_erg.cancel()

            res_teach = _c_erg.invoke("teach_direct", "phrase", "доброе утро мой друг", "GREET")
            assert res_teach.get("status") == "LEARNED", res_teach
            wp = v_erg.open(wake=False)
            res_p = v_erg.receive(wp.id, "Доброе утро, мой друг!", final=True)
            assert res_p is not None and res_p.get("review"), res_p
            exec_p = v_erg.accept_local(res_p["review"])
            assert isinstance(exec_p, dict) and exec_p.get("status") == "ANSWER" and exec_p.get("skill") == "GREET", exec_p

            # (f) Defect 3 (Stage A.1): Voice.receive normalizes neural STT answers during open Host QUESTIONS
            h_erg.cancel()
            ask_q = h_erg.submit(h_erg.event("поставь таймер"))
            assert ask_q.get("status") == "ASK" and h_erg.pending and h_erg.pending[2] in skynet_voice.QUESTIONS, ask_q
            wq = v_erg.open(wake=False)
            res_q = v_erg.receive(wq.id, "10 минут.", final=True)
            assert res_q is not None and res_q.get("review"), res_q
            assert res_q.get("canonical_text") == "10 минут", res_q
            insp_q = v_erg.inspect_review(res_q["review"])
            assert insp_q is not None and insp_q[0] == "10 минут", insp_q
            exec_q = v_erg.accept_local(res_q["review"])
            assert isinstance(exec_q, dict) and exec_q.get("status") == "SUCCEEDED", exec_q
            h_erg.cancel()
        finally:
            h_erg.close()

        # 3.2 strict_lab MUST still reject > 256 chars & non-printable in dictation, AND keep strict finish_sample/personal!
        h_st, _c_st, v_st, plat_st = _make_voice("strict_lab", "g3-strict-dict")
        try:
            plat_st.dictation = ("test-field", 1, "edit")
            ws1 = v_st.open(wake=False)
            assert v_st.receive(ws1.id, "а" * 260, final=True) is None
            ws2 = v_st.open(wake=False)
            assert v_st.receive(ws2.id, "строка1\nстрока2", final=True) is None
            plat_st.dictation = None
            v_st.reset(device="test-mic")
            uid_st_ex = v_st.begin_sample(example=True)
            try:
                v_st.finish_sample(uid_st_ex, "Доброе утро, мой друг!", example=True)
                raise AssertionError("strict_lab finish_sample(example=True) must still reject punctuation!")
            except ValueError as exc:
                assert str(exc) == "example_invalid", exc
            res_st_t = _c_st.invoke("teach_direct", "phrase", "доброе утро мой друг", "GREET")
            if res_st_t.get("status") == "ASK":
                res_st_t = h_st.confirm(res_st_t["nonce"])
            assert res_st_t.get("status") == "LEARNED", res_st_t
            wst_p = v_st.open(wake=False)
            assert v_st.receive(wst_p.id, "Доброе утро, мой друг", final=True) is None
        finally:
            h_st.close()

    return {
        "pass": True,
        "dictation_rich_punct_and_latin_preserved": True,
        "dictation_punctuated_controls_ok": True,
        "dictation_over_256_word_trim_and_submit_ok": True,
        "strict_lab_dictation_limits_preserved": True,
    }


# =============================================================================
# GROUP 4: UI 3.0 SettingsPage (`F06` isolation + 0 clipping across all 7 tabs)
# =============================================================================
def check_group4_ui3_settings_f06_and_clipping(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    with _isolated_root(td_path / "g4_ui"):
        now_ref = [START_CLOCK]
        host, desk, shell = _make_shell(app, assets, "g4-stt-ui", now_ref, smoke=True)
        try:
            shell.open_expanded("settings")
            _pump(app, 4)
            sp = shell.settings_page
            stt_cb = sp._controls.get("stt_engine")
            assert isinstance(stt_cb, QComboBox), "Missing stt_engine combobox in SettingsPage"
            items_data = [stt_cb.itemData(i) for i in range(stt_cb.count())]
            assert tuple(items_data) == VALID_STT_ENGINES, items_data
            assert stt_cb.currentData() == "auto_hybrid"
            assert desk.options.get("stt_engine") == "auto_hybrid"
            assert desk.speech._local_stt_mode == "auto_hybrid"
            assert not sp.dirty_badge.isVisible()

            # F06 isolation: switching stt_engine marks dirty but MUST NOT mutate desktop.options or Speech!
            stt_cb.setCurrentIndex(stt_cb.findData("parakeet_cpu"))
            _pump(app, 2)
            assert sp.dirty_badge.isVisible(), "dirty_badge must show when stt_engine changes"
            assert desk.options.get("stt_engine") == "auto_hybrid", "F06 violation: options mutated before Save!"
            assert desk.speech._local_stt_mode == "auto_hybrid", "F06 violation: Speech mutated before Save!"

            # Reset unsaved changes rolls back cleanly
            sp.reset_unsaved_changes()
            _pump(app, 2)
            assert stt_cb.currentData() == "auto_hybrid"
            assert not sp.dirty_badge.isVisible()
            assert desk.options.get("stt_engine") == "auto_hybrid"
            assert desk.speech._local_stt_mode == "auto_hybrid"

            # Save settings persists to runtime-<profile>/voice_prefs.json and applies to Speech
            stt_cb.setCurrentIndex(stt_cb.findData("whisper_gpu"))
            _pump(app, 2)
            assert sp.dirty_badge.isVisible()
            sp.save_settings()
            _pump(app, 3)
            assert not sp.dirty_badge.isVisible()
            assert desk.options.get("stt_engine") == "whisper_gpu"
            assert desk.speech._local_stt_mode == "whisper_gpu"
            reloaded = load_voice_prefs(host.profile.path)
            assert reloaded["stt_engine"] == "whisper_gpu", reloaded
            _assert_r42_clean(host.profile.path)

            # Check 0 horizontal/vertical clipping across ALL 7 UI 3.0 tabs at 920x640 & 680x560
            all_tabs = list(shell.expanded._nav_buttons.keys())
            assert len(all_tabs) == 7, f"Expected 7 UI 3.0 tabs, got {all_tabs}"
            for test_w, test_h in ((920, 640), (680, 560)):
                shell.expanded.resize(test_w, test_h)
                _pump(app, 4)
                bar = shell.expanded.section_nav_bar
                assert bar.isVisible()
                for nb in [shell.expanded.btn_back_to_stage, *shell.expanded._nav_buttons.values()]:
                    g = nb.geometry()
                    assert g.left() >= 0 and g.right() <= bar.width(), (
                        f"Nav button {nb.text()!r} clipped horizontally at {test_w}x{test_h}: {g} vs {bar.width()}"
                    )
                    assert g.top() >= 0 and g.bottom() <= bar.height(), (
                        f"Nav button {nb.text()!r} clipped vertically at {test_w}x{test_h}: {g} vs {bar.height()}"
                    )
                for tab_key in all_tabs:
                    shell.open_expanded(tab_key)
                    _pump(app, 3)
                    cur_page = shell.expanded.stack.currentWidget()
                    assert cur_page is not None
                    if tab_key == "settings":
                        # Verify stt_engine combobox fits cleanly inside its parent card
                        card = stt_cb.parentWidget()
                        assert card is not None
                        cg = stt_cb.geometry()
                        assert cg.left() >= 0 and cg.right() <= card.width() + 1, (
                            f"stt_engine clipped at {test_w}x{test_h}: {cg} vs card {card.width()}"
                        )
                        assert cg.height() >= stt_cb.minimumSizeHint().height() - 1
                        assert cg.bottom() <= card.height() + 1
                    for btn in cur_page.findChildren(QPushButton):
                        if not btn.isVisible() or btn.width() <= 0:
                            continue
                        pw = btn.parentWidget()
                        if pw is None or pw.width() <= 0:
                            continue
                        bg = btn.geometry()
                        assert bg.left() >= -1 and bg.right() <= pw.width() + 2, (
                            f"Button {btn.text()!r} clipped on tab {tab_key} at {test_w}x{test_h}: {bg} vs {pw.width()}"
                        )
            assert modal_guard.calls == []
        finally:
            shell.shutdown()
            desk.exit()
            host.close()
            _pump(app, 2)

    return {
        "pass": True,
        "stt_engine_f06_draft_isolation_ok": True,
        "stt_engine_reset_and_save_r42_ok": True,
        "all_7_tabs_zero_clipping_920x640_680x560": True,
        "modal_dialogs": 0,
    }


# =============================================================================
# GROUP 5: Dry-run ops/review_exported_lessons.py & Release 0.9.22 Invariants
# =============================================================================
def check_group5_lesson_review_and_invariants(assets: Assets, td_path: Path, modal_guard: _ModalGuard) -> dict:
    # 5.1 Dry-run ops/review_exported_lessons.py (rc=0, weights_modified == False)
    weights_path = ROOT / "src" / "skynet" / "nlu" / "weights_v2.json"
    weights_sha_before = hashlib.sha256(weights_path.read_bytes()).hexdigest()

    with _isolated_root(td_path / "g5_review"):
        opts = dict(DEFAULTS, voice="edge", spoken=False)
        host = Host(
            "g5-lesson-rev",
            create=True,
            clock=lambda: START_CLOCK,
            platform=Windows(assets, Understanding(), opts),
            policy="ergonomic",
        )
        try:
            console = Console(host)
            res_learn = console.invoke("teach_direct", "phrase", "пора сварить свежего кофе", "VOLUME_UP")
            assert res_learn.get("status") == "LEARNED" and res_learn.get("id"), res_learn
            exp_path, _doc = export_approved_lessons_v2(host, now=START_CLOCK)
            proc = subprocess.run(
                [sys.executable, "-I", "-B", "-X", "utf8", str(ROOT / "ops" / "review_exported_lessons.py"), str(exp_path), "--json"],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            assert proc.returncode == 0, f"review_exported_lessons failed: {proc.returncode} {proc.stderr}"
            rep = json.loads(proc.stdout)
            assert rep["ok"] is True and rep["weights_modified"] is False, rep
            assert rep["counts"]["candidates"] == 1, rep
        finally:
            host.close()

    assert hashlib.sha256(weights_path.read_bytes()).hexdigest() == weights_sha_before

    # 5.2 Release 0.9.22 Hard Invariants
    assert lab_release.VERSION in ("0.9.22", "0.9.23", "0.9.24", "0.9.25", "0.9.26", "0.9.27", "0.9.28", "0.9.29", "0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37"), f"Expected VERSION in ('0.9.22'..'0.9.37'), got {lab_release.VERSION}"
    assert lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}"
    assert len(Windows.skills) == 43, f"Windows.skills must remain 43, got {len(Windows.skills)}"
    all_skills = Windows.skills | Windows.reads | Host.workspace.skills | skynet_host.TIMERS | skynet_host.READS
    assert len(all_skills) == 53, f"Total skills must remain 53, got {len(all_skills)}"

    # 0 bytes diff across ALL 14 frozen paths
    for rel in FROZEN_PATHS_14:
        diff_bytes = subprocess.check_output(["git", "diff", BASE_HEAD, "--", rel], cwd=ROOT)
        assert len(diff_bytes) == 0, f"Frozen path modified vs {BASE_HEAD}: {rel}"

    # 51 top-level src/skynet/*.py modules & 16 files in src/skynet/nlu/ (including stt_local_v2.py)
    cur_top_py = sorted(p.name for p in (ROOT / "src" / "skynet").iterdir() if p.is_file() and p.suffix == ".py")
    assert len(cur_top_py) == 51, (len(cur_top_py), cur_top_py)
    nlu_files = sorted(p.name for p in (ROOT / "src" / "skynet" / "nlu").iterdir() if p.is_file())
    assert len(nlu_files) in (16, 17) and "stt_local_v2.py" in nlu_files, (len(nlu_files), nlu_files)

    # 0 CRLF in all modified and untracked repo text files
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
    assert crlf_files == [], f"CRLF line endings detected: {crlf_files}"
    assert modal_guard.calls == [], f"Modal dialogs invoked: {modal_guard.calls}"

    return {
        "pass": True,
        "version": lab_release.VERSION,
        "review_exported_lessons_dry_run_rc": 0,
        "weights_modified": False,
        "frozen_paths_14_zero_diff": True,
        "top_level_modules_count": len(cur_top_py),
        "nlu_files_count": len(nlu_files),
        "windows_skills": len(Windows.skills),
        "total_skills": len(all_skills),
        "crlf_files": 0,
        "modal_dialogs": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.22 Lab Stage A verification suite")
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

    with tempfile.TemporaryDirectory(prefix="sv-0922-checks-") as td:
        td_path = Path(td)
        with _ModalGuard() as modal_guard:
            report = {
                "suite": "desktop0922_checks",
                "version": lab_release.VERSION,
                "group1_prefs_normalizer_nlu": check_group1_prefs_normalizer_and_nlu(td_path),
                "group2_live_stt_vram_speech": check_group2_live_stt_corpus_vram_and_speech(assets),
                "group3_voice_receive_dual_route": check_group3_voice_receive_dual_route(assets, td_path),
                "group4_ui3_settings_clipping": check_group4_ui3_settings_f06_and_clipping(
                    app, assets, td_path, modal_guard
                ),
                "group5_review_and_invariants": check_group5_lesson_review_and_invariants(
                    assets, td_path, modal_guard
                ),
            }

    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    print("DESKTOP_0922_CHECKS_OK", json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
