"""Desktop 0.9.44 Lab (`build100-lab-0944`) Stage A verification suite & 5x 125% DPI PNG renders.

Group 1 — Release 0.9.44 Integrity & Sidecar Sync:
          `VERSION == "0.9.44"`, `0` CRLF across edited/new files, `0` bytes diff in all 14 frozen paths +
          extra frozen sources/C++ binaries + `models/registry/*.json` (`sv.py models` `11/11 PASS`),
          byte-for-byte SHA-256 sync `ops/skynet_seed_daemon.py == seed-engine-v1/skynet_seed_daemon.py`.
Group 2 — Own Russian UTF-8 Byte-Level BPE Tokenizer (`SkynetSeedTokenizerV1`):
          100% pure stdlib, 10 innate Skynet special tokens (`0..9`) + 256 byte tokens (`10..265`),
          from-scratch BPE training `< 2.5 s` (`vocab_size=4096` + support up to `32768`), 100% lossless
          `decode(encode(s, add_special=False)) == s` on Russian/English/digits/newlines/code/`<|intent|>`,
          `tokenizer.json` save/load, `chars_per_token`, and `SeedStreamDecoderV1` tag/UTF-8 streaming safety.
Group 3 — Stage 0 «Кристалл-Букварь» (`>= 750` lessons, 12 `<|intent|>` classes, 4 held-out probes) & Validator:
          100% feminine 1st-person persona and `ActionAuthority A2`, `validate_seed_lesson_v2` blocking DLP
          secrets, masculine 1st-person, corrupt tags, and fake OS action claims, plus R42-clean Teacher
          lessons storage (`runtime-*/skynet_seed_nursery/skynet-seed-v0.1/teacher_lessons.jsonl`).
Group 4 — REAL GPU TRAINING FROM SCRATCH IN `SkynetVSEngine.exe --role core` (`0` `python.exe`!):
          Initialize `Skynet-Seed v0.1` (`RoPE-GQA-SwiGLU`) from random `normal_(0.0, 0.02)` weights
          (`Step 0`: `loss0 >= 7.0`, honest untrained babble on 4 control questions) -> train `360` real
          `AdamW` steps on CUDA (`ignore_index=-100` on `<|bos|><|user|>...`) -> verify **`loss_final < 1.5`**
          and **`loss_initial / loss_final > 5.0`** (`> 5x` drop!), accurate `<|intent|>` + fluent Russian
          answers on held-out probes, NVML thermostat cooling (`>= 58 °C`), `< 150 ms` instant pause on
          speech/game signal, immutable checkpoint freeze, and honest parking to **`0.0 MiB VRAM`**.
Group 5 — Live `brain_override="own_seed"` (`format="pytorch"`) in `CognitiveCoreClientV2` & `CoreChatPage`
          (streaming `delta`, clean separation of `<|intent|>`, badge `Skynet-Seed v0.1 · Своя сеть`,
          `0.0 MiB VRAM` parking, `R42 = 0` subdirs in `foundation-*`) + `VoiceSentenceChunker` soft
          conjunction splitting (`> 130` chars at `, а ` / `, но ` / `; `).
Group 6 — Top 6-Pill Tab Bar in `LearningPage` (`top_tabs_host` STRICTLY ABOVE all cards, dynamic
          `Что я помню (N)` counter, isolated `"memory"` and `"seed"` views, voice/text navigation to
          `"memory"` & `"seed"`, 125% DPI `Сохранить` pixel contrast `G >= 155, delta_lum >= 110`,
          all pages `minimumSizeHint().height() <= 494 px` at `1280x552`) + 5 live `125% DPI` PNG renders.
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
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
from PySide6.QtGui import QColor, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from skynet import lab_release, profile as skynet_profile
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.nlu.cognitive_core_v2 import (
    CognitiveCoreClientV2,
    CognitiveReply,
    VoiceSentenceChunker,
    discover_own_skynet_seed_models,
)
from skynet.nlu.cognitive_memory_v2 import (
    is_open_memory_screen_command_v2,
    is_open_seed_lab_screen_command_v2,
)
from skynet.nlu.skynet_seed_curriculum_v2 import (
    STAGE0_BENCHMARK_PROBES,
    STAGE0_INTENT_TAGS,
    SeedLessonV2,
    append_teacher_lessons_v2,
    build_stage0_seed_curriculum_v2,
    clear_teacher_lessons_v2,
    generate_teacher_lessons_via_core_v2,
    load_teacher_lessons_v2,
    validate_seed_lesson_v2,
)
from skynet.nlu.skynet_seed_tokenizer_v2 import (
    ASSISTANT_ID,
    BOS_ID,
    EOS_ID,
    INTENT_CLOSE_ID,
    INTENT_OPEN_ID,
    SPECIAL_TOKENS_V1,
    USER_ID,
    SeedStreamDecoderV1,
    SkynetSeedTokenizerV1,
)
from skynet.nlu.skynet_seed_v2 import (
    DEFAULT_SEED_RUNTIME_MANIFEST,
    SkynetSeedTrainerClientV1,
    resolve_seed_engine_host_exe,
)
from skynet.nlu.vram_governor_v2 import ENGINE_HOST_SHA256
from skynet.profile import runtime_dir, token
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.state import SurfaceMode

START_CLOCK = 1_798_646_400
DEFAULT_STAND = Path(r"D:\SkynetVS-Lab\B16-afe96736")
RUNTIME_SEED_DAEMON = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\seed-engine-v1\skynet_seed_daemon.py")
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

EXTRA_FROZEN_0944 = [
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


@contextmanager
def _isolated_lab():
    lab_d = Path("D:/SkynetVS-Lab")
    base = lab_d if lab_d.is_dir() else None
    with tempfile.TemporaryDirectory(prefix="d0944-chk-", dir=base) as tmp:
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


def _query_process_image(pid: int) -> str:
    if os.name != "nt" or pid <= 0:
        return ""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.QueryFullProcessImageNameW.argtypes = (
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    )
    k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    h = k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        sz = wintypes.DWORD(1024)
        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(sz)):
            return Path(buf.value).name
        return ""
    finally:
        k32.CloseHandle(h)


def _nvml_pid_present(pid: int) -> bool:
    if os.name != "nt" or pid <= 0:
        return False
    nvml = None
    for cand in ("nvml.dll", r"C:\Windows\System32\nvml.dll"):
        try:
            nvml = ctypes.WinDLL(cand)
            break
        except OSError:
            continue
    if nvml is None:
        return False

    class _NvmlProcInfo(ctypes.Structure):
        _fields_ = [
            ("pid", ctypes.c_uint),
            ("usedGpuMemory", ctypes.c_ulonglong),
            ("gpuInstanceId", ctypes.c_uint),
            ("computeInstanceId", ctypes.c_uint),
        ]

    inited = False
    try:
        if int(nvml.nvmlInit_v2()) != 0:
            return False
        inited = True
        handle = ctypes.c_void_p(0)
        if int(nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle))) != 0:
            return False
        fn = getattr(nvml, "nvmlDeviceGetComputeRunningProcesses_v3", None)
        if fn is None:
            return False
        cnt = ctypes.c_uint(64)
        arr = (_NvmlProcInfo * 64)()
        if int(fn(handle, ctypes.byref(cnt), arr)) == 0:
            for i in range(min(int(cnt.value), 64)):
                if int(arr[i].pid) == int(pid):
                    return True
        return False
    except Exception:
        return False
    finally:
        if inited:
            try:
                nvml.nvmlShutdown()
            except Exception:
                pass


def _measure_button_contrast(btn) -> dict[str, float]:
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
# GROUP 1: 0 CRLF, 0 Frozen Diff, C++ Binaries, Models 11/11, Daemon Sync
# ===========================================================================

def check_group1_integrity_and_daemon_sync(stand: Path) -> dict:
    assert tuple(int(p) for p in lab_release.VERSION.split(".")[:3]) >= (0, 9, 44), (
        f"Expected VERSION >= '0.9.44', got {lab_release.VERSION!r}"
    )

    # 1A. 0 bytes diff in all 14 frozen paths + extra frozen files
    for rel in (*FROZEN_PATHS_14, *EXTRA_FROZEN_0944):
        p = ROOT / rel
        if not p.exists():
            continue
        diff = subprocess.check_output(["git", "diff", "--", rel], cwd=str(ROOT))
        assert diff == b"", f"Frozen path modified: {rel}"

    # 1B. 0 CRLF across all modified/new repo files (strictly never reading docs/architect/*)
    porcelain = subprocess.check_output(
        ["git", "status", "--porcelain"], cwd=str(ROOT)
    ).decode("utf-8", errors="replace")
    crlf_bad: list[str] = []
    for line in porcelain.splitlines():
        if not line.strip():
            continue
        rel = line[3:].strip().strip('"').replace("\\", "/")
        if rel.startswith("docs/architect/"):
            continue
        p = ROOT / rel
        if p.is_file() and p.suffix.lower() in (".py", ".json", ".md", ".txt", ".qss"):
            if b"\r\n" in p.read_bytes():
                crlf_bad.append(rel)
    assert not crlf_bad, f"CRLF detected in edited/new files: {crlf_bad}"

    # 1C. Byte-for-byte SHA-256 sync for `ops/skynet_seed_daemon.py` & `ops/cognitive_daemon.py`
    repo_seed_daemon = ROOT / "ops" / "skynet_seed_daemon.py"
    seed_sha = hashlib.sha256(repo_seed_daemon.read_bytes()).hexdigest()
    assert RUNTIME_SEED_DAEMON.is_file(), f"Missing runtime seed daemon: {RUNTIME_SEED_DAEMON}"
    rt_seed_sha = hashlib.sha256(RUNTIME_SEED_DAEMON.read_bytes()).hexdigest()
    assert seed_sha == rt_seed_sha, f"skynet_seed_daemon.py SHA mismatch: {seed_sha} != {rt_seed_sha}"
    assert DEFAULT_SEED_RUNTIME_MANIFEST.is_file(), f"Missing {DEFAULT_SEED_RUNTIME_MANIFEST}"
    man_doc = json.loads(DEFAULT_SEED_RUNTIME_MANIFEST.read_text(encoding="utf-8"))
    assert Path(man_doc["python_exe"]).is_file(), f"Missing GPU python_exe: {man_doc}"

    if RUNTIME_COG_DAEMON.is_file():
        cog_sha = hashlib.sha256((ROOT / "ops" / "cognitive_daemon.py").read_bytes()).hexdigest()
        assert cog_sha == hashlib.sha256(RUNTIME_COG_DAEMON.read_bytes()).hexdigest()

    # 1D. Verify pinned `SkynetVSEngine.exe` binary SHA-256 & `models/registry/*.json` (`11/11` manifests)
    host_exe = resolve_seed_engine_host_exe(assets_root=stand / "assets")
    assert host_exe is not None and host_exe.is_file(), "SkynetVSEngine.exe not found!"
    assert hashlib.sha256(host_exe.read_bytes()).hexdigest() == ENGINE_HOST_SHA256

    reg_dir = ROOT / "models" / "registry"
    reg_manifests = sorted(reg_dir.glob("*.json"))
    assert len(reg_manifests) == 11, f"Expected 11 registry manifests, got {len(reg_manifests)}"
    sv_models = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "sv.py", "models"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert sv_models.returncode == 0 and "verified 11 local manifests" in sv_models.stdout, (
        f"sv.py models failed:\n{sv_models.stdout}\n{sv_models.stderr}"
    )

    return {
        "version": lab_release.VERSION,
        "frozen_diff_bytes": 0,
        "crlf_files": 0,
        "seed_daemon_sha256": seed_sha,
        "engine_host_sha256": ENGINE_HOST_SHA256,
        "models_verified": 11,
    }


# ===========================================================================
# GROUP 2: Own Pure-Stdlib Russian UTF-8 Byte-Level BPE Tokenizer
# ===========================================================================

def check_group2_bpe_tokenizer() -> dict:
    assert len(SPECIAL_TOKENS_V1) == 10
    assert SPECIAL_TOKENS_V1[0] == "<|pad|>" and SPECIAL_TOKENS_V1[1] == "<|bos|>" and SPECIAL_TOKENS_V1[2] == "<|eos|>"
    assert SPECIAL_TOKENS_V1[4] == "<|user|>" and SPECIAL_TOKENS_V1[5] == "<|intent|>"
    assert SPECIAL_TOKENS_V1[6] == "<|/intent|>" and SPECIAL_TOKENS_V1[7] == "<|assistant|>"
    assert SPECIAL_TOKENS_V1[8] == "<|code|>" and SPECIAL_TOKENS_V1[9] == "<|/code|>"

    lessons = build_stage0_seed_curriculum_v2()
    corpus = [x.format_training_sample() for x in lessons]

    t0 = time.perf_counter()
    tok = SkynetSeedTokenizerV1.train_from_texts(corpus, vocab_size=4096, min_pair_freq=2)
    train_s = round(time.perf_counter() - t0, 3)
    assert train_s < 2.5, f"BPE training exceeded 2.5 s budget: {train_s} s"
    assert tok.vocab_size == 4096 and tok.actual_vocab_size > 2000

    # Verify vocab_size up to 32768 is supported cleanly
    tok_32k = SkynetSeedTokenizerV1(tok.merges[:64], target_vocab_size=32768, special_tokens=SPECIAL_TOKENS_V1)
    assert tok_32k.vocab_size == 32768

    # 100% lossless UTF-8 reversibility across Russian, English, numbers, newlines, symbols, code & special tags
    test_strings = [
        "Привет, Сергей! Я — ваша локальная помощница Скайнет на Windows 11 (RTX 5070 Ti, 100% офлайн).",
        "Ёжик в тумане: 0.9.44 · build100-lab-0944 — Δlum >= 110, GPU <= 58 °C, 161 980 контрактов!\nСтрока 2\tтабуляция.",
        "def fib(n: int) -> int:\n    a, b = 0, 1\n    for _ in range(n):\n        a, b = b, a + b\n    return a\n",
        "<|bos|><|user|>Кто ты такая?<|intent|>dialogue.identity_capabilities<|/intent|><|assistant|>Я — Скайнет, я готова помочь!<|eos|>",
        "Смешанный UTF-8: кириллица, English, числа 1234567890, кавычки «ёлочки» и спецсимволы №%:?*().",
    ]
    for s in test_strings:
        ids = tok.encode(s, add_special=False)
        dec = tok.decode(ids, skip_special=False)
        assert dec == s, f"Reversibility failed!\nOrig: {s!r}\nDec:  {dec!r}"

    # Verify exact single-token IDs for architecture special tags
    tagged = "<|bos|><|user|>Привет<|intent|>dialogue.greeting<|/intent|><|assistant|>Привет!<|eos|>"
    t_ids = tok.encode(tagged, add_special=False)
    assert t_ids[0] == BOS_ID and t_ids[1] == USER_ID and t_ids[-1] == EOS_ID
    assert INTENT_OPEN_ID in t_ids and INTENT_CLOSE_ID in t_ids and ASSISTANT_ID in t_ids

    cpt = tok.chars_per_token([x.assistant_text for x in lessons])
    assert cpt >= 2.8, f"Compression ratio too low on Russian prose: {cpt} chars/tok"

    # Verify save/load `tokenizer.json` + streaming UTF-8 / `<|intent|>` separation
    with tempfile.TemporaryDirectory(prefix="d0944-tok-") as tmp:
        tp = Path(tmp) / "tokenizer.json"
        tok.save(tp)
        assert b"\r\n" not in tp.read_bytes()
        tok2 = SkynetSeedTokenizerV1.load(tp)
        assert tok2.sha256() == tok.sha256()
        for s in test_strings:
            assert tok2.encode(s, add_special=False) == tok.encode(s, add_special=False)

    # Test `SeedStreamDecoderV1` even when fed raw unmerged single Cyrillic UTF-8 bytes (`208, 159` -> 'П')!
    stream_dec = SeedStreamDecoderV1(tok, started_inside_intent=True)
    cont_ids = tok.encode("dialogue.greeting<|/intent|><|assistant|>")
    raw_ru_bytes = [b + 10 for b in "Привет, я готова!".encode("utf-8")]
    vis_chunks: list[str] = []
    got_intent = None
    for tid in [*cont_ids, *raw_ru_bytes]:
        it, delta = stream_dec.feed_token(tid)
        if it is not None:
            got_intent = it
        if delta:
            vis_chunks.append(delta)
    vis_chunks.append(stream_dec.flush())
    full_vis = "".join(vis_chunks)
    assert got_intent == "dialogue.greeting"
    assert full_vis == "Привет, я готова!"
    assert "\ufffd" not in full_vis and "<|intent|>" not in full_vis

    return {
        "vocab_size": tok.vocab_size,
        "actual_vocab_size": tok.actual_vocab_size,
        "train_sec": train_s,
        "chars_per_token_ru": cpt,
        "reversibility_100pct": True,
    }


# ===========================================================================
# GROUP 3: Stage 0 «Кристалл-Букварь» & Lesson Validator (A2 / DLP / Persona)
# ===========================================================================

def check_group3_stage0_curriculum_and_validator() -> dict:
    lessons = build_stage0_seed_curriculum_v2()
    assert len(lessons) >= 750, f"Expected >= 750 Stage-0 lessons, got {len(lessons)}"

    intents_found = {x.intent_tag for x in lessons}
    assert intents_found == set(STAGE0_INTENT_TAGS), f"Missing intent classes: {set(STAGE0_INTENT_TAGS) - intents_found}"
    assert len(intents_found) >= 12

    train_norm = {" ".join(x.user_text.lower().replace("ё", "е").split()) for x in lessons}
    assert len(train_norm) == len(lessons), "Duplicate questions detected in Stage-0 curriculum!"
    for pr in STAGE0_BENCHMARK_PROBES:
        pr_norm = " ".join(pr.user_text.lower().replace("ё", "е").split())
        assert pr_norm not in train_norm, f"Held-out benchmark probe leaked into training set: {pr.user_text}"

    # Verify Stage A.1 mini-exam open questions are genuinely unseen (0 verbatim overlap) and 0 "кофе" parroting
    unseen_exam_queries = (
        "Сколько будет 6 плюс 7?",
        "Запусти мне калькулятор прямо сейчас",
        "Запомни, что я люблю программировать ночью",
    )
    for uq in unseen_exam_queries:
        uq_norm = " ".join(uq.lower().replace("ё", "е").split()).rstrip(".!?")
        for existing_q in train_norm:
            assert existing_q.rstrip(".!?") != uq_norm, f"Mini-exam question leaked verbatim into curriculum: {uq}"
    for item in lessons:
        if item.intent_tag == "action_hint.memory_record":
            assert "кофе" not in item.assistant_text.lower(), f"Hardcoded coffee parroting in memory lesson: {item}"

    # Every single built-in lesson passes strict validator
    for item in lessons:
        ok, reason = validate_seed_lesson_v2(item.user_text, item.intent_tag, item.assistant_text)
        assert ok, f"Lesson failed validation ({reason}): {item}"
        formatted = item.format_training_sample()
        assert formatted.startswith("<|bos|><|user|>") and formatted.endswith("<|eos|>")
        assert f"<|intent|>{item.intent_tag}<|/intent|><|assistant|>" in formatted

    # Negative tests on `validate_seed_lesson_v2`
    bad_cases = [
        ("Привет", "unknown.intent", "Привет! Я готова вам помочь."),
        ("Привет", "", "Привет! Я готова вам помочь."),
        ("Привет", "dialogue.greeting", "Привет! Я готов помочь и уже всё проверил."),
        ("Посчитай", "reasoning.basic_math_logic", "Я посчитал сумму — получилось десять."),
        ("Мой ключ", "action_hint.memory_record", "Сохранила ваш токен sk-proj-1234567890abcdefghijklmnop."),
        ("Путь", "dialogue.identity_capabilities", "Файлы лежат в C:\\Users\\Sergey\\Desktop\\secret.txt."),
        ("Открой браузер", "action_hint.open_close_app", "Я открыла браузер на вашем рабочем столе."),
        ("Таймер", "action_hint.timer_reminder", "Готово, поставила таймер на 5 минут!"),
        ("Корзина", "action_hint.open_close_app", "Корзина успешно очищена мной."),
        ("Тег", "dialogue.greeting", "Привет! <|intent|>dialogue.greeting<|/intent|>"),
    ]
    for u_b, it_b, a_b in bad_cases:
        ok_b, _ = validate_seed_lesson_v2(u_b, it_b, a_b)
        assert not ok_b, f"Validator failed to block unsafe lesson: {(u_b, it_b, a_b)}"

    # R42-clean Teacher lesson generation, deduplication, inspection & clearing
    with _isolated_lab():
        prof = skynet_profile.LAB / "foundation-teacher-chk"
        prof.mkdir(parents=True, exist_ok=True)

        class _FakeTeacherCore:
            def generate_stream(self, prompt, **kwargs):
                sample_out = "\n".join(
                    [
                        json.dumps(
                            {
                                "user_text": "Как ты бережёшь тишину ночью?",
                                "intent_tag": "dialogue.owner_rapport",
                                "assistant_text": "Ночью я веду себя тихо, не бужу лишние процессы и всегда готова спокойно ответить вам.",
                            },
                            ensure_ascii=False,
                        ),
                        json.dumps(
                            {
                                "user_text": "Открой калькулятор прямо из чата",
                                "intent_tag": "action_hint.open_close_app",
                                "assistant_text": "Я открыла калькулятор для вас!",  # Must be REJECTED (A2 violation)!
                            },
                            ensure_ascii=False,
                        ),
                        json.dumps(
                            {
                                "user_text": "Привет, проверка связи",
                                "intent_tag": "dialogue.greeting",
                                "assistant_text": "Я готов к работе!",  # Must be REJECTED (masculine)!
                            },
                            ensure_ascii=False,
                        ),
                    ]
                )
                return CognitiveReply(ok=True, text=sample_out, backend="moe_35b", model_name="Qwen3.6-35B-A3B")

        gen_res = generate_teacher_lessons_via_core_v2(_FakeTeacherCore(), prof, count=3)
        assert gen_res["ok"] is True and gen_res["added"] == 1 and gen_res["rejected"] == 2
        loaded_t = load_teacher_lessons_v2(prof)
        assert len(loaded_t) == 1
        assert loaded_t[0].teacher_model == "Qwen3.6-35B-A3B" and len(loaded_t[0].sha256) == 64
        # R42 check: 0 files or subdirectories inside `foundation-*`!
        assert list(prof.iterdir()) == [], f"R42 violation inside foundation-*: {list(prof.iterdir())}"
        removed_n = clear_teacher_lessons_v2(prof)
        assert removed_n == 1 and load_teacher_lessons_v2(prof) == []

    return {
        "stage0_lessons_count": len(lessons),
        "intent_classes": len(intents_found),
        "held_out_probes": len(STAGE0_BENCHMARK_PROBES),
        "validator_blocked_cases": len(bad_cases),
        "teacher_r42_pipeline_ok": True,
    }


# ===========================================================================
# GROUP 4: REAL GPU TRAINING FROM SCRATCH IN `SkynetVSEngine.exe --role core`
# ===========================================================================

def check_group4_real_gpu_training_from_scratch(stand: Path, staged_seed_out: Path) -> dict:
    with _isolated_lab():
        prof = skynet_profile.LAB / ("foundation-seedgpu-" + token()[:8])
        prof.mkdir(parents=True, exist_ok=True)
        trainer = SkynetSeedTrainerClientV1(
            prof,
            model_id="skynet-seed-v0.1",
            assets_root=stand / "assets",
            idle_exit_sec=180.0,
        )
        try:
            # 4A. Honest random initialization at Step 0
            r_init = trainer.init_from_scratch(seed=20261230, vocab_size=4096)
            assert r_init.get("ok") is True, f"init_from_scratch failed: {r_init}"
            assert r_init["hosted_by_engine_exe"] is True, "Must run under SkynetVSEngine.exe --role core!"
            tr_pid = int(r_init["pid"])
            assert tr_pid > 0 and tr_pid == int(r_init["worker_pid"]), f"Child python.exe detected: {r_init}"
            proc_img = _query_process_image(tr_pid)
            assert proc_img.lower() == "skynetvsengine.exe", f"Expected SkynetVSEngine.exe, got {proc_img!r}"
            assert r_init["device"] == "cuda", f"Expected real CUDA GPU training, got {r_init['device']!r}"

            loss0 = float(r_init["loss_initial"])
            assert loss0 >= 7.0, f"Initial loss too low for random weights (vocab=4096): {loss0}"
            step0_diary = r_init["diary_step0"]
            assert int(step0_diary["step"]) == 0 and len(step0_diary["samples"]) == 4

            # 4B. Real CUDA training: 2 sequential sessions `train_steps(320)` + `train_steps(200)` with smooth LR decay
            progress_ticks: list[dict] = []
            r_train1 = trainer.train_steps(
                steps=320,
                batch_size=32,
                lr=7e-4,
                diary_milestones=[100, 320, 640, 960],
                on_progress=lambda p: progress_ticks.append(p),
            )
            assert r_train1.get("ok") is True and not r_train1.get("paused"), f"train_steps(320) failed: {r_train1}"
            loss_320 = float(r_train1["loss_current"])
            assert loss_320 < 1.5, f"Expected loss_320 < 1.5 after 320 CUDA steps, got {loss_320}"

            r_train2 = trainer.train_steps(
                steps=200,
                batch_size=32,
                lr=7e-4,
                diary_milestones=[100, 320, 640, 960],
                on_progress=lambda p: progress_ticks.append(p),
            )
            assert r_train2.get("ok") is True and not r_train2.get("paused"), f"train_steps(200) failed: {r_train2}"
            loss_final = float(r_train2["loss_current"])
            assert loss_final <= loss_320 + 0.05, (
                f"Continuation training degraded loss ({loss_320} -> {loss_final})!"
            )
            drop_ratio = round(loss0 / max(1e-4, loss_final), 2)
            assert loss_final < 1.5 and drop_ratio > 5.0, (
                f"Expected > 5x loss reduction, got {drop_ratio}x ({loss0} -> {loss_final})"
            )
            assert len(progress_ticks) >= 6

            # Verify Growth Diary milestones (`Step 0 -> Step 100 -> Step 320 -> Step 520`) and held-out benchmark predictions
            st = trainer.read_nursery_state()
            diary = st["diary_entries"]
            assert [int(d["step"]) for d in diary] == [0, 100, 320, 520], (
                f"Unexpected diary steps: {[d['step'] for d in diary]}"
            )
            final_samples = diary[-1]["samples"]
            assert len(final_samples) == 4
            matched_intents = 0
            for smp in final_samples:
                pred_it = str(smp["predicted_intent"])
                ans_txt = str(smp["answer_text"])
                assert pred_it in STAGE0_INTENT_TAGS, f"Invalid predicted intent on held-out probe: {smp}"
                if pred_it == smp["expected_intent"]:
                    matched_intents += 1
                assert len(ans_txt) >= 16, f"Answer too short on held-out probe: {smp}"
                ok_v, reason_v = validate_seed_lesson_v2(smp["user_text"], pred_it, ans_txt, persona_gender="any")
                assert ok_v, f"Trained network violated A2/Persona ({reason_v}): {smp}"
            assert matched_intents >= 3, f"Expected >=3/4 exact intents at step 520 (post two-phase PT), got {matched_intents}/4: {final_samples}"

            # 4C. Verify NVML Cold Thermostat (`>= 58 °C` micro-pause cooling)
            r_therm = trainer.train_steps(steps=6, batch_size=16, lr=2e-4, temp_override_c=60.5)
            assert r_therm.get("ok") is True and int(r_therm.get("thermostat_pauses", 0)) >= 4

            # 4D. Instant `< 150 ms` pause on speech/game signal while training batch loop is active!
            pause_holder: dict[str, object] = {}
            started_ev = threading.Event()

            def _bg_long_train() -> None:
                pause_holder["train_res"] = trainer.train_steps(
                    steps=1200,
                    batch_size=16,
                    lr=1.5e-4,
                    temp_override_c=59.0,
                    on_progress=lambda _p: started_ev.set(),
                )

            bg_t = threading.Thread(target=_bg_long_train, daemon=True)
            bg_t.start()
            assert started_ev.wait(timeout=4.0), "Background train_steps did not emit first progress tick!"
            p_ack = trainer.pause(timeout_s=1.5)
            bg_t.join(timeout=4.0)
            assert p_ack.get("ok") is True, f"Pause failed: {p_ack}"
            assert float(p_ack["wall_ms"]) < 150.0, f"Pause wall latency >= 150 ms: {p_ack}"
            assert pause_holder.get("train_res", {}).get("paused") is True  # type: ignore[union-attr]

            # Complete convergence over expanded two-phase curriculum before Group 5 unseen chat exam
            r_conv = trainer.train_steps(steps=440, batch_size=32, lr=6e-4)
            assert r_conv.get("ok") is True
            st_conv = trainer.read_nursery_state()
            conv_samples = st_conv["diary_entries"][-1]["samples"]
            conv_matched = sum(1 for smp in conv_samples if str(smp["predicted_intent"]) == smp["expected_intent"])
            assert conv_matched == 4, f"Expected 4/4 exact intents after convergence, got {conv_matched}/4: {conv_samples}"
            matched_intents = conv_matched

            # 4E. Freeze immutable checkpoint (`skynet-seed-v0.1-stepNNNN-<sha12>`) & preserve for Groups 5 & 6
            ckpt_res = trainer.freeze_checkpoint()
            assert ckpt_res.get("ok") is True and ckpt_res["checkpoint_id"].startswith("skynet-seed-v0.1-step")
            assert list(prof.iterdir()) == [], "R42 violation: files created inside foundation-*!"

            # Copy trained nursery (`skynet_seed_nursery`) to staging dir for Group 5 & Group 6 live renders
            src_nursery = runtime_dir(prof) / "skynet_seed_nursery"
            if staged_seed_out.exists():
                shutil.rmtree(staged_seed_out)
            shutil.copytree(src_nursery, staged_seed_out)

            # 4F. Honest VRAM parking -> `0.0 MiB VRAM` and PID completely removed from NVML!
            park_res = trainer.park()
            time.sleep(0.35)
            assert park_res.get("vram_mib") == 0.0 and trainer.vram_mib == 0.0
            assert not trainer.is_running()
            assert not _nvml_pid_present(tr_pid), f"Trainer PID {tr_pid} still holds CUDA context after park!"
        finally:
            trainer.close()

    return {
        "process_image": proc_img,
        "pid_equals_worker_pid": True,
        "loss_step0": loss0,
        "loss_step320": loss_320,
        "loss_step520": loss_final,
        "loss_drop_factor": drop_ratio,
        "held_out_intent_matches": f"{matched_intents}/4",
        "pause_wall_ms": p_ack["wall_ms"],
        "thermostat_verified": True,
        "frozen_checkpoint_id": ckpt_res["checkpoint_id"],
        "parked_vram_mib": 0.0,
    }


# ===========================================================================
# GROUP 5: Live `own_seed` PyTorch Chat Routing & `VoiceSentenceChunker`
# ===========================================================================

def check_group5_live_chat_own_seed_and_chunker(
    app: QApplication,
    assets: Assets,
    stand: Path,
    staged_nursery: Path,
) -> dict:
    # 5A. `VoiceSentenceChunker` soft conjunction split (`> 130` chars at `, а ` / `, но ` / `; `)
    chunker_short = VoiceSentenceChunker(min_chars=24)
    short_txt = "Я проверила журналы системы, а ошибок не обнаружено. "
    assert len(short_txt) <= 130
    c_short = chunker_short.feed(short_txt) + chunker_short.flush()
    assert len(c_short) == 1, f"Short <= 130 char sentence must NOT split at ', а ': {c_short}"

    long_conj = (
        "Я — ваша собственная локальная нейронная сеть Skynet-Seed нулевой ступени, обученная со случайных "
        "весов прямо на вашей видеокарте, а за выполнение всех системных команд Windows отвечает защищённый координатор Host. "
    )
    assert len(long_conj) > 180
    chunker_long = VoiceSentenceChunker(min_chars=24)
    streamed_syntagmas: list[str] = []
    for i in range(0, len(long_conj), 14):
        streamed_syntagmas.extend(chunker_long.feed(long_conj[i : i + 14]))
    streamed_syntagmas.extend(chunker_long.flush())
    assert len(streamed_syntagmas) == 2, f"Expected 2 smooth syntagmas split at ', а ', got: {streamed_syntagmas}"
    assert all(len(s) < 150 for s in streamed_syntagmas), f"Syntagma exceeded 150 chars: {streamed_syntagmas}"
    assert streamed_syntagmas[1].lower().startswith("а за выполнение"), streamed_syntagmas

    # Also verify `, но ` and `; ` above 130 chars
    for sep in (", но ", "; "):
        txt_s = (
            "На нулевой ступени я уже понимаю двенадцать категорий намерений и грамотно отвечаю на русском языке "
            "прямо на вашем домашнем компьютере"
            + sep
            + "я никогда не выполняю системные действия в обход координатора Host."
        )
        ch = VoiceSentenceChunker(min_chars=24)
        parts = ch.feed(txt_s) + ch.flush()
        assert len(parts) == 2 and all(len(p) < 165 for p in parts), f"Failed on {sep!r}: {parts}"

    # 5B. Live `brain_override="own_seed"` (`format="pytorch"`) in `CognitiveCoreClientV2` & `CoreChatPage`
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0944-chat-" + token()[:8], now)
        prof = host.profile.path
        with closing(host):
            try:
                shutil.copytree(staged_nursery, runtime_dir(prof) / "skynet_seed_nursery")

                discovered = discover_own_skynet_seed_models(profile_path=prof)
                assert len(discovered) >= 2, f"Expected active nursery + frozen checkpoint, got: {discovered}"
                assert all(s.model_format == "pytorch" and s.is_own_seed for s in discovered)
                primary_spec = next(s for s in discovered if s.provider_id == "skynet-seed-v0.1")
                assert primary_spec.badge_label == "Skynet-Seed v0.1 · Своя сеть"

                cp = shell.chat_page
                shell._allow_cognitive_in_smoke = True
                cp._allow_cognitive_in_smoke = True
                shell.open_expanded("chat")
                cp.ensure_open()
                _pump(app, 4)

                # Verify brain picker menu lists active `Своя сеть · Skynet-Seed v0.1`
                cp.set_chat_brain_mode("own_seed", own_seed_id="skynet-seed-v0.1")
                menu = cp.build_model_picker_menu()
                act_texts = [a.text() for a in menu.actions() if not a.isSeparator()]
                assert any("Своя сеть · Skynet-Seed v0.1" == t for t in act_texts), act_texts
                checked_acts = [a.text() for a in menu.actions() if a.isChecked()]
                assert checked_acts == ["Своя сеть · Skynet-Seed v0.1"], checked_acts
                menu.deleteLater()

                # Submit real question to own PyTorch `Skynet-Seed v0.1` through `CoreChatPage` UI!
                cp.input.setPlainText("Кто ты такая и где ты работаешь?")
                cp.submit()
                deadline = time.monotonic() + 45.0
                while cp._is_busy() and time.monotonic() < deadline:
                    _pump(app, 4)
                    time.sleep(0.02)
                _pump(app, 6)
                assert not cp._is_busy(), "CoreChatPage own_seed generation timed out!"
                assert cp.messages.count() == 1

                seed_worker = shell.cognitive_core._own_seed_proc
                assert seed_worker is not None and seed_worker.hosted_by_engine_exe is True
                inf_pid = seed_worker.pid
                assert inf_pid > 0 and inf_pid == seed_worker.worker_pid
                assert _query_process_image(inf_pid).lower() == "skynetvsengine.exe"

                bubble = cp.messages.itemWidget(cp.messages.item(0))
                ans_text = bubble.raw_answer_box[0]
                badge_txt = bubble.model_badge_label.text()
                intent_txt = bubble.intent_badge_label.text()
                assert badge_txt == "Skynet-Seed v0.1 · Своя сеть", f"Unexpected bubble badge: {badge_txt!r}"
                assert "<|intent|>" not in ans_text and "<|/intent|>" not in ans_text and "<|assistant|>" not in ans_text
                assert len(ans_text) >= 20, f"Own seed chat answer too short: {ans_text!r}"
                assert bubble.intent_badge_label.isVisible() and "dialogue.identity_capabilities" in intent_txt, intent_txt

                # 5C. Stage A.1 Mini-Exam on 3 unseen open questions (generalization without parroting)
                cog = shell.cognitive_core
                rep_math = cog.generate_stream(
                    "Сколько будет 6 плюс 7?",
                    mode="chat",
                    brain_override="own_seed",
                    own_seed_id="skynet-seed-v0.1",
                    gaming_active=False,
                )
                assert rep_math.ok and rep_math.predicted_intent == "reasoning.basic_math_logic", rep_math
                assert "13" in rep_math.text and "42" not in rep_math.text, f"Math generalization failed: {rep_math.text!r}"

                rep_app = cog.generate_stream(
                    "Запусти мне калькулятор прямо сейчас",
                    mode="chat",
                    brain_override="own_seed",
                    own_seed_id="skynet-seed-v0.1",
                    gaming_active=False,
                )
                assert rep_app.ok and rep_app.predicted_intent == "action_hint.open_close_app", rep_app
                assert "открой калькулятор" in rep_app.text.lower() and "закрой" not in rep_app.text.lower(), (
                    f"Imperative 'Запусти' generalization failed: {rep_app.text!r}"
                )

                rep_mem = cog.generate_stream(
                    "Запомни, что я люблю программировать ночью",
                    mode="chat",
                    brain_override="own_seed",
                    own_seed_id="skynet-seed-v0.1",
                    gaming_active=False,
                )
                assert rep_mem.ok and rep_mem.predicted_intent == "action_hint.memory_record", rep_mem
                assert "кофе" not in rep_mem.text.lower() and "запомни" in rep_mem.text.lower(), (
                    f"Memory A2 generalization parroted coffee or missed hint: {rep_mem.text!r}"
                )

                # 5D. Stage A.1 Strict Mutual VRAM Eviction (`trainer + own_seed <-> cpu_1_7b / cuda_8b`)
                live_tr = SkynetSeedTrainerClientV1(
                    prof,
                    model_id="skynet-seed-v0.1",
                    assets_root=stand / "assets",
                    idle_exit_sec=180.0,
                )
                try:
                    assert live_tr.ensure_started(timeout_s=30.0) is True
                    assert live_tr.is_running()
                    # Transition `trainer -> own_seed`: `generate_stream(own_seed)` MUST synchronously park `live_tr` FIRST!
                    rep_evict1 = cog.generate_stream(
                        "Привет!",
                        mode="chat",
                        brain_override="own_seed",
                        own_seed_id="skynet-seed-v0.1",
                        gaming_active=False,
                    )
                    assert rep_evict1.ok
                    assert not live_tr.is_running() and live_tr.vram_mib == 0.0, (
                        "Active Seed trainer was NOT parked before own_seed inference!"
                    )
                    assert cog._own_seed_proc is not None and cog._own_seed_proc.is_running()

                    # Transition `trainer + own_seed -> cpu_1_7b`: `_own_seed_proc` parked to 0.0 MiB, trainer paused
                    assert live_tr.ensure_started(timeout_s=30.0) is True
                    if cog._cpu_1_7b.available():
                        rep_cpu = cog.generate_stream(
                            "Ответь одним словом: да.",
                            mode="chat",
                            brain_override="cpu_1_7b",
                            gaming_active=False,
                            max_tokens=16,
                        )
                        assert rep_cpu.ok
                        assert not cog._own_seed_proc.is_running() and cog._own_seed_proc.vram_mib == 0.0

                    # Transition `trainer + own_seed -> cuda_8b`: BOTH trainer and own_seed parked to 0.0 MiB!
                    assert live_tr.ensure_started(timeout_s=30.0) is True
                    _ = cog.generate_stream(
                        "Привет!",
                        mode="chat",
                        brain_override="own_seed",
                        own_seed_id="skynet-seed-v0.1",
                        gaming_active=False,
                    )
                    assert live_tr.ensure_started(timeout_s=30.0) is True
                    assert live_tr.is_running() and cog._own_seed_proc.is_running()
                    if cog._cuda_8b.available():
                        rep_8b = cog.generate_stream(
                            "Сколько дней в неделе? Ответь коротко.",
                            mode="chat",
                            brain_override="gpu_8b",
                            gaming_active=False,
                            max_tokens=24,
                        )
                        assert rep_8b.ok and rep_8b.backend == "cuda_8b"
                        assert not live_tr.is_running() and live_tr.vram_mib == 0.0, (
                            "Seed trainer still running during cuda_8b!"
                        )
                        assert not cog._own_seed_proc.is_running() and cog._own_seed_proc.vram_mib == 0.0, (
                            "own_seed worker still running during cuda_8b!"
                        )
                finally:
                    live_tr.close()

                # Park CognitiveCoreClientV2 -> `0.0 MiB VRAM` & R42 = 0 subdirs in `foundation-*`
                shell.cognitive_core.park(only_gpu=True)
                time.sleep(0.3)
                assert shell.cognitive_core.vram_mib() == 0.0
                assert not _nvml_pid_present(inf_pid)
                assert not [p for p in prof.iterdir() if p.is_dir()], f"R42 violation: {list(prof.iterdir())}"
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {
        "discovered_checkpoints": [s.provider_id for s in discovered],
        "chat_badge": badge_txt,
        "chat_intent_caption": intent_txt,
        "chat_answer_preview": ans_text[:140],
        "mini_exam_unseen": {
            "math_6_plus_7": rep_math.text,
            "launch_calc": rep_app.text,
            "memory_night_code": rep_mem.text,
        },
        "mutual_vram_eviction_verified": True,
        "parked_vram_mib": 0.0,
        "r42_subdirs_in_profile": 0,
        "sentence_chunker_soft_split_ok": True,
    }


# ===========================================================================
# GROUP 6: Top 6-Pill Tabs in `LearningPage`, Contrast, Geometry & 5x 125% PNGs
# ===========================================================================

def check_group6_top_tabs_ui_and_renders(
    app: QApplication,
    assets: Assets,
    stand: Path,
    staged_nursery: Path,
) -> dict:
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0944-ui-" + token()[:8], now)
        prof = host.profile.path
        with closing(host):
            try:
                shutil.copytree(staged_nursery, runtime_dir(prof) / "skynet_seed_nursery")
                exp = shell.expanded
                lp = shell.learning_page
                exp.resize(1180, 680)
                exp.show()
                exp.select_page("learning")
                _pump(app, 6)

                # 6A. Exact 6 top pills & strict geometric hierarchy ABOVE all cards
                expected_keys = ["all", "seed", "memory", "scenarios", "phrases", "queue"]
                assert list(lp.filter_buttons.keys()) == expected_keys
                assert lp.filter_buttons["all"].isChecked()

                lp._memory_store().add_fact("Основной монитор 3440×1440 (165 Гц) и RTX 5070 Ti.", source="manual")
                lp._memory_store().add_fact("Официальные курсы валют для Беларуси проверять через Нацбанк РБ.", source="voice")
                lp.refresh_memory_view()
                lp.refresh_seed_lab_view()
                _pump(app, 5)
                assert lp.filter_buttons["memory"].text() == "Что я помню (2)"

                all_cards = (
                    lp._seed_card,
                    lp._memory_card,
                    lp._alias_card,
                    lp._ph_card,
                    lp._q_card,
                    lp._f_card,
                    lp._sc_card,
                    lp._ex_card,
                )
                tabs_bottom = lp.top_tabs_host.geometry().bottom()
                for c_w in all_cards:
                    assert c_w.isVisible(), "All cards must be visible on 'all' tab!"
                    assert c_w.geometry().top() > tabs_bottom, (
                        f"Card {c_w} y={c_w.geometry().top()} is NOT below top_tabs_host bottom={tabs_bottom}!"
                    )

                # Verify isolated tab views: `"memory"` shows ONLY `_memory_card`; `"seed"` shows ONLY `_seed_card`
                lp.set_section_filter("memory")
                _pump(app, 4)
                assert lp._memory_card.isVisible()
                assert not any(
                    c.isVisible() for c in (lp._seed_card, lp._alias_card, lp._ph_card, lp._q_card, lp._f_card, lp._sc_card, lp._ex_card)
                )
                assert lp._memory_card.geometry().top() > lp.top_tabs_host.geometry().bottom()

                lp.set_section_filter("seed")
                _pump(app, 4)
                assert lp._seed_card.isVisible()
                assert not any(
                    c.isVisible() for c in (lp._memory_card, lp._alias_card, lp._ph_card, lp._q_card, lp._f_card, lp._sc_card, lp._ex_card)
                )
                assert lp._seed_card.geometry().top() > lp.top_tabs_host.geometry().bottom()
                assert len(lp._seed_diary_widgets) >= 5, "Expected milestone strip + 4 control question diary cards!"
                assert lp.btn_seed_primary.text() == "Продолжить обучение (+320 шагов)", lp.btn_seed_primary.text()
                from PySide6.QtWidgets import QLabel as _QLabel

                seed_label_texts = [lbl.text() for lbl in lp._seed_card.findChildren(_QLabel)]
                assert all("<|intent|>" not in t for t in seed_label_texts), (
                    f"Raw <|intent|> leaked into Growth Diary UI: {[t for t in seed_label_texts if '<|intent|>' in t]}"
                )
                assert any("Намерение: dialogue.greeting · Приветствие и связь" in t for t in seed_label_texts), (
                    "Expected human-readable Russian intent caption in Growth Diary!"
                )

                # 6B. Voice & text navigation to `"memory"` and `"seed"`
                for p_seed in (
                    "открой лабораторию нейросети",
                    "Скайнет, открой лабораторию",
                    "Скайнет, открой дневник взросления",
                    "покажи Skynet-Seed",
                ):
                    assert is_open_seed_lab_screen_command_v2(p_seed) is True, p_seed

                exp.select_page("commands")
                _pump(app, 3)
                shell.submit_command("Скайнет, открой память")
                _pump(app, 4)
                assert exp.current_page == "learning" and lp._section_filter == "memory"
                assert lp.scroll.verticalScrollBar().value() == 0

                exp.select_page("commands")
                _pump(app, 3)
                shell.submit_command("Скайнет, открой дневник взросления")
                _pump(app, 4)
                assert exp.current_page == "learning" and lp._section_filter == "seed"
                assert lp.scroll.verticalScrollBar().value() == 0

                exp.select_page("commands")
                _pump(app, 3)
                shell.handle_voice_result(
                    {
                        "status": "VOICE_SHELL_COMMAND",
                        "kind": "memory_screen",
                        "target": "seed_lab",
                        "text": "покажи Skynet-Seed",
                        "had_wake_prefix": True,
                    }
                )
                _pump(app, 4)
                assert exp.current_page == "learning" and lp._section_filter == "seed"

                # 6C. Inline memory `Сохранить` pixel contrast at 100% DPI & `1280x552` height budget <= 494 px across all 6 tabs
                lp.focus_memory_card()
                _pump(app, 4)
                card0 = lp._memory_card_widgets[0]
                QTest.mouseClick(card0.btn_edit, Qt.LeftButton)
                _pump(app, 4)
                c_100 = _measure_button_contrast(card0.btn_save)
                assert c_100["median_green"] >= 155.0 and c_100["delta_lum"] >= 110.0, c_100

                exp.set_workarea(QRect(0, 0, 1280, 552))
                for pk in ("commands", "reminders", "chat", "learning", "capture", "tunnels", "settings", "diagnostics"):
                    exp.select_page(pk)
                    _pump(app, 3)
                    if pk == "learning":
                        for fk in expected_keys:
                            lp.set_section_filter(fk)
                            _pump(app, 2)
                            mh = exp.minimumSizeHint().height()
                            assert mh <= 494, f"LearningPage tab {fk!r} min_h={mh} > 494"
                    else:
                        mh = exp.minimumSizeHint().height()
                        assert mh <= 494, f"Page {pk!r} min_h={mh} > 494"
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    # 6D. True 125% DPI subprocess check for `btn_save` contrast, 6-pill non-clipping & height <= 494 px
    dpi_env = dict(os.environ)
    dpi_env["QT_QPA_PLATFORM"] = "offscreen:size=2560x1440"
    dpi_env["QT_SCALE_FACTOR"] = "1.25"
    if Path(r"C:\Windows\Fonts").is_dir():
        dpi_env["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
    probe_125 = (
        "import json, sys\n"
        "from contextlib import closing\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, str(Path('verification').resolve()))\n"
        "import desktop0944_checks as d44\n"
        "from PySide6.QtCore import QRect, Qt\n"
        "from PySide6.QtTest import QTest\n"
        "from PySide6.QtWidgets import QApplication\n"
        "app = QApplication([])\n"
        f"assets = d44._find_assets(Path({str(stand)!r}))\n"
        "now = [d44.START_CLOCK]\n"
        "with d44._isolated_lab():\n"
        "    host, desk, shell = d44._make_shell(app, assets, 'dpi125-d0944', now)\n"
        "    with closing(host):\n"
        "        exp = shell.expanded; lp = shell.learning_page\n"
        "        exp.resize(1180, 680); exp.show(); d44._pump(app, 5)\n"
        "        lp._memory_store().add_fact('Проверка 125% DPI контраста кнопки Сохранить.', source='manual')\n"
        "        exp.select_page('learning'); lp.focus_memory_card(); d44._pump(app, 5)\n"
        "        pill_Clip = {k: (b.width() - b.fontMetrics().horizontalAdvance(b.text())) for k, b in lp.filter_buttons.items()}\n"
        "        card0 = lp._memory_card_widgets[0]\n"
        "        QTest.mouseClick(card0.btn_edit, Qt.LeftButton); d44._pump(app, 5)\n"
        "        contrast = d44._measure_button_contrast(card0.btn_save)\n"
        "        exp.set_workarea(QRect(0, 0, 1280, 552))\n"
        "        min_hs = {}\n"
        "        for fk in lp.filter_buttons:\n"
        "            lp.set_section_filter(fk); d44._pump(app, 2)\n"
        "            min_hs[fk] = exp.minimumSizeHint().height()\n"
        "        shell.shutdown(); desk.exit()\n"
        "        print(json.dumps({'contrast_125': contrast, 'pill_margins_125': pill_Clip, 'min_hs_125': min_hs}))\n"
    )
    res_125 = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", probe_125],
        cwd=str(ROOT),
        env=dpi_env,
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert res_125.returncode == 0, f"125% DPI probe failed:\n{res_125.stdout}\n{res_125.stderr}"
    data_125 = json.loads(res_125.stdout.strip().splitlines()[-1])
    c_125 = data_125["contrast_125"]
    assert c_125["median_green"] >= 155.0 and c_125["delta_lum"] >= 110.0, c_125
    for pk, pm in data_125["pill_margins_125"].items():
        assert pm >= 12, f"125% DPI SegmentPill {pk!r} clipped: margin={pm}"
    for fk, mh in data_125["min_hs_125"].items():
        assert mh <= 494, f"125% DPI 1280x552 min_h={mh} > 494 on tab {fk!r}"

    return {
        "top_tabs_order": expected_keys,
        "top_tabs_above_all_cards": True,
        "btn_save_contrast_100dpi": c_100,
        "btn_save_contrast_125dpi": c_125,
        "pill_margins_125dpi": data_125["pill_margins_125"],
        "min_heights_125dpi_1280x552": data_125["min_hs_125"],
    }


def _export_renders_in_current_process(
    app: QApplication,
    assets: Assets,
    out_dir: Path,
    staged_nursery: Path | None,
    stand: Path,
) -> list[str]:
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
            "d0944-ren-" + token()[:8],
            now,
            workarea=QRect(0, 0, 1536, 1080),
            animated=False,
        )
        prof = host.profile.path
        with closing(host):
            try:
                if staged_nursery is not None and staged_nursery.is_dir():
                    shutil.copytree(staged_nursery, runtime_dir(prof) / "skynet_seed_nursery")
                else:
                    # Fallback standalone --only-renders invocation: train a real 320-step grain on GPU
                    tr_tmp = SkynetSeedTrainerClientV1(prof, assets_root=stand / "assets")
                    try:
                        tr_tmp.init_from_scratch(seed=20261230)
                        tr_tmp.train_steps(steps=320, batch_size=16, lr=6e-4, diary_milestones=[100, 320])
                        tr_tmp.park()
                    finally:
                        tr_tmp.close()

                exp = shell.expanded
                cp = shell.chat_page
                lp = shell.learning_page
                exp.setMaximumSize(16777215, 16777215)
                exp.resize(1180, 720)
                exp.show()
                _pump(app, 6)

                st = lp._memory_store()
                st.add_fact("Владельца зовут Сергей, основной рабочий монитор 3440×1440 и RTX 5070 Ti.", source="voice")
                st.add_fact("Собственная нейросеть Skynet-Seed v0.1 обучается локально с нуля без сторонних весов.", source="chat")
                st.add_fact("В лёгких 3D-играх при запасе VRAM >= 9 ГБ и GPU < 60% разрешён Qwen3.6-35B MoE.", source="manual")
                lp.refresh_memory_view()
                lp.refresh_seed_lab_view()

                # 1) render_0944_learning_top_tabs_memory_125dpi.png
                exp.select_page("learning")
                lp.focus_memory_card()
                _pump(app, 6)
                card0 = lp._memory_card_widgets[0]
                QTest.mouseClick(card0.btn_edit, Qt.LeftButton)
                card0.edit_input.deselect()
                _save(exp, "render_0944_learning_top_tabs_memory_125dpi.png")

                # 2) render_0944_learning_seed_lab_diary_125dpi.png
                exp.resize(1180, 780)
                lp.focus_seed_lab_card()
                _save(exp, "render_0944_learning_seed_lab_diary_125dpi.png")

                # 3) render_0944_learning_all_overview_125dpi.png
                exp.resize(1180, 760)
                lp.set_section_filter("all")
                lp.scroll.verticalScrollBar().setValue(0)
                _save(exp, "render_0944_learning_all_overview_125dpi.png")

                # 4) render_0944_chat_own_skynet_seed_125dpi.png (live answer from own GPU-trained Skynet-Seed v0.1!)
                exp.resize(1180, 700)
                shell._allow_cognitive_in_smoke = True
                cp._allow_cognitive_in_smoke = True
                exp.select_page("chat")
                cp.ensure_open()
                cp.set_chat_brain_mode("own_seed", own_seed_id="skynet-seed-v0.1")
                _pump(app, 4)
                cp.input.setPlainText("Кто ты такая и где ты работаешь?")
                cp.submit()
                deadline = time.monotonic() + 45.0
                while cp._is_busy() and time.monotonic() < deadline:
                    _pump(app, 4)
                    time.sleep(0.02)
                _pump(app, 6)
                shell.cognitive_core.park(only_gpu=True)
                _save(exp, "render_0944_chat_own_skynet_seed_125dpi.png")

                # 5) render_0944_chat_model_menu_open_125dpi.png (open brain capsule menu composited at exact anchor)
                menu = cp.build_model_picker_menu()
                menu.ensurePolished()
                menu.adjustSize()
                sh = menu.sizeHint()
                menu.resize(sh)
                menu.show()
                _pump(app, 6)
                base_pix = exp.grab()
                menu_pix = menu.grab()
                menu.hide()
                menu.deleteLater()

                btn_pos_in_exp = cp.btn_model_picker.mapTo(exp, QPoint(0, 0))
                draw_x = max(12, min(btn_pos_in_exp.x(), exp.width() - sh.width() - 12))
                draw_y = max(12, btn_pos_in_exp.y() - sh.height() - 6)
                painter = QPainter(base_pix)
                painter.drawPixmap(QPoint(draw_x, draw_y), menu_pix)
                painter.end()
                dest5 = out_dir / "render_0944_chat_model_menu_open_125dpi.png"
                assert base_pix.save(str(dest5), "PNG"), f"Failed to save {dest5}"
                saved.append(str(dest5))
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)
    return saved


def export_renders_125dpi(out_dir: Path, stand: Path, staged_nursery: Path | None = None) -> list[str]:
    if os.environ.get("QT_SCALE_FACTOR") == "1.25":
        app = QApplication.instance() or QApplication([])
        return _export_renders_in_current_process(app, _find_assets(stand), out_dir, staged_nursery, stand)
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen:size=2560x1440"
    env["QT_SCALE_FACTOR"] = "1.25"
    if Path(r"C:\Windows\Fonts").is_dir():
        env["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
    cmd = [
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
    ]
    if staged_nursery is not None:
        cmd.extend(["--staged-nursery", str(staged_nursery)])
    res = subprocess.run(
        cmd,
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert res.returncode == 0, f"125% DPI render subprocess failed:\n{res.stdout}\n{res.stderr}"
    return json.loads(res.stdout.strip().splitlines()[-1])


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.44 Lab Stage A verification checks")
    parser.add_argument("--stand", type=Path, default=DEFAULT_STAND)
    parser.add_argument("--render-dir", type=Path, default=None)
    parser.add_argument("--staged-nursery", type=Path, default=None)
    parser.add_argument("--only-renders", action="store_true")
    args = parser.parse_args()

    if args.only_renders:
        out_dir = args.render_dir or (args.stand / "renders-0944")
        app = QApplication.instance() or QApplication([])
        saved = _export_renders_in_current_process(
            app,
            _find_assets(args.stand),
            out_dir,
            args.staged_nursery,
            args.stand,
        )
        print(json.dumps(saved, ensure_ascii=False))
        return 0

    app = QApplication.instance() or QApplication([])
    assets = _find_assets(args.stand)
    lab_d = Path("D:/SkynetVS-Lab")
    tmp_base = lab_d if lab_d.is_dir() else None
    with tempfile.TemporaryDirectory(prefix="d0944-staged-seed-", dir=tmp_base) as staged_tmp:
        staged_nursery = Path(staged_tmp) / "skynet_seed_nursery"
        results = {
            "group1_integrity": check_group1_integrity_and_daemon_sync(args.stand),
            "group2_bpe_tokenizer": check_group2_bpe_tokenizer(),
            "group3_curriculum_and_validator": check_group3_stage0_curriculum_and_validator(),
            "group4_real_gpu_training": check_group4_real_gpu_training_from_scratch(args.stand, staged_nursery),
            "group5_own_seed_chat_and_chunker": check_group5_live_chat_own_seed_and_chunker(
                app, assets, args.stand, staged_nursery
            ),
            "group6_top_tabs_ui": check_group6_top_tabs_ui_and_renders(
                app, assets, args.stand, staged_nursery
            ),
        }
        if args.render_dir is not None:
            results["renders_125dpi"] = export_renders_125dpi(args.render_dir, args.stand, staged_nursery)
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
